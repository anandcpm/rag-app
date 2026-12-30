import pytest
from fastapi.testclient import TestClient

from api_server import app
from auth import COOKIE
from conftest import sign_in


@pytest.mark.parametrize("key", ["APP_PASSWORD_HASH", "SESSION_SECRET"])
def test_missing_secret(fake, monkeypatch, key):
    monkeypatch.delenv(key)
    with pytest.raises(RuntimeError, match=key), TestClient(app):
        pass


def test_access_and_logout(fake):
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200
        assert c.get("/demo").url.path == "/login"
        assert c.post("/ask").status_code == 401
        assert c.post("/login", json={"password": "test"}).status_code == 403
        sign_in(c)
        assert c.get("/docs").status_code == 404
        token = c.cookies[COOKIE]
        assert c.post("/logout", headers={"X-RAG-Request": ""}).status_code == 403
        assert c.post("/logout").is_success
        assert COOKIE not in c.cookies
        c.cookies.set(COOKIE, token)
        assert c.post("/ask").status_code == 401


def test_expired_and_forged(fake):
    with TestClient(app) as c:
        sign_in(c)
        token = c.cookies[COOKIE]
        c.cookies.clear()
        c.cookies.set(COOKIE, token + "x")
        assert c.post("/ask").status_code == 401
        c.cookies.set(COOKIE, token)
        sid = next(iter(app.state.auth.sessions))
        app.state.auth.sessions[sid] = 0
        assert c.post("/ask").status_code == 401


def test_limits(fake):
    with TestClient(app) as c:
        sign_in(c)
        for _ in range(9):
            assert c.post("/login", json={"password": "wrong"}).status_code == 401
        assert c.post("/login", json={}).status_code == 429
        for _ in range(30):
            assert c.post("/ask", json={}).status_code == 400
        assert c.post("/ask", json={}).status_code == 429


def test_public_site_and_protected_demo(fake):
    with TestClient(app, follow_redirects=False) as c:
        for path in ("/", "/reference", "/site.css", "/site.js"):
            assert c.get(path).status_code == 200
        assert 'href="/demo"' in c.get("/").text
        assert c.get("/demo").headers["location"] == "/login"
        assert c.get("/documents").status_code == 401
        assert c.get("/static/htmx.min.js").status_code == 401
        sign_in(c)
        assert "AMA" in c.get("/demo").text
