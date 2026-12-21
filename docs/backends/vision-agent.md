# Vision agent driver (Tier 3, optional)

Works against any OpenAI-compatible chat-completions endpoint. The driver is stdlib-only;
it talks to the model only when invoked and never edits assertions or auto-repairs code.

## Environment

```sh
export REQVERIFY_MODEL_BASE_URL="http://localhost:11434/v1"
export REQVERIFY_MODEL_API_KEY="..."    # optional; sent as bearer, never logged
export REQVERIFY_MODEL="model-name"
```

`options.model_base_url` is also accepted; the API key is read only from the environment.

## Journey YAML

```yaml
checks:
  - "The welcome screen is visible"
  - "Adding an item shows it in the list"
```

## Guardrails (in-process)

- Refuses to run without explicit sandbox/demo config (`options.sandbox: true` or
  `options.demo: true`, or `sandbox`/`demo` in the journey).
- Requires a non-empty `options.allowed_hosts`; the model host and any action URL must be in
  it.
- Caps: `options.max_steps` (default 10) and `options.max_model_calls`.
- Refuses credential-shaped actions (password fields, bearer tokens, `password=...` values)
  and redacts secret-shaped text in the transcript.
- Writes the full `transcript.jsonl` as a run artifact; model-cited artifact names are
  stored in `cited_artifacts.json`.
- Verdicts are `passed`, `failed` or `inconclusive`; anything else becomes an error.

## Manual checklist fallback

When no model endpoint is configured, the journey produces `checklist.json` and
`checklist.md` in the run directory and a `skipped` run. After a human checks every item and
fills `signer`, record it:

```sh
reqverify record --root . --checklist path/to/checklist.json --layer manual
```

Unchecked items or a missing signer are refused. The resulting `manual` layer record counts
as non-provisional evidence when clean and pushed.

## Observation input

The backend's `observe()` result is sent as JSON text; when it carries a `screenshot`
path to an existing image file, the driver also attaches that screenshot as an
`image_url` data URL so multimodal models can look at the rendered screen. The driver
re-observes (with a short settle delay) after every action, so the model judges the
result of its own interaction rather than the initial screen. Observation screenshots
are recorded as `observation_screenshot` artifacts and never embedded in the
transcript.

The `device-gateway` backend implements `observe()`/`act()` for simulator and emulator
sessions: `observe()` returns the accessibility tree (refs + coordinates) and a
screenshot; supported actions are `launch`, `tap` (`ref` or `x`/`y`), `type`, `key`,
`swipe` and `screenshot`.

## Limitations

Vision verdicts are model judgements, not deterministic replay: they belong in an
exploratory/manual layer, never as the only evidence for a required layer. Model
responses are non-deterministic and can mis-read or over-trust the tree; keep checks
explicit about the end state and review verdicts before recording them. The driver
does not capture a screenshot by itself — only backends whose `observe()` includes one
give the model pixels.
