# reqverify

Requirement-to-evidence verification: traceability, real-surface scenario runs and a per-layer verdict.

`reqverify` answers one question for a project: **is this requirement actually verified, and where is the evidence?**

It combines two inputs that are usually kept apart:

1. **Traceability** — which requirements exist and which tests or journeys claim to cover them.
2. **Execution evidence** — what actually ran, on which build, on which platform/surface, with what observable result and artifacts.

It never treats a tag, a unit test, or a hidden bridge call as proof that a user-visible requirement works. A requirement is only reported as verified when every declared required layer has non-provisional passing evidence on the same source revision.

## Install / run

The core is stdlib-only (Python 3.11+). Manifests use a bundled YAML-subset parser and schemas a bundled JSON-Schema-subset validator.

```sh
pip install .                       # or: uvx --from . reqverify --help
reqverify init                      # scaffold verification.yaml + an example journey
reqverify run                       # execute journeys, write verification/runs/<run_id>/
reqverify check                     # exits non-zero when a required layer is missing
```

From a source checkout without installing: `PYTHONPATH=src python3 -m reqverify ...`.

## Quickstart by tier

### Tier 0 — traceability from existing tests

```sh
reqverify discover                  # requirement inventory + @req tags/diagnostics
reqverify record --input target/junit.xml --format junit
reqverify report                    # per-requirement verdict matrix
reqverify check                     # non-zero on any missing required layer
```

Requirement sources: `markdown` (headed IDs), `yaml` (list of `{id, text}`), `openspec` (`### Requirement: REQ-...` under `**/spec.md`) and `glob`. Tags use `@req REQ-...` attached to test definitions in Rust, Python, Kotlin, Swift, shell and YAML/Maestro flows.

### Tier 1 — declarative command and HTTP journeys

```sh
python3 -m reqverify run --root examples/cli-todo --commit abc1234 --clean --pushed
python3 -m reqverify report --root examples/cli-todo
```

`examples/cli-todo` contains two requirements and two journeys: one passing (`REQ-TODO-1` verified, `unit_passed`) and one deliberately failing (`REQ-TODO-2` failed); `run` and `check` exit 1 because of the intentional failure. Journey steps support `run`, `request`, `read_file`, `assert_exit`, `assert_stdout`, `assert_file_contains`, `assert_json_path`, variables and cleanup. See [`docs/backends/command.md`](docs/backends/command.md) and [`docs/backends/http.md`](docs/backends/http.md).

### Tier 2 — rendered UI surfaces

```sh
python3 -m reqverify run --root examples/static-site --commit abc1234 --clean --pushed
```

The Playwright journey asserts visible text and captures before/after screenshots. Without the optional `[browser]` extra the command fails with an install hint (`pip install 'reqverify[browser]'` + `playwright install chromium`) and exit code 2, not a traceback. Device drivers: `maestro` (flow YAML, `@req` comment tags, before/after screenshots, optional mutation-log artifact) over `local-simctl`, `local-adb` or `mcp-http`; screenshot baselines live in `verification/baselines/<platform>/` and are opt-in (`compare_baseline: true`). A `maestro-gateway` driver hands the whole flow to an MCP device-gateway server (real Maestro on the device, full command language) — see [`docs/backends/device-gateway.md`](docs/backends/device-gateway.md). See [`docs/backends/`](docs/backends/).

### Tier 3 — vision agent (optional)

With an OpenAI-compatible endpoint in `REQVERIFY_MODEL_BASE_URL`, `REQVERIFY_MODEL_API_KEY` and `REQVERIFY_MODEL`, `driver: vision_agent` observes, acts and emits a structured verdict with a full transcript. Guardrails require explicit sandbox/demo config, a non-empty host allowlist, step/budget caps, and refuse credential-shaped actions. Without an endpoint the same journey emits a manual checklist (`checklist.json` / `checklist.md`); after a human signs it, record it with `reqverify record --checklist signed.json` as a `manual` layer record. See [`docs/backends/vision-agent.md`](docs/backends/vision-agent.md).

## Layout

| Path | Purpose |
| --- | --- |
| `docs/design.md` | Architecture, contracts, layers, tiers, safety rules |
| `docs/handoff.md` | Implementation plan and acceptance criteria |
| `docs/backends/` | Per-backend install, env vars and limitations |
| `schemas/` | Versioned JSON Schemas for the manifest and run record |
| `src/reqverify/` | Stdlib-only core package (CLI, manifest, discovery, journeys, drivers/backends) |
| `examples/` | Runnable self-contained example projects used by the tests |
| `tests/` | Unittest suite + fixtures |

## License

Apache-2.0. See [`LICENSE`](LICENSE).
