# mcp-server-fine-print

NBA analytics data for Claude Desktop, Cursor, Windsurf, and other MCP clients — powered by [Fine Print Analytics](https://fineprintanalytics.com).

Ask Claude about referee tendencies, pace mismatches, travel fatigue, team form, and player streaks. The server queries the Fine Print API in real time.

## Setup

1. Get an API key at https://fineprintanalytics.com/mcp
2. Add to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fine-print": {
      "command": "uvx",
      "args": ["mcp-server-fine-print"],
      "env": {
        "FINE_PRINT_API_KEY": "YOUR_API_KEY"
      }
    }
  }
}
```

3. Restart Claude Desktop.

## Available tools

- `get_team_record` — win/loss with home/away splits
- `get_team_pace` — pace (possessions/game) with rolling averages
- `get_team_rolling_averages` — last 5 / last 10 form
- `get_head_to_head` — head-to-head records
- `get_referee_tendencies` — referee home win % and over/under rates
- `get_team_referee_record` — team ATS record by referee
- `get_travel_data` — travel distance, timezone lag, back-to-backs
- `get_player_streaks` — hot/cold streak data
- `get_game_ats_results` — historical ATS and over/under outcomes

## License

MIT
