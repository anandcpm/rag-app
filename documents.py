"""Filesystem commits for uploads. Only *.json records are ready."""
import json
import os
import re
from pathlib import Path
from threading import RLock
from uuid import uuid4

from fastapi import HTTPException

import rag_core
from vector_store import digest

MAX_BYTES = 64 * 1024


class Library:
    def __init__(self, collection):
        self.collection = collection
        self.lock = RLock()
        self.root = Path(os.getenv("UPLOAD_PATH", str(Path(rag_core.CHROMA_PATH).parent / "uploads")))
        self.root.mkdir(parents=True, exist_ok=True)
        self.files = {}
        self.seeds = {}
        indexed = {}
        rows = collection.get(include=["metadatas"])
        for key, meta in zip(rows["ids"], rows["metadatas"]):
            uid = meta["document_id"]
            if key.startswith("upload:"):
                indexed.setdefault(uid, []).append(key)
            else:
                self.seeds[uid] = meta["source"]
        # A staged upload or a deletion interrupted before cleanup has no
        # committed file. Drop any corresponding vectors before serving reads.
        for path in self.root.glob("*.json"):
            if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            uid = path.stem
            if uid not in indexed:
                self._index(uid, record)
            self.files[uid] = record
        for uid in indexed.keys() - self.files.keys():
            collection.delete(ids=indexed[uid])
        for path in self.root.glob("*.pending"):
            if re.fullmatch(r"[0-9a-f]{32}", path.stem):
                path.unlink()

    def list(self):
        with self.lock:
            return [dict(id=k, name=v, imported=True) for k, v in self.seeds.items()] + [
                dict(id=k, name=v["name"], imported=False) for k, v in self.files.items()
            ]

    def _index(self, uid, record):
        chunks = rag_core._chunk_text(record["text"])
        vectors = rag_core._embed_texts(chunks)
        self.collection.upsert(
            ids=[f"upload:{uid}:{i}" for i in range(len(chunks))],
            documents=chunks, embeddings=vectors.tolist(),
            metadatas=[dict(source=record["name"], document_id=uid, position=i,
                            version=record["version"]) for i in range(len(chunks))],
        )

    def add(self, name, data):
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "Files must be 64 KiB or smaller.")
        if (not name or len(name) > 150 or not name.isprintable()
                or "/" in name or "\\" in name or Path(name).suffix.lower() not in {".md", ".txt"}):
            raise HTTPException(400, "Choose a Markdown or text file with a simple filename.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(400, "Use UTF-8 text.") from None
        if not text.strip() or "\x00" in text:
            raise HTTPException(400, "Use non-empty text.")
        record = dict(name=name, text=text, version=digest(text))
        with self.lock:
            if any(d["name"].casefold() == name.casefold() for d in self.list()) or any(
                d["version"] == record["version"] for d in self.files.values()
            ):
                raise HTTPException(409, "This filename or content is already in the library.")
            uid = uuid4().hex
            pending = self.root / f"{uid}.pending"
            try:
                pending.write_text(json.dumps(record), encoding="utf-8")
                self._index(uid, record)
                pending.replace(self.root / f"{uid}.json")
            except Exception:
                pending.unlink(missing_ok=True)
                self.collection.delete(where={"document_id": uid})
                raise HTTPException(503, "Indexing failed. Please retry.") from None
            self.files[uid] = record
            return dict(id=uid, name=name, imported=False)

    def delete(self, uid):
        with self.lock:
            if uid not in self.files:
                raise HTTPException(404, "Upload not found.")
            ready = self.root / f"{uid}.json"
            pending = ready.with_suffix(".pending")
            ready.replace(pending)
            try:
                self.collection.delete(where={"document_id": uid})
            except Exception:
                pending.replace(ready)
                raise HTTPException(503, "Deletion failed. Please retry.") from None
            del self.files[uid]
            pending.unlink()
