"""`vision_agent` driver (Tier 3): optional model-guided exploratory runs.

Guardrails are in-process: explicit sandbox/demo config, host allowlist,
step and budget caps, credential refusal, full transcript, and no mutation of
the journey or its assertions.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib import error, parse, request

from .. import yaml_lite
from ..backends import make_backend
from ..records import secret_errors
from .base import Driver, DriverResult

_CREDENTIAL_KEY_RE = re.compile(r"(?i)(password|passwd|secret|token|cookie|authorization|api[_-]?key|credential)")
_CREDENTIAL_VALUE_RE = re.compile(
    r"(?i)(?:password|passwd|api[_-]?key|token|secret)\s*[=:]|\bbearer\s+\S|set-cookie\s*:"
)


class GuardrailError(ValueError):
    """Refusal raised when a vision-agent run violates a guardrail."""


def _host(url: str) -> str:
    return (parse.urlparse(url).hostname or "").lower()


def check_config_guardrails(config: dict[str, Any], journey: dict[str, Any], base_url: str) -> None:
    options = dict(config.get("options") or {})
    sandbox = options.get("sandbox") is True or journey.get("sandbox") is True
    demo = options.get("demo") is True or journey.get("demo") is True
    if not (sandbox or demo):
        raise GuardrailError(
            "vision_agent refuses to run without explicit sandbox/demo configuration "
            "(set options.sandbox: true or journey.sandbox: true)"
        )
    allowed = options.get("allowed_hosts") or []
    if not isinstance(allowed, list) or not allowed:
        raise GuardrailError("vision_agent requires an explicit non-empty allowed_hosts list")
    allowed_lower = {str(h).lower() for h in allowed}
    model_host = _host(base_url)
    if model_host not in allowed_lower:
        raise GuardrailError(f"model host {model_host!r} is not in allowed_hosts {sorted(allowed_lower)}")
    max_steps = int(options.get("max_steps", 10))
    if max_steps < 1:
        raise GuardrailError("max_steps must be >= 1")
    if secret_errors(journey):
        raise GuardrailError("journey contains credential-shaped input; refusing to run")


def check_action_guardrails(action: dict[str, Any], allowed_hosts: list[str]) -> None:
    if not isinstance(action, dict) or "type" not in action:
        raise GuardrailError(f"model returned an invalid action: {action!r}")
    raw = json.dumps(action)
    if _CREDENTIAL_VALUE_RE.search(raw):
        raise GuardrailError("refusing to type credential-shaped input")
    for key in action:
        if _CREDENTIAL_KEY_RE.search(str(key)):
            raise GuardrailError(f"refusing action with credential-bearing key {key!r}")
    text = " ".join(str(v) for v in action.values())
    if _CREDENTIAL_KEY_RE.search(text) and any(str(v) for v in action.values() if isinstance(v, str)):
        # e.g. selector: "input[type=password]" or field: "password"
        if re.search(r"(?i)password|secret|token|cookie", text):
            raise GuardrailError("refusing to act on a credential field")
    url = action.get("url")
    if isinstance(url, str) and url:
        host = _host(url)
        if host not in {str(h).lower() for h in allowed_hosts}:
            raise GuardrailError(f"action host {host!r} is not in allowed_hosts")


def _post_chat(base_url: str, model: str, api_key: str | None, messages: list[dict[str, Any]]) -> dict[str, Any]:
    payload = {"model": model, "messages": messages, "temperature": 0}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = base_url.rstrip("/") + "/chat/completions"
    req = request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (error.URLError, OSError, json.JSONDecodeError) as exc:
        raise ConnectionError(f"model request failed: {exc}") from exc


def _extract_content(response: dict[str, Any]) -> str:
    try:
        return str(response["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"unexpected model response shape: {response!r}") from exc


def _parse_json_content(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


class VisionAgentDriver(Driver):
    name = "vision_agent"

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
            raise FileNotFoundError(f"vision journey not found: {path}")
        journey = yaml_lite.parse(path.read_text(encoding="utf-8")) or {}
        if not isinstance(journey, dict):
            raise ValueError(f"vision journey must be a mapping: {path}")
        options = dict(config.get("options") or {})
        model_base_url = os.environ.get("REQVERIFY_MODEL_BASE_URL") or options.get("model_base_url")
        model_key = os.environ.get("REQVERIFY_MODEL_API_KEY")
        model = os.environ.get("REQVERIFY_MODEL") or options.get("model", "mock-model")

        run_dir.mkdir(parents=True, exist_ok=True)
        if not model_base_url:
            return self._manual_checklist(journey, variables, run_dir, path)

        check_config_guardrails(config, journey, str(model_base_url))
        allowed_hosts = list(options.get("allowed_hosts") or [])
        max_steps = int(options.get("max_steps", 10))
        max_calls = int(options.get("max_model_calls", max_steps * 2))
        if backend is None:
            backend_name = config.get("backend") or options.get("backend")
            if not backend_name:
                raise GuardrailError("vision_agent requires a device/browser backend (config.backend)")
            backend = make_backend(str(backend_name), config, run_dir)

        checks = journey.get("checks") or []
        if isinstance(checks, str):
            checks = [checks]
        journal = run_dir / "transcript.jsonl"
        transcript_entries: list[dict[str, Any]] = []

        def log(entry: dict[str, Any]) -> None:
            transcript_entries.append(entry)
            with journal.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        observation = backend.observe()
        log({"type": "observation", "observation": _sanitize(observation)})
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You verify acceptance checks by choosing safe UI actions. Reply with JSON only. "
                    'Either {"action": {"type": "...", ...}} or '
                    '{"verdict": "passed|failed|inconclusive", "reason": "...", "assertions": [...]}.'
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "checks": checks,
                        "journey_id": variables.get("journey_id"),
                        "platform": platform,
                        "observation": _sanitize(observation),
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        calls = 0
        steps = 0
        verdict: dict[str, Any] | None = None
        agent_error: str | None = None
        while calls < max_calls and steps <= max_steps:
            calls += 1
            try:
                response = _post_chat(str(model_base_url), str(model), model_key, messages)
                content = _extract_content(response)
            except (ConnectionError, ValueError) as exc:
                agent_error = str(exc)
                log({"type": "error", "error": agent_error})
                break
            log({"type": "model_response", "content": _sanitize(content)})
            try:
                parsed = _parse_json_content(content)
            except json.JSONDecodeError:
                agent_error = "model returned non-JSON content"
                log({"type": "error", "error": agent_error})
                break
            if not isinstance(parsed, dict):
                agent_error = "model returned a non-object JSON value"
                log({"type": "error", "error": agent_error})
                break
            if "verdict" in parsed:
                verdict = parsed
                break
            if "action" in parsed:
                if steps >= max_steps:
                    agent_error = "step cap exceeded"
                    break
                action = parsed["action"]
                try:
                    check_action_guardrails(action, allowed_hosts)
                except GuardrailError as exc:
                    log({"type": "guardrail_refusal", "error": str(exc)})
                    # Persist transcript before propagating the refusal.
                    return self._finish(
                        run_dir,
                        "error",
                        [{"name": "guardrail", "result": "error", "detail": str(exc)}],
                        None,
                        str(exc),
                        journal,
                        path,
                    )
                steps += 1
                try:
                    result = backend.act(action)
                except Exception as exc:
                    agent_error = f"action failed: {exc}"
                    log({"type": "error", "error": agent_error})
                    break
                log({"type": "action", "action": action, "result": _sanitize(result)})
                messages.append({"role": "assistant", "content": content})
                messages.append(
                    {
                        "role": "user",
                        "content": json.dumps({"action_result": _sanitize(result)}),
                    }
                )
                continue
            agent_error = "model response had neither action nor verdict"
            log({"type": "error", "error": agent_error})
            break

        if verdict is None and agent_error is None:
            agent_error = "model budget/step cap reached before a verdict"

        if verdict is None:
            return self._finish(
                run_dir,
                "error",
                [{"name": "vision_verdict", "result": "error", "detail": agent_error or "no verdict"}],
                None,
                agent_error,
                journal,
                path,
            )

        verdict_token = verdict.get("verdict")
        reason = str(verdict.get("reason", ""))
        raw_assertions = verdict.get("assertions")
        assertions: list[dict[str, Any]]
        if isinstance(raw_assertions, list) and raw_assertions:
            assertions = [
                {
                    "name": str(a.get("name", "assertion")),
                    "result": str(a.get("result", "error")),
                    "detail": str(a.get("detail", reason)),
                }
                for a in raw_assertions
                if isinstance(a, dict)
            ]
        else:
            mapped = {"passed": "passed", "failed": "failed", "inconclusive": "error"}.get(str(verdict_token), "error")
            assertions = [{"name": "vision_verdict", "result": mapped, "detail": reason}]
        if verdict_token == "passed" and all(a["result"] == "passed" for a in assertions):
            result = "passed"
        elif verdict_token == "failed":
            result = "failed"
        else:
            result = "error"
        log({"type": "verdict", "verdict": verdict_token, "reason": reason})
        return self._finish(run_dir, result, assertions, verdict, None, journal, path, reason)

    def _finish(
        self,
        run_dir: Path,
        result: str,
        assertions: list[dict[str, Any]],
        verdict: dict[str, Any] | None,
        error: str | None,
        journal: Path,
        journey_path: Path,
        reason: str = "",
    ) -> DriverResult:
        artifacts = [{"kind": "transcript", "path": "transcript.jsonl"}]
        if verdict is not None and isinstance(verdict.get("artifacts"), list):
            # Cited artifacts are recorded as references, not written by the model.
            artifacts.append({"kind": "cited_artifacts", "path": "cited_artifacts.json"})
            (Path(run_dir) / "cited_artifacts.json").write_text(
                json.dumps(verdict["artifacts"], indent=2), encoding="utf-8"
            )
        if error:
            (Path(run_dir) / "error.txt").write_text(error + "\n", encoding="utf-8")
            artifacts.append({"kind": "error", "path": "error.txt"})
        if not journal.exists():
            journal.write_text("", encoding="utf-8")
        assertions_with_meta = list(assertions)
        if reason:
            assertions_with_meta.append({"name": "vision_reason", "result": "passed", "detail": reason[:500]})
        return DriverResult(
            result=result,
            assertions=assertions_with_meta,
            artifacts=artifacts,
            error=error,
            requirement_ids=[],
        )

    def _manual_checklist(
        self, journey: dict[str, Any], variables: dict[str, str], run_dir: Path, journey_path: Path
    ) -> DriverResult:
        checks = journey.get("checks") or []
        if isinstance(checks, str):
            checks = [checks]
        if not checks:
            checks = [f"Verify {journey_path.stem} manually"]
        req_ids = [r for r in str(variables.get("requirement_ids", "")).split(",") if r]
        checklist = {
            "journey_id": variables.get("journey_id") or journey_path.stem,
            "platform": variables.get("platform", "local"),
            "requirement_ids": req_ids,
            "created_by": "reqverify vision_agent manual fallback",
            "items": [{"name": str(check), "checked": False, "evidence": None, "note": ""} for check in checks],
            "signer": None,
            "signed_at": None,
        }
        (run_dir / "checklist.json").write_text(json.dumps(checklist, indent=2), encoding="utf-8")
        (run_dir / "checklist.md").write_text(
            "# Manual checklist: "
            + str(checklist["journey_id"])
            + "\n\n"
            + "\n".join(f"- [ ] {item['name']}" for item in checklist["items"])
            + "\n\nSigner: __________________\n",
            encoding="utf-8",
        )
        return DriverResult(
            result="skipped",
            assertions=[
                {
                    "name": "manual_checklist_required",
                    "result": "skipped",
                    "detail": "no model endpoint configured; sign checklist.json and record it manually",
                }
            ],
            artifacts=[
                {"kind": "manual_checklist", "path": "checklist.json"},
                {"kind": "manual_checklist_markdown", "path": "checklist.md"},
            ],
        )


def _sanitize(value: Any) -> Any:
    """Redact secret-shaped values before writing transcript entries."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if _CREDENTIAL_KEY_RE.search(str(k)):
                out[k] = "[REDACTED]"
            else:
                out[k] = _sanitize(v)
        return out
    if isinstance(value, list):
        return [_sanitize(v) for v in value]
    if isinstance(value, str):
        if _CREDENTIAL_VALUE_RE.search(value):
            return "[REDACTED]"
        return value[:2000]
    return value
