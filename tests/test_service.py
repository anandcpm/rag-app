from conftest import sign_in
import json

from fastapi.testclient import TestClient

import rag_core
from api_server import app
from rag_service import Hit, RAGService


def test_service_http_and_cli_agree(fake, monkeypatch, capsys):
    question = "How do I reset my password?"
    expected = {
        "answer": "Use the reset link [faq_auth.md].",
        "sources": ["faq_auth.md", "faq_employee.md"],
    }
    assert rag_core.build_service().ask(question) == expected
    with TestClient(app) as client:
        sign_in(client)
        response = client.post("/ask", json={"question": question})
        assert response.status_code == 200
        assert response.json() == expected

    monkeypatch.setattr("builtins.input", lambda prompt: question)
    rag_core.main_cli()
    assert json.loads(capsys.readouterr().out) == expected
    assert fake.prompts == [fake.prompts[0]] * 3


def test_search_returns_ranked_chunks_without_generation(fake):
    hits = rag_core.build_service().search("reset password", top_k=1)
    assert hits[0].source == "faq_auth.md"
    assert hits[0].text and hits[0].score >= hits[1].score
    assert len({hit.source for hit in hits}) == 2
    assert not fake.prompts


def test_alternate_retriever_and_generator():
    class FixedRetriever:
        def search(self, question, top_k):
            assert (question, top_k) == ("When?", 2)
            return [Hit("Today.", "schedule.md", 1.0)]

    def generate(context, question):
        assert context == "From schedule.md:\nToday."
        assert question == "When?"
        return "Today [schedule.md]."

    service = RAGService(FixedRetriever(), generate, default_top_k=2)
    assert service.ask(" When? ") == {
        "answer": "Today [schedule.md].",
        "sources": ["schedule.md"],
    }
