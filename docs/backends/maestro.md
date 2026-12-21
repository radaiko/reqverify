# Maestro driver

No Python dependencies; requires an external device backend (`mcp-http`, `local-simctl`,
`local-adb`) that can take screenshots and perform input actions.

## Flow YAML

```yaml
# @req REQ-ORD-1
appId: com.example.orders
---
- launchApp
- tapOn: "Add"
- inputText: "buy milk"
- assertVisible: "Welcome to Orders"
- takeScreenshot: added
```

Tags `@req REQ-...` in flow comments are added to the run record's requirement IDs.

## Behaviour

- `screenshot_before.png` and `screenshot_after.png` are always captured.
- `options.mutation_log: path/to/log.json` copies the app's mutation log into the run
  directory as `mutation_log.json` when present.
- `options.compare_baseline: true` compares the after screenshot with
  `verification/baselines/<platform>/<flow>.png` and emits `screenshot_diff.txt` on mismatch.
- Supported commands: `launchApp`, `tapOn`, `inputText`, `eraseText`, `back`,
  `assertVisible`, `takeScreenshot`, `swipe`, `scroll`, `waitForAnimationToEnd`,
  `hideKeyboard`, `pressKey`, `openLink`, `clearState`, `stopApp`. Unknown commands mark the
  record `error`.

## Limitations

`runFlow`, conditionals and JavaScript are not interpreted; use them only via external
Maestro if needed. Assertions read the backend's observed UI tree.
