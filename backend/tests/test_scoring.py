"""Deterministic checks for the evaluation itself. No model requests."""

import math
import uuid

import pytest

from tests.eval.answers import NAMES, Case, dataset, grade
from tests.eval.scoring import score
from tome.ingestion.nodes import build


def test_metrics() -> None:
    """Duplicates consume slots, and a relevant document beyond the cutoff gets no credit."""
    result = score({"a", "b"}, ["miss", "a", "a", "b"], 3)
    assert result == pytest.approx(
        {
            "hit": 1,
            "precision": 1 / 3,
            "recall": 0.5,
            "mrr": 0.5,
            "ndcg": (1 / math.log2(3)) / (1 + 1 / math.log2(3)),
        }
    )
    assert score({"a", "b"}, ["b"], 1)["ndcg"] == 1
    assert not any(score({"a"}, [], 6).values())
    with pytest.raises(ValueError):
        score(set(), ["a"], 1)


def test_labels() -> None:
    """Check every value against the actual passage split, independently of retrieval."""
    questions = set()
    missing = 0
    for name in NAMES:
        files, cases = dataset(name)
        passages = {}
        for filename, text in files.items():
            nodes = build(
                text,
                team_id=uuid.uuid4(),
                project_id=uuid.uuid4(),
                document_id=uuid.uuid4(),
                document_name=filename,
            )
            for node in nodes:
                passages[f"{filename}:{node.metadata['position']}"] = node.get_content()
        for case in cases:
            questions.add((case.history, case.question))
            missing += not case.facts
            for value, source in case.facts:
                assert value in passages[source]
    assert len(questions) == 200
    assert missing == 25


def test_grading() -> None:
    """Reject fabricated IDs, swapped evidence, extra claims and incorrect refusals."""
    case = Case("Room and delay?", (("Blue", "a:1"), ("15 minutes", "b:2")))
    sources = {"1": "a:1", "2": "b:2"}
    result = grade(case, "Blue【1】\n15 minutes【2】【9】", sources)
    assert result["correct"] == 1 and result["supported"] == 2
    assert result["valid"] == 2 and result["markers"] == 3
    assert grade(case, "Blue【2】\n15 minutes【1】", sources)["supported"] == 0
    assert not grade(case, "Blue\n15 minutes\nMore claims", sources)["correct"]
    assert not grade(case, "UNKNOWN", sources)["correct"]
    assert grade(Case("Missing?"), "UNKNOWN", sources)["correct"]
    assert grade(Case("Missing?"), "**UNKNOWN.**", sources)["correct"]
    assert grade(case, "- Blue【1】\n- 15 minutes【2】", sources)["supported"] == 2
    assert not grade(Case("Missing?"), "UNKNOWN but 60", sources)["correct"]
