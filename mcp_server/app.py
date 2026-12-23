"""
mcp_server/app.py
-----------------
The web entry point (an ASGI app). Vercel loads ``app`` from here; locally:

    uvicorn mcp_server.app:app --port 8765

Routes:
    POST /mcp/<token>   the MCP endpoint (Claude and ChatGPT both speak
                        "streamable HTTP" to it)
    GET  /              "ok", for a quick is-it-up check
    anything else       404

Stateless on purpose: every request gets a fresh MCP session manager that
lives only as long as that request. A serverless function can't hold a
session open between calls, and none of these tools needs one: each call
reads the household's data from Supabase and writes it back.
"""

import os
import sys

# The tools import the app's own modules (mealplan/, supabase_kv.py…) from
# the repo root.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from mcp.server.streamable_http_manager import StreamableHTTPSessionManager  # noqa: E402

from mcp_server.auth import resolve_user  # noqa: E402
from mcp_server.server import build_server  # noqa: E402

_mcp = build_server()


async def _text(send, status: int, body: str, headers: list | None = None) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain; charset=utf-8"), *(headers or [])]})
    await send({"type": "http.response.body", "body": body.encode()})


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        # Nothing to start up or shut down; acknowledge so hosts that send
        # lifespan events don't wait on us.
        while True:
            msg = await receive()
            if msg["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif msg["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    if scope["type"] != "http":
        return

    path = scope.get("path", "")
    if path in ("", "/"):
        return await _text(send, 200, "ok")
    parts = path.strip("/").split("/")
    if len(parts) != 2 or parts[0] != "mcp":
        return await _text(send, 404, "Not found")
    user = resolve_user(parts[1])
    if not user:
        # Same answer as a missing page, so a wrong link learns nothing.
        return await _text(send, 404, "Not found")
    if scope.get("method") != "POST":
        # GET would open a server→client event stream this server never uses
        # (and hold a serverless function open); the MCP spec allows 405.
        return await _text(send, 405, "Method not allowed", [(b"allow", b"POST")])

    scope = dict(scope)
    scope["path"] = "/mcp"
    scope["raw_path"] = b"/mcp"
    scope["smartcart_user"] = user

    manager = StreamableHTTPSessionManager(
        app=_mcp._mcp_server,
        json_response=True,
        stateless=True,
        security_settings=_mcp.settings.transport_security,
    )
    async with manager.run():
        await manager.handle_request(scope, receive, send)
