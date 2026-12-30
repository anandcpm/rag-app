"""Shared retrieval and answer logic, independent of HTTP and model SDKs."""
import logging
import time
from dataclasses import dataclass
from typing import Callable, Protocol

log = logging.getLogger("rag")
MIN_SOURCES = 2


@dataclass(frozen=True)
class Hit:
    text: str
    source: str
    score: float


class Retriever(Protocol):
    def search(self, question: str, top_k: int) -> list[Hit]:
        """Return ranked chunks, including extra hits for source diversity."""
        ...


def _pick_sources(answer: str, retrieved: list[str]) -> list[str]:
    cited = [name for name in retrieved if name in answer]
    others = [name for name in retrieved if name not in cited]
    return cited + others[:max(0, MIN_SOURCES - len(cited))]


@dataclass
class RAGService:
    retriever: Retriever
    generate: Callable[[str, str], str]
    default_top_k: int = 4

    def search(self, question: str, top_k: int | None = None) -> list[Hit]:
        question = (question or "").strip()
        if not question:
            raise ValueError("question is required")
        limit = top_k if top_k and top_k > 0 else self.default_top_k
        return self.retriever.search(question, limit)

    def ask(self, question: str, top_k: int | None = None) -> dict[str, object]:
        start = time.perf_counter()
        hits = self.search(question, top_k)
        context = "\n\n".join(f"From {hit.source}:\n{hit.text}" for hit in hits)
        answer = self.generate(context, question.strip())
        sources = list(dict.fromkeys(hit.source for hit in hits))
        scores = [f"{hit.source}:{hit.score:.2f}" for hit in hits]
        log.info("answered in %.1fs, hits=%s", time.perf_counter() - start, scores)
        return {"answer": answer, "sources": _pick_sources(answer, sources)}
