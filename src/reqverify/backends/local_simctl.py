"""`local-simctl` backend wrapping `xcrun simctl` (macOS + Xcode only)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from .base import Backend, BackendUnavailable

HINT = "install Xcode and the iOS simulator (xcrun simctl is macOS-only)"


def require_tool(tool: str, hint: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise BackendUnavailable(f"{tool!r} not found on PATH; {hint}")
    return path


class LocalSimctlBackend(Backend):
    name = "local-simctl"

    def __init__(self, udid: str | None = None, artifact_dir: Path | str | None = None, tool: str = "xcrun"):
        self.xcrun = require_tool(tool, HINT)
        self.udid = udid
        self.artifact_dir = Path(artifact_dir) if artifact_dir else None
        self.last_screenshot: str | None = None

    def capabilities(self) -> dict[str, Any]:
        return {
            "screenshot": True,
            "tree": False,
            "actions": ["launch", "terminate", "open_url", "screenshot"],
        }

    def _run(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [self.xcrun, "simctl", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = action.get("type")
        udid = action.get("udid") or self.udid
        if not udid and kind != "list":
            raise ValueError("local-simctl action requires a simulator udid")
        if kind == "screenshot":
            path = action.get("path")
            if not path and self.artifact_dir:
                path = str(self.artifact_dir / f"{action.get('name', 'screenshot')}.png")
            if not path:
                raise ValueError("screenshot action requires a path")
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            proc = self._run("io", str(udid), "screenshot", str(path))
            if proc.returncode != 0:
                raise RuntimeError(f"simctl screenshot failed: {proc.stderr.strip()}")
            self.last_screenshot = str(path)
            return {"screenshot": str(path)}
        if kind == "launch":
            bundle = action.get("app_id") or action.get("bundle_id")
            if not bundle:
                raise ValueError("launch action requires app_id")
            proc = self._run("launch", str(udid), str(bundle))
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "terminate":
            bundle = action.get("app_id") or action.get("bundle_id")
            proc = self._run("terminate", str(udid), str(bundle))
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        if kind == "open_url":
            proc = self._run("openurl", str(udid), str(action.get("url", "")))
            return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
        raise BackendUnavailable(
            f"local-simctl backend does not support {kind!r}; "
            "use `maestro` with an MCP device backend or XCTest for UI input"
        )

    def observe(self) -> dict[str, Any]:
        return {"screenshot": self.last_screenshot, "tree": {"udid": self.udid, "backend": self.name}}
