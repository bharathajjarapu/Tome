# Tome

Tome is a retrieval-augmented generation (RAG) app for team documents. Ask a question,
then select a citation in the streamed answer to read the passage it came from.

[Demo](https://github.com/user-attachments/assets/2b87ba96-1002-4152-8b65-0e91cc6828f5) · [Backend](backend/README.md) · [Frontend](frontend/README.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

## How it works

1. **Index.** A background worker splits uploads into passages and stores dense and BM25
   vectors in Qdrant. PostgreSQL tracks jobs, document versions and conversations.
2. **Retrieve.** Tome uses LlamaIndex to search the latest indexed versions in your project. It combines
   semantic and keyword results, then reranks up to 12 candidates with a cross-encoder.
3. **Answer.** FastAPI sends up to six passages to an OpenAI-compatible model and streams
   the reply to the React client. You can inspect source rankings and revisit earlier versions.

Embeddings and reranking run locally on CPU. The configured model provider receives the
question, recent conversation context and selected passages.

## Evaluation

Reranking 12 candidates instead of 30 reduced p95 retrieval time by **54–59%**.
Both settings found relevant sources for the same questions.

| Dataset | Hits in top 6 | p95 with 30 | p95 with 12 |
| --- | ---: | ---: | ---: |
| Three research papers | 18/18 | 949 ms | 391 ms |
| SciFact subset, 845 abstracts | 47/50 | 1,831 ms | 844 ms |

Timings exclude indexing and answer generation. On SciFact, hybrid search alone was
faster and found relevant abstracts for 48 of 50 questions.

In a separate [synthetic evaluation](backend/README.md#answers), the model gave 17/17 exact
answers, declined all three unanswerable questions and cited the expected passage for all 19 facts.

[Reproduce the benchmarks](backend/README.md#evaluation) · [View the benchmark run](https://github.com/bharathajjarapu/Tome/actions/runs/49024112537)

## Quick start

From the repository root, create the environment file and generate a signing secret.

```sh
cp -n backend/.env.example backend/.env
openssl rand -hex 32
```

In `backend/.env`, set `JWT_SECRET` to the generated value and configure `LLM_BASE_URL`,
`LLM_MODEL` and `LLM_API_KEY` for your provider.

If you have Qdrant 1.12 data, back it up and [upgrade one minor version at a time](https://qdrant.tech/documentation/faq/qdrant-fundamentals/#do-you-guarantee-compatibility-across-versions)
before starting the bundled 1.20 image.

```sh
docker compose up --build
```

Open [localhost:8080](http://localhost:8080), create an account and upload a document to a project.
