# Tome Backend

[← Tome](../README.md)

A local RAG assistant over a team's project documents. Upload files to a project, ask questions
about them, and get a streamed answer with citations. Nothing leaves the machine except the call
to the LLM.

## Architecture

```mermaid
flowchart LR
  Routes --> Services
  Services --> RAG
  Services --> Models
  Worker --> Ingestion
  Ingestion --> RAG
  RAG --> Qdrant
  Models --> Postgres
```

Routes are thin, and auth is a dependency (`CurrentUser`, `AccessibleProject`). Services hold the
logic. `rag/` and `ingestion/` are the only code that touches LlamaIndex. Postgres is the source of
truth; Qdrant only holds chunks.

### Ingestion

```mermaid
flowchart LR
  Upload --> Queue
  Queue --> Worker
  Worker --> Parse
  Parse --> Chunk
  Chunk --> Embed
  Embed --> Qdrant
```

- **Upload** copies the spooled file in 1 MiB blocks, hashes it and queues an `IngestionJob`.
- **Worker** claims jobs with `FOR UPDATE SKIP LOCKED`, so several can run side by side.
- **Parse** turns binaries into Markdown through AnyDoc; text files are decoded directly.
- **Chunk** splits by heading, then into 512-token sentence windows. Tables split by row and repeat
  their header in every chunk. Each chunk carries document name and section.
- **Embed** writes dense and sparse vectors in batches of 128.
- A failure drops the document's chunks and retries up to `MAX_ATTEMPTS`, then marks it `failed`.
- Workers renew claims before each batch. After `STALE_MINUTES` without progress another worker
  can retry. Chat checks each candidate against the completed attempt before reranking.
- **Delete** removes the document and records a cleanup task in one database transaction.
  File and vector deletion run after commit. The worker retries up to ten pending deletions
  per minute. A 204 confirms removal from the project. Physical cleanup can still be pending.

### Retrieval

```mermaid
flowchart LR
  Question --> Condense
  Condense --> Dense
  Condense --> Sparse
  Dense --> Fusion
  Sparse --> Fusion
  Fusion --> Rerank
  Rerank --> LLM
```

| Step | Detail |
| --- | --- |
| Condense | Follow-ups rewritten into a standalone query; skipped on the first question |
| Dense | `nomic-embed-text-v1.5-Q`, 768 dims, 8k context, int8 |
| Sparse | `Qdrant/bm25`, exact terms such as codes and names |
| Fusion | Relative score fusion, equal weight, top 30 from each |
| Rerank | `ms-marco-MiniLM-L-6-v2` scores the first 12 fused candidates and keeps 6 |
| LLM | Answers from the numbered passages only, cites them, refuses when they fall short |

Every query filters on `team_id` and `project_id`, both indexed in Qdrant. `rag/store.py` holds the
only retriever and requires both ids, so an unscoped search cannot be built.
When all candidates fit, Tome preserves search order and skips the cross-encoder.
Set `RERANK_LIMIT=30` to rescore the full default pool. The shortlist always includes
at least `RERANK_TOP_N` candidates when available.

### Versions and evidence

- Add `?previous={document_id}` to a document upload to append to that project's existing
  version history. Each version has its own ID. Chat selects the highest indexed version in
  each series before searching.
- `GET /documents/{document_id}/preview?position=1` returns one passage in reading order.
  Use `?chunk={chunk_id}` for an exact citation. Older indexes lack positions, so they offer
  a sample or a specific cited passage. Upload a new version to enable ordered browsing.
- Each selected passage keeps its search rank, final number and score when reranked.
  The model receives the numbered passages. A marker indicates a reference and does not
  establish that the claim is true.
- `PUT /conversations/{conversation_id}/messages/{message_id}/feedback` accepts
  `{"helpful": true}`, `false` for a negative rating or `null` to clear the value.
  Only the conversation owner can rate an assistant message. Ratings are stored for review
  and do not automatically change ranking or train a model.

### Streaming

`POST /projects/{id}/chat` stores the question. `GET /projects/{id}/chat/stream` answers it as SSE:
`message_start`, `citation`..., `token`..., `message_end`. The answer and its citations are saved
once the stream ends. Provider rate limits and timeouts send a single `error` event.
The SDK has automatic retries disabled. **Try again** reopens the same saved question.
Only the owner can read a conversation. A pending or completed answer returns 409 on retry.
Failed streams release their claim. Active streams renew it as tokens arrive. After a crash,
the claim expires after `ANSWER_MINUTES` (default 5), independently of ingestion retries.
The model receives up to `HISTORY_LIMIT` prior messages (default 20). The UI retains the
full history. Timing logs record milliseconds to prepare the stream and to emit the first
nonempty token, measured from the start of generation after the initial SSE frame.

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker, for Postgres and Qdrant
- An API key for any OpenAI-compatible chat endpoint

## Setup

```bash
cd backend
uv sync
cp .env.example .env
```

Generate a signing secret with `openssl rand -hex 32` and paste it into `JWT_SECRET` in
`.env`. The signing key must be at least 32 bytes. For local development, keep the three
provider settings in `backend/.env.local`. They override `.env` when launched from `backend`.
Exported environment variables take precedence. Docker Compose reads `backend/.env`.

```
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_API_KEY=sk-...
```

Start Postgres and Qdrant from the repository root, then create the schema:

```bash
docker compose up -d postgres qdrant
cd backend && uv run alembic upgrade head
```

With Podman and no compose plugin, the same two services:

```bash
podman run -d --name tome-postgres -p 5432:5432 \
  -e POSTGRES_USER=tome -e POSTGRES_PASSWORD=tome -e POSTGRES_DB=tome docker.io/library/postgres:17-alpine
podman run -d --name tome-qdrant -p 6333:6333 docker.io/qdrant/qdrant:v1.20.3
```

## Run

Two processes. The API serves requests; the worker indexes uploads in the background.

```bash
uv run uvicorn tome.main:app --reload    # http://localhost:8000
uv run python -m tome.worker             # in a second terminal
```

`GET /health` answers `{"status": "ok"}`. The interactive API docs are at `/docs`.

In containers, `Dockerfile` builds one image that compose runs twice: `api` applies migrations and
serves, `worker` indexes. Both run as a non-root user and share the `uploads` and `models` volumes,
so the embedding and reranking models download once.

## Walkthrough

Register, log in, and keep the token:

```bash
curl -sX POST localhost:8000/auth/register \
  -H 'content-type: application/json' \
  -d '{"email":"sam@example.com","password":"correct-horse"}'

TOKEN=$(curl -sX POST localhost:8000/auth/login \
  -H 'content-type: application/json' \
  -d '{"email":"sam@example.com","password":"correct-horse"}' | jq -r .access_token)
```

Registration creates a personal team. Create a project in it:

```bash
PROJECT=$(curl -sX POST localhost:8000/projects \
  -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"name":"Handbook"}' | jq -r .id)
```

Upload a document. The request returns immediately; the worker does the work.

```bash
DOC=$(curl -sX POST localhost:8000/projects/$PROJECT/documents \
  -H "authorization: Bearer $TOKEN" -F file=@handbook.pdf | jq -r .id)

curl -s localhost:8000/documents/$DOC/status -H "authorization: Bearer $TOKEN"
```

Wait for `"state": "indexed"`, then ask a question. Asking and streaming are two calls, because
`EventSource` cannot send a POST.

```bash
MESSAGE=$(curl -sX POST localhost:8000/projects/$PROJECT/chat \
  -H "authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"question":"How long are logs kept?"}' | jq -r .message_id)

curl -N "localhost:8000/projects/$PROJECT/chat/stream?message_id=$MESSAGE" \
  -H "authorization: Bearer $TOKEN"
```

The stream sends `message_start` with the reply ID, then a `citation` event per source so markers
work as tokens arrive. Only `message_end` confirms the save. A follow-up is rewritten into a standalone
one using the conversation so far, so "and after that?" retrieves sensibly. A question the documents
do not cover is refused by the model, which has seen the passages, rather than by a score threshold.
Reopen the whole exchange later with `GET /conversations/{conversation_id}`.

## Tests and checks

```bash
uv run pytest
uv run ruff check .
uv run mypy tome
```

Tests default to temporary SQLite and in-memory Qdrant. For integration tests, use a dedicated
PostgreSQL database ending in `_test` with schema creation privileges. Each run creates its own
schema and Qdrant collection and removes them during teardown.

```bash
TEST_DATABASE_URL=postgresql+psycopg://tome:tome@localhost:5432/tome_test \
TEST_QDRANT_URL=http://localhost:6333 uv run pytest
```

### Evaluation

Run from `backend` with Python 3.12. Both retrieval benchmarks run without a chat provider.
The first run downloads the models and checks the SHA-256 digest of each corpus file.

```bash
uv sync --frozen --python 3.12
uv run --frozen pytest -m eval -s              # both suites
uv run --frozen pytest -m eval -s -k papers    # three research papers
uv run --frozen pytest -m eval -s -k scifact   # BEIR subset
```

The manual [Benchmarks workflow](../.github/workflows/benchmarks.yml) runs the same suites
on separate runners. Each saves the labels, ranked passages, metrics and timings per query in
`.eval-cache/papers.json` or `.eval-cache/scifact.json` and uploads that file as an artifact.
See the [results and methodology](../README.md#evaluation).

#### Retrieval

- **Papers** uses 18 questions over *Attention Is All You Need*, *BERT* and *Retrieval-Augmented
  Generation*. The [labels](tests/eval/corpus.py) identify passages by filename and one-based
  position. The suite checks the parsed splits as well as the PDF files. A changed parser or
  chunk size requires reviewing the labels again. The labels may miss other valid passages.
- **SciFact** uses the first 50 queries with positive judgments in BEIR's test relevance file.
  The first 800 abstracts plus all missing positives give 845 abstracts. A hit here means
  finding a relevant abstract within six passage slots. This subset has fewer distractors
  than the full benchmark.

Each test builds a separate in-memory Qdrant collection. Each search retrieves up to 30
candidates. The full and shortlisted rerankers use copies of the same hybrid ranking.
All five methods are scored at six. Duplicate hits consume slots but earn credit only once.
Hit rate counts questions with any match. Precision divides matches by six and recall
divides by the number of labeled
items. MRR rewards the first match. Binary nDCG rewards ranking all matches near the top.
Each metric is averaged over queries.

Timing starts after a warm-up query and excludes indexing and answer generation. Reranked
latency includes hybrid search. The nearest-rank p95 for 18 questions is the slowest query,
so compare quality first and repeat measurements on your target hardware.

#### Answers

The [answer cases](tests/eval/answers.py) cover policy lookup, paraphrases, identifiers,
tables, two-document questions, follow-ups, missing information and conflicting text.
The default tests validate all 200 labels against the actual chunker without calling a model.
For a paid run, set the three provider fields in `.env.local` and explicitly enable live requests.

```bash
TOME_LIVE=1 uv run --frozen pytest -m live -s
```

The default edition, Juniper, sends 20 questions plus two follow-up rewrites using synthetic
uploads in isolated test stores. Choose a development edition with `TOME_EDITION=Aster`.
Inspect model replies and source IDs in `.eval-cache/Juniper.json` after the default run.
The system prompt requests one value per line in order, or `UNKNOWN` for missing information.
The grader ignores case and simple formatting. It checks each marker against the labeled
passage for the exact value on that line. Time to first token includes any follow-up rewrite,
retrieval and the provider request. Free-form claims still need human review.

### Changing models

Changing the embedding model leaves every stored vector stale and the wrong width. Drop the
collection and upload the documents again:

```bash
curl -X DELETE "$QDRANT_URL/collections/nodes"
```

## Layout

```
tome/api/       routers, thin
tome/services/  business logic
tome/ingestion/ parse, nodes
tome/rag/       store, rerank, llm, chat, prompts
tome/core/      settings, database, security, dependencies, errors, logging
tome/worker.py  the ingestion worker
tome/storage.py files on disk
```

Retrieval, reranking and generation are LlamaIndex: a hybrid Qdrant store, a cross-encoder node
postprocessor, and a `CondensePlusContextChatEngine`. Three pieces are meant to be swapped, each at
one call site: the parser (`ingestion/parse.py`), the reranker (`rag/rerank.py`), and the LLM
(`rag/llm.py`).

`rag/store.py` holds the only retriever, and it takes the team and project ids as required
arguments, so an unscoped one cannot be built.
