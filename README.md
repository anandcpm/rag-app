# rag-app · Shared document library

Sign in with one shared password to ask questions about FAQs and uploaded documents. The browser shows cited answers and the REST API remains available.

| File | Role |
|---|---|
| [ChatGPT MCP](docs/chatgpt.md) | Optional read-only FAQ tools and OAuth setup |
| `rag_service.py` | Shared search and answer flow, retrieval interface and citations |
| `rag_core.py` | FAQ ingestion, OpenAI calls, service construction and CLI |
| `vector_store.py` | Persistent Chroma FAQ index and cosine search |
| `api_server.py` | FastAPI wrapper: `GET /health`, `POST /ask`, validation, status codes |
| `faqs/` | Sample corpus |
| `tests/` | Offline tests; they never call OpenAI |
| [rag-app roadmap](plan.md) | Planned web application and deployment |
| [Original rag-api plan](docs/rag-api-plan.md) | Requirements and implementation history |
| `postman_collection.json` | Live API tests for Postman: import it, start the server, run the collection |
| `walkthrough.html` | Historical walkthrough of the original in-memory implementation |

See the [Railway deployment and recovery guide](docs/railway.md) for the hosted configuration.
## Architecture site

Preview the static site with `python3 -m http.server 8081 --bind 127.0.0.1 --directory docs`
and open http://127.0.0.1:8081/. To publish after merging, select **Settings → Pages**
in GitHub, choose **Deploy from a branch**, then select **main** and **/docs**.
The project URL is https://anandcpm.github.io/rag-app/. Links use relative paths
so the site works under the repository prefix. The diagram and retrieval example
run locally in the browser.

## Local Docker run

Use Docker Compose 2.30+ and a local `.env` containing APP_PASSWORD_HASH
and SESSION_SECRET as raw, unquoted values. Generate them using the Python
commands below. Export OPENAI_API_KEY in your shell or supply it through
Compose's `--env-file` option. Never commit secrets.

```sh
docker compose build web
docker compose run --rm web python rag_core.py import-faqs
docker compose up -d --wait
docker compose ps
```

Open http://127.0.0.1:8000/ and use your shared password. Compose binds
only to loopback and uses HTTP cookies locally. A named volume stores both
Chroma and uploads under /data. Stop with `docker compose down` and resume
with `docker compose up -d --wait`. Keep the volume. Stop the service before
running an import. Rebuild the image after changing bundled FAQ files.

For an isolated test run without API credentials or a live model:

```sh
docker build --target test -t rag-app:local-test .
docker run --rm --network none rag-app:local-test
```

## Quick start

Needs Python 3.10 or newer (macOS ships 3.9; check with `python3 --version`).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export OPENAI_API_KEY=sk-...

python rag_core.py import-faqs

# For loopback HTTP only. Otherwise cookies require HTTPS.
export APP_ENV=local
export SESSION_SECRET=$(python -c 'import secrets; print(secrets.token_urlsafe(48))')
export APP_PASSWORD_HASH=$(python -c 'import getpass,argon2; print(argon2.PasswordHasher().hash(getpass.getpass("Choose shared password: ")))')
uvicorn api_server:app --host 127.0.0.1 --port 8000
```

To keep the key in a file, put `OPENAI_API_KEY=sk-...` in `.env` (ignored by Git) and load it with `set -a; source .env; set +a`.

```bash
curl -s http://127.0.0.1:8000/health
# {"status":"ok"}

# Sign in and reuse a private temporary cookie jar.
jar=$(mktemp)
python -c 'import getpass,json; print(json.dumps({"password":getpass.getpass()}))' | curl -s -c "$jar" -H 'X-RAG-Request: 1' -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8000/login
curl -s -b "$jar" -H 'X-RAG-Request: 1' -X POST http://127.0.0.1:8000/ask -H 'Content-Type: application/json' \
  -d '{"question":"How do I reset my password?","top_k":4}'
# {"answer":"Use the reset link on the login page. [faq_auth.md]","sources":["faq_auth.md","faq_sso.md"]}
```

Open /login in the browser. All users share access. Sessions expire after SESSION_MAX_AGE seconds (default 86400) or restart. Run one worker. Set an independent random SESSION_SECRET (32+ characters) and Argon2id APP_PASSWORD_HASH. Keep both private. Restart after rotation. Set APP_ENV=local only on loopback. Leave cross-origin access disabled. All writes require X-RAG-Request: 1. Global limits per minute are 10 login attempts and 30 paid requests. Postman users should set a local secret variable named `password`, run Sign in first and keep cookies enabled.

Without the server: `python rag_core.py`. Tests: `pip install -r requirements-dev.txt && pytest`.

## Shared library

Visit http://127.0.0.1:8000/ after starting the server. Everyone with the shared
password can ask questions, upload documents and delete uploads for everyone.
Use Refresh list to see changes from another browser. Imported FAQs are read-only
in the browser. Edit them in FAQ_DIR and run the import command below.

Upload UTF-8 Markdown or plain text files up to 64 KiB each. File contents are
sent to OpenAI for embedding. Questions and matching excerpts are sent for answer
generation. Use only documents approved for this purpose. The UI displays a
no-answer message if the model supplies no matching file citation.

- GET /documents lists files and IDs.
- POST /documents accepts a multipart field named file. Duplicate upload content
  or filenames return 409.
- DELETE /documents/{id} removes the upload and its vectors. The UI asks for
  confirmation. API calls delete immediately.

Keep UPLOAD_PATH (default data/uploads next to the Chroma directory) and
CHROMA_PATH together on persistent storage. Reserve both directories for this
application. Uploads are stored as JSON containing the filename and text.
Startup reconciles interrupted operations. After an explicit FAQ rebuild,
the next server startup re-embeds saved uploads, which incurs provider charges.
Keep the app on a single worker. The browser uses the bundled HTMX 2.0.8
distribution and its license in static/.

## Updating the index

Stop the server before importing. Use a single process with one worker.
Run `python rag_core.py import-faqs` after editing the FAQ directory. The
import embeds new or changed files and removes obsolete chunks. A repeat
import of unchanged files makes no embedding calls. An empty source directory
is rejected to protect the previous index.

Use `python rag_core.py import-faqs --rebuild` after changing embedding models,
dimensions or chunk settings. This replaces the collection and incurs embedding
costs for the entire corpus. Keep the source files available for recovery.
If an import is interrupted, rerun it before starting the server.
The local index contains text as well as vectors. Keep it out of Git.

## Python service

With the same environment as the CLI, build one service and reuse it across questions:

```python
from rag_core import build_service

service = build_service()
hits = service.search("How do I reset my password?", top_k=2)
result = service.ask("How do I reset my password?")
```

Building the service opens the existing index without calling OpenAI. Each search embeds the
question and returns ranked hits with text, source and cosine score. It may add
a hit beyond `top_k` to cover a second file. Only `ask` calls the chat model.
FastAPI builds its service at startup. The CLI and existing `ask_faq_core`
callers build theirs on first use.

## API

`POST /ask` takes `{"question": string, "top_k"?: integer}`. `question` is 1 to 1000 characters; `top_k` is 1 to 10, default 4.

| Status | When | Body |
|---|---|---|
| 200 | Success | `{"answer": "...", "sources": ["..."]}`, never any other keys |
| 400 | Blank or missing `question`, `top_k` out of range or not an integer, unknown field, invalid JSON | `{"detail": "top_k: Input should be ..."}` |
| 500 | Anything that fails on our side, including OpenAI errors | `{"detail": "Internal error"}`; details go to the server log only |

## Configuration

All from environment variables. The app refuses to start without `OPENAI_API_KEY`.

| Variable | Default | |
|---|---|---|
| `EMBED_MODEL` | `text-embedding-3-small` | |
| `LLM_MODEL` | `gpt-6-luna` | |
| `CHROMA_PATH` | `./data/chroma` | Local persistent index directory |
| `FAQ_DIR` | `./faqs` | |
| `CHUNK_SIZE` | `200` | Maximum characters of answer text per chunk |
| `TOP_K_DEFAULT` | `4` | |
| `OPENAI_TIMEOUT` | `20` | Seconds per attempt |
| `OPENAI_MAX_RETRIES` | `2` | Retries on timeouts, rate limits and server errors |

## How it works

1. **Chunk.** Each file is split into question/answer entries, and each answer into sentence-aligned chunks of up to 200 characters. Every chunk starts with its document title and question.
2. **Embed.** Explicit import stores normalized embeddings and chunk metadata in Chroma.
3. **Retrieve.** The question is embedded the same way. Chroma ranks chunks by cosine distance, and the top 4 chunks are kept.
4. **Generate.** The model answers only from those chunks, cites filenames inline, or says it doesn't know.
5. **Cite.** `sources` lists the files the answer cites, topped up to two with the next best retrieved file.

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Split by question, then sentence | Plain 200-character slices cut words in half and mix unrelated answers | Assumes FAQ-shaped markdown |
| Repeat the question on every chunk | The second half of a long answer still names its topic | Full chunks run slightly over 200 characters (longest: 222) |
| Embedded Chroma | Reuses stored embeddings across restarts | Single process, full ranking for the small FAQ corpus |
| Add a chunk from a second file when the top 4 share one | Meets the two-source rule without losing a better match | That file may be only loosely related |
| Cited files first in `sources` | Shows what supports the answer; invented filenames are ignored | An "I don't know" answer still lists two files |
| Explicit import | Startup needs no embedding request | Reimport after editing FAQs |
| Bad input returns 400, not FastAPI's 422 | The brief asks for 400 | Automatic API docs are disabled |
| Newer default models than the starter | [OpenAI lists](https://developers.openai.com/api/docs/deprecations) `gpt-3.5-turbo` as shut down on 2026-10-23 | |

**Extras.** Model calls have a timeout and retries. The log has one line per question with the time taken and the similarity scores, but not the question text, which may be personal.

## Results

Historical results from the original in-memory implementation.

| Question | Answer (shortened) | `sources` | Top score |
|---|---|---|---|
| How do I reset my password? | Use the reset link on the login page | auth, sso | 0.67 |
| I can't log in, I forgot my credentials | Use the reset link | auth, sso | 0.47 |
| How do I enable SSO? | Contact your admin | sso, auth | 0.79 |
| PTO policy and notice? | Unlimited, 15-day minimum, 2 weeks' notice except emergencies | employee, sso | 0.65 |
| Equity vested after 3 years? | 55% | employee, sso | 0.61 |
| Dress code? | I don't know based on the FAQs | employee, sso | 0.26 |
| Capital of France? | I don't know based on the FAQs | auth, employee | 0.07 |

## Scaling this up

Roughly in the order the need would appear:

1. **Evaluation set:** a file of questions with expected sources, run on every change.
2. **Similarity floor:** skip the model call when nothing scores well. The results above suggest a cut-off between 0.26 and 0.47, but that needs more data.
3. **Bounded retrieval:** fetch ranked hits in batches for larger corpora.
4. **Hybrid search and reranking:** once there are enough documents for near-misses to matter.
5. **Service concerns:** authentication, rate limits, and metrics before exposing it beyond one machine.
