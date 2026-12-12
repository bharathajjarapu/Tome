import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import BinaryIO

from sqlalchemy import delete as remove
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tome import storage
from tome.core.db import SessionLocal
from tome.models import Cleanup, Document, IngestionJob, Project, State
from tome.rag import store

log = logging.getLogger(__name__)


def create(
    db: Session,
    projectid: uuid.UUID,
    filename: str,
    source: BinaryIO,
    previous: Document | None = None,
) -> Document:
    """Store the file and queue it. Parsing happens in the worker, never here."""
    key, digest = storage.save(source, filename)
    doc = Document(
        project_id=projectid,
        filename=filename,
        storage_key=key,
        sha256=digest,
        state=State.uploaded,
    )
    try:
        if previous is not None:
            # Serialize version allocation across uploads targeting different revisions.
            db.get(Project, projectid, with_for_update=True)
            doc.series = previous.series
            # Allocate inside the INSERT so SQLite's single writer also sees the latest row.
            doc.version = (
                select(func.coalesce(func.max(Document.version), 0) + 1)
                .where(Document.series == previous.series)
                .scalar_subquery()
            )
        db.add(doc)
        db.flush()
        db.add(IngestionJob(document_id=doc.id, state=State.uploaded))
        db.commit()
    except Exception:
        db.rollback()
        storage.delete(key)
        raise
    return doc


def current(projectid: uuid.UUID) -> list[str]:
    """Limit both vector searches to the newest ready version in each series."""
    latest = (
        select(Document.series, func.max(Document.version).label("version"))
        .where(Document.project_id == projectid, Document.state == State.indexed)
        .group_by(Document.series)
        .subquery()
    )
    with SessionLocal() as db:
        ids = db.scalars(
            select(Document.id).where(
                Document.series == latest.c.series, Document.version == latest.c.version
            )
        )
        return [str(key) for key in ids]


def listfor(db: Session, projectid: uuid.UUID) -> Sequence[Document]:
    return db.scalars(
        select(Document).where(Document.project_id == projectid).order_by(Document.created_at)
    ).all()


def delete(db: Session, doc: Document) -> None:
    """Commit the deletion and its cleanup request together before touching either store."""
    task = Cleanup(document_id=doc.id, storage_key=doc.storage_key)
    db.add(task)
    db.delete(doc)
    db.commit()
    _purge(task)


def _purge(task: Cleanup) -> None:
    """Both deletes are idempotent, including after a crash between them."""
    try:
        storage.delete(task.storage_key)
        store.forget(task.document_id)
        with SessionLocal.begin() as db:
            db.execute(remove(Cleanup).where(Cleanup.document_id == task.document_id))
    except Exception:
        log.exception("cleanup pending for document %s", task.document_id)


def retry() -> None:
    """Reserve a batch briefly so slow deletes do not hold database connections."""
    now = datetime.now(UTC)
    with SessionLocal.begin() as db:
        tasks = db.scalars(
            select(Cleanup)
            .where(Cleanup.retry_at <= now)
            .order_by(Cleanup.retry_at)
            .limit(10)
            .with_for_update(skip_locked=True)
        ).all()
        for task in tasks:
            task.retry_at = now + timedelta(minutes=1)
    for task in tasks:
        _purge(task)
