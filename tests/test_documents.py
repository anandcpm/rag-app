from fastapi.testclient import TestClient
import pytest

import rag_core
from api_server import app
from conftest import sign_in


def upload(c, name="guide.txt", text=b"March March March"):
    return c.post("/documents", files={"file": (name, text)})


def test_shared_upload_ask_delete_restart(fake):
    with TestClient(app) as first:
        second = TestClient(app)  # Independent cookie jar, same running application.
        sign_in(first)
        sign_in(second)
        assert first.get("/demo").status_code == 200
        assert first.get("/static/htmx.min.js").is_success
        response = upload(first)
        assert response.status_code == 201
        doc = response.json()
        assert doc in second.get("/documents").json()
        assert upload(first).status_code == 409
        assert upload(first, "copy.txt").status_code == 409
        fake.answer = "March [guide.txt] <script>alert()</script>"
        r = second.post("/answer", data={"question": "March"})
        assert "guide.txt" in fake.prompts[-1] and "<li>guide.txt</li>" in r.text
        assert "<script>" not in r.text
        assert "[guide.txt]" not in r.text
        assert '<sup title="guide.txt">1</sup>' in r.text
        assert "<ol><li>guide.txt</li></ol>" in r.text
        second.close()
    assert rag_core.import_faqs() == 0
    with TestClient(app) as c:
        sign_in(c)
        assert doc in c.get("/documents").json()
        assert c.delete("/documents/" + doc["id"]).is_success
        assert not list(app.state.library.root.iterdir())
    with TestClient(app) as c:
        sign_in(c)
        assert doc not in c.get("/documents").json()
        fake.answer = "I don't know based on the FAQs."
        assert "couldn" in c.post("/answer", data={"question": "March"}).text
        assert "guide.txt" not in fake.prompts[-1]
        assert app.state.library.collection.count() == 6


@pytest.mark.parametrize("name,text,status", [
    ("bad.md", b"\xff", 400), ("bad.exe", b"x", 400),
    ("../bad.txt", b"x", 400), ("x.txt", b" ", 400),
    ("x.txt", b"x"*65537, 413), ("x.txt", b"x"*80000, 413),
])
def test_invalid_upload(fake, name, text, status):
    with TestClient(app) as c:
        sign_in(c)
        assert upload(c, name, text).status_code == status
        assert len(fake.embed_calls) == 1


def test_provider_failure_and_recovery(fake, monkeypatch):
    with TestClient(app) as c:
        assert c.get("/documents").status_code == 401
        assert upload(c).status_code == 401
        sign_in(c)
        library = app.state.library
        with monkeypatch.context() as m:
            def fail(*args):
                raise RuntimeError("sensitive provider details")
            m.setattr(rag_core, "_embed_texts", fail)
            response = upload(c)
            assert response.status_code == 503 and "sensitive" not in response.text
            assert not list(library.root.iterdir())
        doc = upload(c).json()
        path = library.root / (doc["id"] + ".json")
        path.rename(path.with_suffix(".pending"))
    with TestClient(app):
        assert app.state.library.collection.count() == 6
        assert not list(library.root.iterdir())


def test_htmx_fragment_and_rebuild(fake):
    with TestClient(app) as c:
        sign_in(c)
        c.headers["HX-Request"] = "true"
        r = upload(c, "<b>.md")
        assert "&lt;b&gt;.md" in r.text
    rag_core.import_faqs(rebuild=True)
    with TestClient(app) as c:
        sign_in(c)
        assert app.state.library.collection.count() == 7
        assert "&lt;b&gt;.md" in c.get("/demo").text



def test_numbered_answer_uses_first_appearance_and_reuses_numbers():
    from api_server import numbered_answer

    parts, names = numbered_answer(
        "A [b.txt] [a.md]. B [b.txt].",
        ["a.md", "b.txt", "uncited.md"],
    )
    assert parts == ["A ", 1, " ", 2, ". B ", 1, "."]
    assert names == ["b.txt", "a.md"]
