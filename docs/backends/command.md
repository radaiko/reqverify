# `command` backend and driver

No extra dependencies. Used by `driver: command` with `backend: command` on
`surface: process` (default layer `unit`).

## Journey YAML

```yaml
variables:
  greeting: "hello"
steps:
  - run: "printf '%s' '{{greeting}}' > out.txt"
    assert_exit: 0
    assert_stdout:
      contains: "hello"
  - read_file: out.txt
    assert_file_contains: "hello"
cleanup:
  - run: "rm -f out.txt"
```

Supported assertions: `assert_exit`, `assert_stdout` (string, `equals`, `contains`, `regex`),
`assert_stderr`, `assert_file_contains`, `assert_json_path` (path plus `equals`/`contains`).

## Behaviour

- Commands run in the journey's `workdir` (`verification/runs/<run_id>/work`).
- `{{variables}}` are interpolated through the whole step; unknown variables are an error.
- Cleanup always runs, even after a failure.
- Toolchain: only `sh` and standard POSIX utilities.
