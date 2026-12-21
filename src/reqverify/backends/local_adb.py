"""`local-adb` backend wrapping `adb` (Android SDK only)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .base import Backend, BackendUnavailable

HINT = "install the Android SDK platform-tools and put `adb` on PATH"


class LocalAdbBackend(Backend):
    name = "local-adb"

    def __init__(self, serial: str | None = None, artifact_dir: Path | str | None = None, tool: str = "adb"):
        self.adb = shutil.which(tool)
        if not self.adb:
            raise BackendUnavailable(f"{tool!r} not found on PATH; {HINT}")
        self.serial = serial
        self.artifact_dir = Path(artifact_dir) if artifact_dir else None
        self.last_screenshot: str | None = None

    def capabilities(self) -> dict[str, Any]:
        return {
            "screenshot": True,
            "tree": True,
            "actions": ["launch", "tap", "type", "key", "screenshot", "open_url"],
        }

    def _run(self, *args: str, timeout: float = 30.0, binary: bool = False):
        cmd = [self.adb]
        if self.serial:
            cmd.extend(["-s", self.serial])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=not binary, timeout=timeout, check=False)

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = action.get("type")
        if kind == "screenshot":
            path = action.get("path")
            if not path and self.artifact_dir:
                path = str(self.artifact_dir / f"{action.get('name', 'screenshot')}.png")
            if not path:
                raise ValueError("screenshot action requires a path")
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            proc = self._run("exec-out", "screencap", "-p", binary=True)
            if proc.returncode != 0:
                raise RuntimeError("adb screencap failed")
            Path(path).write_bytes(proc.stdout)
            self.last_screenshot = str(path)
            return {"screenshot": str(path)}
        if kind == "tap":
            proc = self._run("shell", "input", "tap", str(action.get("x", 0)), str(action.get("y", 0)))
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "type":
            text = str(action.get("text", "")).replace(" ", "%s")
            proc = self._run("shell", "input", "text", text)
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "key":
            proc = self._run("shell", "input", "keyevent", str(action.get("key", "")))
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "launch":
            component = action.get("component") or action.get("app_id")
            if not component:
                raise ValueError("launch action requires app_id/component")
            proc = self._run("shell", "monkey", "-p", str(component), "-c", "android.intent.category.LAUNCHER", "1")
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "open_url":
            proc = self._run(
                "shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", str(action.get("url", ""))
            )
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        raise ValueError(f"local-adb backend does not support action {kind!r}")

    def observe(self) -> dict[str, Any]:
        tree: Any = {"backend": self.name, "serial": self.serial}
        proc = self._run("shell", "uiautomator", "dump", "/sdcard/window_dump.xml")
        if proc.returncode == 0:
            cat = self._run("exec-out", "cat", "/sdcard/window_dump.xml")
            if cat.returncode == 0:
                tree = {"backend": self.name, "serial": self.serial, "xml": cat.stdout}
        return {"screenshot": self.last_screenshot, "tree": tree}
