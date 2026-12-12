"""Streams an answer as Server-Sent Events. Frames are built by hand; no SSE dependency."""

import json
import logging
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from itertools import takewhile

from llama_index.core.base.llms.types import ChatMessage
from llama_index.core.schema import NodeWithScore
from sqlalchemy import ColumnElement, and_, delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tome.core.config import settings
from tome.core.db import SessionLocal
from tome.models import Answer, Citation, Conversation, Message, Role
from tome.rag.chat import stream
from tome.schemas import CitationOut
from tome.services import chat

log = logging.getLogger(__name__)

# How much of a passage is stored and sent with a citation.
SNIPPET = 400


def find(
    db: Session, projectid: uuid.UUID, userid: uuid.UUID, messageid: uuid.UUID
) -> Message | None:
    """The question to answer, or None when it is not this user's to see."""
    message = db.get(Message, messageid)
    if message is None or message.role != Role.user:
        return None
    conversation = db.get(Conversation, message.conversation_id)
    if conversation is None:
        return None
    if conversation.project_id != projectid or conversation.user_id != userid:
        return None
    return message


def claim(db: Session, question: uuid.UUID) -> Answer | None:
    """Reserve one stream per question, replacing abandoned claims."""
    cutoff = datetime.now(UTC) - timedelta(minutes=settings.answer_minutes)
    db.execute(
        delete(Answer).where(
            Answer.question_id == question, Answer.reply_id.is_(None), Answer.claimed_at < cutoff
        )
    )
    pending = Answer(question_id=question)
    db.add(pending)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return pending


def _owned(pending: Answer) -> ColumnElement[bool]:
    """Match only the reservation held by this stream."""
    return and_(
        Answer.question_id == pending.question_id,
        Answer.claimed_at == pending.claimed_at,
        Answer.reply_id.is_(None),
    )


def _renew(pending: Answer) -> None:
    """Keep an active stream's claim alive without writing on every token."""
    now = datetime.now(UTC)
    if now - pending.claimed_at < timedelta(minutes=settings.answer_minutes) / 2:
        return
    with SessionLocal.begin() as db:
        db.execute(
            update(Answer)
            .where(_owned(pending))
            .values(claimed_at=now)
            .returning(Answer.question_id)
        ).one()
    pending.claimed_at = now


def history(db: Session, conversationid: uuid.UUID, messageid: uuid.UUID) -> list[ChatMessage]:
    """Everything said before this question, in the shape the chat engine wants."""
    before = takewhile(lambda row: row[0].id != messageid, chat.history(db, conversationid))
    return [ChatMessage(role=message.role.value, content=message.content) for message, _ in before]


def events(
    question: Message,
    teamid: uuid.UUID,
    projectid: uuid.UUID,
    pending: Answer,
    thread: list[ChatMessage],
) -> Generator[str, None, None]:
    """Stream one answer and release unfinished claims on cancellation or failure."""
    stored = None
    try:
        reply = uuid.uuid4()
        yield frame("message_start", {"message_id": str(question.id), "reply_id": str(reply)})
        response = stream(teamid, projectid, thread, question.content)
        sources = []
        for hit in response.source_nodes:
            source = citation(hit)
            sources.append(source)
            data = source.model_dump(mode="json")
            data["document_name"] = hit.node.metadata.get("document_name")
            yield frame("citation", data)
        answer = ""
        for token in response.response_gen:
            _renew(pending)
            if not token:
                continue
            answer += token
            yield frame("token", {"text": token})
        stored = persist(pending, question.conversation_id, answer, sources, reply)
        yield frame("message_end", {"message_id": str(stored)})
    except Exception:
        log.exception("streaming failed for message %s", question.id)
        yield frame("error", {"detail": "The answer could not be generated"})
    finally:
        if stored is None:
            with SessionLocal.begin() as db:
                db.execute(delete(Answer).where(_owned(pending)))


def persist(
    pending: Answer,
    conversationid: uuid.UUID,
    answer: str,
    sources: list[CitationOut],
    reply: uuid.UUID | None = None,
) -> uuid.UUID:
    """Save the reply and sources only while this stream owns the claim."""
    with SessionLocal() as db:
        message = Message(
            id=reply, conversation_id=conversationid, role=Role.assistant, content=answer
        )
        db.add(message)
        db.flush()
        db.execute(
            update(Answer)
            .where(_owned(pending))
            .values(reply_id=message.id)
            .returning(Answer.question_id)
        ).one()
        db.add_all(Citation(message_id=message.id, **source.model_dump()) for source in sources)
        db.commit()
        return message.id


def frame(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def citation(hit: NodeWithScore) -> CitationOut:
    """Use the same source snapshot for the live stream and saved answer."""
    node = hit.node
    return CitationOut(
        document_id=uuid.UUID(str(node.ref_doc_id)),
        chunk_id=node.node_id,
        section=node.metadata.get("section"),
        page=node.metadata.get("page"),
        snippet=node.get_content()[:SNIPPET],
        number=node.metadata["number"],
        rank=node.metadata.get("rank"),
        score=hit.score,
    )
