import uuid

from fastapi import APIRouter, HTTPException, status

from tome.core.db import Db
from tome.core.deps import AccessibleConversation
from tome.models import Message, Role
from tome.schemas import CitationOut, ConversationOut, Feedback, MessageOut
from tome.services import chat

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.get("/{conversation_id}", response_model=ConversationOut)
def read(conversation: AccessibleConversation, db: Db) -> ConversationOut:
    return ConversationOut(
        id=conversation.id,
        project_id=conversation.project_id,
        messages=[
            MessageOut(
                id=message.id,
                role=message.role,
                content=message.content,
                helpful=message.helpful,
                citations=[CitationOut.model_validate(c) for c in cited],
            )
            for message, cited in chat.history(db, conversation.id)
        ],
    )


@router.put("/{conversation_id}/messages/{message_id}/feedback", status_code=204)
def feedback(
    conversation: AccessibleConversation, message_id: uuid.UUID, body: Feedback, db: Db
) -> None:
    """Set or clear the owner's rating on an assistant reply."""
    reply = db.get(Message, message_id)
    if not reply or reply.conversation_id != conversation.id or reply.role != Role.assistant:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    reply.helpful = body.helpful
    db.commit()
