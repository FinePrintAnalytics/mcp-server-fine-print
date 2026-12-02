"""
Fine Print Analytics MCP Server.

Exposes the Fine Print NBA analytics API as MCP tools so Claude Desktop
(and other MCP clients like Cursor / Windsurf) can query NBA data directly.

Design:
- Every tool maps to one HTTP GET against the Fine Print API.
- The user's API key (env: FINE_PRINT_API_KEY) is sent on every request so the
  API's auth middleware can validate and meter usage.
- All tools are declared in the ENDPOINTS list below. To add/edit a tool,
  edit that one list -- nothing else needs to change.
"""

import os
import json
from typing import Any

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

API_BASE = os.environ.get(
    "FINE_PRINT_API_BASE",
    "https://nba-fine-print-api-1020739541265.us-central1.run.app",
).rstrip("/")

API_KEY = os.environ.get("FINE_PRINT_API_KEY", "")

# Direct MCP customers authenticate with our own key header (validated by our
# own middleware), separate from RapidAPI's X-RapidAPI-Key.
AUTH_HEADER = "X-Fine-Print-Key"

# ---------------------------------------------------------------------------
# Tool / endpoint definitions  (all 18 live endpoints)
# ---------------------------------------------------------------------------

ENDPOINTS: list[dict[str, Any]] = [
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

server = Server("fine-print")


@server.list_tools()
async def list_tools() -> list[Tool]:
    """Expose every endpoint in ENDPOINTS as an MCP tool."""
    return [
        Tool(
            name=ep["name"],
            description=ep["description"],
            inputSchema={
                "type": "object",
                "properties": ep["params"],
                "required": ep.get("required", []),
            },
        )
        for ep in ENDPOINTS
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Route a tool call to its HTTP endpoint and return the JSON result."""
    ep = next((e for e in ENDPOINTS if e["name"] == name), None)
    if ep is None:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]

    if not API_KEY:
        return [TextContent(
            type="text",
            text="No API key configured. Set FINE_PRINT_API_KEY in your MCP config.",
        )]

    # Split arguments into path params (those that appear as {placeholder}) and
    # query params (everything else).
    path = ep["path"]
    query: dict[str, Any] = {}
    for key, value in (arguments or {}).items():
        placeholder = "{" + key + "}"
        if placeholder in path:
            path = path.replace(placeholder, str(value))
        elif value is not None:
            query[key] = value

    url = f"{API_BASE}{path}"
    headers = {AUTH_HEADER: API_KEY}

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, params=query, headers=headers)

        if resp.status_code == 429:
            return [TextContent(
                type="text",
                text=("Fine Print API rate limit reached for this billing period. "
                      "Upgrade your plan at https://fineprintanalytics.com/mcp to continue."),
            )]
        if resp.status_code == 401:
            return [TextContent(
                type="text",
                text="Fine Print API key is invalid or inactive. Check your FINE_PRINT_API_KEY.",
            )]
        resp.raise_for_status()

        try:
            data = resp.json()
            text = json.dumps(data, indent=2)
        except Exception:
            text = resp.text

        return [TextContent(type="text", text=text)]

    except httpx.HTTPStatusError as e:
        return [TextContent(type="text", text=f"Fine Print API error {e.response.status_code}: {e.response.text[:300]}")]
    except Exception as e:
        return [TextContent(type="text", text=f"Failed to reach Fine Print API: {e}")]


async def serve() -> None:
    """Run the server over stdio (how Claude Desktop talks to it)."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
