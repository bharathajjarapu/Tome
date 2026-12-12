import hashlib
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from tome import storage
from tome.models import Document, IngestionJob, State
from tome.rag import store


def create(db: Session, projectid: uuid.UUID, filename: str, data: bytes) -> Document:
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
        db.add(doc)
        db.flush()
        db.add(IngestionJob(document_id=doc.id, state=State.uploaded))
        db.commit()
    except Exception:
        db.rollback()
        storage.delete(key)
        raise
    return doc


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
