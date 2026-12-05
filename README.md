<!-- mcp-name: io.github.FinePrintAnalytics/mcp-server-fine-print -->
# Fine Print Analytics MCP Server

Free NBA injury and rotation data for Claude, Cursor and any MCP client. No API key needed, and no install if your app supports remote MCP servers.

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

## Option 1: Add by URL (no install)

The server is hosted. Add this URL as a remote MCP server (in Claude, a custom connector):

```
https://mcp.fineprintanalytics.com/mcp
```

In Cursor, add it to `mcp.json`:

```json
{
  "mcpServers": {
    "fine-print": {
      "url": "https://mcp.fineprintanalytics.com/mcp"
    }
  }
}
```

## Option 2: Run it locally (Claude Desktop)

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

### Self-hosting

`pip install "mcp-server-fine-print[hosted]"` adds the `mcp-server-fine-print-http` command, which serves the same free tools over Streamable HTTP at `/mcp` (port from `PORT`, default 8080). The repo's `Dockerfile` runs it on Cloud Run.

## Notes

- Free use is rate-limited per user to keep the service fast for everyone.
- Projected minutes are a beta model, refreshed every 30 minutes on game days from 6:20 AM ET.
- Existing API subscribers: run it locally and set `FINE_PRINT_API_KEY` in `env` to also get the original 18 research tools. The hosted URL offers the free tools only.

## License

MIT
