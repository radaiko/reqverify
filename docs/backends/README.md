# Backends and drivers

All core commands are stdlib-only and make no network calls. Optional integrations import
third-party packages lazily and keep credentials out of records and transcripts.

| Doc | Covers |
| --- | --- |
| [command.md](command.md) | `command` backend/driver, Tier 1 journeys |
| [http.md](http.md) | `http` backend against local base URLs |
| [playwright.md](playwright.md) | Playwright browser driver/backend (`[browser]`) |
| [maestro.md](maestro.md) | Maestro flow driver |
| [local-simctl.md](local-simctl.md) | `xcrun simctl` backend (macOS) |
| [local-adb.md](local-adb.md) | `adb` backend (Android SDK) |
| [mcp-http.md](mcp-http.md) | Generic MCP-over-HTTP backend |
| [vision-agent.md](vision-agent.md) | Vision agent driver + manual checklist fallback |
