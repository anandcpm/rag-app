import logging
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
        yield


app = FastAPI(title="FAQ RAG API", version="1.0.0", lifespan=lifespan, openapi_url=None)
app.middleware("http")(auth.protect)
app.get("/login")(auth.login_page)
app.post("/login")(auth.login)
app.post("/logout")(auth.logout)


@app.get("/")
def home():
    return {"status": "signed in"}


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
        return request.app.state.rag.ask(body.question, top_k=body.top_k)
    except Exception:
        # Input is already validated, so anything raised here is our fault, not
        # the caller's. Log the details; don't leak them.
        log.error("/ask failed")
        raise HTTPException(status_code=500, detail="Internal error")
