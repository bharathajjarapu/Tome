"""Chunk storage and retrieval. One collection for everything, isolation by metadata filter."""

import logging
import uuid
from collections.abc import Callable, Sequence
from functools import cache

from llama_index.core import VectorStoreIndex
from llama_index.core.retrievers import VectorIndexRetriever
from llama_index.core.schema import BaseNode
from llama_index.core.vector_stores import MetadataFilter, MetadataFilters
from llama_index.core.vector_stores.types import VectorStoreQueryMode
from llama_index.core.vector_stores.utils import metadata_dict_to_node
from llama_index.embeddings.fastembed import FastEmbedEmbedding
from llama_index.vector_stores.qdrant import QdrantVectorStore
from qdrant_client import QdrantClient, models

from tome.core.config import settings

log = logging.getLogger(__name__)

COLLECTION = "nodes"
# Nodes embedded and written per slice. Indexing a whole book in one call holds every
# vector in memory and reports nothing until it finishes.
BATCH = 128
# Reads 8192 tokens, so a chunk is never half-embedded. The -Q build is the same weights
# quantised to int8: a quarter of the size, and it ranked our sample identically.
DENSE_MODEL = "nomic-ai/nomic-embed-text-v1.5-Q"
# This model requires a marker on every passage and every query. FastEmbed does not add
# them, so an unprefixed passage embeds away from the question that is looking for it.
DOCUMENT, QUERY = "search_document: ", "search_query: "
SPARSE_MODEL = "Qdrant/bm25"

# Every query filters on these, so they are indexed rather than scanned. A node's document is
# LlamaIndex's own ref_doc_id, which is why it is not in the metadata we set.
SCOPED = ("team_id", "project_id", "ref_doc_id", "doc_id")


@cache
def client() -> QdrantClient:
    """One client per process. `location` takes a URL or `:memory:` for tests."""
    return QdrantClient(location=settings.qdrant_url)


class Embedding(FastEmbedEmbedding):
    """FastEmbed, with the prefixes the dense model needs."""

    def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
        return super()._get_text_embeddings([DOCUMENT + text for text in texts])

    def _get_query_embedding(self, query: str) -> list[float]:
        return super()._get_query_embedding(QUERY + query)


@cache
def embedding() -> Embedding:
    return Embedding(model_name=DENSE_MODEL)


@cache
def store() -> QdrantVectorStore:
    return QdrantVectorStore(
        COLLECTION,
        client=client(),
        enable_hybrid=True,
        fastembed_sparse_model=SPARSE_MODEL,
        payload_indexes=[
            models.CreateFieldIndex(
                field_name=key, field_schema=models.PayloadSchemaType.KEYWORD
            ).model_dump()
            for key in SCOPED
        ],
    )


@cache
def index() -> VectorStoreIndex:
    return VectorStoreIndex.from_vector_store(store(), embed_model=embedding())


def add(nodes: Sequence[BaseNode], heartbeat: Callable[[], None] | None = None) -> int:
    """Renew the worker claim before each batch."""
    for start in range(0, len(nodes), BATCH):
        if heartbeat:
            heartbeat()
        index().insert_nodes(list(nodes[start : start + BATCH]))
        log.info("indexed %d/%d nodes", min(start + BATCH, len(nodes)), len(nodes))
    return len(nodes)


def scope(team_id: uuid.UUID, project_id: uuid.UUID) -> MetadataFilters:
    return MetadataFilters(
        filters=[
            MetadataFilter(key="team_id", value=str(team_id)),
            MetadataFilter(key="project_id", value=str(project_id)),
        ]
    )


def retriever(
    team_id: uuid.UUID,
    project_id: uuid.UUID,
    documents: list[str] | None = None,
    *,
    mode: VectorStoreQueryMode = VectorStoreQueryMode.HYBRID,
) -> VectorIndexRetriever:
    """The one way to read. Both ids are required, so an unscoped retriever cannot be built."""
    return VectorIndexRetriever(
        index=index(),
        vector_store_query_mode=mode,
        similarity_top_k=settings.top_k,
        sparse_top_k=settings.top_k,
        filters=scope(team_id, project_id),
        doc_ids=documents,
    )


def _document(document_id: uuid.UUID, attempt: int | None = None) -> models.Filter:
    """Match a document, optionally excluding newer attempts."""
    match = models.MatchValue(value=str(document_id))
    scope = models.Filter(must=[models.FieldCondition(key="ref_doc_id", match=match)])
    if attempt is not None:
        scope.must_not = [models.FieldCondition(key="attempt", range=models.Range(gt=attempt))]
    return scope


def passage(
    document: uuid.UUID, attempt: int, position: int, chunk: uuid.UUID | None
) -> BaseNode | None:
    """Fetch text from the published attempt without loading vectors or parsing files."""
    conditions: list[models.Condition] = [_document(document, attempt)]
    if attempt:
        # Reject stale batches but keep legacy chunks with no attempt tag.
        older = models.FieldCondition(key="attempt", range=models.Range(lt=attempt))
        conditions.append(models.Filter(must_not=[older]))
    if chunk:
        conditions.append(models.HasIdCondition(has_id=[str(chunk)]))
    elif position > 1:
        conditions.append(
            models.FieldCondition(key="position", match=models.MatchValue(value=position))
        )
    else:
        # Old documents have no positions. Show a sample and keep citations addressable.
        later = models.FieldCondition(key="position", range=models.Range(gt=1))
        conditions.append(models.Filter(must_not=[later]))
    scope = models.Filter(must=conditions)
    points, _ = client().scroll(COLLECTION, scroll_filter=scope, limit=1, with_vectors=False)
    if not points or not points[0].payload:
        return None
    return metadata_dict_to_node(points[0].payload)


def forget(document_id: uuid.UUID, attempt: int | None = None) -> None:
    """Delete chunks up to the given attempt."""
    if client().collection_exists(COLLECTION):
        client().delete(COLLECTION, points_selector=_document(document_id, attempt), wait=True)


def count(document_id: uuid.UUID) -> int:
    if not client().collection_exists(COLLECTION):
        return 0
    return client().count(COLLECTION, count_filter=_document(document_id)).count
