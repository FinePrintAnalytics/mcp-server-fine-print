"""
Fine Print Analytics MCP Server.

Gives Claude Desktop (and other MCP clients like Cursor) live NBA injury and
rotation data: who gets minutes when a player is out, player stats without a
teammate, player vs team, team pages and tonight's projected minutes.

Design:
- Free tools need no key. Each maps to one GET against
  https://fineprintanalytics.com/api/free/..., which serves the same data as the
  website and returns the page URL with every answer.
- Paid tools (the original 18 betting-research endpoints) are listed only when
  FINE_PRINT_API_KEY is set, and call the paid API with that key.
- To add or edit a tool, edit FREE_TOOLS or PAID_ENDPOINTS; nothing else changes.
"""

import os
import json
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

VERSION = "0.3.0"

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

FREE_BASE = os.environ.get(
    "FINE_PRINT_FREE_BASE",
    "https://fineprintanalytics.com/api/free",
).rstrip("/")

API_BASE = os.environ.get(
    "FINE_PRINT_API_BASE",
    "https://nba-fine-print-api-1020739541265.us-central1.run.app",
).rstrip("/")

API_KEY = os.environ.get("FINE_PRINT_API_KEY", "")

# Hosted mode (the public URL at /mcp): free tools only, never the paid ones,
# whatever env vars are set. http_app.py turns this on.
HOSTED = False

# Shared secret the hosted server sends to the free API along with the caller's
# IP, so the free API can rate-limit each caller instead of the server's own IP.
HOSTED_SECRET = os.environ.get("FINE_PRINT_HOSTED_SECRET", "")

# Direct MCP customers authenticate with our own key header (validated by our
# own middleware), separate from RapidAPI's X-RapidAPI-Key.
AUTH_HEADER = "X-Fine-Print-Key"

USER_AGENT = f"mcp-server-fine-print/{VERSION}"

CITE = " Every response includes a 'url' for the full page on fineprintanalytics.com; share it with the user."

# ---------------------------------------------------------------------------
# Free tools (no key)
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
            "projected minutes for every player next to his last-10 average (beta model, refreshed every 30 "
            "minutes from 6:20 AM ET)." + CITE
        ),
        "path": "/tonight",
        "params": {},
        "required": [],
    },
]

# ---------------------------------------------------------------------------
# Paid tools (listed only when FINE_PRINT_API_KEY is set)
# ---------------------------------------------------------------------------

PAID_ENDPOINTS: list[dict[str, Any]] = [
    # ---- Basic / Free ----
    {
        "name": "get_team_record",
        "description": (
            "Get a team's win/loss record by season, including home record, away record, and overall "
            "win percentage. Use to assess how a team performs at home vs on the road before evaluating a spread."
        ),
        "path": "/v1/teams/record",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation, e.g. 'DET'. Optional."},
            "season": {"type": "integer", "description": "Season year, e.g. 2026. Defaults to current."},
        },
        "required": [],
    },
    {
        "name": "get_team_pace",
        "description": (
            "Get game pace and possession data by team: average possessions per game and pace ranking relative "
            "to the league. Use for pace-mismatch analysis -- a high-pace team vs a slow defensive team often "
            "produces pace suppression the total line misses."
        ),
        "path": "/v1/teams/pace",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation, e.g. 'DET'. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific game date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_team_rest",
        "description": (
            "Get rest days and back-to-back flags per game by team, including days since last game for both "
            "home and away teams. Use to identify back-to-back disadvantages across the slate."
        ),
        "path": "/v1/teams/rest",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific game date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_head_to_head",
        "description": (
            "Get the all-time head-to-head record between two teams across all available seasons. "
            "Use to identify persistent matchup tendencies the market may underweight."
        ),
        "path": "/v1/teams/head-to-head",
        "params": {
            "team_a": {"type": "string", "description": "First team abbreviation, e.g. 'DET'. Required."},
            "team_b": {"type": "string", "description": "Second team abbreviation, e.g. 'LAL'. Required."},
        },
        "required": ["team_a", "team_b"],
    },
    # ---- Pro ----
    {
        "name": "get_referee_tendencies",
        "description": (
            "Get historical referee game tendencies: average pace, total fouls called, free throw rate, and "
            "home team win percentage. Omit referee_name to get the leaderboard. Use to factor tonight's "
            "referee assignment into a model before the line moves."
        ),
        "path": "/v1/referees/tendencies",
        "params": {
            "referee_name": {"type": "string", "description": "Full referee name, e.g. 'Scott Foster'. Optional -- omit for leaderboard."},
            "min_games": {"type": "integer", "description": "Minimum games officiated. Defaults to 20."},
        },
        "required": [],
    },
    {
        "name": "get_referee_ats",
        "description": (
            "Get historical ATS and over/under splits for each referee: home team ATS percentage, over "
            "percentage, and average ATS margin. Use to find officials whose foul-calling style inflates or "
            "suppresses scoring."
        ),
        "path": "/v1/referees/ats",
        "params": {
            "referee_name": {"type": "string", "description": "Full referee name. Optional."},
            "min_games": {"type": "integer", "description": "Minimum games threshold. Defaults to 20."},
        },
        "required": [],
    },
    {
        "name": "get_team_referee_record",
        "description": (
            "Get a team's win/loss record split by individual referee. Surfaces which officials a specific "
            "team consistently performs well or poorly with."
        ),
        "path": "/v1/teams/referee-record",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "referee_name": {"type": "string", "description": "Filter to a specific referee. Optional."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_team_referee_ats",
        "description": (
            "Get a team's ATS record and over/under splits broken down by referee. Use to build a lookup of "
            "team/referee ATS combinations -- e.g. does a team cover more often with a specific official."
        ),
        "path": "/v1/teams/referee-ats",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "referee_name": {"type": "string", "description": "Filter to a specific referee. Optional."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_travel_data",
        "description": (
            "Get travel distance and direction per game for both home and away teams, including miles traveled "
            "and whether the team crossed significant time zones. Use to identify structural travel disadvantages."
        ),
        "path": "/v1/games/travel",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific game date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_timezone_lag",
        "description": (
            "Get timezone shift data per game including home and away timezone changes from the previous game "
            "location and an overall lag advantage score. Use to find body-clock disadvantages, e.g. a West "
            "Coast team playing an early East Coast road game."
        ),
        "path": "/v1/games/timezone-lag",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific game date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    # ---- Ultra ----
    {
        "name": "get_game_ats_results",
        "description": (
            "Get game against-the-spread results: home line, over/under, ATS result, and line source. Covers "
            "3+ seasons. Use for backtesting historical cover rates in specific situations."
        ),
        "path": "/v1/games/ats",
        "params": {
            "team_id": {"type": "string", "description": "Filter to a specific team. Optional."},
            "season": {"type": "integer", "description": "Season year. Historical requires Ultra tier."},
            "game_date": {"type": "string", "description": "Filter to a specific date, YYYY-MM-DD."},
        },
        "required": [],
    },
    {
        "name": "get_altitude_fatigue",
        "description": (
            "Get altitude fatigue data per game: arena altitude, the away team's previous game altitude, and "
            "the altitude change they're experiencing. Use for totals analysis in Denver and Salt Lake City."
        ),
        "path": "/v1/games/altitude-fatigue",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_team_streaks",
        "description": (
            "Get team win/loss streak data with streak length and label by game. Use to spot when the public "
            "has overreacted to momentum -- e.g. a team on a 7-game streak getting inflated betting action."
        ),
        "path": "/v1/teams/streaks",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_team_rolling_averages",
        "description": (
            "Get rolling averages for team stats: points scored, points allowed, win percentage, and pace over "
            "the last 5 and 10 games. Use to build a dynamic total estimate against the posted line."
        ),
        "path": "/v1/teams/rolling-averages",
        "params": {
            "team_id": {"type": "string", "description": "Basketball Reference abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Rolling averages as of this date, YYYY-MM-DD."},
        },
        "required": ["team_id"],
    },
    {
        "name": "get_player_streaks",
        "description": (
            "Get player hot/cold streak data: points above or below their season average over the last 3 and "
            "5 games. Use to flag players 5+ points off their average against posted prop lines."
        ),
        "path": "/v1/players/streaks",
        "params": {
            "player_name": {"type": "string", "description": "Full player name, e.g. 'Cade Cunningham'. Required."},
            "team_id": {"type": "string", "description": "Team abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
        },
        "required": ["player_name", "team_id"],
    },
    {
        "name": "get_player_rolling_averages",
        "description": (
            "Get rolling averages for player stats: points, rebounds, and assists over the last 3 and 5 games, "
            "compared against their season average. Use to identify reliable same-game parlay legs."
        ),
        "path": "/v1/players/rolling-averages",
        "params": {
            "player_name": {"type": "string", "description": "Full player name. Required."},
            "team_id": {"type": "string", "description": "Team abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Rolling averages as of this date, YYYY-MM-DD."},
        },
        "required": ["player_name", "team_id"],
    },
    {
        "name": "get_player_referee_stats",
        "description": (
            "Get player performance splits by referee: average points, season average comparison, and "
            "plus/minus with that official. Use to find prop edges where a player performs differently with "
            "specific referees."
        ),
        "path": "/v1/players/referee-stats",
        "params": {
            "player_name": {"type": "string", "description": "Full player name. Required."},
            "team_id": {"type": "string", "description": "Team abbreviation. Required."},
            "referee_name": {"type": "string", "description": "Filter to a specific referee. Optional."},
            "min_games": {"type": "integer", "description": "Minimum games with this referee. Defaults to 10."},
        },
        "required": ["player_name", "team_id"],
    },
    {
        "name": "get_player_altitude_fatigue",
        "description": (
            "Get player performance broken down by quarter in altitude games, including stats and altitude "
            "change from the previous game location. Use before betting first-half player props in Denver or "
            "Salt Lake City."
        ),
        "path": "/v1/players/altitude-fatigue",
        "params": {
            "player_name": {"type": "string", "description": "Full player name. Required."},
            "team_id": {"type": "string", "description": "Team abbreviation. Required."},
            "season": {"type": "integer", "description": "Season year. Defaults to current."},
            "game_date": {"type": "string", "description": "Filter to a specific game date, YYYY-MM-DD."},
        },
        "required": ["player_name", "team_id"],
    },
]

# ---------------------------------------------------------------------------
# Server implementation
# ---------------------------------------------------------------------------

server = Server("fine-print", version=VERSION)


def active_tools() -> list[dict[str, Any]]:
    """Free tools always; paid tools only when a key is configured and not hosted."""
    return FREE_TOOLS + (PAID_ENDPOINTS if API_KEY and not HOSTED else [])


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
    """Expose every active tool to the MCP client."""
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
        for t in active_tools()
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
    if resp.status_code == 401:
        return text("Fine Print API key is invalid or inactive. Check FINE_PRINT_API_KEY.")
    if data is not None:
        # Free endpoints return a JSON 'error' message on 404/400; pass it through so Claude can recover.
        return text(json.dumps(data, indent=2))
    if resp.status_code >= 400:
        return text(f"Fine Print error {resp.status_code}: {resp.text[:300]}")
    return text(resp.text)


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Route a tool call to its free or paid endpoint."""
    args = {k: v for k, v in (arguments or {}).items() if v is not None}

    free = next((t for t in FREE_TOOLS if t["name"] == name), None)
    if free:
        return await fetch(f"{FREE_BASE}{free['path']}", args, caller_headers())

    paid = next((t for t in PAID_ENDPOINTS if t["name"] == name), None)
    if paid:
        if HOSTED:
            return text(f"Unknown tool: {name}")
        if not API_KEY:
            return text("This tool needs a Fine Print API key. Set FINE_PRINT_API_KEY in your MCP config.")
        path = paid["path"]
        query: dict[str, Any] = {}
        for key, value in args.items():
            placeholder = "{" + key + "}"
            if placeholder in path:
                path = path.replace(placeholder, str(value))
            else:
                query[key] = value
        return await fetch(f"{API_BASE}{path}", query, {AUTH_HEADER: API_KEY})

    return text(f"Unknown tool: {name}")


async def serve() -> None:
    """Run the server over stdio (how Claude Desktop talks to it)."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())