# Design

Status: settled architecture, Milestones 0–1 (Tier 0) implemented. This document is
authoritative for contracts, tiers and safety rules.

## 1. Problem

Projects document requirements ("ordering at or after 09:00 is not allowed") and have
tests, but nothing reliably answers whether a requirement is *verified*:

- a `@req` tag on a unit test proves nothing about the rendered UI;
- a hidden call into the bridge is not a user journey;
- a simulator run on a dirty commit is not durable evidence;
- pass counts inflate coverage and hide untraced requirements.

`reqverify` joins requirement traceability with execution evidence collected on real
surfaces, and reports a fixed set of per-requirement statuses that cannot be inflated by
tags or unit tests alone.

## 2. Core concepts

| Concept | Definition |
| --- | --- |
| **Requirement** | An identified statement from the project's source of truth (`REQ-ORD-07`). Discovered by an adapter, never stored as a copy. |
| **Journey (scenario)** | A declared, executable check: setup, actions, observations, assertions. Belongs to one or more requirements and declares which layers must pass. |
| **Layer** | Evidence class: `unit`, `ui`, `simulator`, `emulator`, `physical-device`, `release`, `network-contract` (extensible via manifest). |
| **Surface** | Something that can be observed and acted on: a browser page, a simulator screen, a window, a process, an HTTP endpoint. |
| **Backend** | Implements `observe()` and `act()` for one kind of surface (Playwright, `xcrun simctl`, `adb`, OS accessibility, subprocess, HTTP, MCP-over-HTTP). |
| **Driver** | Executes a journey on a backend and produces a run record: `maestro`, `xctest`, `playwright`, `command`, `vision_agent`. |
| **Run record** | Immutable JSON record of one journey × surface × build, validated against `run-record.schema.json` on write. |
| **Report** | Pure function of manifest + run records. Recomputable at any time from files. |

## 3. Tiers

A project adopts at the rung it can support; each rung is useful on its own.

- **Tier 0 — traceability and report.** Requirement discovery + ingestion of existing test
  results (JUnit, cargo/nextest JSON, pytest, go test). `report` and `check` work with no
  automation at all.
- **Tier 1 — local automated journeys.** `command` and `http` backends: assert CLI output,
  exit codes, generated files, API responses. No browser or device.
- **Tier 2 — rendered UI journeys.** Browser / simulator / emulator / desktop
  accessibility backends, deterministic replay files (Maestro, Playwright, XCTest, shell).
- **Tier 3 — vision agent.** Optional exploratory/acceptance driver using any
  OpenAI-compatible model endpoint. Without a model, the same journey produces a manual
  checklist artifact that a human can sign off as an evidence layer.

## 4. Contracts

### 4.1 Manifest — `verification.yaml` (per project, `verification.schema.json`)

```yaml
schema_version: 1
requirements:
  source: openspec            # adapter kind: openspec | markdown | yaml | glob
  path: openspec/specs
  id_pattern: "REQ-[A-Z]+-\\d+"
test_roots:
  - src/core/tests
  - src/ui/model/tests
layers: [unit, ui, simulator, emulator, physical-device, release, network-contract]
journeys:
  - id: cutoff-order-blocked
    reqs: [REQ-ORD-07]
    required: [unit, ui, simulator, emulator]
    platforms:
      ios-sim:
        surface: simulator
        driver: maestro
        flow: verification/journeys/ios-cutoff-blocked.yaml
        backend: local-simctl
      android-emu:
        surface: emulator
        driver: maestro
        flow: verification/journeys/android-cutoff-blocked.yaml
        backend: local-adb
    asserts:
      - visible: "Bestellung geschlossen"
      - mutation_log: {count: 0}
      - screenshot_before_after: true
  - id: reminder-background-delivery
    reqs: [REQ-NTF-05]
    required: [unit, simulator, physical-device]
```

Requirements without an entry are `unclassified`. A journey only counts for a layer it
declares in `required`.

Optional top-level `not_applicable: [{req, reason}]` explicitly waives a requirement; the
report shows the only `not_applicable` status for it and `check` excludes it from scope.

### 4.2 Run record — `run-record.schema.json`

Required fields:

`schema_version, run_id, journey_id, requirement_ids, layer, platform, result,
assertions[], artifacts[], commit, dirty, pushed, build_id, host, device_id,
os_version, tool_versions{}, started_at, ended_at`

Rules:

- `result` ∈ `passed | failed | skipped | error`.
- A signed manual checklist is recorded as a `manual` layer record via
  `reqverify record --checklist <file>`; unchecked items or a missing signer are refused.
  This is additive to schema_version 1 (artifacts use kind `manual_checklist`).

- `dirty: true` or `pushed: false` ⇒ the record is **provisional**; `report`/`check` never
  count it as verified.
- A `passed` `ui`/`simulator`/`emulator`/`physical-device` record must reference existing
  before/after screenshot artifacts; records whose artifacts are missing fail validation.
- Known secret keys (`password`, `token`, `cookie`, `authorization`, `api_key`, …) and
  secret-shaped values (`bearer …`, `password=…`, `set-cookie:`) are rejected.
- Cross-platform evidence joins on `commit`; each platform keeps its own `build_id`.

### 4.3 Report statuses (fixed tokens)

`untraced`, `tagged_not_executed`, `unit_passed`, `simulator_emulator_passed`,
`physical_device_passed`, `release_passed`, `network_contract_passed`, `failed`,
`unclassified`, plus `not_applicable` only when the manifest says so explicitly.

A requirement is `verified` only when every declared required layer has a non-provisional
passing record on the same commit.

Status precedence implemented in `report.py`: `not_applicable` → `unclassified` for IDs
referenced (tags or manifest) but absent from the requirement source; otherwise a
requirement with no manifest journey entry is `untraced` (no tags) or `unclassified`
(tagged); with an entry, any non-provisional failing required layer is `failed`, passing
required layers show the highest achieved layer token (even if not yet verified), and no
non-provisional pass is `tagged_not_executed` (provisional-only evidence stays here and is
flagged `provisional`). `ui` maps to `simulator_emulator_passed`.

### 4.4 CLI

`reqverify init | discover | run | record | report | check`

- `check` exits non-zero when any in-scope requirement is missing a required layer.
- Exit codes and report tokens are stable public API.
- `--json` output for machine consumption; human output is a compact matrix.

## 5. Surfaces and backends

Backends implement `observe()` / `act()` (and `capabilities()`). The local set requires
only tools already on a developer machine or CI runner:

| Scenario | Surface | Backend | Requires |
| --- | --- | --- | --- |
| CLI / library | process | `command` | nothing |
| API / service | http | `http` | nothing |
| Web / docs site | browser | `playwright` | Playwright + browser |
| iOS app | simulator | `local-simctl` | macOS + Xcode |
| Android app | emulator | `local-adb` | Android SDK |
| Desktop app | window | `desktop` (OS accessibility + screenshot) | the OS |
| Remote device farm | device | `mcp-http` | any MCP device server (endpoint + bearer from env) |

A homelab device gateway is just one `mcp-http` endpoint — an optional backend, never a
requirement. Framework code must not know any specific gateway, host or network.

## 6. Vision agent (Tier 3)

- Talks to any OpenAI-compatible endpoint via `REQVERIFY_MODEL_BASE_URL` and a key env var.
- Loop: observe (accessibility tree preferred, screenshot for visual truth) → choose a
  structured action → act via the backend → assert against requirement text → emit a
  structured verdict with cited artifacts.
- Guardrails are in-process because there may be no policy server:
  - refuses to run without explicit sandbox/demo configuration;
  - host allowlist; no live credentials or real mutations;
  - step and budget caps;
  - full transcript (`transcript.jsonl`) saved as an artifact;
  - **never edits assertions, never auto-repairs a failing flow.** Its output is a verdict
    and optionally a *proposed* deterministic flow that a human reviews.
- AI-driven runs complement deterministic replay; they never replace it for a required
  layer unless the manifest says so (e.g. exploratory acceptance).

## 7. Test seam convention

Deadline-, credential- or notification-gated behaviour usually needs a debug-only control
surface in the app being tested: a manual clock, synthetic identity, demo backend, and a
mutation log of what was/wasn't sent. `reqverify` cannot provide this generically; it
specifies a convention (documented in the adopter's manifest and checked by a
`release-isolation` journey: the answer is the stripped release artifact, never an unset
env var).

## 8. Safety and provenance

- Bug-in-scope thinking: malformed requirement files, malformed run records, missing
  artifacts, dirty trees, secret leakage into records or transcripts.
- Never write secrets to records, logs or transcripts; redact on write, reject on read.
- Evidence is portable: a report is recomputable from files; merging runs from a laptop,
  a colleague and CI is collecting JSON.

## 9. Distribution

- Python package, stdlib core, optional extras per backend; `uvx`/`pipx` installable.
- `reqverify init` scaffolds the manifest and an example journey.
- `examples/` contains small self-contained projects (a CLI tool, a static web page) that
  the framework's own tests run end to end — they prove reusability and double as docs.
