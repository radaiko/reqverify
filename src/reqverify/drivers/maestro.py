"""`maestro` driver: executes Maestro YAML flows against a device backend."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .. import yaml_lite
from ..backends import make_backend
from .base import Driver, DriverResult
from .screenshots import compare_to_baseline

_TAG_RE = re.compile(r"@req\s+([A-Z][A-Z0-9_]*(?:-[A-Z0-9]+)*-\d+)")

_SUPPORTED_COMMANDS = {
    "launchApp",
    "tapOn",
    "inputText",
    "eraseText",
    "back",
    "assertVisible",
    "takeScreenshot",
    "swipe",
    "scroll",
    "waitForAnimationToEnd",
    "hideKeyboard",
    "pressKey",
    "openLink",
    "clearState",
    "stopApp",
}


def _flow_steps(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("steps"), list):
            return data["steps"]
        for doc in data.get("_docs", []):
            if isinstance(doc, list):
                return doc
    return []


def load_maestro_flow(path: Path) -> tuple[dict[str, Any], list[Any]]:
    text = path.read_text(encoding="utf-8")
    docs = yaml_lite.parse_multi(text)
    header: dict[str, Any] = {}
    steps: list[Any] = []
    for doc in docs:
        if isinstance(doc, dict) and not steps:
            header = doc
        elif isinstance(doc, list):
            steps = doc
        elif isinstance(doc, dict) and "steps" in doc:
            steps = list(doc["steps"])
    return header, steps


class MaestroDriver(Driver):
    name = "maestro"

    def execute(
        self,
        flow_path: str,
        *,
        root: Path,
        platform: str,
        config: dict[str, Any],
        variables: dict[str, str],
        run_dir: Path,
        workdir: Path,
        backend: Any = None,
    ) -> DriverResult:
        path = Path(flow_path)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            raise FileNotFoundError(f"Maestro flow not found: {path}")
        header, steps = load_maestro_flow(path)
        options = dict(config.get("options") or {})
        if backend is None:
            backend_name = config.get("backend") or options.get("backend") or "local-simctl"
            backend = make_backend(str(backend_name), config, run_dir)
        artifacts: list[dict[str, str]] = []
        assertions: list[dict[str, Any]] = []
        requirement_ids = sorted(set(_TAG_RE.findall(path.read_text(encoding="utf-8"))))

        run_dir.mkdir(parents=True, exist_ok=True)

        def screenshot(name: str) -> str | None:
            target = run_dir / f"{name}.png"
            try:
                backend.act({"type": "screenshot", "path": str(target), "name": name})
            except Exception as exc:
                assertions.append({"name": f"screenshot {name}", "result": "error", "detail": str(exc)})
                return None
            if target.exists():
                artifacts.append({"kind": name, "path": f"{name}.png"})
                return str(target)
            assertions.append({"name": f"screenshot {name}", "result": "error", "detail": "screenshot not produced"})
            return None

        before = screenshot("screenshot_before")
        result = "passed"
        app_id = header.get("appId")

        def fail(name: str, detail: str) -> None:
            nonlocal result
            result = "failed"
            assertions.append({"name": name, "result": "failed", "detail": detail})

        for idx, step in enumerate(steps):
            try:
                if isinstance(step, str):
                    command, arg = step, None
                elif isinstance(step, dict) and step:
                    command, arg = next(iter(step.items()))
                else:
                    fail(f"step {idx}", f"unsupported Maestro step: {step!r}")
                    continue
                if command == "launchApp":
                    bundle = arg.get("appId") if isinstance(arg, dict) else None
                    backend.act({"type": "launch", "app_id": bundle or app_id or ""})
                    assertions.append({"name": "launchApp", "result": "passed", "detail": str(bundle or app_id)})
                elif command in ("tapOn",):
                    text = arg.get("text") if isinstance(arg, dict) else arg
                    backend.act({"type": "tap", "text": text})
                    assertions.append({"name": "tapOn", "result": "passed", "detail": str(text)})
                elif command == "inputText":
                    backend.act({"type": "type", "text": str(arg)})
                    assertions.append({"name": "inputText", "result": "passed", "detail": "typed text"})
                elif command == "eraseText":
                    backend.act({"type": "key", "key": "DEL"})
                    assertions.append({"name": "eraseText", "result": "passed"})
                elif command == "back":
                    backend.act({"type": "key", "key": "BACK"})
                    assertions.append({"name": "back", "result": "passed"})
                elif command == "assertVisible":
                    wanted = arg.get("text") if isinstance(arg, dict) else arg
                    obs = backend.observe()
                    tree_text = json.dumps(obs.get("tree"), default=str)
                    ok = str(wanted) in tree_text
                    assertions.append(
                        {
                            "name": "assertVisible",
                            "result": "passed" if ok else "failed",
                            "detail": f"{wanted!r} " + ("visible" if ok else "not visible in tree"),
                        }
                    )
                    if not ok:
                        result = "failed"
                elif command == "takeScreenshot":
                    name = str(arg or f"step_{idx}")
                    target = run_dir / f"{name}.png"
                    backend.act({"type": "screenshot", "path": str(target), "name": name})
                    if target.exists():
                        artifacts.append({"kind": "screenshot", "path": f"{name}.png"})
                elif command in _SUPPORTED_COMMANDS:
                    backend.act({"type": command, **(arg if isinstance(arg, dict) else {"value": arg})})
                    assertions.append({"name": command, "result": "passed"})
                else:
                    assertions.append(
                        {"name": command, "result": "error", "detail": f"unsupported Maestro command {command!r}"}
                    )
                    result = "error"
            except Exception as exc:
                assertions.append({"name": f"step {idx} {command}", "result": "error", "detail": str(exc)})
                result = "error"

        after = screenshot("screenshot_after")
        if before and after and options.get("compare_baseline"):
            assertion, diff_artifact = compare_to_baseline(root, platform, path.stem, Path(after), run_dir)
            assertions.append(assertion)
            if diff_artifact:
                artifacts.append(diff_artifact)
            if assertion["result"] != "passed":
                result = "failed"

        mutation_log = options.get("mutation_log")
        if mutation_log:
            source = Path(str(mutation_log))
            if not source.is_absolute():
                source = root / source
            if source.exists():
                target = run_dir / "mutation_log.json"
                shutil.copyfile(source, target)
                artifacts.append({"kind": "mutation_log", "path": "mutation_log.json"})
        if not assertions:
            assertions = [{"name": "flow_completed", "result": "passed", "detail": str(len(steps)) + " steps"}]
        return DriverResult(
            result=result,
            assertions=assertions,
            artifacts=artifacts,
            requirement_ids=requirement_ids,
        )
