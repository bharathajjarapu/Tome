"""The whole loop through the HTTP seam, with only the LLM faked."""

import json
from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import Account
from tests.test_stream import data, events, stream
from tests.test_upload import make_project, upload
from tome.models import State
from tome.worker import tick

HANDBOOK = b"""# Support

## Escalation

Page the on-call engineer after fifteen minutes without an acknowledgement.
"""


def test_upload_to_cited_answer(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    account = signup()
    projectid = make_project(client, account)
    documentid = upload(client, account, projectid, "support.md", HANDBOOK).json()["id"]

    assert tick()

    status = client.get(f"/documents/{documentid}/status", headers=account.headers).json()
    assert status["state"] == State.indexed

    body = stream(client, account, projectid, "When do we page the on-call engineer?")
    assert events(body)[0] == "message_start"
    assert events(body)[-1] == "message_end"

    cited = json.loads(data(body, "citation")[0])
    assert cited["document_id"] == documentid
    assert cited["document_name"] == "support.md"
    assert "fifteen minutes" in cited["snippet"]
    assert "source: 【1】" in fakellm[-1]
    assert cited["number"] == cited["rank"] == 1
    assert isinstance(cited["score"], float)
    preview = client.get(
        f"/documents/{documentid}/preview",
        params={"chunk": cited["chunk_id"]},
        headers=account.headers,
    ).json()
    assert preview["chunk_id"] == cited["chunk_id"]
    assert preview["text"] == cited["snippet"]


def test_versions(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    """A replacement becomes searchable only after publication and can be rolled back."""
    owner = signup()
    project = make_project(client, owner)
    original = upload(client, owner, project, "guide.md", HANDBOOK).json()
    assert tick()
    question = "When do we page the on-call engineer?"

    def matches() -> set[str]:
        """Read every source sent for this question."""
        body = stream(client, owner, project, question)
        return {json.loads(row)["document_id"] for row in data(body, "citation")}

    replacement = client.post(
        f"/projects/{project}/documents",
        params={"previous": original["id"]},
        files={"file": ("update.md", HANDBOOK.replace(b"fifteen", b"twenty"))},
        headers=owner.headers,
    ).json()
    assert replacement["series"] == original["series"]
    assert replacement["version"] == 2
    assert matches() == {original["id"]}
    assert tick()
    assert matches() == {replacement["id"]}
    path = f"/documents/{original['id']}/preview"
    assert "fifteen" in client.get(path, headers=owner.headers).json()["text"]
    latest = f"/documents/{replacement['id']}"
    assert client.delete(latest, headers=owner.headers).status_code == 204
    assert matches() == {original["id"]}


def test_a_deleted_document_stops_answering(
    client: TestClient, signup: Callable[..., Account], fakellm: list[str]
) -> None:
    """Deleting a document must take its passages out of every future answer."""
    account = signup()
    projectid = make_project(client, account)
    documentid = upload(client, account, projectid, "support.md", HANDBOOK).json()["id"]

    assert tick()

    question = "When do we page the on-call engineer?"
    assert data(stream(client, account, projectid, question), "citation")

    assert client.delete(f"/documents/{documentid}", headers=account.headers).status_code == 204
    assert data(stream(client, account, projectid, question), "citation") == []
