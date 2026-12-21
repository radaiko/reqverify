# Handoff: implement reqverify

For: a fresh session opened in this project (`~/dev/reqverify`, repo `radaiko/reqverify`).
Read `AGENTS.md`, then `docs/design.md`, then this file. Do not change the architecture in
`docs/design.md` without an explicit owner decision recorded there.

Repository state to expect: empty scaffold on `main` — `LICENSE` (Apache-2.0), `README.md`,
`AGENTS.md`, `docs/design.md`, `docs/handoff.md`, `.gitignore`. No code yet.

## Ground rules

- Python 3.11+, **stdlib only in the core**; optional third-party deps only inside
  backends/drivers behind lazy imports and extras.
- File-based; core commands make no network calls (the `http` backend and the vision driver
  are the only things that talk to anything, and only when invoked).
- Schemas (`schemas/*.schema.json`) are the public contract; bump `schema_version` for any
  breaking change and note it in `docs/design.md`.
- No project names, no private hosts, no endpoints, no secrets in the repo. Connection
  details come from env vars only.
- Tests for parsers, schema validation and report logic are mandatory and must fail without
  the change. Fixtures under `tests/fixtures/`.
- Work on a branch, open a PR against `main`, never push to `main`, never force-push. Run
  the repo's checks before claiming done.

## Milestone 0 — skeleton and contracts

Deliverable: package importable, schemas v1 published, CLI stub.

1. `pyproject.toml` (`reqverify`, console script `reqverify`, `requires-python >= 3.11`,
   stdlib only, extras placeholders `browser`, `ios`, `android`, `mcp`), `src/reqverify/`
   layout, `Makefile` with `check` (lint + tests), `test`, `lint`.
2. `schemas/verification.schema.json` and `schemas/run-record.schema.json` matching
   `docs/design.md` §4. Include a small stdlib validator if `jsonschema` is not accepted
   as a dev dependency.
3. Package layout: `cli.py`, `manifest.py`, `discover.py`, `records.py`, `report.py`,
   `drivers/`, `backends/`.

Acceptance: `make check` green from a clean clone; schema fixtures cover valid and invalid
manifests/records (missing provenance, dirty record, secret-bearing record, missing
screenshot artifacts).

## Milestone 1 — Tier 0 (no infrastructure)

Deliverable: a project with only existing tests gets traceability and a report.

1. Requirement adapters: `markdown` (headings with an ID), `yaml` (list of `{id, text}`),
   `openspec` (`### Requirement: REQ-...` headings under `**/spec.md`). Each returns
   `{id, text, source_path, line}`.
2. Test-tag scanner: `@req REQ-...` attached to test definitions in Rust, Python, Kotlin,
   Swift, shell and YAML/Maestro flows; ignores build/output trees; reports dangling tags
   and tags on non-test code.
3. Result ingestion: JUnit XML, `cargo test`/`nextest` JSON, pytest JUnit. Map test IDs to
   `@req` tags → `unit` layer records.
4. `discover`, `record`, `report`, `check`:
   - statuses exactly as in design §4.3;
   - provisional records (`dirty` / not `pushed`) never count as verified;
   - `check` non-zero on any missing required layer;
   - human matrix + `--json`.

Acceptance: fixture project with 1 traced, 1 tagged-but-not-run, 1 dirty-passing and 1
missing requirement produces the four expected statuses; tests for every branch.

## Milestone 2 — Tier 1 (command and http)

Deliverable: declarative journeys that need nothing but a shell.

1. Journey file format (YAML): steps (`run`, `request`, `read_file`, `assert_exit`,
   `assert_stdout`, `assert_file_contains`, `assert_json_path`), variables, cleanup.
2. `command` backend (`observe` = exit code/stdout/stderr/files; `act` = run command) and
   the `command` driver. `run` records clean/committed provenance from git, `build_id`,
   tool versions, and writes `verification/runs/<run_id>/`.
3. `http` backend against a local base URL (no external hosts by default).
4. `init` scaffolds `verification.yaml` + one passing example journey for the detected
   requirement format.

Acceptance: `examples/cli-todo/` — a ~50-line CLI with 2 requirements and 2 journeys, one
passing, one deliberately failing — runs end to end via `uvx`/`python -m reqverify` and
the report shows one verified and one failed requirement.

## Milestone 3 — Tier 2 (rendered UI)

Deliverable: deterministic replay journeys on real surfaces.

1. Driver interface + backend interface finalized from what milestones 1–2 proved
   (`observe() -> {screenshot, tree}`, `act(action)`, `capabilities()`).
2. `maestro` driver (flow YAML, `@req` tags in comments, screenshots before/after,
   mutation-log artifact when the app provides one); `playwright` backend+driver as
   optional extra; `local-simctl` / `local-adb` backends wrap `xcrun simctl` / `adb` and
   must fail with a clear message when the toolchain is absent.
3. Screenshot comparison hook: baseline per platform in `verification/baselines/`, opt-in,
   reports diff artifacts rather than silently failing.
4. `mcp-http` backend (generic MCP over HTTP; endpoint + bearer from env) as optional extra.

Acceptance: `examples/static-site/` with a Playwright journey that asserts visible text
and a screenshot pair; on a machine without Playwright the same command fails with an
install hint, not a crash.

## Milestone 4 — Tier 3 (vision agent)

Deliverable: an optional, safe AI driver over any OpenAI-compatible endpoint.

1. `vision_agent` driver: `REQVERIFY_MODEL_BASE_URL`, `REQVERIFY_MODEL_API_KEY`,
   `REQVERIFY_MODEL`. Observe → structured action → act → assert against requirement text →
   structured verdict (`passed|failed|inconclusive`, cited artifacts).
2. In-process guardrails from design §6: explicit sandbox/demo config required, host
   allowlist, step/budget caps, transcript artifact, refuses credential input, never edits
   assertions or auto-repairs.
3. Manual-checklist fallback when no model endpoint is configured: renders the journey as
   a checklist with empty screenshot slots; a completed checklist can be recorded as a
   `manual` layer record.

Acceptance: with a mock model endpoint (scripted responses, no network), a journey produces
a valid run record and transcript; the guardrail tests prove refusal when sandbox mode is
off or a non-allowlisted host is requested.

## Milestone 5 — packaging and docs

- README quickstart per tier; `docs/backends/*.md` for each optional backend (install,
  env vars, limitations).
- `uvx reqverify init && uvx reqverify check` verified in a fresh container.
- CHANGELOG, release tag `v0.1.0` only with owner approval.

## What was deliberately left out

- No PyPI publish, release, CI workflow or branch protection without owner approval.
- No SnackPilot integration here — SnackPilot will consume a pinned revision later.
- No device farm, no homelab specifics, no telemetry.
