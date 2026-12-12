import uuid
from collections.abc import Callable

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from alembic import command
from tests.conftest import Account
from tests.test_chat import ask
from tests.test_stream import seed
from tests.test_upload import make_project, upload
from tome.models import Answer, Membership, Message, Role

QUESTION = "How long are logs kept?"


def test_backfill(
    client: TestClient, signup: Callable[..., Account], db: Session, schema: Config
) -> None:
    """Link legacy replies while leaving unanswered follow-ups available."""
    account = signup()
    project = make_project(client, account)
    for _ in range(2):
        upload(client, account, project, "notes.md", b"Same filename")
    first = ask(client, account, project, QUESTION)
    thread = uuid.UUID(first["conversation_id"])
    reply = Message(conversation_id=thread, role=Role.assistant, content="Ninety days.")
    db.add(reply)
    db.commit()
    ask(client, account, project, "And backups?", conversation_id=str(thread))

    command.downgrade(schema, "7c1e5a9b2f40")
    command.upgrade(schema, "head")

    docs = client.get(f"/projects/{project}/documents", headers=account.headers).json()
    assert len({doc["series"] for doc in docs}) == 2
    assert all(doc["version"] == 1 for doc in docs)
    link = db.scalars(select(Answer)).one()
    assert link.question_id == uuid.UUID(first["message_id"])
    assert link.reply_id == reply.id


def test_a_full_exchange_reads_back_in_order(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]  # noqa: F811
) -> None:
    account = signup()
    projectid = seed(client, account)
    asked = ask(client, account, projectid, QUESTION)
    client.get(
        f"/projects/{projectid}/chat/stream",
        params={"message_id": asked["message_id"]},
        headers=account.headers,
    )
    ask(client, account, projectid, "And backups?", conversation_id=asked["conversation_id"])

    read = client.get(
        f"/conversations/{asked['conversation_id']}", headers=account.headers
    ).json()
    assert [m["role"] for m in read["messages"]] == [Role.user, Role.assistant, Role.user]
    assert read["messages"][0]["content"] == QUESTION
    assert read["messages"][1]["citations"][0]["section"] == "Retention"
    assert read["messages"][1]["citations"][0]["number"] == 1
    assert read["messages"][2]["citations"] == []


def test_feedback(client: TestClient, signup: Callable[..., Account], db: Session) -> None:
    """Only the conversation owner can rate a reply or undo that rating."""
    owner = signup()
    member = signup("other@example.com")
    db.add(Membership(team_id=owner.team.id, user_id=member.user.id))
    project = make_project(client, owner)
    posted = ask(client, owner, project, QUESTION)
    thread = posted["conversation_id"]
    reply = Message(conversation_id=uuid.UUID(thread), role=Role.assistant, content="Ninety.")
    db.add(reply)
    db.commit()
    path = f"/conversations/{thread}"
    url = f"{path}/messages/{reply.id}/feedback"
    vote = {"helpful": True}
    assert client.put(url, headers=member.headers, json=vote).status_code == 404
    question = f"{path}/messages/{posted['message_id']}/feedback"
    assert client.put(question, headers=owner.headers, json=vote).status_code == 404
    other = ask(client, owner, project, QUESTION)["conversation_id"]
    wrong = url.replace(thread, other)
    assert client.put(wrong, headers=owner.headers, json=vote).status_code == 404
    for value in (True, False, None):
        response = client.put(url, headers=owner.headers, json={"helpful": value})
        assert response.status_code == 204
        messages = client.get(path, headers=owner.headers).json()["messages"]
        assert messages[1]["helpful"] is value


def test_another_teams_conversation_is_not_found(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    owner = signup("owner@example.com")
    projectid = client.post(
        "/projects", json={"name": "Docs"}, headers=owner.headers
    ).json()["id"]
    conversationid = ask(client, owner, projectid, "Mine")["conversation_id"]
    stranger = signup("stranger@example.com")

    got = client.get(f"/conversations/{conversationid}", headers=stranger.headers)
    assert got.status_code == 404


def test_privacy(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    owner = signup()
    member = signup("member@example.com")
    db.add(Membership(team_id=owner.team.id, user_id=member.user.id))
    db.commit()
    project = client.post("/projects", json={"name": "Docs"}, headers=owner.headers).json()
    thread = ask(client, owner, project["id"], "Private")
    assert client.get(f"/projects/{project['id']}", headers=member.headers).status_code == 200
    path = f"/conversations/{thread['conversation_id']}"
    assert client.get(path, headers=member.headers).status_code == 404
    endpoint = f"/projects/{project['id']}/chat/stream"
    params = {"message_id": thread["message_id"]}
    assert client.get(endpoint, params=params, headers=member.headers).status_code == 404
    other = ask(client, member, project["id"], "Hi", conversation_id=thread["conversation_id"])
    assert other["conversation_id"] != thread["conversation_id"]


def test_an_unknown_conversation_is_not_found(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    got = client.get(f"/conversations/{uuid.uuid4()}", headers=signup().headers)
    assert got.status_code == 404




def test_conversations_are_listed_newest_first_with_their_opening_question(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    account = signup()
    projectid = client.post(
        "/projects", json={"name": "Docs"}, headers=account.headers
    ).json()["id"]
    first = ask(client, account, projectid, "First question")
    ask(client, account, projectid, "Follow-up", conversation_id=first["conversation_id"])
    second = ask(client, account, projectid, "Second question")

    listed = client.get(f"/projects/{projectid}/conversations", headers=account.headers).json()
    assert [row["title"] for row in listed] == ["Second question", "First question"]
    assert [row["id"] for row in listed] == [
        second["conversation_id"],
        first["conversation_id"],
    ]


def test_another_teams_conversations_cannot_be_listed(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    owner = signup("owner@example.com")
    projectid = client.post(
        "/projects", json={"name": "Docs"}, headers=owner.headers
    ).json()["id"]
    stranger = signup("stranger@example.com")

    got = client.get(f"/projects/{projectid}/conversations", headers=stranger.headers)
    assert got.status_code == 404
