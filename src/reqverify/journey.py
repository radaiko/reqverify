"""Declarative Tier 1 journey files and their step executor."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import yaml_lite
from .backends.base import Backend

_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


class JourneyError(ValueError):
    pass


@dataclass
class Execution:
    result: str = "passed"
    assertions: list[dict[str, Any]] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    artifacts: list[dict[str, str]] = field(default_factory=list)


def load_journey(path: Path | str) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        raise JourneyError(f"journey file not found: {path}")
    try:
        data = yaml_lite.parse(path.read_text(encoding="utf-8"))
    except yaml_lite.YamlError as exc:
        raise JourneyError(f"invalid journey YAML {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise JourneyError(f"journey file must be a mapping: {path}")
    return data


def interpolate(value: Any, variables: dict[str, str]) -> Any:
    if isinstance(value, str):

        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in variables:
                raise JourneyError(f"undefined variable {name!r} in {value!r}")
            return str(variables[name])

        return _VAR_RE.sub(repl, value)
    if isinstance(value, dict):
        return {k: interpolate(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate(v, variables) for v in value]
    return value


def _expect_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _eval_scalar(actual: Any, spec: Any) -> tuple[bool, str]:
    """Evaluate `value` or `{contains|equals|matches|not_contains|exists}`."""
    if isinstance(spec, dict):
        if "equals" in spec:
            return actual == spec["equals"], f"equals {spec['equals']!r}"
        if "contains" in spec:
            return spec["contains"] in (actual or ""), f"contains {spec['contains']!r}"
        if "not_contains" in spec:
            return spec["not_contains"] not in (actual or ""), f"not_contains {spec['not_contains']!r}"
        if "matches" in spec:
            return re.search(str(spec["matches"]), str(actual or "")) is not None, f"matches {spec['matches']!r}"
        if "exists" in spec:
            return (actual is not None) == bool(spec["exists"]), f"exists {spec['exists']!r}"
        raise JourneyError(f"unsupported assertion spec: {spec!r}")
    return spec in (actual or ""), f"contains {spec!r}"


def _get_path(data: Any, path: str) -> tuple[bool, Any]:
    current = data
    for part in [p for p in str(path).split(".") if p]:
        if isinstance(current, dict):
            if part not in current:
                return False, None
            current = current[part]
        elif isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError):
                return False, None
        else:
            return False, None
    return True, current


def _json_path_assertion(actual_json: Any, spec: Any, name_prefix: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for item in _expect_list(spec):
        if isinstance(item, str):
            item = {"path": item, "exists": True}
        path = item.get("path", "")
        found, value = _get_path(actual_json, path)
        if "exists" in item:
            ok = found == bool(item["exists"])
            detail = f"{path} exists={found}"
        elif not found:
            ok = False
            detail = f"{path} missing"
        elif "equals" in item:
            ok = value == item["equals"]
            detail = f"{path}={value!r} expected {item['equals']!r}"
        elif "contains" in item:
            ok = item["contains"] in (value if isinstance(value, str) else str(value))
            detail = f"{path} contains {item['contains']!r}"
        else:
            ok = True
            detail = f"{path}={value!r}"
        results.append(
            {"name": f"{name_prefix} json_path {path}", "result": "passed" if ok else "failed", "detail": detail}
        )
    return results


class StepExecutor:
    def __init__(
        self,
        workdir: Path,
        command_backend: Backend | None,
        http_backend: Backend | None,
        variables: dict[str, str],
        execution: Execution,
    ):
        self.workdir = Path(workdir)
        self.command = command_backend
        self.http = http_backend
        self.variables = variables
        self.execution = execution
        self.last_run: dict[str, Any] | None = None
        self.last_file: str | None = None
        self.last_response: dict[str, Any] | None = None

    def _assert(self, name: str, ok: bool, detail: str = "") -> None:
        self.execution.assertions.append({"name": name, "result": "passed" if ok else "failed", "detail": detail})
        if not ok:
            self.execution.result = "failed"

    def _log(self, text: str) -> None:
        self.execution.logs.append(text)

    def _apply_run_assertions(self, step: dict[str, Any], run: dict[str, Any]) -> None:
        if "assert_exit" in step:
            expected = _expect_list(step["assert_exit"])
            actual = run.get("exit_code")
            self._assert(f"assert_exit {expected}", actual in expected, f"exit_code={actual}")
        if "assert_stdout" in step:
            ok, detail = _eval_scalar(run.get("stdout", ""), step["assert_stdout"])
            self._assert("assert_stdout", ok, detail)
        if "assert_stderr" in step:
            ok, detail = _eval_scalar(run.get("stderr", ""), step["assert_stderr"])
            self._assert("assert_stderr", ok, detail)

    def run_step(self, step: dict[str, Any], cleanup: bool = False) -> None:
        if self.command is None:
            raise JourneyError("command backend is not available")
        command = interpolate(step["run"], self.variables)
        action: dict[str, Any] = {"type": "run", "command": command}
        if "cwd" in step:
            action["cwd"] = interpolate(step["cwd"], self.variables)
        if "env" in step:
            action["env"] = interpolate(step["env"], self.variables)
        if "timeout" in step:
            action["timeout"] = step["timeout"]
        result = self.command.act(action)
        self.last_run = result
        self._log(
            f"$ {command}\n[exit {result.get('exit_code')}]\n--- stdout ---\n{result.get('stdout', '')}"
            f"--- stderr ---\n{result.get('stderr', '')}\n"
        )
        if not cleanup:
            self._apply_run_assertions(step, result)

    def request_step(self, step: dict[str, Any]) -> None:
        if self.http is None:
            raise JourneyError("http backend is not available")
        spec = interpolate(step["request"], self.variables)
        if not isinstance(spec, dict):
            raise JourneyError("request step must be a mapping with method/url")
        action = {"type": "request", **spec}
        response = self.http.act(action)
        self.last_response = response
        self._log(
            f"HTTP {spec.get('method', 'GET')} {response.get('url', spec.get('url'))} -> {response.get('status')}\n"
        )
        if "assert_status" in step:
            expected = _expect_list(step["assert_status"])
            status = response.get("status")
            self._assert(f"assert_status {expected}", status in expected, f"status={status}")
        if "assert_body_contains" in step:
            ok, detail = _eval_scalar(response.get("body", ""), step["assert_body_contains"])
            self._assert("assert_body_contains", ok, detail)
        if "assert_json_path" in step:
            for assertion in _json_path_assertion(response.get("json"), step["assert_json_path"], "response"):
                self._assert(assertion["name"], assertion["result"] == "passed", assertion["detail"])

    def read_file_step(self, step: dict[str, Any]) -> None:
        path = interpolate(step["read_file"], self.variables)
        target = Path(path)
        if not target.is_absolute():
            target = self.workdir / target
        if not target.is_file():
            self._assert(f"read_file {path}", False, "file not found")
            self.last_file = None
            return
        self.last_file = target.read_text(encoding="utf-8", errors="replace")
        if "assert_file_contains" in step:
            ok, detail = _eval_scalar(self.last_file, step["assert_file_contains"])
            self._assert("assert_file_contains", ok, detail)
        if "assert_file_equals" in step:
            self._assert(
                "assert_file_equals",
                self.last_file == step["assert_file_equals"],
                "content equality",
            )
        if "assert_json_path" in step:
            try:
                parsed = json.loads(self.last_file)
            except json.JSONDecodeError:
                parsed = None
            for assertion in _json_path_assertion(parsed, step["assert_json_path"], f"file {path}"):
                self._assert(assertion["name"], assertion["result"] == "passed", assertion["detail"])

    def standalone_assert(self, step: dict[str, Any]) -> None:
        if "assert_exit" in step:
            if self.last_run is None:
                raise JourneyError("assert_exit without a preceding run step")
            self._apply_run_assertions({"assert_exit": step["assert_exit"]}, self.last_run)
        if "assert_stdout" in step:
            if self.last_run is None:
                raise JourneyError("assert_stdout without a preceding run step")
            self._apply_run_assertions({"assert_stdout": step["assert_stdout"]}, self.last_run)
        if "assert_file_contains" in step:
            if self.last_file is None:
                self._assert("assert_file_contains", False, "no file read before assertion")
            else:
                ok, detail = _eval_scalar(self.last_file, step["assert_file_contains"])
                self._assert("assert_file_contains", ok, detail)
        if "assert_json_path" in step:
            if self.last_response is not None:
                for assertion in _json_path_assertion(
                    self.last_response.get("json"), step["assert_json_path"], "response"
                ):
                    self._assert(assertion["name"], assertion["result"] == "passed", assertion["detail"])
            elif self.last_file is not None:
                try:
                    parsed = json.loads(self.last_file)
                except json.JSONDecodeError:
                    parsed = None
                for assertion in _json_path_assertion(parsed, step["assert_json_path"], "file"):
                    self._assert(assertion["name"], assertion["result"] == "passed", assertion["detail"])
            else:
                raise JourneyError("assert_json_path without a preceding request or read_file step")

    def execute_step(self, step: dict[str, Any], cleanup: bool = False) -> None:
        if not isinstance(step, dict):
            raise JourneyError(f"step must be a mapping, got {type(step).__name__}")
        step = interpolate(step, self.variables)
        if "run" in step:
            self.run_step(step, cleanup=cleanup)
        elif "request" in step:
            self.request_step(step)
        elif "read_file" in step:
            self.read_file_step(step)
        elif any(k in step for k in ("assert_exit", "assert_stdout", "assert_file_contains", "assert_json_path")):
            self.standalone_assert(step)
        else:
            raise JourneyError(f"unsupported step: {step!r}")


def execute_journey(
    journey: dict[str, Any],
    *,
    workdir: Path,
    command_backend: Backend | None,
    http_backend: Backend | None,
    variables: dict[str, str],
) -> Execution:
    execution = Execution()
    executor = StepExecutor(workdir, command_backend, http_backend, variables, execution)
    try:
        for step in journey.get("setup", []) or []:
            executor.execute_step(step)
        for step in journey.get("steps", []) or []:
            executor.execute_step(step)
    except (JourneyError, ValueError, PermissionError, ConnectionError, OSError) as exc:
        execution.result = "error"
        execution.error = str(exc)
        execution.assertions.append({"name": "execution", "result": "error", "detail": str(exc)})
    finally:
        for step in journey.get("cleanup", []) or []:
            if isinstance(step, dict) and "run" in step:
                try:
                    executor.run_step(step, cleanup=True)
                except Exception as exc:  # cleanup errors must not mask the verdict
                    execution.logs.append(f"cleanup error: {exc}\n")
    return execution
