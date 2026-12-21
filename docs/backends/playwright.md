# Playwright driver/backend

Optional extra:

```sh
pip install 'reqverify[browser]'
playwright install chromium
```

Without the package the run fails with an install hint and exit code 2 (not a traceback).

## Journey YAML

```yaml
path: index.html          # resolved relative to project root, opened as file:// URL
# or: url: "http://localhost:8000/"
steps:
  - assert_visible: "Verified by reqverify"
  - assert_text: "static site example"
  - click: "#submit"
  - fill:
      selector: "#name"
      value: "Ada"
```

The driver captures `screenshot_before.png` and `screenshot_after.png` in the run directory.
Opt in to baseline comparison with `options: {compare_baseline: true}`; baselines live in
`verification/baselines/<platform>/<journey>.png`. Mismatch or a missing baseline writes
`screenshot_diff.txt` and marks the run failed.

## Limitations

Headless Chromium by default (`options.headed: true` to show the window); no Firefox/WebKit
selection yet.
