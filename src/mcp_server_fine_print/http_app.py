"""
Hosted Fine Print MCP server (Streamable HTTP).

People add https://<host>/mcp as a custom connector in Claude, ChatGPT or
Cursor, with no install. Same free tools as the stdio server.

Stateless and JSON-only, so every request stands alone and Cloud Run can
scale to zero or to several instances without session stickiness.

Run locally:  python -m mcp_server_fine_print.http_app   (then POST to http://localhost:8080/mcp)
"""

import contextlib
import os

import uvicorn
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

from . import server as srv

# Hosted: pass each caller's IP to the free API for per-caller rate limits.
srv.HOSTED = True

DOCS_URL = "https://fineprintanalytics.com/mcp"

session_manager = StreamableHTTPSessionManager(
    app=srv.server,
    stateless=True,
    json_response=True,
)


class MCPEndpoint:
    """Raw ASGI app for /mcp (a class, so Starlette routes /mcp without a /mcp/ redirect)."""

    async def __call__(self, scope, receive, send):
        # Directories link to this address. MCP apps always ask for text/event-stream when they GET it;
        # without that the server can only answer with an error, so send people and search engines to the docs page.
        if scope["method"] in ("GET", "HEAD") and "text/event-stream" not in Headers(scope=scope).get("accept", ""):
            await RedirectResponse(DOCS_URL, status_code=301, headers={"Vary": "Accept"})(scope, receive, send)
            return
        await session_manager.handle_request(scope, receive, send)


async def info(request: Request) -> JSONResponse:
    return JSONResponse({
        "name": "Fine Print Analytics MCP server",
        "version": srv.VERSION,
        "mcp_endpoint": "/mcp",
        "tools": [t["name"] for t in srv.FREE_TOOLS],
        "docs": DOCS_URL,
    })


async def glama(request: Request) -> JSONResponse:
    """Lets Glama verify who maintains this hosted connector (claims the listing).
    The email comes from GLAMA_MAINTAINER_EMAIL so it isn't hardcoded in the repo."""
    email = os.environ.get("GLAMA_MAINTAINER_EMAIL", "")
    if not email:
        return JSONResponse({"error": "not configured"}, status_code=404)
    return JSONResponse({
        "$schema": "https://glama.ai/mcp/schemas/connector.json",
        "maintainers": [{"email": email}],
    })


async def favicon(request: Request) -> RedirectResponse:
    """Apps look for an icon at /favicon.ico on this host; send them to the site's current one."""
    return RedirectResponse("https://fineprintanalytics.com/favicon.ico", status_code=301)


@contextlib.asynccontextmanager
async def lifespan(app):
    async with session_manager.run():
        yield


app = Starlette(
    routes=[
        Route("/", endpoint=info),
        Route("/favicon.ico", endpoint=favicon),
        Route("/.well-known/glama.json", endpoint=glama),
        Route("/mcp", endpoint=MCPEndpoint()),
    ],
    lifespan=lifespan,
)


def main() -> None:
    """Entry point for the mcp-server-fine-print-http command (Cloud Run sets PORT)."""
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
    )


if __name__ == "__main__":
    main()
