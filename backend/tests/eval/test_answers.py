"""Opt-in evaluation of the production retriever, chat prompts and model."""

import json
import math
import os
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from time import perf_counter

import pytest
from fastapi.testclient import TestClient
from llama_index.core.base.llms.types import ChatMessage

from tests.conftest import ROOT, Account
from tests.eval.answers import FORMAT, NAMES, dataset, grade
from tests.eval.corpus import CACHE
from tests.test_upload import make_project, upload
from tome.core.config import Settings, settings
from tome.rag import prompts
from tome.rag.chat import stream
from tome.rag.llm import llm
from tome.worker import tick


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Use just the three local provider fields, retaining all test store isolation."""
    if os.getenv("TOME_LIVE") != "1":
        pytest.skip("Set TOME_LIVE=1 to allow paid model requests")
    fields = ("llm_base_url", "llm_model", "llm_api_key")
    for field in fields:
        monkeypatch.delenv(field.upper())
    local = Settings(_env_file=ROOT / ".env.local")
    for field in fields:
        monkeypatch.setattr(settings, field, getattr(local, field))
    monkeypatch.setattr(prompts, "SYSTEM", prompts.SYSTEM + FORMAT)
    llm.cache_clear()
    try:
        yield
    finally:
        llm.cache_clear()


@pytest.mark.live
def test_answers(client: TestClient, signup: Callable[..., Account], provider: None) -> None:
    """Run a fixed edition through real uploads, retrieval and generation."""
    name = os.getenv("TOME_EDITION", NAMES[-1])
    files, cases = dataset(name)
    owner = signup()
    project = make_project(client, owner)
    for filename, text in files.items():
        doc = upload(client, owner, project, filename, text.encode()).json()
        assert tick()
        status = client.get(f"/documents/{doc['id']}/status", headers=owner.headers).json()
        assert status["state"] == "indexed"

    rows = []
    totals: Counter[str] = Counter()
    for case in cases:
        history = []
        if case.history:
            prompt, reply = case.history
            history = [
                ChatMessage(role="user", content=prompt),
                ChatMessage(role="assistant", content=reply),
            ]
        start = perf_counter()
        response = stream(owner.team.id, uuid.UUID(project), history, case.question)
        tokens = (token for token in response.response_gen if token)
        first = next(tokens)
        latency = perf_counter() - start
        answer = first + "".join(tokens)
        sources = {}
        for hit in response.source_nodes:
            meta = hit.node.metadata
            sources[str(meta["number"])] = f"{meta['document_name']}:{meta['position']}"
        scores = grade(case, answer, sources)
        totals.update(scores)
        rows.append(
            dict(
                question=case.question,
                expected=case.facts,
                answer=answer,
                sources=sources,
                scores=scores,
                first_ms=latency * 1000,
            )
        )
        print(f"{len(rows)}/{len(cases)} {case.question} correct={scores['correct']}", flush=True)

    CACHE.mkdir(exist_ok=True)
    (CACHE / f"{name}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    missing = [row for row in rows if not row["expected"]]
    refusals = sum(row["scores"]["refused"] for row in missing)
    latency = sorted(row["first_ms"] for row in rows)[math.ceil(0.95 * len(rows)) - 1]
    print(f"Exact answers {totals['correct'] - refusals}/{len(rows) - len(missing)}")
    print(
        f"Correct refusals {refusals}/{len(missing)}, false refusals {totals['refused'] - refusals}"
    )
    print(f"Correct citations on exact values {totals['valid']}/{totals['markers']}")
    print(
        f"Supported facts {totals['supported']}/{totals['facts']}, p95 first token {latency:.0f} ms"
    )
    assert totals["supported"] > 0 and refusals > 0
