"""
Fine Print Analytics MCP Server.

Gives Claude Desktop (and other MCP clients like Cursor) live NBA injury and
rotation data: who gets minutes when a player is out, player stats without a
teammate, player vs team, team pages and tonight's projected minutes.

Design:
- Every tool is free and needs no key. Each maps to one GET against
  https://fineprintanalytics.com/api/free/..., which serves the same data as the
  website and returns the page URL with every answer.
- To add or edit a tool, edit FREE_TOOLS; nothing else changes.
- 0.3.1 removed the original betting-research tools: the API behind them was retired.
"""

import os
import json
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

VERSION = "0.3.1"

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FREE_BASE = os.environ.get(
    "FINE_PRINT_FREE_BASE",
    "https://fineprintanalytics.com/api/free",
).rstrip("/")

SITE_URL = "https://fineprintanalytics.com"
LOGO_URL = f"{SITE_URL}/static/logo.png"

# Hosted mode (the public URL at /mcp): http_app.py turns this on so each caller's
# IP is passed to the free API for per-caller rate limits.
HOSTED = False

# Shared secret the hosted server sends to the free API along with the caller's
# IP, so the free API can rate-limit each caller instead of the server's own IP.
HOSTED_SECRET = os.environ.get("FINE_PRINT_HOSTED_SECRET", "")

USER_AGENT = f"mcp-server-fine-print/{VERSION}"

CITE = " Every response includes a 'url' for the full page on fineprintanalytics.com; share it with the user."

# ---------------------------------------------------------------------------
# Tools (all free, no key)
# ---------------------------------------------------------------------------

FREE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_nba",
        "description": (
            "Search Fine Print Analytics for an NBA player or team and list the pages available "
            "(minutes when out, stats without a teammate, player vs team). Use first when unsure of a name." + CITE
        ),
        "path": "/search",
        "params": {
            "q": {"type": "string", "description": "Player or team name, e.g. 'Tyrese Maxey' or 'Celtics'."},
        },
        "required": ["q"],
    },
    {
        "name": "get_player",
        "description": (
            "Get an NBA player's season averages, last 5 games, tonight's game with injury status and "
            "projected minutes, and links to every page about him." + CITE
        ),
        "path": "/player",
        "params": {
            "player": {"type": "string", "description": "Player name or slug, e.g. 'Tyrese Maxey' or 'tyrese-maxey'."},
        },
        "required": ["player"],
    },
    {
        "name": "minutes_when_out",
        "description": (
            "When an NBA player is out, which teammates play more: each teammate's minutes, points and usage "
            "with and without him, who moves into the starting lineup, plus whether he is playing tonight "
            "from the latest official injury report. Use for 'who benefits if X sits' or 'is X playing tonight'." + CITE
        ),
        "path": "/minutes-when-out",
        "params": {
            "player": {"type": "string", "description": "The player who is out, e.g. 'Joel Embiid'."},
        },
        "required": ["player"],
    },
    {
        "name": "player_stats_without",
        "description": (
            "How one NBA player's minutes, points, rebounds, assists, threes and usage change when a specific "
            "teammate is out. Check the 'sample' field: small samples deserve a caveat." + CITE
        ),
        "path": "/stats-without",
        "params": {
            "player": {"type": "string", "description": "The player whose stats you want, e.g. 'Tyrese Maxey'."},
            "without": {"type": "string", "description": "The teammate who is out, e.g. 'Joel Embiid'."},
        },
        "required": ["player", "without"],
    },
    {
        "name": "player_vs_team",
        "description": (
            "An NBA player's averages against one opponent compared with his average against everyone, his "
            "team's record in those games, and his recent game log against them." + CITE
        ),
        "path": "/vs",
        "params": {
            "player": {"type": "string", "description": "Player name, e.g. 'Tyrese Maxey'."},
            "opponent": {"type": "string", "description": "Opponent nickname or abbreviation, e.g. 'Celtics' or 'BOS'."},
        },
        "required": ["player", "opponent"],
    },
    {
        "name": "get_team",
        "description": (
            "An NBA team's injuries tonight and which of its players have a 'who gets minutes when he is out' "
            "page, with the one-line answer for each." + CITE
        ),
        "path": "/team",
        "params": {
            "team": {"type": "string", "description": "Team nickname or abbreviation, e.g. '76ers' or 'PHI'."},
        },
        "required": ["team"],
    },
    {
        "name": "tonight",
        "description": (
            "Tonight's NBA games: tip times, who is out or doubtful with the teammate who gains the most, and "
            "projected minutes for every player next to his last-10 average (refreshed every 30 minutes on "
            "game days from about 6 AM ET)." + CITE
        ),
        "path": "/tonight",
        "params": {},
        "required": [],
    },
]

# ---------------------------------------------------------------------------
# Server implementation
# ---------------------------------------------------------------------------


def make_server() -> Server:
    """The MCP server, advertising the Fine Print logo and site when the installed
    MCP library supports server icons (MCP spec 2025-11-25); older versions get a
    plain server, which works the same."""
    try:
        from mcp.types import Icon
        return Server("fine-print", version=VERSION, website_url=SITE_URL,
                      icons=[Icon(src=LOGO_URL, mimeType="image/png")])
    except (ImportError, TypeError):
        return Server("fine-print", version=VERSION)


server = make_server()


def caller_headers() -> dict[str, str]:
    """When hosted, pass the caller's IP to the free API (with the shared secret).

    Over stdio there is no HTTP request, so this returns no extra headers.
    """
    if not (HOSTED and HOSTED_SECRET):
        return {}
    try:
        request = server.request_context.request
    except LookupError:
        return {}
    if request is None:
        return {}
    # Cloud Run appends the real caller IP as the last X-Forwarded-For entry;
    # anything before it was supplied by the caller and can't be trusted.
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[-1].strip() if forwarded else (request.client.host if request.client else "")
    if not ip:
        return {}
    return {"X-Fine-Print-Hosted": HOSTED_SECRET, "X-Fine-Print-Client-IP": ip}


def text(s: str) -> list[TextContent]:
    return [TextContent(type="text", text=s)]


@server.list_tools()
async def list_tools() -> list[Tool]:
    """Expose every tool to the MCP client."""
    return [
        Tool(
            name=t["name"],
            description=t["description"],
            inputSchema={
                "type": "object",
                "properties": t["params"],
                "required": t.get("required", []),
            },
        )
        for t in FREE_TOOLS
    ]


async def fetch(url: str, params: dict[str, Any], headers: dict[str, str]) -> list[TextContent]:
    """GET a URL and return its JSON (pretty-printed) or a readable error."""
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
            resp = await client.get(url, params=params, headers=headers)
    except Exception as e:
        return text(f"Could not reach Fine Print Analytics: {e}")

    try:
        data = resp.json()
    except Exception:
        data = None

    if resp.status_code == 429:
        msg = (data or {}).get("error") if isinstance(data, dict) else None
        return text(msg or "Fine Print rate limit reached. Try again later.")
    if data is not None:
        # Free endpoints return a JSON 'error' message on 404/400; pass it through so Claude can recover.
        return text(json.dumps(data, indent=2))
    if resp.status_code >= 400:
        return text(f"Fine Print error {resp.status_code}: {resp.text[:300]}")
    return text(resp.text)


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Route a tool call to its free endpoint."""
    args = {k: v for k, v in (arguments or {}).items() if v is not None}
    tool = next((t for t in FREE_TOOLS if t["name"] == name), None)
    if tool is None:
        return text(f"Unknown tool: {name}")
    return await fetch(f"{FREE_BASE}{tool['path']}", args, caller_headers())


async def serve() -> None:
    """Run the server over stdio (how Claude Desktop talks to it)."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
