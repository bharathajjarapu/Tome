# Tome

Team knowledge assistant over project documents. Upload files to a project, ask questions, get a
streamed answer grounded in those files with citations. Each team sees only its own projects.

https://github.com/user-attachments/assets/2b87ba96-1002-4152-8b65-0e91cc6828f5

## Features

- Team and project isolation, enforced at the API and in every vector query
- Background ingestion: PDF, DOCX, PPTX, XLSX, EPUB, CSV, Markdown, text
- Hybrid retrieval, dense and BM25, fused then reranked by a cross-encoder
- Follow-up questions rewritten from the conversation before retrieval
- Streamed answers with inline citations that open the highlighted passage
- Retrieval inspector with search rank, reranked position and cross-encoder score
- Document version history and private helpfulness ratings
- Conversations persisted and reopenable

## Stack

| Part | Detail |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLAlchemy, Alembic |
| RAG | LlamaIndex, Qdrant, FastEmbed |
| Embeddings | `nomic-embed-text-v1.5-Q` dense, `Qdrant/bm25` sparse |
| Reranker | `ms-marco-MiniLM-L-6-v2` |
| Parsing | AnyDoc |
| LLM | Any OpenAI-compatible endpoint |
| Database | PostgreSQL 17 |
| Frontend | React 19, TypeScript, Vite, TanStack Query, shadcn, Streamdown |

Embedding and reranking run in process on CPU. The only outbound call is to the LLM.

## Architecture

```mermaid
flowchart LR
  Web --> API
  API --> Postgres
  API --> Qdrant
  API --> LLM
  API --> Disk
  Worker --> Postgres
  Worker --> Disk
  Worker --> Qdrant
```

| Part | Role |
| --- | --- |
| Web | React client: projects, uploads, chat |
| API | FastAPI: auth, projects, documents, chat stream |
| Worker | Polls Postgres for jobs, parses, chunks, indexes |
| Postgres | Source of truth: users, teams, documents, jobs, messages, citations |
| Qdrant | Chunks with dense and sparse vectors, filtered by team and project |
| Disk | Uploaded files under generated names |

In containers, nginx serves the web build and proxies `/api` to the API; the API and the worker
share one image.

## How a question is answered

```mermaid
flowchart LR
  Question --> Condense
  Condense --> Dense
  Condense --> Sparse
  Dense --> Fusion
  Sparse --> Fusion
  Fusion --> Rerank
  Rerank --> LLM
  LLM --> Stream
```

Both searches take the top 30 from the latest indexed versions in the project. After fusion,
Tome rescores up to 12 candidates when more than six remain. It sends up to six passages
to the model and asks it to cite each claim
with a marker such as `【1】`. Open a marker to read the indexed text or use **Inspect retrieval**
to compare the selected passages. Scores describe relevance. Checking whether a passage actually
supports a claim still takes judgment.

**Upload version** keeps previous files available for older citations. A normal upload starts
an independent history, even with the same filename. A pending or failed revision leaves the
last ready version in use. Deleting a version removes its citations and makes the newest
remaining ready version searchable.

## Evaluation

[Reproduce the benchmarks](backend/README.md#evaluation) · [View the run and per-query results](https://github.com/bharathajjarapu/Tome/actions/runs/49022769861)

Each method gets six passage slots. A hit means at least one labeled passage for the three
research papers, or one relevant abstract for the 845-abstract SciFact subset. The timings
come from separate GitHub Actions CPU runners after warm-up. They exclude generation.

| Corpus | Method | Hits | Precision@6 | Recall@6 | MRR@6 | nDCG@6 | p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Papers | BM25 | 15/18 | 22.2% | 69.4% | 0.618 | 0.598 | 7 ms |
| Papers | Dense | 15/18 | 17.6% | 62.5% | 0.630 | 0.553 | 22 ms |
| Papers | Hybrid | 17/18 | 23.1% | 79.2% | 0.696 | 0.665 | 26 ms |
| Papers | Rerank 30 | 18/18 | 25.0% | 84.3% | 0.766 | 0.730 | 1,301 ms |
| Papers | Rerank 12 | 18/18 | 25.9% | 86.1% | 0.770 | 0.742 | 552 ms |
| SciFact | BM25 | 47/50 | 17.7% | 91.7% | 0.857 | 0.860 | 25 ms |
| SciFact | Dense | 46/50 | 18.3% | 91.6% | 0.832 | 0.849 | 50 ms |
| SciFact | Hybrid | 48/50 | 19.0% | 95.6% | 0.895 | 0.905 | 126 ms |
| SciFact | Rerank 30 | 47/50 | 18.7% | 93.6% | 0.861 | 0.875 | 1,387 ms |
| SciFact | Rerank 12 | 47/50 | 18.7% | 93.6% | 0.864 | 0.877 | 602 ms |

Scoring 12 candidates kept the same hit counts as scoring 30 and cut p95 retrieval time
by 58% on the papers and 57% on SciFact. Hybrid search alone found one more relevant
abstract on SciFact. Results reflect this run on these small datasets.

The [earlier live evaluation](backend/README.md#answers) used the 30-candidate configuration.
It ran 20 questions from one reserved edition of a 200-case synthetic set. The editions
share templates. A privately configured model gave
**16/17 exact answers**, correctly declined **3/3** unanswerable questions and made no false
refusals. **18/19** citations accompanied exact values in the expected passages. The one miss
cited the right passage and said “After 21 minutes without resolution” instead of “21 minutes”.
Median time to first token was 2.23 seconds and p95 was 64.06 seconds. Two requests exceeded
a minute. These results depend on the provider and the constrained answer format.

## Quick start

Generate `JWT_SECRET` with `openssl rand -hex 32`. For existing Qdrant 1.12 volumes, back up
first and [upgrade one minor version at a time](https://qdrant.tech/documentation/faq/qdrant-fundamentals/#do-you-guarantee-compatibility-across-versions)
before starting the 1.20 image.

Everything in containers, served on http://localhost:8080:

```bash
cp backend/.env.example backend/.env                  # set LLM_API_KEY, LLM_MODEL, JWT_SECRET
docker compose up --build
```

Local development:

```bash
docker compose up -d postgres qdrant

cd backend
uv sync && cp .env.example .env                       # set LLM_API_KEY, LLM_MODEL, JWT_SECRET
uv run alembic upgrade head
uv run uvicorn tome.main:app --reload                 # :8000
uv run python -m tome.worker                          # second terminal

cd ../frontend
pnpm install && pnpm dev                              # :5173
```

## Docs

- [Backend](backend/README.md): API, ingestion, retrieval, tests, evaluation
- [Frontend](frontend/README.md): routes, streaming client, checks
- [Security](SECURITY.md): threat model and reporting

## License

[MIT](LICENSE)
