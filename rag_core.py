import os
import re
import json
import logging
import textwrap
from functools import lru_cache
from typing import Dict, List, Tuple
from pathlib import Path

import numpy as np
from openai import OpenAI

from rag_service import Hit, MIN_SOURCES, RAGService

# --- Config ---
FAQ_DIR = os.getenv("FAQ_DIR", str(Path(__file__).parent / "faqs"))
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-6-luna")
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "200"))
TOP_K_DEFAULT = int(os.getenv("TOP_K_DEFAULT", "4"))
OPENAI_TIMEOUT = float(os.getenv("OPENAI_TIMEOUT", "20"))  # seconds per attempt
OPENAI_MAX_RETRIES = int(os.getenv("OPENAI_MAX_RETRIES", "2"))  # the SDK backs off between attempts

log = logging.getLogger("rag")

# Initialize the OpenAI client (fail fast if key missing)
_API_KEY = os.getenv("OPENAI_API_KEY")
if not _API_KEY:
    raise RuntimeError("OPENAI_API_KEY is not set")
client = OpenAI(api_key=_API_KEY, timeout=OPENAI_TIMEOUT, max_retries=OPENAI_MAX_RETRIES)

# ---------------- Core utilities ----------------
def _chunk_text(text: str, size: int = CHUNK_SIZE) -> List[str]:
    """Split text into chunks of at most `size` characters.

    Packs whole sentences together. Only a sentence longer than `size` is
    split further, between words where possible.
    """
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    # textwrap also collapses whitespace, and hard-cuts a word longer than `size`.
    pieces = [p for s in sentences for p in textwrap.wrap(s, size, break_on_hyphens=False)]

    chunks: List[str] = []
    for piece in pieces:
        if chunks and len(chunks[-1]) + 1 + len(piece) <= size:
            chunks[-1] += " " + piece
        else:
            chunks.append(piece)
    return chunks

def _split_entries(markdown: str) -> Tuple[str, List[Tuple[str, str]]]:
    """Parse an FAQ file into (title, [(question, answer), ...]).

    Handles both styles in the corpus: a "## Question" heading followed by a
    paragraph, and "Q: ..." / "A: ..." lines.
    """
    title = ""
    entries: List[Tuple[str, List[str]]] = []
    for line in markdown.splitlines():
        line = line.strip()
        if not title and not entries and line.startswith("# "):
            title = line[2:].strip()
        elif m := re.match(r"(?:#{1,6}\s+|Q:\s*)(.+)", line):
            entries.append((m.group(1), []))
        elif line:
            if not entries:
                entries.append(("", []))  # text before the first question
            entries[-1][1].append(re.sub(r"^A:\s*", "", line))
    return title, [(question, " ".join(answer)) for question, answer in entries]

def _load_and_chunk_faqs(faq_dir: str) -> Tuple[List[str], List[str]]:
    """Load *.md files and return (chunks, matching_source_filenames).

    Every chunk starts with its document title and question, so the second half
    of a long answer can still be matched to what was asked. CHUNK_SIZE limits
    the answer text; the header comes on top of it.
    """
    chunks: List[str] = []
    sources: List[str] = []
    for path in sorted(Path(faq_dir).glob("*.md")):  # sorted: same order every run
        title, entries = _split_entries(path.read_text(encoding="utf-8"))
        for question, answer in entries:
            header = " | ".join(part for part in (title, question) if part)
            for piece in _chunk_text(answer):
                chunks.append(f"{header}\n{piece}".strip())
                sources.append(path.name)
    return chunks, sources

def _embed_texts(texts: List[str]) -> np.ndarray:
    """Embed texts in one request; return a (N, d) float32 array of unit-length rows."""
    resp = client.embeddings.create(model=EMBED_MODEL, input=texts)
    vecs = np.array([item.embedding for item in resp.data], dtype=np.float32)
    return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)

def _embed_query(q: str) -> np.ndarray:
    """Embed the query; return a (d,) float32 unit vector."""
    return _embed_texts([q])[0]

class NumPyRetriever:
    """In-memory FAQ index. Document and query vectors have unit length."""

    def __init__(self, chunks: List[str], sources: List[str]):
        self.chunks = chunks
        self.sources = sources
        self.embeddings = _embed_texts(chunks)

    def search(self, question: str, top_k: int) -> List[Hit]:
        scores = self.embeddings @ _embed_query(question)
        ranked = np.argsort(-scores, kind="stable").tolist()
        picked = ranked[:top_k]
        # Backfill distinct sources without displacing a higher-ranked chunk.
        files = {self.sources[i] for i in picked}
        for i in ranked[top_k:]:
            if len(files) >= MIN_SOURCES:
                break
            if self.sources[i] not in files:
                picked.append(i)
                files.add(self.sources[i])
        return [Hit(self.chunks[i], self.sources[i], float(scores[i])) for i in picked]


SYSTEM_PROMPT = """Answer the question using only the FAQ excerpts in the context.
- Cite the file each fact comes from in square brackets, e.g. [faq_example.md].
- Cite every excerpt you use, and none that you do not use.
- If the excerpts do not contain the answer, say "I don't know based on the FAQs." and cite nothing.
- Answer in one to three sentences."""

def _generate_answer(context: str, question: str) -> str:
    """Ask the chat model to answer from the context only, citing filenames."""
    # No temperature: reasoning models such as the default one do not take it.
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {question}"},
        ],
    )
    answer = (resp.choices[0].message.content or "").strip()
    if not answer:
        raise RuntimeError("The chat model returned an empty answer")
    return answer


def build_service() -> RAGService:
    """Build once at API startup or on first use by the CLI."""
    chunks, sources = _load_and_chunk_faqs(FAQ_DIR)
    if not chunks:
        raise RuntimeError(f"No FAQ content found in {FAQ_DIR}")
    retriever = NumPyRetriever(chunks, sources)
    log.info("indexed %d chunks from %d files", len(chunks), len(set(sources)))
    return RAGService(retriever, _generate_answer, TOP_K_DEFAULT)


@lru_cache(maxsize=1)
def _default_service() -> RAGService:
    return build_service()


def ask_faq_core(question: str, top_k: int = TOP_K_DEFAULT) -> Dict[str, object]:
    """Compatibility entry point for existing Python callers and the CLI."""
    if not (question or "").strip():
        raise ValueError("question is required")
    return _default_service().ask(question, top_k)


# ---------------- Optional CLI runner ----------------
def main_cli():
    q = input("Enter your question: ")
    print(json.dumps(ask_faq_core(q), indent=2))

if __name__ == "__main__":
    main_cli()
