# Build plan

One PR at a time, each branched from `main` after the previous one has merged.
Every PR leaves the app runnable and is verified before it is opened.

## Requirements

| # | Requirement | Phase |
|---|---|---|
| R1 | Ingest a directory of FAQ markdown files | 1 |
| R2 | Chunks of ~200 characters | 1 |
| R3 | Cosine-similarity retrieval, top 4 chunks by default | 2 |
| R4 | LLM answer grounded in the retrieved content | 2 |
| R5 | Cite at least 2 distinct source filenames when available | 2 |
| R6 | `GET /health` returns `{"status":"ok"}` | 3 (already in starter) |
| R7 | `POST /ask` returns exactly `answer` and `sources` | 3 |
| R8 | Reject an empty `question` or out-of-range `top_k` | 3 |
| R9 | Status codes: 200, 400 (bad input), 500 (internal) | 3 |
| R10 | Config from environment; fail fast without an API key | 3 (key check already in starter) |

## Phases

Three PRs in total, after the base commit.

| Phase | Scope | Done when |
|---|---|---|
| 0. Base (no PR) | Unmodified starter | On `main`; server boots and returns the placeholder answer |
| 1. Ingestion | `_chunk_text`, `_load_and_chunk_faqs` | Every FAQ answer is in the chunks, each chunk names its question, sizes are ~200 |
| 2. RAG core | Embeddings, cosine top-k ranking, grounded generation, the two-source rule | The right file ranks first for a known question; live answers are correct and cited; an unanswerable question gets "I don't know" |
| 3. API and finish | Validation, 400 instead of 422, strict response schema, index built at startup, model-call timeouts and retries, minimal logging, README with design decisions | Every status code is exercised over real HTTP; a clean clone works by following the README |

## Findings from running the base

- An empty `question` returns **422** (the FastAPI default), but R9 asks for 400. Fixed in phase 3.
- `ndarray | None` needs **Python 3.10+**; macOS ships 3.9. Documented in phase 3.
- `ask_faq_core` returns `sources[:2]` in alphabetical order, which can drop the best match. Fixed in phase 2.
- The starter's default `gpt-3.5-turbo` was shut down on 2026-10-23 according to [OpenAI's deprecations page](https://developers.openai.com/api/docs/deprecations), and `gpt-4o-mini` follows on 2027-01-14. Phase 2 moves the defaults to `gpt-6-luna` and `text-embedding-3-small`.

## Out of scope

Vector database, reranking, hybrid search, auth, streaming. The corpus is a few
kilobytes, so these would add moving parts without improving the answers.
