"""`command` driver: executes declarative journey files with command/http backends."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..backends.command import CommandBackend
from ..backends.http import HttpBackend
from ..journey import execute_journey, interpolate, load_journey
from .base import Driver, DriverResult


class CommandDriver(Driver):
    name = "command"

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
    ) -> DriverResult:
        journey_path = Path(flow_path)
        if not journey_path.is_absolute():
            journey_path = root / journey_path
        journey = load_journey(journey_path)
        options = dict(config.get("options") or {})
        vars_ = dict(journey.get("variables") or {})
        vars_.update(variables)
        vars_ = interpolate(vars_, vars_)
        vars_["workdir"] = str(workdir)
        vars_["run_dir"] = str(run_dir)
        vars_["root"] = str(root)
        vars_["platform"] = platform

        workdir.mkdir(parents=True, exist_ok=True)
        run_dir.mkdir(parents=True, exist_ok=True)
        base_url = config.get("base_url") or options.get("base_url") or ""
        env = {
            "REQVERIFY_ROOT": str(root),
            "REQVERIFY_WORKDIR": str(workdir),
            "REQVERIFY_RUN_DIR": str(run_dir),
        }
        command_backend = CommandBackend(cwd=workdir, env=env, timeout=float(options.get("timeout", 60)))
        http_backend = HttpBackend(
            base_url=str(interpolate(base_url, vars_)) if base_url else "",
            allow_external_hosts=bool(options.get("allow_external_hosts", False)),
            timeout=float(options.get("timeout", 15)),
        )
        execution = execute_journey(
            journey,
            workdir=workdir,
            command_backend=command_backend,
            http_backend=http_backend,
            variables=vars_,
        )
        artifacts: list[dict[str, str]] = []
        log_path = run_dir / "journey.log"
        log_path.write_text("".join(execution.logs), encoding="utf-8")
        artifacts.append({"kind": "log", "path": "journey.log"})
        if execution.error:
            err_path = run_dir / "error.txt"
            err_path.write_text(execution.error + "\n", encoding="utf-8")
            artifacts.append({"kind": "error", "path": "error.txt"})
        meta_path = run_dir / "execution.json"
        meta_path.write_text(
            json.dumps(
                {
                    "journey_file": str(journey_path),
                    "assertions": execution.assertions,
                    "error": execution.error,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        artifacts.append({"kind": "execution_summary", "path": "execution.json"})
        assertions = execution.assertions
        if not assertions and execution.result == "passed":
            assertions = [{"name": "journey_completed", "result": "passed", "detail": "no failing assertions"}]
        return DriverResult(
            result=execution.result,
            assertions=assertions,
            artifacts=artifacts,
            error=execution.error,
        )
