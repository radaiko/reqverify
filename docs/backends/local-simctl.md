# `local-simctl` backend

Wraps `xcrun simctl`. Requires macOS with Xcode installed; there is no extra Python
dependency. When `xcrun` is missing the backend raises `BackendUnavailable` with an install
hint rather than crashing.

## Configuration

```yaml
platforms:
  ios:
    surface: simulator
    driver: maestro
    backend: local-simctl
    options:
      udid: "SIMULATOR-UDID"    # from `xcrun simctl list devices`
```

## Actions

`launch`, `terminate`, `open_url`, `screenshot`. `observe()` returns the last screenshot
path and simulator metadata (no accessibility tree). UI input (`tap`/`type`) is not
supported through `simctl`; use `mcp-http` with a device MCP or Maestro/XCTest tooling for
interaction.

## Limitations

Screenshots require an existing device UDID and booted simulator; no auto-boot or selection.
