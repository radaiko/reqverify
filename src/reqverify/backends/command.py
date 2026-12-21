"""`command` backend: runs local processes and observes exit code/stdout/stderr/files."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .base import Backend


class CommandBackend(Backend):
    name = "command"

    def __init__(self, cwd: Path, env: dict[str, str] | None = None, timeout: float = 60.0):
        self.cwd = Path(cwd)
        self.base_env = env or {}
        self.timeout = timeout
        self.last: dict[str, Any] | None = None

    def capabilities(self) -> dict[str, Any]:
        return {"screenshot": False, "tree": True, "actions": ["run"]}

    def _files(self) -> list[str]:
        if not self.cwd.is_dir():
            return []
        return sorted(p.relative_to(self.cwd).as_posix() for p in self.cwd.rglob("*") if p.is_file())[:200]

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        if action.get("type") != "run":
            raise ValueError(f"command backend does not support action {action.get('type')!r}")
        command = str(action["command"])
        cwd = Path(action.get("cwd") or self.cwd)
        if not cwd.is_absolute():
            cwd = self.cwd / cwd
        cwd.mkdir(parents=True, exist_ok=True)
        env = dict(self.base_env)
        env.update({str(k): str(v) for k, v in (action.get("env") or {}).items()})
        timeout = float(action.get("timeout", self.timeout))
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=cwd,
                env=env or None,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            result = {
                "exit_code": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "files": self._files(),
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            result = {
                "exit_code": 124,
                "stdout": out,
                "stderr": f"{err}command timed out after {timeout}s",
                "files": self._files(),
                "timed_out": True,
            }
        self.last = result
        return result

    def observe(self) -> dict[str, Any]:
        tree = dict(self.last) if self.last else {"exit_code": None, "stdout": "", "stderr": "", "files": self._files()}
        return {"screenshot": None, "tree": tree}
