"""Cross-encoder reranking, in process. FastEmbed is already here for the embeddings."""

from functools import cache

from fastembed.rerank.cross_encoder import TextCrossEncoder
from llama_index.core.postprocessor.types import BaseNodePostprocessor
from llama_index.core.schema import MetadataMode, NodeWithScore, QueryBundle
from pydantic import Field

from tome.core.config import settings

MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


@cache
def encoder() -> TextCrossEncoder:
    """One model per process; loading it is the expensive part."""
    return TextCrossEncoder(MODEL)


class Reranker(BaseNodePostprocessor):
    """Rescore the candidates against the query and keep the best few."""

    top_n: int = Field(default_factory=lambda: settings.rerank_top_n)
    limit: int = Field(default_factory=lambda: settings.rerank_limit)

    def _postprocess_nodes(
        self, nodes: list[NodeWithScore], query_bundle: QueryBundle | None = None
    ) -> list[NodeWithScore]:
        if not nodes or query_bundle is None:
            return nodes
        shortlist = nodes[: max(self.limit, self.top_n)]
        ranked = list(enumerate(shortlist, 1))
        if len(nodes) > self.top_n:
            texts = [hit.node.get_content(MetadataMode.EMBED) for hit in shortlist]
            scores = encoder().rerank(
                query_bundle.query_str, texts, batch_size=settings.rerank_batch
            )
            for hit, score in zip(shortlist, scores, strict=True):
                hit.score = float(score)
            ranked.sort(key=lambda pair: pair[1].score or 0.0, reverse=True)
        else:
            # Every passage fits. Keep search order and omit the cross-encoder score.
            for hit in shortlist:
                hit.score = None
        selected = []
        for number, (rank, hit) in enumerate(ranked[: self.top_n], 1):
            passage = hit.node
            passage.metadata.update(source=f"【{number}】", number=number, rank=rank)
            passage.excluded_llm_metadata_keys = [
                *passage.excluded_llm_metadata_keys,
                "rank",
                "number",
            ]
            selected.append(hit)
        return selected
