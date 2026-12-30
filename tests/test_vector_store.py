import numpy as np
import pytest

import rag_core
from vector_store import ChromaRetriever


def test_reimport_and_restart_avoid_corpus_embeddings(offline):
    assert rag_core.import_faqs() == 6
    assert rag_core.import_faqs() == 0
    offline.embed_calls.clear()
    for _ in range(2):
        index = rag_core.open_index()
        with index.client:
            assert index.open().count() == 6
            rag_core.build_service(index)
            assert offline.embed_calls == []
    service = rag_core.build_service()
    assert service.search("reset password")[0].source == "faq_auth.md"
    assert offline.embed_calls == [["reset password"]]


def test_changed_and_removed_files(offline, tmp_path, monkeypatch):
    monkeypatch.setattr(rag_core, "FAQ_DIR", str(tmp_path))
    a, b, c = (tmp_path / name for name in ("a.md", "b.md", "c.md"))
    a.write_text("Q: PTO?\nA: Today.")
    b.write_text("Q: SSO?\nA: Yes.")
    c.write_text("Q: Notice?\nA: None.")
    assert rag_core.import_faqs() == 3
    a.write_text("Q: PTO?\nA: Tomorrow.")
    b.unlink()
    assert rag_core.import_faqs() == 1
    index = rag_core.open_index()
    with index.client:
        rows = index.open().get()
        assert sorted(rows["documents"]) == ["Notice?\nNone.", "PTO?\nTomorrow."]
        assert {m["source"] for m in rows["metadatas"]} == {"a.md", "c.md"}


@pytest.mark.parametrize("setting", ["EMBED_MODEL", "CHUNK_SIZE"])
def test_incompatible_config_requires_explicit_rebuild(fake, monkeypatch, setting):
    monkeypatch.setattr(rag_core, setting, "other-model" if setting == "EMBED_MODEL" else 100)
    with pytest.raises(RuntimeError, match="--rebuild"):
        rag_core.build_service()
    with pytest.raises(RuntimeError, match="--rebuild"):
        rag_core.import_faqs()
    assert len(fake.embed_calls) == 1
    assert rag_core.import_faqs(rebuild=True) > 0
    assert rag_core.build_service().search("SSO")[0].source == "faq_sso.md"


def test_dimension_mismatch_and_failed_rebuild(fake):
    index = rag_core.open_index()
    with index.client:
        retriever = ChromaRetriever(index, lambda q: np.ones(3))
        with pytest.raises(RuntimeError, match="--rebuild"):
            retriever.search("SSO", 1)

        def fail(texts):
            raise RuntimeError("provider unavailable")

        with pytest.raises(RuntimeError, match="provider unavailable"):
            index.import_faqs(["text"], ["x.md"], fail, rebuild=True)
        assert index.open().count() == 6


def test_empty_collection(offline):
    index = rag_core.open_index()
    with index.client:
        index.client.create_collection("faq_chunks", embedding_function=None)
        with pytest.raises(RuntimeError, match="import-faqs"):
            index.open()
