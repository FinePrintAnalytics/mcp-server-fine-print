"""
Fine Print Analytics MCP Server.

Gives Claude Desktop (and other MCP clients like Cursor) live NBA injury and
rotation data: who gets minutes when a player is out, player stats without a
teammate, player vs team, team pages, the injury report, past injuries and tonight's projected minutes.

Design:
- Every tool is free and needs no key. Each maps to one GET against
  https://fineprintanalytics.com/api/free/..., which serves the same data as the
  website and returns the page URL with every answer.
- To add or edit a tool, edit FREE_TOOLS; nothing else changes.
- 0.3.1 removed the original betting-research tools: the API behind them was retired.
- 0.3.2 tags the page URLs in every answer with utm_source=mcp (utm_medium = tool,
  utm_campaign = hosted or local) so visits from MCP answers show up in analytics,
  and the hosted server logs one JSON line per tool call (tool, arguments, result,
  an anonymous daily caller id) for usage counts. Nothing is logged over stdio.
- 0.4.0 (Dec 2026, for the Claude and ChatGPT directories): every tool has a human title
  and read-only annotations (readOnlyHint, no side effects); new depth_chart tool (projected
  starting lineup and depth chart); answer links carry the calling client's name in
  utm_campaign (e.g. claude-ai, openai-mcp) so each directory's traffic shows separately.
- 0.4.1: the hosted server is stateless (no handshake per request), so the client name falls
  back to the HTTP User-Agent (claude / chatgpt / cursor / first UA token); the usage log also
  records the raw User-Agent (trimmed) to refine the mapping.
- Jan 2027: injury_report and injury_history tools.
"""

import os
import sys
import json
import hashlib
from datetime import date
from typing import Any
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

try:  # tool annotations arrived in MCP spec 2025-03-26; older libraries just skip them
    from mcp.types import ToolAnnotations
except ImportError:  # pragma: no cover
    ToolAnnotations = None

VERSION = "0.4.3"

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FREE_BASE = os.environ.get(
    "FINE_PRINT_FREE_BASE",
    "https://fineprintanalytics.com/api/free",
).rstrip("/")

SITE_URL = "https://fineprintanalytics.com"
LOGO_URL = f"{SITE_URL}/static/logo.png?v=2"   # ?v=2: new seal logo (Dec 16); new URL so cached copies refresh

# Hosted mode (the public URL at /mcp): http_app.py turns this on so each caller's
# IP is passed to the free API for per-caller rate limits.
HOSTED = False

# Shared secret the hosted server sends to the free API along with the caller's
# IP, so the free API can rate-limit each caller instead of the server's own IP.
HOSTED_SECRET = os.environ.get("FINE_PRINT_HOSTED_SECRET", "")

USER_AGENT = f"mcp-server-fine-print/{VERSION}"

CITE = " Every response includes a 'url' for the full page on fineprintanalytics.com."

# ---------------------------------------------------------------------------
# Tools (all free, no key)
# ---------------------------------------------------------------------------

FREE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_nba",
        "title": "Search players and teams",
        "description": (
            "Search Fine Print Analytics for an NBA player or team and list the pages available "
            "(minutes when out, stats without a teammate, player vs team). Helpful when a name or spelling is uncertain." + CITE
        ),
        "path": "/search",
        "params": {
            "q": {"type": "string", "description": "Player or team name, e.g. 'Tyrese Maxey' or 'Celtics'."},
        },
        "required": ["q"],
    },
    {
        "name": "get_player",
        "title": "Player overview",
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
        "title": "Who plays more when a player is out",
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
        "title": "Player stats without a teammate",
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
        "title": "Player vs a team",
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
        "title": "Team injuries and pages",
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
        "title": "Tonight's games and projected minutes",
        "description": (
            "Tonight's NBA games: tip times, who is out or doubtful with the teammate who gains the most, and "
            "projected minutes for every player next to his last-10 average. The injury list is current; the "
            "projected minutes are from about 9 AM ET, minus anyone ruled out since. The page in 'url' has the "
            "latest projections, updated through the day." + CITE
        ),
        "path": "/tonight",
        "params": {},
        "required": [],
    },
    {
        "name": "injury_report",
        "title": "Injury report and today's status changes",
        "description": (
            "Every NBA player on the official injury report right now: status, reason, games missed and last game "
            "played, plus every status change on today's reports with the report time (for example Doubtful to Out at "
            "5:30 PM ET). Every filter is optional. Use for 'who is out for X', 'X injury report', 'is player X out' "
            "or 'who was ruled out today'." + CITE
        ),
        "path": "/injuries",
        "params": {
            "team": {"type": "string", "description": "Team nickname or abbreviation, e.g. 'Mavericks' or 'DAL'. Leave out for the whole league."},
            "player": {"type": "string", "description": "One player's name, e.g. 'Cooper Flagg'."},
            "status": {"type": "string", "enum": ["out", "doubtful", "questionable", "probable"], "description": "Only players with this status."},
        },
        "required": [],
    },
    {
        "name": "injury_history",
        "title": "Past injuries and games missed",
        "description": (
            "NBA injury history since October 2022: each absence with the injury, first and last game missed, games "
            "missed and whether the player returned, newest first, with the total games missed. Needs at least one "
            "filter. Use for 'X injury history' or 'how many games has X missed'." + CITE
        ),
        "path": "/injury-history",
        "params": {
            "player": {"type": "string", "description": "Player name, e.g. 'Joel Embiid'."},
            "team": {"type": "string", "description": "Team nickname or abbreviation, e.g. '76ers'."},
            "injury": {"type": "string", "description": "Words in the injury, e.g. 'hamstring' or 'ankle sprain'."},
            "season": {"type": "string", "description": "Season, e.g. '2025-26'."},
        },
        "required": [],
    },
    {
        "name": "depth_chart",
        "title": "Projected starting lineup and depth chart",
        "description": (
            "An NBA team's projected starting lineup and depth chart by position (PG, SG, SF, PF, C), built from "
            "who has actually started and played lately, with each player's injury status from the latest "
            "official report and an estimated return range for players who are out. Use for 'who starts for X "
            "tonight', 'X starting lineup' or 'X depth chart'." + CITE
        ),
        "path": "/depth-chart",
        "params": {
            "team": {"type": "string", "description": "Team nickname or abbreviation, e.g. 'Lakers' or 'LAL'."},
        },
        "required": ["team"],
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
    """Expose every tool to the MCP client. Every tool only reads public data, so each is
    annotated read-only, non-destructive and idempotent; openWorld because it calls the website."""
    tools = []
    for t in FREE_TOOLS:
        extra: dict[str, Any] = {}
        if ToolAnnotations is not None:
            extra["annotations"] = ToolAnnotations(
                title=t.get("title"), readOnlyHint=True, destructiveHint=False,
                idempotentHint=True, openWorldHint=True)
        try:
            tools.append(Tool(name=t["name"], title=t.get("title"), description=t["description"],
                              inputSchema={"type": "object", "properties": t["params"],
                                           "required": t.get("required", [])}, **extra))
        except TypeError:  # older library without Tool.title
            tools.append(Tool(name=t["name"], description=t["description"],
                              inputSchema={"type": "object", "properties": t["params"],
                                           "required": t.get("required", [])}, **extra))
    return tools


def user_agent() -> str:
    """The HTTP User-Agent of the current hosted request ('' over stdio or when missing)."""
    try:
        request = server.request_context.request
        return (request.headers.get("user-agent") or "") if request is not None else ""
    except Exception:
        return ""


def client_name() -> str:
    """The calling app, lowercased and URL-safe ('' when unknown): the name from the MCP
    handshake when there is one (stdio, stateful clients), else read from the User-Agent,
    since the hosted server is stateless and never sees the handshake."""
    name = ""
    try:
        info = server.request_context.session.client_params.clientInfo
        name = (getattr(info, "name", "") or "").strip().lower()
    except Exception:
        name = ""
    if not name:
        ua = user_agent().lower()
        if "claude" in ua or "anthropic" in ua:
            name = "claude"
        elif "openai" in ua or "chatgpt" in ua:
            name = "chatgpt"
        elif "cursor" in ua:
            name = "cursor"
        elif ua:
            name = ua.split("/")[0].split()[0] if ua.split() else ""
    return "".join(c if c.isalnum() else "-" for c in name)[:40]


def tag_url(url: str, tool: str) -> str:
    """Add MCP campaign tags to a fineprintanalytics.com page URL (not API, static or
    already-tagged URLs), so a click from an MCP answer is counted as utm_source=mcp."""
    parts = urlsplit(url)
    if parts.netloc not in ("fineprintanalytics.com", "www.fineprintanalytics.com"):
        return url
    if parts.path.startswith(("/api/", "/static/")):
        return url
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(k == "utm_source" for k, _ in query):
        return url
    campaign = client_name() or ("hosted" if HOSTED else "local")
    query += [("utm_source", "mcp"), ("utm_medium", tool), ("utm_campaign", campaign)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), parts.fragment))


def tag_urls(data: Any, tool: str) -> Any:
    """Walk a JSON answer and tag every fineprintanalytics.com page URL in it."""
    if isinstance(data, dict):
        return {k: tag_urls(v, tool) for k, v in data.items()}
    if isinstance(data, list):
        return [tag_urls(v, tool) for v in data]
    if isinstance(data, str) and data.startswith(("https://fineprintanalytics.com", "https://www.fineprintanalytics.com")):
        return tag_url(data, tool)
    return data


def caller_id() -> str:
    """Anonymous id for the hosted caller, stable for one day: a short hash of the IP and
    the date, so usage can count distinct callers without storing anyone's IP."""
    ip = caller_headers().get("X-Fine-Print-Client-IP", "")
    if not ip:
        return ""
    return hashlib.sha256(f"{ip}|{date.today().isoformat()}".encode()).hexdigest()[:12]


def log_call(tool: str, args: dict[str, Any], result: str) -> None:
    """Hosted only: one structured log line per tool call (Cloud Run reads JSON on
    stdout as a structured log entry). Never over stdio, where stdout is the protocol."""
    if not HOSTED:
        return
    entry = {
        "severity": "INFO",
        "message": f"mcp tool call {tool}",
        "event": "mcp_tool_call",
        "tool": tool,
        "args": args,
        "result": result,
        "caller": caller_id(),
        "client": client_name(),
        "user_agent": user_agent()[:120],
        "version": VERSION,
    }
    try:
        print(json.dumps(entry), file=sys.stdout, flush=True)
    except Exception:
        pass


async def fetch(url: str, params: dict[str, Any], headers: dict[str, str], tool: str) -> tuple[list[TextContent], str]:
    """GET a URL and return its JSON (pretty-printed, page URLs tagged) or a readable
    error, plus a short result label for the usage log."""
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
            resp = await client.get(url, params=params, headers=headers)
    except Exception as e:
        return text(f"Could not reach Fine Print Analytics: {e}"), "unreachable"

    try:
        data = resp.json()
    except Exception:
        data = None

    if resp.status_code == 429:
        msg = (data or {}).get("error") if isinstance(data, dict) else None
        return text(msg or "Fine Print rate limit reached. Try again later."), "rate_limited"
    if data is not None:
        # Free endpoints return a JSON 'error' message on 404/400; pass it through so Claude can recover.
        label = "ok" if resp.status_code < 400 else f"error_{resp.status_code}"
        return text(json.dumps(tag_urls(data, tool), indent=2)), label
    if resp.status_code >= 400:
        return text(f"Fine Print error {resp.status_code}: {resp.text[:300]}"), f"error_{resp.status_code}"
    return text(resp.text), "ok"


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Route a tool call to its free endpoint, and log it when hosted."""
    args = {k: v for k, v in (arguments or {}).items() if v is not None}
    tool = next((t for t in FREE_TOOLS if t["name"] == name), None)
    if tool is None:
        log_call(name, args, "unknown_tool")
        return text(f"Unknown tool: {name}")
    content, result = await fetch(f"{FREE_BASE}{tool['path']}", args, caller_headers(), name)
    log_call(name, args, result)
    return content


async def serve() -> None:
    """Run the server over stdio (how Claude Desktop talks to it)."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
