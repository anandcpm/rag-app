"""One embedded Chroma collection, updated by an offline FAQ import."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from weakref import finalize

import chromadb
from chromadb.config import Settings
from chromadb.errors import NotFoundError

from rag_service import Hit, MIN_SOURCES

NAME = "faq_chunks"
REBUILD = "Index configuration changed. Run python rag_core.py import-faqs --rebuild"


def digest(text):
    return sha256(text.encode()).hexdigest()


class FAQIndex:
    def __init__(self, path, model, chunk_size):
        self.client = chromadb.PersistentClient(
            path=str(Path(path).resolve()), settings=Settings(anonymized_telemetry=False)
        )
        # Also release clients owned by short-lived Python service instances.
        finalize(self, self.client.close)
        self.config = {"model": model, "chunk_size": chunk_size, "chunker": "faq-v1"}

    def _existing(self):
        try:
            return self.client.get_collection(NAME, embedding_function=None)
        except NotFoundError:
            return None

    def _check(self, collection):
        if any((collection.metadata or {}).get(k) != v for k, v in self.config.items()):
            raise RuntimeError(REBUILD)

    def import_faqs(self, chunks, sources, embed, rebuild=False):
        collection = self._existing()
        if collection is not None and not rebuild:
            self._check(collection)

        grouped = defaultdict(list)
        for source, chunk in zip(sources, chunks, strict=True):
            grouped[source].append(chunk)
        records = {}
        for source, pieces in grouped.items():
            doc_id = digest(source)
            version = digest("\0".join(pieces))
            for position, text in enumerate(pieces):
                key = f"{doc_id}:{version}:{position}"
                records[key] = (text, dict(source=source, document_id=doc_id,
                                           version=version, position=position))
        if not records:
            raise RuntimeError("No FAQ content found")

        old = set(collection.get(include=[])["ids"]) if collection is not None else set()
        old = {key for key in old if not key.startswith("upload:")}
        pending = [key for key in records if rebuild or key not in old]
        # Complete the paid request before changing the existing index.
        if pending:
            vectors = embed([records[key][0] for key in pending])
            dimensions = vectors.shape[1]
            if collection is not None and rebuild:
                self.client.delete_collection(NAME)
                collection = None
                old.clear()
            if collection is None:
                collection = self.client.create_collection(
                    NAME, embedding_function=None,
                    configuration={"hnsw": {"space": "cosine"}},
                    metadata={**self.config, "dimensions": dimensions},
                )
            if dimensions != collection.metadata["dimensions"]:
                raise RuntimeError(REBUILD)
            collection.upsert(ids=pending, embeddings=vectors.tolist(),
                              documents=[records[k][0] for k in pending],
                              metadatas=[records[k][1] for k in pending])
        stale = old.difference(records)
        if stale:
            collection.delete(ids=list(stale))
        return len(pending)

    def open(self):
        collection = self._existing()
        if collection is None or not collection.count():
            raise RuntimeError("No FAQ content indexed. Run python rag_core.py import-faqs")
        self._check(collection)
        return collection


class ChromaRetriever:
    def __init__(self, index: FAQIndex, embed_query):
        self.index = index
        self.collection = index.open()
        self.embed_query = embed_query

    def search(self, question: str, top_k: int) -> list[Hit]:
        vector = self.embed_query(question)
        if len(vector) != self.collection.metadata["dimensions"]:
            raise RuntimeError(REBUILD)
        # Fetch the small FAQ corpus so tied scores and source backfill are stable.
        result = self.collection.query(query_embeddings=[vector.tolist()],
                                       n_results=self.collection.count())
        rows = zip(result["distances"][0], result["metadatas"][0],
                   result["documents"][0], strict=True)
        ranked = sorted(rows, key=lambda r: (r[0], r[1]["source"], r[1]["position"]))
        hits = []
        sources = set()
        for distance, metadata, text in ranked:
            source = metadata["source"]
            if len(hits) >= top_k:
                if len(sources) >= MIN_SOURCES:
                    break
                if source in sources:
                    continue
            hits.append(Hit(text, source, 1 - distance))
            sources.add(source)
        return hits
