"""Compare retrieval strategies on the same questions and passage budget."""

import hashlib
import json
import math
import uuid
from collections.abc import Sequence
from statistics import mean
from time import perf_counter

from llama_index.core.schema import NodeWithScore, QueryBundle
from llama_index.core.vector_stores.types import VectorStoreQueryMode as Mode

from tests.eval.corpus import CACHE, SPLITS
from tome.core.config import settings
from tome.ingestion.nodes import build
from tome.rag import store
from tome.rag.rerank import Reranker

MODES = {"bm25": Mode.SPARSE, "dense": Mode.DEFAULT, "hybrid": Mode.HYBRID}


def score(expected: set[str], found: Sequence[str], cutoff: int) -> dict[str, float]:
    """Count a relevant ID only at its first rank, leaving repeated slots occupied."""
    if not expected or cutoff < 1:
        raise ValueError("Positive cutoff and relevance labels required")
    remaining = expected.copy()
    ranks = []
    for rank, key in enumerate(found[:cutoff], 1):
        if key in remaining:
            ranks.append(rank)
            remaining.remove(key)
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(cutoff, len(expected)) + 1))
    return {
        "hit": float(bool(ranks)),
        "precision": len(ranks) / cutoff,
        "recall": len(ranks) / len(expected),
        "mrr": 1 / ranks[0] if ranks else 0.0,
        "ndcg": sum(1 / math.log2(rank + 1) for rank in ranks) / ideal,
    }


def result(
    question: str,
    method: str,
    expected: set[str],
    hits: list[NodeWithScore],
    elapsed: float,
    passages: bool,
) -> dict:
    """Snapshot the ranking before the reranker mutates its candidates."""
    cutoff = settings.rerank_top_n
    metadata = [hit.node.metadata for hit in hits[:cutoff]]
    documents = [meta["document_name"] for meta in metadata]
    found = [f"{meta['document_name']}:{meta['position']}" for meta in metadata]
    if passages:
        metrics = score(expected, found, cutoff)
        papers = score({key.rsplit(":", 1)[0] for key in expected}, documents, cutoff)
        metrics.update(paper_hit=papers["hit"], paper_mrr=papers["mrr"])
    else:
        metrics = score(expected, documents, cutoff)
    return dict(
        question=question,
        method=method,
        expected=sorted(expected),
        passages=found,
        ms=elapsed * 1000,
        metrics=metrics,
    )


def benchmark(
    name: str, corpus: dict[str, str], questions: list[tuple[str, set[str]]], *, passages: bool
) -> dict[str, dict[str, float]]:
    """Index once, then rerank the very same hybrid candidates scored before reranking."""
    team, project = uuid.uuid4(), uuid.uuid4()
    labels = set()
    for index, (filename, text) in enumerate(corpus.items(), 1):
        document = uuid.uuid5(uuid.NAMESPACE_URL, filename)
        nodes = build(
            text, team_id=team, project_id=project, document_id=document, document_name=filename
        )
        assert nodes, f"No passages in {filename}"
        if passages:
            split = "".join(
                f"{node.metadata['position']} {node.metadata['section']} "
                f"{' '.join(node.get_content().split())}\n"
                for node in nodes
            )
            assert hashlib.sha256(split.encode()).hexdigest() == SPLITS[filename], (
                f"Recheck passage labels for {filename}"
            )
        for node in nodes:
            position = node.metadata["position"]
            node.id_ = str(uuid.uuid5(document, str(position)))
            labels.add(f"{filename}:{position}" if passages else filename)
        store.add(nodes)
        if index % 100 == 0:
            print(f"{name}: indexed {index}/{len(corpus)}", flush=True)

    cutoff = settings.rerank_top_n
    searches = {key: store.retriever(team, project, mode=mode) for key, mode in MODES.items()}
    rerankers = {"full": Reranker(limit=settings.top_k), "reranked": Reranker()}
    # Warm the search paths and lazy cross-encoder before measuring query latency.
    warmup = questions[0][0]
    rerankers["full"].postprocess_nodes(searches["hybrid"].retrieve(warmup), QueryBundle(warmup))
    rows = []
    print(f"\n{name}: {len(questions)} queries, {len(corpus)} documents, k={cutoff}", flush=True)
    for question, expected in questions:
        assert expected and expected <= labels, f"Missing labels for {question}"
        for method, search in searches.items():
            start = perf_counter()
            candidates = search.retrieve(question)
            elapsed = perf_counter() - start
            rows.append(result(question, method, expected, candidates, elapsed, passages))
            if method != "hybrid":
                continue
            for label, reranker in rerankers.items():
                # Both passes must start with unmodified metadata and search ranks.
                hits = [hit.model_copy(deep=True) for hit in candidates]
                start = perf_counter()
                ranked = reranker.postprocess_nodes(hits, QueryBundle(question))
                duration = elapsed + (perf_counter() - start)
                rows.append(result(question, label, expected, ranked, duration, passages))

    CACHE.mkdir(exist_ok=True)
    (CACHE / f"{name}.json").write_text(json.dumps(rows, indent=2))
    results = {}
    for method in (*searches, *rerankers):
        scores = [row["metrics"] for row in rows if row["method"] == method]
        times = sorted(row["ms"] for row in rows if row["method"] == method)
        summary = {key: mean(row[key] for row in scores) for key in scores[0]}
        summary["p95_ms"] = times[math.ceil(0.95 * len(times)) - 1]
        results[method] = summary
        print(method, " ".join(f"{key}={value:.4f}" for key, value in summary.items()))
    return results
