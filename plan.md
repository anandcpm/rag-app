# rag-app implementation plan

Build one password-protected web app for asking questions about a shared collection of Markdown and text files. Anyone with the password can read, upload and delete documents and use the shared OpenAI budget. Share access only with trusted people.

The starting point is the [local rag-api implementation](docs/rag-api-plan.md). Its existing tag v1.0.0 belongs to that history. Phases 1–4 are implemented. Phases 5–6 are planned. Keep the app on loopback until the access controls pass their tests.

Use one pull request per phase. Keep the offline test suite green with mocked OpenAI calls and temporary storage. Update the README and configuration examples as behavior changes.

## 1. Extract a shared Python service

- Move orchestration from rag_core.py into a RAGService with search and ask methods. Keep HTTP, HTML and authentication outside the service.
- Reuse FAQ parsing, chunking, embeddings, generation and source selection. Introduce a retrieval interface with the existing NumPy implementation first.
- Keep GET /health and POST /ask, including question validation, top_k bounds and the answer/sources response. Preserve the CLI and existing Postman examples.

**Done when** the existing pytest suite passes and service and HTTP tests return the same answer and citations for a fixed fixture.

## 2. Persist the shared index

- Use Chroma PersistentClient at CHROMA_PATH. Store one collection with cosine distance and explicit OpenAI embeddings for both documents and queries.
- Give each chunk a deterministic ID based on document ID, content version and chunk position. Store source name, document ID and position as metadata.
- Replace startup embedding with an explicit FAQ import. Record embedding model, dimensions and chunking configuration. Require a deliberate rebuild from source files if these change.

**Done when** importing twice creates no duplicates, a restart makes no embedding calls, and a known question retrieves the expected source. Test an empty collection and incompatible index settings.

## 3. Protect access with one password

- Add GET and POST /login and POST /logout. Verify APP_PASSWORD_HASH with Argon2id. Use a separate SESSION_SECRET and signed, expiring HttpOnly cookies with SameSite and Secure in production.
- Protect the UI, POST /ask and all document routes by default. Keep only login, required static assets and a minimal health response public. Disable public API docs in production.
- Apply CSRF protection to state changes, throttle login and paid requests, and keep credentials and document text out of logs. Update Postman to use an authenticated session.

**Done when** missing secrets prevent startup, invalid or expired sessions cannot access data, logout clears the session, and tests cover throttling and forged requests.

## 4. Manage documents and answer questions in the browser

- Serve a single HTML page with FastAPI templates and HTMX. Show the shared document list, upload and delete controls, question field, answer and cited filenames.
- Add GET and POST /documents and DELETE /documents/{id}. Accept bounded UTF-8 .md and .txt uploads. Use server-generated storage paths under UPLOAD_PATH and escape displayed text.
- Serialize writes. Stage uploads, index chunks, then mark the document ready. Clean up failed writes and reconcile incomplete operations on restart. Confirm deletion and remove both file and vectors.
- Treat retrieved text as untrusted content. Show a clear no-answer state when evidence is missing.

**Done when** two signed-in browsers see the same files, an uploaded fact produces a citation, and deletion removes it from retrieval after restart. Test malformed uploads, duplicate files and provider failures.

## 5. Deploy the web MVP to Railway

Deployed via Railway CLI. Live HTTPS, login, upload, citations, logout and redeployment persistence verified. Isolated Docker restore passed. Production backup and restore remain pending because Hobby rejected native backups. See the [runbook](docs/railway.md).

- Build a Docker image and run one Uvicorn worker on 0.0.0.0 using Railway's PORT. Use one replica for the embedded Chroma writer.
- Mount a persistent volume at /data. Set CHROMA_PATH=/data/chroma and UPLOAD_PATH=/data/uploads. Keep local development paths separate and out of Git.
- Configure HTTPS, health checks, secrets, upload limits and spending alerts. Document password and session-secret rotation, volume backups, restore and rollback. Keep document data out of the image.
- Smoke-test login, upload, ask, citation, logout and unauthorized access. Redeploy and verify the uploaded document is searchable without re-indexing. Restore a backup into an isolated environment.

**Release gate** is a working HTTPS app with verified persistence and recovery. MCP is outside this release.

## 6. Later — add read-only MCP access

After the web MVP is stable, identify target clients and choose a compatible remote authentication flow. Keep /mcp disabled until access controls are tested. Never give clients the shared browser password.

Expose search_documents and list_documents through the same service. Add ask_question only if clients need server-generated answers. Keep writes in the web UI. Run the adapter in the existing process or call the service over an authenticated API to avoid another embedded database writer.

**Done when** an authorized client can retrieve a document uploaded through the browser, deleted content disappears, unauthorized requests fail and no write tools are exposed.
