# Railway deployment and recovery

Use a dedicated Railway service for rag-app. Local Compose remains independent.
The release is ready only after the HTTPS, redeployment and restore checks below.

## Provisioning

1. Create an empty service and attach a [persistent volume](https://docs.railway.com/volumes)
   at `/data`. Use one replica in one region. Do not enable sleep for an always-on
   instance. Expect downtime when the volume moves during deployment.
2. Configure the approved Railway usage alert and a separate OpenAI project budget.
   Alerts are notifications. Confirm any hard spending cap separately since it
   can stop the app. Limit access to trusted users with permission to send
   document contents to OpenAI.
3. Set the variables below before deploying. Store secrets in Railway, never
   in the repository or build arguments. Use a fresh password and signing secret.
4. Install the Railway CLI and Python SDK from .railway/requirements.txt.
   Link the existing production service and review `railway config plan`.
   The Python infrastructure file describes one replica and its attached
   volume. Check the region and volume before applying changes. Never
   approve unexpected detachments. Leave the start command unset.
5. Publish only the reviewed source files. This deployment uses CLI uploads,
   so pushing a commit does not update production. From the repository root:

   ```sh
   railway status
   release=$(mktemp -d)
   git archive HEAD Dockerfile .dockerignore requirements.txt requirements-dev.txt \
     start.py api_server.py auth.py documents.py rag_core.py rag_service.py \
     vector_store.py static templates 'faqs/faq_*.md' | tar -xf - -C "$release"
   railway up "$release" --path-as-root --service rag-app --environment production
   ```

   Check logs for FAQ sync and a successful health check before generating
   the Railway HTTPS domain. Keep credentials and local data out of uploads.

| Variable | Value |
|---|---|
| OPENAI_API_KEY | Key approved for this environment |
| APP_PASSWORD_HASH | Raw Argon2id hash, without surrounding quotes |
| SESSION_SECRET | Random secret of at least 32 characters |
| APP_ENV | production |
| RAILWAY_RUN_UID | 0 for a root-owned mount. The launcher transfers ownership of the mount root and drops to UID 10001 before importing or serving |
| CHROMA_PATH | /data/chroma (image default) |
| UPLOAD_PATH | /data/uploads (image default) |

Railway supplies PORT, RAILWAY_PROJECT_ID and RAILWAY_VOLUME_MOUNT_PATH.
Do not set these manually. Generate secrets locally using the commands in the
[README](../README.md#quick-start). The shared password belongs in a password
manager. Rotate it by replacing the hash and SESSION_SECRET together, then
redeploy. Existing sessions are invalidated on restart. To rotate the API key,
deploy the replacement, verify an answer and revoke the old key if it is dedicated
to this service.

## Startup and smoke test

The [volume](https://docs.railway.com/volumes/reference) is available at runtime.
The launcher syncs only top-level FAQ Markdown before starting one Uvicorn worker.
It embeds new or changed chunks and leaves uploads alone. A model or chunking
mismatch stops startup. Never rebuild automatically against production data.

1. Verify HTTPS and GET /health. Expect HTTP 401 from /documents without a cookie.
2. Sign in. Verify the cookie is Secure and HttpOnly. Upload a synthetic .txt
   under 64 KiB with a unique fact. Ask about it and check its numbered citation.
3. Sign out and verify access is denied. Redeploy the same commit. Expect zero
   changed FAQ chunks. Sign in again and verify the uploaded answer and citation.
4. Complete a restore drill before deleting the synthetic upload. Remove only
   that test file and verify it is absent from the list after refreshing.

## Backup, restore and rollback

The Hobby workspace rejected both manual and scheduled native backups.
Keep original documents separately. Re-uploading them to a fresh instance
reconstructs the library at the cost of embedding requests. It does not
restore the original document IDs. No automatic off-platform backup runs.

On a supported plan, enable daily [volume backups](https://docs.railway.com/volumes/backups) and
take a manual backup before changing storage formats or embedding models.
Pause writes during backup. Record the timestamp, deployed commit and model settings.
Keep the entire volume together, including uploads and Chroma.

Restore to a new, isolated service with no public domain. Match the original
commit, volume mount and model settings. Use separate login credentials. Check
the upload count and a known citation over a private connection before considering
a production restore. Avoid writing to the production volume during this drill.

For code-only rollback, redeploy the last verified commit with compatible settings.
If data changed incompatibly, first take a backup of the current volume, then
recover the matching snapshot in isolation and verify it before switching traffic.
Retain the previous volume until the recovery is accepted.
