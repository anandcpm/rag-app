import pytest
from fastapi.testclient import TestClient

import rag_core
from api_server import app


@pytest.fixture
def api(fake):
    with TestClient(app) as client:  # "with" runs the startup hook
        yield client


def test_health(api):
    response = api.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_ask_returns_exactly_answer_and_sources(api):
    response = api.post("/ask", json={"question": "How do I reset my password?"})
    assert response.status_code == 200
    assert response.json() == {
        "answer": "Use the reset link [faq_auth.md].",
        "sources": ["faq_auth.md", "faq_employee.md"],
    }


@pytest.mark.parametrize("top_k", [1, 10])
def test_top_k_limits_are_inclusive(api, top_k):
    assert api.post("/ask", json={"question": "PTO?", "top_k": top_k}).status_code == 200


@pytest.mark.parametrize("body, field", [
    ({}, "question"),
    ({"question": ""}, "question"),
    ({"question": "   "}, "question"),
    ({"question": None}, "question"),
    ({"question": 5}, "question"),
    ({"question": "x" * 1001}, "question"),
    ({"question": "PTO?", "top_k": 0}, "top_k"),
    ({"question": "PTO?", "top_k": 11}, "top_k"),
    ({"question": "PTO?", "top_k": "4"}, "top_k"),
    ({"question": "PTO?", "top_k": True}, "top_k"),
    ({"question": "PTO?", "top_k": 2.5}, "top_k"),
    ({"question": "PTO?", "topk": 4}, "topk"),
    ([], "body"),
])
def test_bad_input_is_400_and_names_the_field(api, fake, body, field):
    response = api.post("/ask", json=body)
    assert response.status_code == 400
    assert response.json()["detail"].startswith(f"{field}: ")
    assert fake.prompts == []  # rejected before any model call


@pytest.mark.parametrize("content", ["", "{not json"])
def test_missing_or_malformed_body_is_400(api, content):
    response = api.post("/ask", content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == 400


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_internal_failure_is_500_without_details(api, monkeypatch, error):
    def fail(*args, **kwargs):
        raise error("secret detail")
    monkeypatch.setattr(app.state.rag, "generate", fail)
    response = api.post("/ask", json={"question": "PTO?"})
    assert (response.status_code, response.json()) == (500, {"detail": "Internal error"})


def test_server_does_not_start_without_faqs(fake, monkeypatch, tmp_path):
    monkeypatch.setattr(rag_core, "FAQ_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="No FAQ content"):
        with TestClient(app):
            pass


def test_question_text_is_not_logged(api, caplog):
    with caplog.at_level("INFO"):
        api.post("/ask", json={"question": "password for jane.doe"})
    assert "answered in" in caplog.text
    assert "jane" not in caplog.text
