# reqverify

Requirement-to-evidence verification: traceability, real-UI scenario runs and a per-layer verdict.

`reqverify` answers one question for a project: **is this requirement actually verified, and where is the evidence?**

It combines two inputs that are usually kept apart:

1. **Traceability** — which requirements exist and which tests or journeys claim to cover them.
2. **Execution evidence** — what actually ran, on which build, on which platform/surface, with what observable result and artifacts.

It never treats a tag, a unit test, or a hidden bridge call as proof that a user-visible requirement works. A requirement is only reported as verified when every evidence layer the project declares for it has passed on the same source revision.

## Status

Milestones 0 and 1 (skeleton, contracts and Tier 0 traceability/report) are implemented.
Tier 1 journeys (`run`, `init`) are planned for Milestone 2; see [`docs/handoff.md`](docs/handoff.md).
The core is stdlib-only; manifests are read with a bundled YAML-subset parser
(`yaml_lite.py`), and schemas are validated with a bundled JSON-Schema-subset validator.

```sh
PYTHONPATH=src python3 -m reqverify discover --json
PYTHONPATH=src python3 -m reqverify record --input results.junit.xml --format junit
PYTHONPATH=src python3 -m reqverify report
PYTHONPATH=src python3 -m reqverify check
```

## Intended use (Tier 0, no infrastructure)

```sh
uvx reqverify init                    # scaffold verification.yaml + an example journey
uvx reqverify discover                # requirement inventory + @req traceability
uvx reqverify report                  # matrix: untraced / tagged_not_executed / passed layers / failed
uvx reqverify check                   # exits non-zero when a required layer is missing
```

Everything is file-based: a manifest, scenario files and run records on disk. No server, no gateway, no model endpoint is required for Tier 0–1.

## Layout

| Path | Purpose |
| --- | --- |
| `docs/design.md` | Architecture, contracts, layers, tiers, safety rules |
| `docs/handoff.md` | Implementation plan and acceptance criteria |
| `AGENTS.md` | Rules for AI sessions working in this repo |
| `schemas/` | Versioned JSON Schemas for the manifest and run record |
| `src/reqverify/` | Stdlib-only core package (CLI, manifest, discovery, records, report, stub drivers/backends) |
| `tests/fixtures/` | Valid/invalid schema fixtures and the Tier 0 fixture project |
| `examples/` | Small self-contained projects the framework's own tests run against (to be added in Milestone 2) |

## License

Apache-2.0. See [`LICENSE`](LICENSE).
