"""A fixed slice of SciFact, preserving BEIR's abstract-level relevance judgments."""

import json
from collections.abc import Iterator
from zipfile import ZipFile

from tests.eval.corpus import download

URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip"
DIGEST = "536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165"
QUERIES = 50
CORPUS = 800


def _lines(archive: ZipFile, filename: str) -> Iterator[dict[str, str]]:
    """Read only the named dataset member."""
    with archive.open(f"scifact/{filename}.jsonl") as rows:
        for row in rows:
            yield json.loads(row)


def load() -> tuple[dict[str, str], list[tuple[str, set[str]]]]:
    """Keep the first 50 test queries and add any positives outside the first 800 abstracts."""
    with ZipFile(download("scifact.zip", URL, DIGEST)) as archive:
        relevant: dict[str, set[str]] = {}
        for row in archive.read("scifact/qrels/test.tsv").decode().splitlines()[1:]:
            query, document, score = row.split("\t")
            if int(score) > 0:
                relevant.setdefault(query, set()).add(document)
        queries = {row["_id"]: row["text"] for row in _lines(archive, "queries")}
        asked = [(queries[key], relevant[key]) for key in list(relevant)[:QUERIES]]
        assert len(asked) == QUERIES
        needed = set().union(*(docs for _, docs in asked))
        corpus = {
            row["_id"]: f"# {row['title']}\n\n{row['text']}"
            for index, row in enumerate(_lines(archive, "corpus"))
            if index < CORPUS or row["_id"] in needed
        }
    return corpus, asked
