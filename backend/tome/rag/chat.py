"""The chat engine. One per request, scoped to the caller's project and carrying the thread."""

import uuid

from llama_index.core.base.llms.types import ChatMessage
from llama_index.core.chat_engine import CondensePlusContextChatEngine
from llama_index.core.postprocessor.types import BaseNodePostprocessor
from llama_index.core.schema import NodeWithScore, QueryBundle
from sqlalchemy import select

from tome.core.db import SessionLocal
from tome.models import Document, IngestionJob, State
from tome.rag import prompts, store
from tome.rag.llm import llm
from tome.rag.rerank import Reranker
from tome.services import documents


class Published(BaseNodePostprocessor):
    """Only pass completed attempts to the reranker and model."""

    def _postprocess_nodes(
        self, nodes: list[NodeWithScore], query_bundle: QueryBundle | None = None
    ) -> list[NodeWithScore]:
        if not nodes:
            return []
        ids = [uuid.UUID(str(hit.node.ref_doc_id)) for hit in nodes]
        with SessionLocal() as db:
            rows = db.execute(
                select(Document.id, IngestionJob.attempts)
                .join(IngestionJob)
                .where(Document.id.in_(ids), Document.state == State.indexed)
            )
            current = {key: attempt for key, attempt in rows}
        # Older indexed chunks predate attempt tags.
        return [
            hit for key, hit in zip(ids, nodes, strict=True)
            if key in current and hit.node.metadata.get("attempt", current[key]) == current[key]
        ]


def engine(
    team_id: uuid.UUID, project_id: uuid.UUID, history: list[ChatMessage]
) -> CondensePlusContextChatEngine:
    """Retrieve, rerank, then answer with the conversation in view.

    `condense_plus_context` rewrites a follow-up into a standalone retrieval query using the
    history, and puts the passages in the system prompt, so an ordinary conversational turn is
    answered instead of being run through retrieval and refused. It skips the rewrite when the
    history is empty, so a first question costs one model call, not two.
    """
    return CondensePlusContextChatEngine.from_defaults(
        retriever=store.retriever(team_id, project_id, documents.current(project_id)),
        llm=llm(),
        node_postprocessors=[Published(), Reranker()],
        system_prompt=prompts.SYSTEM,
        context_prompt=prompts.CONTEXT,
        chat_history=history,
    )
