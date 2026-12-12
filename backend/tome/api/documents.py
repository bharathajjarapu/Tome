import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile, status
from sqlalchemy import select

from tome.core.config import settings
from tome.core.db import Db
from tome.core.deps import AccessibleDocument, AccessibleProject
from tome.models import Document, IngestionJob, State
from tome.rag import store
from tome.schemas import DocumentOut, Passage
from tome.services import documents

router = APIRouter(tags=["documents"])


@router.post(
    "/projects/{project_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
def upload(
    project: AccessibleProject, db: Db, file: UploadFile, previous: uuid.UUID | None = None
) -> DocumentOut:
    """Queue a new document or a revision of one in this project."""
    filename = file.filename or ""
    if Path(filename).suffix.lower() not in settings.allowed_extensions:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Unsupported file type"
        )
    if file.size is not None and file.size > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")

    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is too large")

    parent = None
    if previous is not None:
        parent = db.get(Document, previous)
        if parent is None or parent.project_id != project.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    doc = documents.create(db, project.id, filename, data, parent)
    return DocumentOut.model_validate(doc)


@router.get("/projects/{project_id}/documents", response_model=list[DocumentOut])
def index(project: AccessibleProject, db: Db) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in documents.listfor(db, project.id)]


@router.get("/documents/{document_id}/status", response_model=DocumentOut)
def read_status(doc: AccessibleDocument) -> DocumentOut:
    return DocumentOut.model_validate(doc)


@router.get("/documents/{document_id}/preview")
def preview(
    doc: AccessibleDocument,
    db: Db,
    position: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    chunk: uuid.UUID | None = None,
) -> Passage:
    """Read a single indexed passage by citation or position."""
    attempt = db.scalar(
        select(IngestionJob.attempts).where(
            IngestionJob.document_id == doc.id, IngestionJob.state == State.indexed
        )
    )
    if doc.state == State.indexed and attempt is not None:
        node = store.passage(doc.id, attempt, position, chunk)
        if node:
            return Passage(
                chunk_id=node.node_id,
                section=node.metadata.get("section", ""),
                text=node.get_content(),
                position=node.metadata.get("position"),
                total=node.metadata.get("total"),
            )
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Passage not found")


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(doc: AccessibleDocument, db: Db) -> None:
    documents.delete(db, doc)
