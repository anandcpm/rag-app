FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 CHROMA_PATH=/data/chroma UPLOAD_PATH=/data/uploads
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 rag && mkdir /data && chown rag:rag /data
COPY faq_mcp.py start.py api_server.py auth.py documents.py rag_core.py rag_service.py vector_store.py ./
COPY faqs/*.md faqs/
COPY templates/ templates/
COPY static/ static/
COPY docs/index.html docs/reference.html docs/site.css docs/site.js docs/

FROM base AS test
COPY requirements-dev.txt conftest.py ./
COPY tests/ tests/
RUN pip install --no-cache-dir -r requirements-dev.txt
USER rag
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS app
USER rag
HEALTHCHECK --interval=10s --timeout=4s --start-period=30s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT','8000') + '/health', timeout=3)"
CMD ["python", "start.py"]
