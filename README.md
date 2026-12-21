# reqverify

Requirement-to-evidence verification: traceability, real-UI scenario runs and a per-layer verdict.

`reqverify` answers one question for a project: **is this requirement actually verified, and where is the evidence?**

It combines two inputs that are usually kept apart:

1. **Traceability** — which requirements exist and which tests or journeys claim to cover them.
2. **Execution evidence** — what actually ran, on which build, on which platform/surface, with what observable result and artifacts.

It never treats a tag, a unit test, or a hidden bridge call as proof that a user-visible requirement works. A requirement is only reported as verified when every evidence layer the project declares for it has passed on the same source revision.

## Status

Pre-implementation. The architecture is settled in [`docs/design.md`](docs/design.md); the implementation plan for the first session is in [`docs/handoff.md`](docs/handoff.md). Nothing is built or validated yet.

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
| `schemas/` | Versioned JSON Schemas for the manifest and run record (to be added) |
| `examples/` | Small self-contained projects the framework's own tests run against (to be added) |

## License

Apache-2.0. See [`LICENSE`](LICENSE).
