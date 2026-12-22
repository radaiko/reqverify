"""`maestro-gateway` driver: run a Maestro YAML flow through a device gateway.

Unlike the `maestro` driver (which interprets a small command subset itself over a
backend), this driver hands the whole flow to the gateway's `flow` tool, i.e. to real
Maestro on a leased device. That supports the full Maestro language (selectors,
`optional`, `assertNotVisible`, `scrollUntilVisible`, `setLocation`, ...) at the cost
of requiring a device-gateway endpoint (env `REQVERIFY_GATEWAY_URL` / `_TOKEN`).

The flow file is the evidence description: `@req REQ-...` comments in it become the
record's requirement IDs, before/after screenshots are captured with `look screenshot`,
and the gateway's flow output is stored as `flow_output.json`.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..backends.base import BackendUnavailable
from ..backends.device_gateway import DeviceGatewayBackend
from .base import Driver, DriverResult

_TAG_RE = re.compile(r"@req\s+([A-Z][A-Z0-9_]*(?:-[A-Z0-9]+)*-\d+)")
_APP_ID_RE = re.compile(r"(?m)^appId:\s*(\S+)\s*$")
_INFRA_RE = re.compile(
    r"did not start up in time|no launcher activity found|Package .+ is not installed|"
    r"device (?:offline|not found)|not booted|no devices? (?:found|connected)",
    re.IGNORECASE,
)


def _infra_problem(raw: dict[str, Any]) -> str | None:
    """Return the matched infrastructure symptom from a gateway flow result, if any."""
    parts = [json.dumps(raw.get("structuredContent") or {})]
    parts.append(json.dumps(raw))
    for part in parts:
        match = _INFRA_RE.search(part)
        if match:
            return match.group(0)
    return None


def _startup_timeout(raw: dict[str, Any]) -> bool:
    return "did not start up in time" in json.dumps(raw).lower()


def _preflight_yaml(bundle_id: str) -> str:
    return f"appId: {bundle_id}\n---\n- launchApp\n"


def _platform_for(config: dict[str, Any], platform: str) -> str:
    options = config.get("options") or {}
    explicit = options.get("platform")
    if explicit:
        return str(explicit)
    surface = str(config.get("surface", ""))
    if surface == "simulator":
        return "ios"
    if surface in ("emulator", "device"):
        return "android"
    if platform in ("ios-sim", "ios", "simulator"):
        return "ios"
    if platform in ("android-emu", "android", "emulator"):
        return "android"
    raise RuntimeError(
        f"maestro-gateway cannot infer platform {platform!r}/{surface!r}; set options.platform"
    )


def _text_blocks(raw: dict[str, Any]) -> str:
    parts: list[str] = []
    for block in raw.get("content", []) or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "\n".join(parts).strip()


def _flow_outcome(raw: dict[str, Any]) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Normalize a gateway `flow` result into (result, assertions, parsed)."""
    structured = raw.get("structuredContent")
    parsed: dict[str, Any] = structured if isinstance(structured, dict) else {}
    text = _text_blocks(raw)
    if not parsed and text:
        try:
            decoded = json.loads(text)
            if isinstance(decoded, dict):
                parsed = decoded
        except json.JSONDecodeError:
            pass
    success: bool | None = None
    for key in ("passed", "success", "ok"):
        if isinstance(parsed.get(key), bool):
            success = parsed[key]
            break
    if success is None:
        status = str(parsed.get("status") or parsed.get("result") or parsed.get("state") or "").lower()
        if status in ("passed", "pass", "success", "succeeded", "ok", "completed"):
            success = True
        elif status in ("failed", "failure", "error", "timeout"):
            success = False
    if success is None and text:
        lowered = text.lower()
        if "passed" in lowered or "completed successfully" in lowered:
            success = True
        elif "failed" in lowered or "error" in lowered:
            success = False

    assertions: list[dict[str, Any]] = []
    steps = parsed.get("steps") or parsed.get("commands")
    if isinstance(steps, list):
        for idx, step in enumerate(steps):
            if isinstance(step, dict):
                name = str(step.get("name") or step.get("command") or f"step {idx}")
                status = str(step.get("status") or step.get("result") or "").lower()
                ok = status in ("passed", "ok", "success", "completed") or step.get("passed") is True
                detail = str(step.get("detail") or step.get("message") or "")
                assertions.append({"name": name, "result": "passed" if ok else "failed", "detail": detail})
    detail = text[:4000] if text else json.dumps(parsed)[:4000]
    if success is None:
        assertions.append(
            {"name": "flow", "result": "error", "detail": f"unrecognised flow result: {detail}"}
        )
        return "error", assertions, parsed
    assertions.append(
        {
            "name": "flow",
            "result": "passed" if success else "failed",
            "detail": detail if (not success or not assertions) else "",
        }
    )
    return ("passed" if success else "failed"), assertions, parsed


class MaestroGatewayDriver(Driver):
    name = "maestro-gateway"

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
        path = Path(flow_path)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            raise FileNotFoundError(f"Maestro flow not found: {path}")
        text = path.read_text(encoding="utf-8")
        requirement_ids = sorted(set(_TAG_RE.findall(text)))
        options = dict(config.get("options") or {})
        gateway_platform = _platform_for(config, platform)
        build_id = options.get("build_id") or os.environ.get("REQVERIFY_GATEWAY_BUILD_ID")
        serial = options.get("serial") or os.environ.get("REQVERIFY_GATEWAY_SERIAL")
        app_match = _APP_ID_RE.search(text)
        bundle_id = str(options.get("bundle_id") or (app_match.group(1) if app_match else "") or "") or None
        preflight = bool(options.get("preflight", False))
        retries = int(options.get("retries", 1))
        retry_delay = float(options.get("retry_delay", 5.0))

        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)

        assertions: list[dict[str, Any]] = []
        artifacts: list[dict[str, str]] = []
        backend: DeviceGatewayBackend | None = None
        try:
            backend = DeviceGatewayBackend(
                serial=str(serial) if serial else None,
                platform=gateway_platform,
                kind=str(options.get("kind", "simulator")),
                build_id=str(build_id) if build_id else None,
                bundle_id=bundle_id,
                artifact_dir=run_dir,
                url=options.get("url"),
            )
            if preflight and bundle_id:
                pre_raw = backend.run_flow(
                    _preflight_yaml(bundle_id), timeout_s=int(options.get("preflight_timeout", 180))
                )
                pre_ok, pre_assertions, _ = _flow_outcome(pre_raw)
                pre_problem = _infra_problem(pre_raw)
                if pre_ok != "passed" or pre_problem:
                    detail = pre_problem or (pre_assertions[-1].get("detail") if pre_assertions else "preflight failed")
                    assertions.append({"name": "preflight", "result": "error", "detail": str(detail)[:500]})
                    return DriverResult(
                        result="error",
                        assertions=assertions,
                        artifacts=artifacts,
                        error=f"gateway preflight failed: {str(detail)[:300]}",
                        requirement_ids=requirement_ids,
                        device_id=backend.serial,
                        host=str(backend.lease.get("node") or "") or None,
                        os_version=(
                            f"{backend.lease.get('platform')}-{backend.lease.get('kind', 'simulator')}"
                            if backend.lease.get("platform")
                            else None
                        ),
                    )
            before = run_dir / "screenshot_before.png"
            if backend.screenshot(before):
                artifacts.append({"kind": "screenshot_before", "path": "screenshot_before.png"})
            else:
                assertions.append(
                    {"name": "screenshot_before", "result": "error", "detail": "no image returned"}
                )

            env = options.get("env") if isinstance(options.get("env"), dict) else None
            raw = backend.run_flow(text, timeout_s=int(options.get("timeout", 600)), env=env)
            attempt = 0
            while _startup_timeout(raw) and attempt < retries:
                attempt += 1
                time.sleep(retry_delay)
                raw = backend.run_flow(text, timeout_s=int(options.get("timeout", 600)), env=env)
            after = run_dir / "screenshot_after.png"
            if backend.screenshot(after):
                artifacts.append({"kind": "screenshot_after", "path": "screenshot_after.png"})
            else:
                assertions.append(
                    {"name": "screenshot_after", "result": "error", "detail": "no image returned"}
                )

            result, flow_assertions, parsed = _flow_outcome(raw)
            problem = _infra_problem(raw)
            if problem and result == "failed":
                result = "error"
                flow_assertions.append(
                    {
                        "name": "environment",
                        "result": "error",
                        "detail": f"device infrastructure problem: {problem}",
                    }
                )
            assertions.extend(flow_assertions)

            output_path = run_dir / "flow_output.json"
            output_path.write_text(
                json.dumps({"result": parsed, "text": _text_blocks(raw)}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            artifacts.append({"kind": "flow_output", "path": "flow_output.json"})
        except (ConnectionError, RuntimeError, BackendUnavailable) as exc:
            assertions.append({"name": "gateway", "result": "error", "detail": str(exc)})
            return DriverResult(
                result="error",
                assertions=assertions,
                artifacts=artifacts,
                error=str(exc),
                requirement_ids=requirement_ids,
            )
        finally:
            if backend is not None:
                backend.close()

        device_id = None
        host = None
        os_version = None
        if backend is not None:
            device_id = backend.serial
            host = str(backend.lease.get("node") or "") or None
            meta = backend.lease
            os_version = str(meta.get("platform") or "") or None
            if os_version:
                os_version = f"{os_version}-{meta.get('kind', 'simulator')}"
        return DriverResult(
            result=result,
            assertions=assertions,
            artifacts=artifacts,
            requirement_ids=requirement_ids,
            device_id=device_id,
            host=host,
            os_version=os_version,
        )

