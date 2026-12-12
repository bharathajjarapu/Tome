"""The evaluation corpus: real PDFs, downloaded once and cached, plus the questions they answer.

Three papers on adjacent topics, so a question about one is a plausible miss into another.
"""

import hashlib
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parents[2] / ".eval-cache"

PAPERS = {
    "attention.pdf": (
        "1706.03762v7",
        "bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697",
    ),
    "bert.pdf": (
        "1810.04805v2",
        "5692a5514787a8c6727b4ff3b726a3385798bc68e12138d1d4af83947e2acf6e",
    ),
    "rag.pdf": ("2005.11401v4", "23e3249e9a1e75418d82efecab0ea8c4d033b89c93742f63208d47ce01f21233"),
}

# Check the normalized text and headings so a parser update cannot shift labels silently.
SPLITS = {
    "attention.pdf": "9347ab1d4421abe6293dfba4a80cd0fb6e787c35aa766e17f492c11c688d4175",
    "bert.pdf": "9481b7e43d50f25e9fd3b53a8403fb1d8e8ec2e8b2dd0d664ab2d28c1badc3da",
    "rag.pdf": "5b93acef2c91493ea92cef358f291426b05e0140cb4d49620270379a4750ff6a",
}

# One-based passage positions in the default 512/50 split, read from the parsed PDFs.
QUESTIONS = [
    ("What is the scaling factor used in scaled dot-product attention?", {"attention.pdf:13"}),
    ("How many heads does the multi-head attention layer use?", {"attention.pdf:15"}),
    ("What positional encoding function does the Transformer use?", {"attention.pdf:19"}),
    (
        "What BLEU score was reached on English to German translation?",
        {"attention.pdf:5", "attention.pdf:26", "attention.pdf:27"},
    ),
    ("How many layers are in the encoder stack?", {"attention.pdf:10"}),
    ("What optimizer and learning rate schedule were used for training?", {"attention.pdf:25"}),
    (
        "What is the masked language model pre-training objective?",
        {"bert.pdf:4", "bert.pdf:13", "bert.pdf:14"},
    ),
    (
        "What percentage of tokens are masked during pre-training?",
        {"bert.pdf:13", "bert.pdf:14", "bert.pdf:42", "bert.pdf:45"},
    ),
    ("What is next sentence prediction?", {"bert.pdf:15", "bert.pdf:45"}),
    ("What GLUE score did the large model achieve?", {"bert.pdf:2", "bert.pdf:21"}),
    ("Which corpora were used for pre-training?", {"bert.pdf:16", "bert.pdf:47"}),
    ("How does the WordPiece vocabulary work?", {"bert.pdf:12"}),
    (
        "What is the difference between the sequence and token variants of the model?",
        {"rag.pdf:4", "rag.pdf:7", "rag.pdf:10"},
    ),
    ("Which retriever is used to fetch supporting passages?", {"rag.pdf:7", "rag.pdf:11"}),
    ("How is the non-parametric memory built from Wikipedia?", {"rag.pdf:15"}),
    ("What open-domain question answering datasets were evaluated?", {"rag.pdf:16"}),
    ("How does marginalising over retrieved documents work?", {"rag.pdf:7", "rag.pdf:10"}),
    (
        "Can the document index be replaced without retraining?",
        {"rag.pdf:26", "rag.pdf:29", "rag.pdf:32"},
    ),
]


def download(name: str, url: str, digest: str) -> Path:
    """Reject a changed corpus before scoring against stale labels."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / name
    if path.exists():
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(url, timeout=120) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected contents for {name}. Check the source and labels.")
    if not path.exists():
        path.write_bytes(data)
    return path


def fetch() -> dict[str, bytes]:
    """Fetch the annotated paper versions."""
    return {
        name: download(name, f"https://arxiv.org/pdf/{paper}", digest).read_bytes()
        for name, (paper, digest) in PAPERS.items()
    }
