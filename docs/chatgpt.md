# Connect ChatGPT to rag-app

The demo exposes two read-only tools over MCP Streamable HTTP.

| Tool | Input | Result |
|---|---|---|
| `list_faq` | No arguments | Filenames from the FAQ panel, including uploads |
| `ask_faq` | `question`, optional `top_k` (1–10) | Answer and cited filenames from the same index as AMA |

## Enable the endpoint

After the code deploys, set `MCP_ORIGIN` in Railway to the exact HTTPS origin,
without a trailing slash or path. For this demo use
`https://rag-app-production-5a08a954.up.railway.app`. Redeploy and check
`GET /.well-known/oauth-protected-resource/mcp` for the resource URL.
An unauthenticated POST to `/mcp` should return 401. Remove the variable
and redeploy to disable MCP.

## Connect

In [ChatGPT Plugins](https://developers.openai.com/plugins/deploy/connect-chatgpt),
choose **Add custom MCP server** if available in your workspace. Use the public
endpoint `https://rag-app-production-5a08a954.up.railway.app/mcp` and OAuth.
The server implements dynamic registration, authorization code with S256 PKCE,
and the `faq:read` scope. It accepts ChatGPT callback URLs of the form
`https://chatgpt.com/connector/oauth/{callback_id}`.

Enter the shared password only on the rag-app approval page. ChatGPT receives
a token that can read every FAQ and uploaded document. Do not paste the password
into a conversation. Verify that the two tools appear and enable the connection.

Try “Use list_faq to show the available files” and “Use ask_faq to explain
the equity vesting schedule and cite your source.” For an upload test, add
a synthetic file in the browser, ask about it, delete it and check the list again.

## Demo limits

OAuth registrations and tokens stay in the single worker's memory. A restart
clears them, so reconnect after a redeployment. Access tokens last one hour
and refresh tokens rotate after use. Browser logout ends the web session only.
The shared limit of 30 paid requests per minute includes `ask_faq`.
