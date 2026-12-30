import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

import api_server
from faq_mcp import create_mcp


def test_chatgpt_flow(fake, monkeypatch):
    origin = "https://demo.example"
    app = api_server.app
    monkeypatch.setattr(app.router, "routes", list(app.router.routes))
    monkeypatch.setattr(app, "state", type(app.state)())
    server = create_mcp(app, origin)
    monkeypatch.setattr(api_server, "mcp", server)
    with TestClient(app, base_url=origin, follow_redirects=False) as c:
        headers = {"accept": "application/json, text/event-stream"}
        assert c.post("/mcp", headers=headers, json={}).status_code == 401
        assert c.get("/.well-known/oauth-protected-resource/mcp").json()["resource"] == origin + "/mcp"
        assert c.post("/register", json={"redirect_uris": ["https://example.org/callback"]}).status_code == 400
        callback = "https://chatgpt.com/connector/oauth/test"
        client = c.post("/register", json={"redirect_uris": [callback],
                                            "token_endpoint_auth_method": "client_secret_post"}).json()
        verifier = "a" * 64
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        auth = c.get("/authorize", params=dict(client_id=client["client_id"], response_type="code",
                     redirect_uri=callback, code_challenge=challenge, code_challenge_method="S256",
                     state="test", resource=origin + "/mcp", scope="faq:read"))
        target = auth.headers["location"]
        assert c.get(target).status_code == 200
        assert c.post(target, data={"password": "test"}).status_code == 403
        approval = c.post(target, data={"password": "test"}, headers={"origin": origin})
        args = parse_qs(urlsplit(approval.headers["location"]).query)
        assert args["state"] == ["test"]
        data = dict(client_id=client["client_id"], client_secret=client["client_secret"],
                    grant_type="authorization_code", code=args["code"][0], redirect_uri=callback,
                    code_verifier=verifier, resource=origin + "/mcp")
        assert c.post("/token", data={**data, "resource": "https://wrong.example/mcp"}).status_code == 400
        assert c.post("/token", data={**data, "code_verifier": "b"*64}).status_code == 400
        token = c.post("/token", data=data).json()
        assert c.post("/token", data=data).status_code == 400
        headers["authorization"] = "Bearer " + token["access_token"]

        def rpc(method, **params):
            response = c.post("/mcp", headers=headers,
                              json=dict(jsonrpc="2.0", id=1, method=method, params=params))
            assert response.status_code == 200, response.text
            return response.json()["result"]

        assert rpc("initialize", protocolVersion="2025-06-18", capabilities={},
                   clientInfo={"name": "test", "version": "1"})["serverInfo"]["name"] == "rag-app"
        tools = rpc("tools/list")["tools"]
        assert {t["name"] for t in tools} == {"ask_faq", "list_faq"}
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        app.state.library.add("new.txt", b"March")
        assert "new.txt" in str(rpc("tools/call", name="list_faq", arguments={}))
        fake.answer = "March [new.txt]."
        result = rpc("tools/call", name="ask_faq", arguments={"question": "March"})
        assert result["structuredContent"]["sources"] == ["new.txt"]
        assert "new.txt" in fake.prompts[-1]
        assert c.get("/documents", headers=headers).status_code == 401
        assert rpc("tools/call", name="ask_faq", arguments={"question": " "})["isError"]
        app.state.library.delete(app.state.library.list()[-1]["id"])
        assert "new.txt" not in str(rpc("tools/call", name="list_faq", arguments={}))
        assert c.post("/documents", headers=headers).status_code == 401
        assert c.post("/revoke", data=dict(client_id=client["client_id"],
                      client_secret=client["client_secret"], token=token["access_token"])).is_success
        assert c.post("/mcp", headers=headers, json={}).status_code == 401
