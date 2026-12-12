"""Reranking: the passage that answers the question comes first, and only the best survive."""

from llama_index.core.schema import NodeWithScore, QueryBundle, TextNode

from tome.rag.rerank import Reranker

PASSAGES = [
    "The espresso machine on floor two needs descaling monthly.",
    "Archived logs are kept for ninety days, then deleted.",
    "New engineers get a laptop on their first day.",
]


def scored(texts: list[str]) -> list[NodeWithScore]:
    return [NodeWithScore(node=TextNode(text=text), score=0.5) for text in texts]


def test_the_passage_that_answers_the_question_comes_first() -> None:
    ranked = Reranker(top_n=2).postprocess_nodes(
        scored(PASSAGES), QueryBundle("how long are archived logs kept")
    )
    assert "ninety days" in ranked[0].node.text
    assert ranked[0].node.metadata["rank"] == 2


def test_shortlist(monkeypatch) -> None:
    """Keep all matching passages without loading an encoder when they already fit."""

    def unexpected():
        raise AssertionError("Unnecessary rerank")

    monkeypatch.setattr("tome.rag.rerank.encoder", unexpected)
    hits = Reranker().postprocess_nodes(scored(PASSAGES), QueryBundle("logs"))
    assert [hit.node.text for hit in hits] == PASSAGES
    for number, hit in enumerate(hits, 1):
        assert hit.score is None
        assert hit.metadata["number"] == hit.metadata["rank"] == number


def test_only_the_configured_number_survives() -> None:
    """A relevant passage outside the shortlist never reaches the encoder."""
    hits = scored(PASSAGES)
    ranked = Reranker(top_n=1, limit=2).postprocess_nodes(hits, QueryBundle("new engineers"))
    assert len(ranked) == 1
    assert ranked[0] in hits[:2]
    assert hits[2].score == 0.5
