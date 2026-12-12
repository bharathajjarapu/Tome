"""Grade individual supporting passages and retain the original paper-level checks."""

import pytest

from tests.eval.corpus import QUESTIONS, fetch
from tests.eval.scoring import benchmark
from tome.core.config import settings
from tome.ingestion.parse import parse


@pytest.mark.eval
def test_papers() -> None:
    """Compare all methods against the annotated passages in the three papers."""
    assert (settings.chunk_size, settings.chunk_overlap) == (512, 50), "Recheck passage labels"
    corpus = {name: parse(data, name) for name, data in fetch().items()}
    results = benchmark("papers", corpus, QUESTIONS, passages=True)
    assert results["reranked"]["hit"] >= 0.85
    assert results["reranked"]["paper_hit"] >= 0.95
    assert results["reranked"]["paper_mrr"] >= 0.90
