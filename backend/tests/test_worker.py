import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from llama_index.core.schema import BaseNode, NodeWithScore
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from tests.conftest import Account
from tests.test_upload import make_project, upload
from tome import worker
from tome.core.config import settings
from tome.core.db import SessionLocal
from tome.models import Document, IngestionJob, State
from tome.rag import store
from tome.rag.chat import Published
from tome.worker import claim, tick

RUNBOOK = b"# Runbook\n\nRestart the ingestion worker before the database.\n"


def queue(
    client: TestClient, account: Account, name: str, data: bytes, db: Session
) -> IngestionJob:
    projectid = make_project(client, account)
    upload(client, account, projectid, name, data)
    return db.scalars(select(IngestionJob)).one()


def test_a_good_document_reaches_indexed(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    assert tick()

    db.expunge_all()
    doc = db.get(Document, job.document_id)
    assert doc.state == State.indexed
    assert doc.error is None
    assert db.get(IngestionJob, job.id).state == State.indexed
    assert store.count(doc.id) > 0


def test_a_parse_failure_is_recorded_and_leaves_no_chunks(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    """A retry is still in progress, so the document reads as pending rather than failed."""
    job = queue(client, signup(), "broken.pdf", b"%PDF-1.4 not a pdf", db)
    assert tick()

    db.expunge_all()
    doc = db.get(Document, job.document_id)
    assert doc.state == State.uploaded
    assert "broken.pdf" in doc.error
    assert store.count(doc.id) == 0
    assert db.get(IngestionJob, job.id).attempts == 1


def test_failures_stop_retrying_at_the_cap(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    job = queue(client, signup(), "broken.pdf", b"%PDF-1.4 not a pdf", db)
    for _ in range(settings.max_attempts):
        assert tick()

    db.expunge_all()
    assert db.get(IngestionJob, job.id).state == State.failed
    assert db.get(Document, job.document_id).state == State.failed


def test_visibility(
    client: TestClient, signup: Callable[..., Account], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue(client, signup(), "runbook.md", RUNBOOK, db)
    hits = []

    def capture(nodes: Sequence[BaseNode], heartbeat: Callable[[], None]) -> int:
        """Check visibility between writing the first batch and publishing it."""
        heartbeat()
        hits.extend(NodeWithScore(node=node) for node in nodes)
        assert Published().postprocess_nodes(hits) == []
        return len(nodes)

    monkeypatch.setattr(store, "add", capture)
    assert tick()
    assert hits and Published().postprocess_nodes(hits) == hits
    hits[0].node.metadata["attempt"] += 1
    assert Published().postprocess_nodes(hits) == []


def test_reclaim(
    client: TestClient, signup: Callable[..., Account], db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    add = store.add

    def reclaim(nodes: Sequence[BaseNode], heartbeat: Callable[[], None]) -> int:
        """Let a replacement finish while the original batch is in flight."""
        heartbeat()
        abandon(job.id)
        monkeypatch.setattr(store, "add", add)
        assert tick()
        count = add(nodes)
        with pytest.raises(NoResultFound):
            heartbeat()
        return count

    monkeypatch.setattr(store, "add", reclaim)
    assert tick()
    assert store.count(job.document_id) == 1
    db.refresh(job)
    assert job.state == State.indexed and job.attempts == 1


def test_claim_takes_the_queued_job_once(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    assert claim().id == job.id
    assert claim() is None


def abandon(jobid: uuid.UUID) -> None:
    """Leave the job as a worker that died mid-run would: processing, claimed long ago."""
    with SessionLocal() as session:
        job = session.get(IngestionJob, jobid)
        assert job is not None
        job.claimed_at = datetime.now(UTC) - timedelta(minutes=settings.stale_minutes + 1)
        session.commit()


def test_a_job_whose_worker_died_is_taken_again(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    assert claim().id == job.id
    abandon(job.id)

    assert claim().id == job.id
    db.expire_all()
    assert db.get(IngestionJob, job.id).attempts == 1


def test_a_job_that_keeps_killing_its_worker_is_failed(
    client: TestClient, signup: Callable[..., Account], db: Session
) -> None:
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    for _ in range(settings.max_attempts):
        claim()
        abandon(job.id)
    assert claim() is None

    db.expire_all()
    assert db.get(IngestionJob, job.id).state == State.failed
    assert db.get(Document, job.document_id).state == State.failed


def test_a_document_deleted_while_it_indexes_leaves_no_nodes(
    client: TestClient,
    signup: Callable[..., Account],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The delete cannot see nodes written after it ran, so the worker cleans up its own."""
    job = queue(client, signup(), "runbook.md", RUNBOOK, db)
    documentid = job.document_id
    added = store.add

    def add_then_delete(nodes: Sequence[BaseNode], heartbeat: Callable[[], None]) -> int:
        count = added(nodes, heartbeat)
        with SessionLocal() as other:
            other.delete(other.get(Document, documentid))
            other.commit()
        return count

    monkeypatch.setattr(worker.store, "add", add_then_delete)
    assert tick()

    assert store.count(documentid) == 0


def test_one_bad_job_does_not_stop_the_worker(
    client: TestClient, signup: Callable[..., Account], db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A crash on one document must not take the queue down with it."""
    queue(client, signup(), "runbook.md", RUNBOOK, db)

    def boom(job: IngestionJob) -> None:
        raise RuntimeError("kaboom")

    monkeypatch.setattr(worker, "process_job", boom)
    assert worker.tick() is False
