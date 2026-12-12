"""Ingestion worker. Run with python -m tome.worker."""

import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update

from tome import storage
from tome.core.config import settings
from tome.core.db import SessionLocal
from tome.core.log import setup as setup_logging
from tome.ingestion.nodes import build
from tome.ingestion.parse import ParseError, parse
from tome.models import Document, IngestionJob, Project, State
from tome.rag import store
from tome.services import documents

log = logging.getLogger(__name__)


def claim() -> IngestionJob | None:
    """Claim the oldest available job and count abandoned attempts."""
    now = datetime.now(UTC)
    abandoned = and_(
        IngestionJob.state == State.processing,
        IngestionJob.claimed_at < now - timedelta(minutes=settings.stale_minutes),
    )
    with SessionLocal() as db:
        row = db.execute(
            select(IngestionJob, Document)
            .join(Document)
            .where(or_(IngestionJob.state == State.uploaded, abandoned))
            .order_by(IngestionJob.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if row is None:
            return None
        job, doc = row
        if job.state == State.processing:
            job.attempts += 1
            if job.attempts >= settings.max_attempts:
                job.state = doc.state = State.failed
                job.error = doc.error = "ingestion failed"
                db.commit()
                store.forget(doc.id, job.attempts - 1)
                return None
        job.state = doc.state = State.processing
        job.claimed_at = now
        db.commit()
        return job


def process_job(job: IngestionJob) -> None:
    """Publish results only if this attempt still owns the job."""
    owned = (
        IngestionJob.id == job.id,
        IngestionJob.attempts == job.attempts,
        IngestionJob.state == State.processing,
    )

    def heartbeat() -> None:
        """Stop writing if another worker reclaimed the job."""
        with SessionLocal.begin() as db:
            db.execute(
                update(IngestionJob)
                .where(*owned)
                .values(claimed_at=datetime.now(UTC))
                .returning(IngestionJob.id)
            ).one()

    with SessionLocal() as db:
        source = db.execute(
            select(Document, Project.team_id)
            .join_from(Document, Project)
            .join_from(Document, IngestionJob)
            .where(*owned)
        ).first()
        if source is None:
            return
        doc, team = source

    error = None
    try:
        if job.attempts:
            store.forget(doc.id, job.attempts - 1)
        nodes = build(
            parse(storage.open(doc.storage_key), doc.filename),
            team_id=team,
            project_id=doc.project_id,
            document_id=doc.id,
            document_name=doc.filename,
            attempt=job.attempts,
        )
        if not nodes:
            raise ParseError(f"{doc.filename}: no text found")
        store.add(nodes, heartbeat)
    except Exception as exc:
        log.exception("ingestion failed for document %s (job %s)", doc.id, job.id)
        error = str(exc) if isinstance(exc, ParseError) else "ingestion failed"

    with SessionLocal.begin() as db:
        # Match the document-first lock order of cascading deletes.
        document = db.get(Document, doc.id, with_for_update=True)
        current = db.scalar(select(IngestionJob).where(*owned).with_for_update())
        if document is not None and current is not None:
            if error:
                current.attempts += 1
                spent = current.attempts >= settings.max_attempts
                state = State.failed if spent else State.uploaded
            else:
                state = State.indexed
            current.state = document.state = state
            current.error = document.error = error
    if current is None or document is None or error:
        store.forget(doc.id, job.attempts)


def tick() -> bool:
    """Process one job without letting a failure stop the queue."""
    try:
        job = claim()
        if job is None:
            return False
        process_job(job)
        return True
    except Exception:
        log.exception("worker iteration failed")
        return False


def run() -> None:
    """Poll for new uploads."""
    setup_logging()
    log.info("worker started")
    cleanup = 0.0
    while True:
        if time.monotonic() >= cleanup:
            cleanup = time.monotonic() + 60
            try:
                documents.retry()
            except Exception:
                log.exception("cleanup poll failed")
        if not tick():
            time.sleep(settings.poll_seconds)


if __name__ == "__main__":
    run()
