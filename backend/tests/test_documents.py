from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import Account
from tests.test_upload import make_project, upload
from tome import storage
from tome.models import Cleanup, Document, IngestionJob, State
from tome.rag import store
from tome.services import documents
from tome.worker import tick


def test_list_shows_state(client: TestClient, signup: Callable[..., Account]) -> None:
    account = signup()
    projectid = make_project(client, account)
    upload(client, account, projectid, "a.pdf", b"x")
    upload(client, account, projectid, "b.docx", b"y")

    listed = client.get(f"/projects/{projectid}/documents", headers=account.headers).json()
    assert [d["filename"] for d in listed] == ["a.pdf", "b.docx"]
    assert {d["state"] for d in listed} == {State.uploaded}


def test_status_reports_failure(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    account = signup()
    projectid = make_project(client, account)
    docid = upload(client, account, projectid, "a.pdf", b"x").json()["id"]

    doc = db.scalars(select(Document)).one()
    doc.state = State.failed
    doc.error = "parser returned nothing"
    db.commit()

    body = client.get(f"/documents/{docid}/status", headers=account.headers).json()
    assert body["state"] == State.failed
    assert body["error"] == "parser returned nothing"


def test_delete_removes_file_and_rows(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    account = signup()
    projectid = make_project(client, account)
    docid = upload(client, account, projectid, "a.pdf", b"x").json()["id"]
    key = db.scalars(select(Document)).one().storage_key

    assert client.delete(f"/documents/{docid}", headers=account.headers).status_code == 204
    db.expunge_all()
    assert db.scalars(select(Document)).all() == []
    assert db.scalars(select(IngestionJob)).all() == []
    assert db.scalar(select(Cleanup)) is None
    assert not storage.path(key).exists()


def test_retry(
    client: TestClient, signup: Callable[..., Account], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A vector outage leaves a durable retry and no visible document."""
    owner = signup()
    project = make_project(client, owner)
    upload(client, owner, project, "logs.md", b"Archived logs expire after 90 days.")
    assert tick()
    doc = db.scalars(select(Document)).one()
    assert store.count(doc.id) > 0

    def unavailable(document):
        """Simulate a vector outage after the database commit."""
        raise ConnectionError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(store, "forget", unavailable)
        assert client.delete(f"/documents/{doc.id}", headers=owner.headers).status_code == 204
    assert db.scalar(select(Document)) is None
    assert db.scalar(select(Cleanup.document_id)) == doc.id
    assert not storage.path(doc.storage_key).exists()
    documents.retry()
    assert store.count(doc.id) == 0
    assert db.scalar(select(Cleanup)) is None


def test_reads_are_not_found_across_teams(
    client: TestClient, signup: Callable[..., Account]
) -> None:
    owner = signup("owner@example.com")
    outsider = signup("outsider@example.com")
    projectid = make_project(client, owner)
    docid = upload(client, owner, projectid, "a.pdf", b"x").json()["id"]

    assert client.get(
        f"/projects/{projectid}/documents", headers=outsider.headers
    ).status_code == 404
    assert client.get(f"/documents/{docid}/status", headers=outsider.headers).status_code == 404
    assert client.get(f"/documents/{docid}/preview", headers=outsider.headers).status_code == 404
    assert client.delete(f"/documents/{docid}", headers=outsider.headers).status_code == 404


def test_preview(client: TestClient, signup: Callable[..., Account]) -> None:
    """Browse in document order and reject a chunk from another document."""
    owner = signup()
    project = make_project(client, owner)
    text = b"# First\n\nA short introduction.\n\n# Second\n\nMore details here."
    first, second = [upload(client, owner, project, "doc.md", text).json() for _ in range(2)]
    assert first["series"] != second["series"]
    path = f"/documents/{first['id']}/preview"
    assert client.get(path, headers=owner.headers).status_code == 404
    assert tick() and tick()
    assert client.get(path, headers=owner.headers).json()["position"] == 1
    page = client.get(path, params={"position": 2}, headers=owner.headers).json()
    assert page["position"] == page["total"] == 2
    assert "More details" in page["text"]
    other = f"/documents/{second['id']}/preview"
    params = {"chunk": page["chunk_id"]}
    assert client.get(other, params=params, headers=owner.headers).status_code == 404
    project = make_project(client, owner)
    response = client.post(
        f"/projects/{project}/documents",
        params={"previous": first["id"]},
        files={"file": ("other.md", text)},
        headers=owner.headers,
    )
    assert response.status_code == 404
