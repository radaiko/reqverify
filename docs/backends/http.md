# `http` backend

Used by request steps in Tier 1 journeys and by `driver: command` with a local HTTP server
started by the journey.

## Configuration

```yaml
platforms:
  local:
    surface: http
    driver: command
    backend: http
    base_url: "http://127.0.0.1:8000"   # optional; step URLs may be absolute
    options:
      allow_external: false              # default false
```

## Security

- Only loopback hosts (`127.0.0.1`, `localhost`, `::1`) are allowed by default.
- External hosts are refused unless `options.allow_external: true` is set explicitly.
- Redirects to disallowed hosts are rejected.
- No credentials are read from the manifest; nothing is persisted to records except response
  status/body excerpts asserted by the journey.
- On a machine with no local server, the journey itself fails clearly; no implicit network call
  leaves the loopback interface.

## Limitations

No TLS client certificates, no browser cookies and no WebSocket support.
