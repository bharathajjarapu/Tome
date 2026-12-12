"""The published SciFact relevance labels identify abstracts, not individual chunks."""

import pytest

from tests.eval.beir import load
from tests.eval.scoring import benchmark


@pytest.mark.eval
def test_scifact() -> None:
    """Score unique relevant abstracts within the first six passage slots."""
    corpus, questions = load()
    results = benchmark("scifact", corpus, questions, passages=False)
    assert results["reranked"]["hit"] >= 0.5
