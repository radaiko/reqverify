# `local-adb` backend

Wraps `adb`. Requires Android SDK platform-tools on `PATH`; no extra Python dependency.
Missing `adb` raises `BackendUnavailable` with an install hint.

## Configuration

```yaml
platforms:
  android:
    surface: emulator
    driver: maestro
    backend: local-adb
    options:
      serial: "emulator-5554"
```

## Actions

`launch` (package/component), `tap` (x/y), `type` (text, spaces escaped), `key`
(keyevent), `open_url`, `screenshot` (`adb exec-out screencap -p`).

`observe()` returns the last screenshot plus the `uiautomator dump` XML tree when available.

## Limitations

Only one serial at a time; does not lease/start emulators. XML tree dump can be slow on
animations.
