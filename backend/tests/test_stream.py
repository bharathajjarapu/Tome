import json
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from llama_index.core.base.llms.types import LLMMetadata
from sqlalchemy import select, update
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from tests.conftest import ANSWER, Account, FakeLLM
from tests.test_chat import ask
from tests.test_upload import make_project, upload
from tome.core.config import settings
from tome.models import Answer, Citation, Message, Role
from tome.rag import chat as ragchat
from tome.services import answer
from tome.worker import tick

DOC = "# Retention\n\nArchived logs are kept for ninety days, then deleted.\n"


def seed(client: TestClient, account: Account) -> str:
    """Index one document in a new project."""
    projectid = make_project(client, account)
    upload(client, account, projectid, "handbook.md", DOC.encode())
    assert tick()
    return projectid


def events(body: str) -> list[str]:
    lines = body.splitlines()
    return [line.removeprefix("event: ") for line in lines if line.startswith("event: ")]


def data(body: str, event: str) -> list[str]:
    frames = body.split("\n\n")
    return [f.split("data: ", 1)[1] for f in frames if f.startswith(f"event: {event}\n")]


def stream(client: TestClient, account: Account, projectid: str, question: str) -> str:
    posted = ask(client, account, projectid, question)
    got = client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": posted["message_id"]},
        headers=account.headers,
    )
    assert got.status_code == 200
    assert got.headers["content-type"].startswith("text/event-stream")
    return got.text


def test_the_event_order_is_fixed(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    account = signup()
    body = stream(client, account, seed(client, account), "How long are logs kept?")
    order = events(body)

    assert order[0] == "message_start"
    assert order[-1] == "message_end"
    assert set(order[1:-1]) == {"token", "citation"}
    assert "citation" not in order[order.index("token"):]
    started = json.loads(data(body, "message_start")[0])
    assert started["reply_id"] == json.loads(data(body, "message_end")[0])["message_id"]


def test_deltas(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str], caplog
) -> None:
    """Preserve provider boundaries, including a marker split between two chunks."""
    account = signup()
    with caplog.at_level("INFO", logger=answer.log.name):
        body = stream(client, account, seed(client, account), "How long are logs kept?")
    assert [json.loads(frame)["text"] for frame in data(body, "token")] == ANSWER
    assert caplog.text.count("first_token_ms=") == 1
    assert "How long are logs kept?" not in caplog.text


def test_refinement(
    client: TestClient,
    signup: Callable[..., Account],
    fakellm: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A small context window must expose only the final refined answer."""
    metadata = LLMMetadata(model_name="fake", num_output=64, context_window=1300)
    monkeypatch.setattr(FakeLLM, "metadata", metadata)
    account = signup()
    project = make_project(client, account)
    upload(client, account, project, "logs.md", b"Logs expire after ninety days. " * 150)
    assert tick()
    body = stream(client, account, project, "When do logs expire?")
    assert len(fakellm) > 1
    assert "".join(json.loads(frame)["text"] for frame in data(body, "token")) == "".join(ANSWER)


def test_citations_carry_their_source(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    account = signup()
    body = stream(client, account, seed(client, account), "How long are logs kept?")
    cited = json.loads(data(body, "citation")[0])

    assert cited["document_name"] == "handbook.md"
    assert cited["section"].endswith("Retention")
    assert cited["page"] is None
    assert "ninety days" in cited["snippet"]


def test_a_generation_failure_ends_with_an_error_event(
    client: TestClient, signup: Callable[..., Account], monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    def boom() -> object:
        raise RuntimeError("upstream is down")

    monkeypatch.setattr(ragchat, "llm", boom)
    account = signup()
    body = stream(client, account, seed(client, account), "How long are logs kept?")

    assert events(body) == ["message_start", "error"]
    assert "upstream" not in body
    assert db.scalar(select(Answer)) is None


@pytest.mark.parametrize("failure", ["busy", "timeout"])
def test_provider(
    client: TestClient, signup: Callable[..., Account], db: Session, monkeypatch, failure: str
) -> None:
    """A transient error makes one request, releases the claim and hides provider details."""
    calls = 0

    def reject(request):
        nonlocal calls
        calls += 1
        if failure == "timeout":
            raise httpx.ReadTimeout("private", request=request)
        return httpx.Response(429, json={"error": {"message": "private"}})

    model = ragchat.llm().model_copy()
    with httpx.Client(transport=httpx.MockTransport(reject)) as http:
        model._http_client = http
        monkeypatch.setattr(ragchat, "llm", lambda: model)
        owner = signup()
        body = stream(client, owner, seed(client, owner), "How long are logs kept?")
    assert calls == 1
    assert "private" not in body
    assert ("busy" if failure == "busy" else "too long") in data(body, "error")[0]
    assert db.scalar(select(Answer)) is None


def test_another_users_message_is_not_found(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    owner = signup("owner@example.com")
    projectid = make_project(client, owner)
    posted = ask(client, owner, projectid, "Mine")
    stranger = signup("stranger@example.com")

    got = client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": posted["message_id"]},
        headers=stranger.headers,
    )
    assert got.status_code == 404


def test_the_answer_and_its_citations_are_stored(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str], db: Session
) -> None:
    account = signup()
    stream(client, account, seed(client, account), "How long are logs kept?")

    stored = db.scalars(select(Message).where(Message.role == Role.assistant)).one()
    assert stored.content == "".join(ANSWER)
    cited = db.scalars(select(Citation).where(Citation.message_id == stored.id)).all()
    assert cited and all("ninety days" in c.snippet or c.snippet for c in cited)
    assert cited[0].section.endswith("Retention")


def test_an_uncovered_question_reaches_the_model_rather_than_a_threshold(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    """Refusing is the model's job now: it sees the passages and decides they do not answer."""
    account = signup()
    body = stream(client, account, seed(client, account), "What is the capital of Peru?")

    assert events(body)[0] == "message_start"
    assert events(body)[-1] == "message_end"
    assert fakellm, "the question must be put to the model"
    assert "capital of Peru" in fakellm[-1]


def test_a_follow_up_question_is_asked_with_the_conversation_in_view(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    account = signup()
    projectid = seed(client, account)
    first = ask(client, account, projectid, "How long are logs kept?")
    client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": first["message_id"]},
        headers=account.headers,
    )
    second = ask(
        client, account, projectid, "And after that?", conversation_id=first["conversation_id"]
    )
    fakellm.clear()
    client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": second["message_id"]},
        headers=account.headers,
    )

    # The follow-up cannot stand alone, so the earlier turn has to reach the model.
    assert any("How long are logs kept?" in prompt for prompt in fakellm)


def test_an_answer_cannot_be_answered_as_a_question(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str], db: Session
) -> None:
    account = signup()
    projectid = seed(client, account)
    stream(client, account, projectid, "How long are logs kept?")
    reply = db.scalars(select(Message).where(Message.role == Role.assistant)).one()

    got = client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": str(reply.id)},
        headers=account.headers,
    )
    assert got.status_code == 404


def test_history_stops_at_the_question_being_answered(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str], db: Session
) -> None:
    account = signup()
    projectid = seed(client, account)
    first = ask(client, account, projectid, "How long are logs kept?")
    ask(client, account, projectid, "And after that?", conversation_id=first["conversation_id"])

    question = db.get(Message, uuid.UUID(first["message_id"]))
    assert answer.history(db, question) == []


def test_recent(
    client: TestClient, signup: Callable[..., Account], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bound the model context while preserving order at equal timestamps."""
    monkeypatch.setattr(settings, "history_limit", 2)
    owner = signup()
    posted = ask(client, owner, make_project(client, owner), "Old")
    thread = uuid.UUID(posted["conversation_id"])
    stamp = datetime.now(UTC)
    rows = [
        Message(
            id=uuid.UUID(int=index),
            conversation_id=thread,
            role=Role.user,
            content=text,
            created_at=stamp,
        )
        for index, text in enumerate(["First", "Second", "Now", "Later"], 1)
    ]
    db.add_all(rows)
    db.flush()
    assert [item.content for item in answer.history(db, rows[2])] == ["First", "Second"]


def test_pending(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    account = signup()
    project = make_project(client, account)
    posted = ask(client, account, project, "Question")
    assert answer.claim(db, uuid.UUID(posted["message_id"])) is not None
    response = client.get(
        f"/projects/{project}/chat/stream",
        params={"message_id": posted["message_id"]},
        headers=account.headers,
    )
    assert response.status_code == 409


def test_disconnect(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    """Closing a stream before its first token releases the question."""
    account = signup()
    project = make_project(client, account)
    posted = ask(client, account, project, "Question")
    question = db.get(Message, uuid.UUID(posted["message_id"]))
    pending = answer.claim(db, question.id)
    assert pending is not None
    with closing(answer.events(question, account.team.id, uuid.UUID(project), pending, [])) as feed:
        assert "message_start" in next(feed)
    assert db.scalar(select(Answer)) is None


def test_replacement(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    account = signup()
    posted = ask(client, account, make_project(client, account), "Question")
    question = uuid.UUID(posted["message_id"])
    thread = uuid.UUID(posted["conversation_id"])
    stale = answer.claim(db, question)
    assert stale is not None
    db.expunge(stale)
    past = datetime.now(UTC) - timedelta(minutes=settings.answer_minutes + 1)
    db.execute(update(Answer).where(Answer.question_id == question).values(claimed_at=past))
    pending = answer.claim(db, question)
    assert pending is not None
    with pytest.raises(NoResultFound):
        answer.persist(stale, thread, "Late", [])
    reply = answer.persist(pending, thread, "Current", [])
    assert db.scalars(select(Message.id).where(Message.role == Role.assistant)).all() == [reply]


def test_a_question_is_answered_once(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    account = signup()
    projectid = seed(client, account)
    posted = ask(client, account, projectid, "How long are logs kept?")
    url = f"/projects/{projectid}/chat/stream"
    params = {"message_id": posted["message_id"]}

    ask(client, account, projectid, "Another question", conversation_id=posted["conversation_id"])
    assert client.get(url, params=params, headers=account.headers).status_code == 200
    assert client.get(url, params=params, headers=account.headers).status_code == 409
