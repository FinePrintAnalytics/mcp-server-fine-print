<!-- mcp-name: io.github.FinePrintAnalytics/mcp-server-fine-print -->
# Fine Print Analytics MCP Server

Free NBA injury and rotation data for Claude Desktop, Cursor and any MCP client. No API key needed.

Ask things like:

- "Who gets more minutes when Tyrese Maxey is out?"
- "How does LeBron James play without Joel Embiid?"
- "What NBA games are on tonight, and who's out?"
- "How does Jalen Brunson do against the Celtics?"

Every answer links to the full page on [fineprintanalytics.com](https://fineprintanalytics.com), rebuilt every night from NBA box scores and the official NBA injury report.

## Tools

| Tool | What it answers |
| --- | --- |
| `search_nba` | Find a player or team and the pages available |
| `get_player` | Season averages, last 5 games, tonight's status and projected minutes |
| `minutes_when_out` | Who plays more when a player is out, and whether he's playing tonight |
| `player_stats_without` | How a player's stats change when a teammate sits |
| `player_vs_team` | A player's averages against one opponent vs. everyone |
| `get_team` | A team's injuries tonight and its injury-impact pages |
| `tonight` | Tonight's games, who's out, and projected minutes for every player |

## Setup (Claude Desktop)

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude:

```json
{
  "mcpServers": {
    "fine-print": {
      "command": "uvx",
      "args": ["mcp-server-fine-print"]
    }
  }
}
```

Requires [uv](https://docs.astral.sh/uv/). The same block works in Cursor and other MCP clients.

## Notes

- Free use is rate-limited per IP to keep the service fast for everyone.
- Projected minutes are a beta model, refreshed every 30 minutes on game days.
- Existing API subscribers: set `FINE_PRINT_API_KEY` in `env` to also get the original 18 research tools.

## License

MIT