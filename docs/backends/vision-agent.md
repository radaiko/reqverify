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

## Limitations

Vision input is whatever the backend's `observe()` returns; the driver sends the journey's
text checks plus observation summaries, not raw screenshots unless the backend's result
includes them.
