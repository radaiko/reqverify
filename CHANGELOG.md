# Changelog

## Unreleased

- device-gateway/maestro-gateway hardening: verify `app install` via `app list`
  (clear error + lease release when the install silently no-ops), retry Maestro driver
  startup timeouts (`retries`, `retry_delay`), classify infrastructure symptoms as
  environment `error` records, and an optional launch-only `preflight`.
- report: records with result `error` (environment/infrastructure failure) no longer mark a requirement `failed`; they set status `error` with `error_layers`, block verification, and are shown in a separate ERROR column; `app list` verification now also handles iOS content-only JSON lists.
- report/check: `--commit <sha>` restricts evidence to that commit so stale passes cannot verify a target; report shows the newest verified common commit; a later same-commit pass supersedes an environment error.
- `vision_agent` driver: sends observation screenshots to the model as `image_url`
  data URLs, re-observes after every action, records `observation_screenshot`
  artifacts, closes the backend it created, and the `device-gateway` backend now works
  with it via `make_backend` (`observe()` = tree + screenshot, actions `launch`,
  `tap`, `type`, `key`, `swipe`).
- `device-gateway` backend and `maestro-gateway` driver: run full Maestro YAML flows
  through an MCP device-gateway server (`acquire`/`app`/`look`/`act`/`flow`/`release`),
  record `device_id`/`host`/`os_version` from the lease, and store before/after
  screenshots plus `flow_output.json`. See `docs/backends/device-gateway.md`.

## 0.1.1

- CI workflow (`.github/workflows/check.yml`) running `make check` on Python 3.11–3.13;
  `make lint` now also enforces `ruff format --check` when ruff is present.
- `browser` optional extra now declares `playwright>=1.40` (it was an empty placeholder).
- Playwright driver reports a clear error record when Chromium cannot launch (missing
  browser binary or OS libraries) instead of raising a traceback.

## 0.1.0 — first runnable and testable release

### Added

- Versioned JSON Schemas for the manifest (`verification.yaml`) and run records, with a
  bundled stdlib JSON-Schema-subset validator.
- Stdlib-only Tier 0 core: requirement discovery (`markdown`, `yaml`, `openspec`, `glob`),
  `@req` tag scanning across Rust/Python/Kotlin/Swift/shell/YAML tests, JUnit XML and
  cargo/libtest JSON result ingestion, immutable run records with git provenance safeguards,
  and the per-layer verdict report (`discover`, `record`, `report`, `check`).
- Tier 1 declarative journeys (`run`, `init`): command and local HTTP backends, `command`
  driver, variables, assertions, cleanup, and the `examples/cli-todo` example (one passing
  and one deliberately failing requirement).
- Tier 2 rendered-surface support: `maestro` driver, optional `playwright` driver/backend,
  `local-simctl` / `local-adb` / `mcp-http` backends, opt-in screenshot baseline comparison
  with diff artifacts, and the `examples/static-site` example with an install-hint failure
  when Playwright is absent.
- Tier 3 `vision_agent` driver for OpenAI-compatible endpoints with in-process guardrails
  (sandbox/demo requirement, host allowlist, step/budget caps, credential refusal, full
  transcript) and a manual-checklist fallback recordable as a signed `manual` layer record.
- Backend docs under `docs/backends/`, README quickstart by tier, and `CHANGELOG.md`.
