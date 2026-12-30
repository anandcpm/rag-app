"""Single-worker shared login. Sessions and throttles reset on restart."""
import os
import secrets
from collections import deque
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs

from argon2 import PasswordHasher, extract_parameters, Type
from argon2.exceptions import VerificationError
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from itsdangerous import BadSignature, TimestampSigner
from starlette.concurrency import run_in_threadpool

COOKIE = "rag_session"
LOGIN = Path(__file__).with_name("templates") / "login.html"


class Auth:
    def __init__(self):
        self.password = os.getenv("APP_PASSWORD_HASH", "")
        secret = os.getenv("SESSION_SECRET", "")
        if not self.password or extract_parameters(self.password).type != Type.ID:
            raise RuntimeError("Set APP_PASSWORD_HASH to an Argon2id hash")
        if len(secret) < 32 or secret == self.password:
            raise RuntimeError("Set an independent SESSION_SECRET of at least 32 characters")
        self.signer = TimestampSigner(secret)
        self.ttl = int(os.getenv("SESSION_MAX_AGE", "86400"))
        if self.ttl < 1:
            raise RuntimeError("SESSION_MAX_AGE must be positive")
        self.secure = os.getenv("APP_ENV") != "local"
        self.sessions = {}
        self.attempts = deque()
        self.paid = deque()

    async def verify(self, password):
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            return False
        try:
            return await run_in_threadpool(PasswordHasher().verify, self.password, password)
        except VerificationError:
            return False

    def session(self, request):
        try:
            sid = self.signer.unsign(request.cookies.get(COOKIE, ""), max_age=self.ttl).decode()
        except BadSignature:
            return None
        return sid if self.sessions.get(sid, 0) > monotonic() else None

    @staticmethod
    def allowed(bucket, limit):
        now = monotonic()
        while bucket and bucket[0] <= now - 60:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


async def protect(request: Request, call_next):
    auth = request.app.state.auth
    path = request.url.path
    if path in request.app.state.mcp_paths:
        if request.method == "POST" and path != "/mcp":
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or int(length) > 72 * 1024:
                return JSONResponse({"detail": "Invalid request size"}, 413)
            if path == "/token":
                form = await request.body()
                resources = parse_qs(form.decode("utf-8", errors="replace")).get("resource")
                if resources != [request.app.state.mcp_resource]:
                    return JSONResponse({"error": "invalid_target"}, 400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
    public = {"/", "/reference", "/site.css", "/site.js", "/login", "/health"}
    if path not in public:
        request.state.sid = auth.session(request)
        if not request.state.sid:
            if path == "/demo":
                return RedirectResponse("/login", 303)
            return JSONResponse({"detail": "Sign in required"}, 401)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        # Non-simple header requires a preflight across origins. Never enable
        # credentialed cross-origin requests on this same-origin application.
        if request.headers.get("X-RAG-Request") != "1":
            return JSONResponse({"detail": "Missing request header"}, 403)
        length = request.headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > 72 * 1024 or "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "Request too large or missing fixed length."}, 413)
        if path == "/login" and not auth.allowed(auth.attempts, 10):
            return JSONResponse({"detail": "Too many login attempts"}, 429)
        if path in ("/ask", "/answer", "/documents") and not auth.allowed(auth.paid, 30):
            return JSONResponse({"detail": "Request limit reached"}, 429)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def login_page():
    return HTMLResponse(LOGIN.read_text())


async def login(request: Request):
    auth = request.app.state.auth
    try:
        password = (await request.json())["password"]
        if not await auth.verify(password):
            raise ValueError
    except (ValueError, TypeError, KeyError, VerificationError):
        raise HTTPException(401, "Invalid password") from None
    now = monotonic()
    auth.sessions = {k: v for k, v in auth.sessions.items() if v > now}
    sid = secrets.token_urlsafe(32)
    auth.sessions[sid] = now + auth.ttl
    response = JSONResponse({"status": "ok"})
    response.set_cookie(COOKIE, auth.signer.sign(sid).decode(), max_age=auth.ttl,
                        httponly=True, secure=auth.secure, samesite="strict")
    return response


async def logout(request: Request):
    request.app.state.auth.sessions.pop(request.state.sid, None)
    response = JSONResponse({"status": "ok"})
    response.delete_cookie(COOKIE)
    return response
