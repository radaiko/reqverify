# `device-gateway` backend and `maestro-gateway` driver

For teams that already run an MCP device-gateway server in front of simulators,
emulators and physical devices (lease, install, observe, input, run Maestro flows).
The backend speaks MCP "streamable HTTP" (JSON-RPC over POST, session id in
`Mcp-Session-Id`, JSON or SSE responses) with stdlib urllib only.

## Environment

```sh
export REQVERIFY_GATEWAY_URL=http://gateway-host:30880/mcp
export REQVERIFY_GATEWAY_TOKEN=...            # bearer token, never written to records
export REQVERIFY_GATEWAY_BUILD_ID=mac:...     # optional fallback for options.build_id
export REQVERIFY_GATEWAY_SERIAL=node:device   # optional: use an existing lease
```

## Tools the gateway must expose

| Tool | Arguments used |
| --- | --- |
| `acquire` | `{platform, kind}` → `{serial, node, platform, kind}` |
| `release` | `{serial}` |
| `app` | `{serial, action: install, build_id}` / `{serial, action: launch, bundle_id}` |
| `look` | `{serial, what: screenshot}` → image content block; `what: elements` |
| `act` | `{serial, actions: [{type: tap, x, y} \| {type: tap, ref} \| type \| key \| swipe]}` |
| `flow` | `{serial, yaml, timeout_s}` → `{ok, exit_code, summary, output_tail}` |

## Journey platform config

```yaml
platforms:
  ios-sim:
    surface: simulator
    driver: maestro-gateway
    layer: simulator
    flow: verification/journeys/login.yaml
    options:
      platform: ios          # required unless surface implies it
      kind: simulator        # default
      build_id: mac:...      # or REQVERIFY_GATEWAY_BUILD_ID
      bundle_id: com.example.app
      timeout: 900
      env: {FOO: bar}
```

## Behaviour

- Acquires a lease (unless `options.serial` / env gives one), installs `build_id`
  when set, captures `screenshot_before.png`, sends the whole flow YAML to `flow`
  (real Maestro on the device), captures `screenshot_after.png`, stores the flow
  result as `flow_output.json`, and always releases the lease it acquired.
- `@req REQ-...` comments in the flow file become the record's requirement IDs.
- `structuredContent.ok` decides passed/failed; a gateway/transport failure is an
  `error` record with the message in `assertions[-1].detail` and `error`.
- Record provenance takes `device_id` (serial), `host` (node) and
  `os_version` (`<platform>-<kind>`) from the lease.
- The full Maestro language is available (unlike the in-process `maestro` driver):
  `setLocation`, `launchApp.permissions`, `assertNotVisible`, `scrollUntilVisible`,
  `optional`, `runFlow`, selectors by `id`/`text`/`index`.
- `flow` runs on simulators/emulators only; physical-device journeys need gateway
  tools that do not exist here and stay out of scope for this driver.

## Android hardening

- **Install verification**: when `build_id` and `bundle_id` are both set (the driver
  takes `bundle_id` from `options.bundle_id` or the flow's `appId:` line), the backend
  calls `app list` after installing and raises `BackendUnavailable` if the package is
  absent — the record is an `error` naming the missing package and the gateway listing,
  the lease is released, and the flow is not run. This catches gateways whose `install`
  reports success without installing.
- **Startup retry**: `options.retries` (default 1) and `options.retry_delay` (seconds,
  default 5) re-run the flow when Maestro's Android driver reports
  `did not start up in time` on a cold emulator.
- **Environment classification**: gateway flow output containing an infrastructure
  symptom (`did not start up in time`, `no launcher activity found`,
  `Package … is not installed`, `device offline`, `not booted`) becomes an `error`
  record with an `environment` assertion, not a product `failed`.
- **Preflight**: `options.preflight: true` runs a launch-only smoke flow
  (`launchApp`) first and aborts with a `preflight` error before the real journey if
  the device or app is unhealthy. `options.preflight_timeout` sets its timeout (180 s).

## Limitations

The gateway returns one aggregate `ok` plus the failing step names, not a
per-step assertion list; the flow output is kept in `flow_output.json`.

An `error` record from this driver means the run could not establish a product
result: the report marks the requirement `error` (with the blocked layer in
`error_layers`), not `failed`, and never verifies it.

Android emulator health on the node (dropped installs, cold-boot readiness) is outside
this driver: the hardening above detects and reports it, but only the gateway/node owner
can fix it (tracked in radaiko/reqverify issue #6).
