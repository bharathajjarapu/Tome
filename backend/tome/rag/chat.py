"""The chat engine. One per request, scoped to the caller's project and carrying the thread."""

import uuid

from llama_index.core.base.llms.types import ChatMessage
from llama_index.core.base.response.schema import StreamingResponse
from llama_index.core.chat_engine import CondensePlusContextChatEngine
from llama_index.core.postprocessor.types import BaseNodePostprocessor
from llama_index.core.schema import MetadataMode, NodeWithScore, QueryBundle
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


def stream(
    team_id: uuid.UUID, project_id: uuid.UUID, history: list[ChatMessage], question: str
) -> StreamingResponse:
    """Rewrite follow-ups, retrieve once and stream the final answer."""
    model = llm()
    engine = CondensePlusContextChatEngine.from_defaults(
        retriever=store.retriever(team_id, project_id, documents.current(project_id)),
        llm=model,
        node_postprocessors=[Published(), Reranker()],
        system_prompt=prompts.SYSTEM,
        context_prompt=prompts.CONTEXT,
        chat_history=history,
    )
    # LlamaIndex 0.14.24 buffers deltas in Refine. Recheck both helpers on upgrades.
    synthesis, _, nodes = engine._run_c3(question, streaming=True)
    passages = [hit.node.get_content(MetadataMode.LLM) for hit in nodes]
    chunks = synthesis._make_compact_text_chunks(question, passages) if passages else []
    if len(chunks) == 1:
        prompt = synthesis.get_prompts()["text_qa_template"]
        tokens = model.stream(prompt, query_str=question, context_str=chunks[0])
        return StreamingResponse(response_gen=tokens, source_nodes=nodes)

    # Keep the built-in empty response and multi-prompt refinement.
    response = synthesis.synthesize(question, nodes)
    assert isinstance(response, StreamingResponse)
    return response
