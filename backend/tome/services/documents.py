import hashlib
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tome import storage
from tome.core.db import SessionLocal
from tome.models import Document, IngestionJob, Project, State
from tome.rag import store


def create(
    db: Session, projectid: uuid.UUID, filename: str, data: bytes, previous: Document | None = None
) -> Document:
    """Store the file and queue it. Parsing happens in the worker, never here."""
    key = storage.save(data, filename)
    doc = Document(
        project_id=projectid,
        filename=filename,
        storage_key=key,
        sha256=hashlib.sha256(data).hexdigest(),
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
        select(Document)
        .where(Document.project_id == projectid)
        .order_by(Document.created_at)
    ).all()


def delete(db: Session, doc: Document) -> None:
    """Remove the file, the chunks, and the rows."""
    db.delete(doc)
    db.flush()
    store.forget(doc.id)
    storage.delete(doc.storage_key)
    db.commit()
