# reqverify — agent instructions

`reqverify` is a standalone, reusable requirement-verification framework: requirement
discovery, scenario execution on real surfaces, immutable run records, and a per-layer
verdict report. It was extracted from SnackPilot's verification work but must contain
**no project-specific knowledge** and **no private infrastructure references**.

## Source of truth

- `docs/design.md` is authoritative for architecture, contracts, tiers and safety rules.
- `docs/handoff.md` is the implementation plan; read it before the first change.
- When code and docs disagree, treat it as a defect in one of them and resolve it explicitly.

## Rules

- **Python 3.11+, standard-library only in the core.** Backends and drivers that need
  third-party packages live behind optional extras (`reqverify[browser]`, `[ios]`,
  `[android]`) and are imported lazily. Adding a dependency needs explicit approval.
- **File-based by design.** No database, no server, no network calls from core commands.
- **No secrets, no private hosts.** Never commit endpoints, keys, node names, tokens or
  cookies. Backends read connection details from environment variables only.
- **Schemas are the public API.** Change `schemas/*.schema.json` only with a
  `schema_version` bump and a migration note in `docs/design.md`.
- **Tests first for parsers and report logic.** Every behaviour that affects a verdict
  gets a test that fails without the change. Fixtures live under `tests/fixtures/`.
- **No project names in framework code.** If something is specific to one adopter, it
  belongs in that project's `verification.yaml` or in an example.
- Work on a branch, open a PR against `main`, never push to `main` directly, never
  force-push.
- Update `docs/design.md` when a decision changes; do not let docs drift.

## Commands

To be defined by the first implementation task (expected: `make check`, `make test`,
`make lint`). Do not claim a check you did not run.

## Boundaries

Never, without explicit approval in the conversation:

- add runtime dependencies to the core
- edit `LICENSE`, publish to PyPI, create releases or tags
- commit real credentials, live responses, private hostnames or screenshots from live data
