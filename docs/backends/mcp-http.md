# `mcp-http` backend

Generic MCP-over-HTTP tool-call client. Optional extra `[mcp]` is a placeholder; the
backend itself uses only the standard library.

## Configuration (environment only)

```sh
export REQVERIFY_MCP_URL="https://mcp-host.example/mcp"
export REQVERIFY_MCP_TOKEN="..."     # optional bearer, never written to records
```

Or set `options.url` in the manifest platform config (not recommended for secrets).

## Protocol

Each action is sent as JSON-RPC `tools/call`:

- `act({"type": "tap", "text": "Add"})` → tool `tap` with arguments `{"text": "Add"}`
- `act({"type": "tool", "tool": "tapOn", "arguments": {...}})` → explicit tool call
- `observe()` returns the last tool result as the tree and any `screenshot` field as the
  screenshot path.

`options.tool_aliases` maps logical names to remote tool names.

## Limitations

One endpoint; no MCP session initialization/negotiation beyond `tools/call`, no SSE.
Network errors are reported as action errors.
