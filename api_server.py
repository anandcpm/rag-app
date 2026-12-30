import logging
import os
import re
from pathlib import Path
from fastapi import Form, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from documents import Library
from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import auth
import rag_core

# Libraries log at WARNING, the RAG core at INFO: one line per question, not per HTTP call.
logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("rag").setLevel(logging.INFO)
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.auth = auth.Auth()
    # Refuse to serve an absent or incompatible index.
    index = rag_core.open_index()
    with index.client:
        application.state.rag = rag_core.build_service(index)
        application.state.library = Library(application.state.rag.retriever.collection)
        if mcp:
            async with mcp.session_manager.run():
                yield
        else:
            yield


app = FastAPI(title="FAQ RAG API", version="1.0.0", lifespan=lifespan, openapi_url=None)
app.middleware("http")(auth.protect)
app.state.mcp_paths = set()
mcp = None

app.get("/login")(auth.login_page)
app.post("/login")(auth.login)
app.post("/logout")(auth.logout)


BASE = Path(__file__).parent
templates = Jinja2Templates(directory=BASE / "templates")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
def overview():
    return FileResponse(BASE / "docs/index.html")


@app.get("/reference")
def reference():
    return FileResponse(BASE / "docs/reference.html")


@app.get("/site.css")
def site_css():
    return FileResponse(BASE / "docs/site.css")


@app.get("/site.js")
def site_js():
    return FileResponse(BASE / "docs/site.js")


@app.get("/demo")
def home(request: Request):
    return templates.TemplateResponse(request, "index.html",
                                      {"documents": app.state.library.list()})


def document_response(request, data):
    if request.headers.get("HX-Request") == "true":
        return templates.TemplateResponse(request, "documents.html",
                                          {"documents": app.state.library.list()})
    return data


@app.get("/documents")
def documents(request: Request):
    return document_response(request, app.state.library.list())


@app.post("/documents", status_code=201)
def upload(request: Request, file: UploadFile):
    return document_response(request, app.state.library.add(file.filename, file.file.read()))


@app.delete("/documents/{uid}")
def delete(request: Request, uid: str):
    app.state.library.delete(uid)
    return document_response(request, {"status": "deleted"})


class AskBody(BaseModel):
    # Unknown fields are rejected, so a typo like "topk" is not silently ignored.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(rag_core.TOP_K_DEFAULT, ge=1, le=10, strict=True)


class AskResponse(BaseModel):
    answer: str
    sources: List[str]


@app.exception_handler(RequestValidationError)
async def bad_input(_: Request, exc: RequestValidationError):
    """Return 400 with a readable message, instead of FastAPI's default 422."""
    problems = []
    for err in exc.errors():
        if err["type"] == "json_invalid":
            problems.append("body is not valid JSON")
        else:
            field = ".".join(str(part) for part in err["loc"][1:]) or "body"
            problems.append(f"{field}: {err['msg']}")
    return JSONResponse(status_code=400, content={"detail": "; ".join(problems)})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskBody, request: Request):
    try:
        with request.app.state.library.lock:
            return request.app.state.rag.ask(body.question, top_k=body.top_k)
    except Exception:
        # Input is already validated, so anything raised here is our fault, not
        # the caller's. Log the details; don't leak them.
        log.error("/ask failed")
        raise HTTPException(status_code=500, detail="Internal error")


def numbered_answer(text: str, sources: List[str]):
    """Split trusted citation markers from plain text for escaped HTML rendering."""
    if not sources:
        return [text], []
    markers = {f"[{name}]": name for name in sources}
    pattern = re.compile("|".join(re.escape(marker) for marker in markers))
    numbers = {}
    parts = []
    start = 0
    for match in pattern.finditer(text):
        name = markers[match.group()]
        parts.append(text[start:match.start()])
        parts.append(numbers.setdefault(name, len(numbers) + 1))
        start = match.end()
    parts.append(text[start:])
    return parts, list(numbers)


@app.post("/answer")
def answer(request: Request, question: str = Form(min_length=1, max_length=1000)):
    if not question.strip():
        raise HTTPException(400, "Enter a question.")
    result = ask(AskBody(question=question), request)
    parts, cited = numbered_answer(result["answer"], result["sources"])
    return templates.TemplateResponse(request, "answer.html",
                                      {"question": question, "parts": parts, "cited": cited})


if origin := os.getenv("MCP_ORIGIN"):
    from faq_mcp import create_mcp

    mcp = create_mcp(app, origin)
