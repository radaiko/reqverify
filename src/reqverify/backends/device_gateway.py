"""`device-gateway` backend: MCP-over-HTTP client for a device-gateway server.

Any server exposing these MCP tools can be driven:

- `acquire` / `release` lease a simulator or allowlisted physical device;
- `app` installs a build (by `build_id`) and launches/terminates/clears an app;
- `look` returns the UI element tree, a screenshot, logs or crashes;
- `act` performs input actions (tap by element ref or coordinates, type, key, swipe);
- `flow` runs a Maestro YAML flow on the leased device.

Configuration comes from the environment only:

    REQVERIFY_GATEWAY_URL     e.g. http://gateway-host:30880/mcp
    REQVERIFY_GATEWAY_TOKEN   bearer token (never written to records or transcripts)

Stdlib only. The transport is MCP "streamable HTTP": JSON-RPC requests answered
with either a JSON body or an SSE stream, with the session id carried in the
`Mcp-Session-Id` header returned by `initialize`.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .base import Backend, BackendUnavailable


def _parse_body(raw: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            payload = line[5:].strip()
            if not payload:
                continue
            try:
                messages.append(json.loads(payload))
            except json.JSONDecodeError:
                continue
    if not messages and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            messages.append(parsed)
        elif isinstance(parsed, list):
            messages.extend(m for m in parsed if isinstance(m, dict))
    return messages


class DeviceGatewayClient:
    """Minimal MCP streamable-HTTP client for the device-gateway tool surface."""

    def __init__(self, url: str, token: str | None = None, timeout: float = 120.0) -> None:
        if not url:
            raise BackendUnavailable(
                "device-gateway backend requires an endpoint; set REQVERIFY_GATEWAY_URL"
            )
        self.url = url
        self._token = token if token is not None else os.environ.get("REQVERIFY_GATEWAY_TOKEN")
        self.timeout = timeout
        self._id = 0
        self._session: str | None = None
        self._initialize()

    def _post(self, method: str, params: dict[str, Any] | None, *, notify: bool = False) -> list[dict[str, Any]]:
        self._id += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            body["id"] = self._id
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        request = urllib.request.Request(
            self.url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    self._session = session
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise ConnectionError(f"device-gateway HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ConnectionError(f"device-gateway call failed: {exc}") from exc
        return _parse_body(raw)

    def _initialize(self) -> None:
        messages = self._post(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "reqverify", "version": "0.1"},
            },
        )
        if not any("result" in message for message in messages):
            raise ConnectionError(f"device-gateway initialize failed: {messages[:1]}")
        try:
            self._post("notifications/initialized", {}, notify=True)
        except ConnectionError:
            # Some gateways reject the notification; the session is already open.
            pass

    def call_raw(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        messages = self._post("tools/call", {"name": tool, "arguments": arguments or {}})
        for message in messages:
            if message.get("id") != self._id:
                continue
            if "error" in message:
                raise RuntimeError(f"device-gateway {tool} error: {message['error']}")
            result = message.get("result")
            if not isinstance(result, dict):
                raise RuntimeError(f"device-gateway {tool}: unexpected result {result!r}")
            if result.get("isError"):
                text = " ".join(
                    block.get("text", "") for block in result.get("content", []) if isinstance(block, dict)
                )
                raise RuntimeError(f"device-gateway {tool} failed: {text.strip()[:400]}")
            return result
        raise RuntimeError(f"device-gateway {tool}: no response to request {self._id}")

    def call(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self.call_raw(tool, arguments)
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        for block in result.get("content", []):
            if isinstance(block, dict) and block.get("type") == "text":
                try:
                    parsed = json.loads(block.get("text", ""))
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    return parsed
        return {}


class DeviceGatewayBackend(Backend):
    """Backend bound to one leased device; implements `observe()` / `act()`."""

    name = "device-gateway"

    def __init__(
        self,
        *,
        serial: str | None = None,
        platform: str | None = None,
        kind: str = "simulator",
        build_id: str | None = None,
        bundle_id: str | None = None,
        artifact_dir: Path | None = None,
        url: str | None = None,
        token: str | None = None,
    ) -> None:
        self.url = url or os.environ.get("REQVERIFY_GATEWAY_URL") or ""
        self._token = token
        self.client = DeviceGatewayClient(self.url, token)
        self.artifact_dir = Path(artifact_dir) if artifact_dir else Path(".")
        self.bundle_id = bundle_id
        self._leased = False
        self.serial = serial
        self.lease: dict[str, Any] = {}
        if not self.serial:
            if not platform:
                raise BackendUnavailable("device-gateway needs a serial or a platform to acquire")
            lease = self.client.call("acquire", {"platform": platform, "kind": kind})
            self.lease = lease
            self.serial = str(lease.get("serial") or "")
            if not self.serial:
                raise BackendUnavailable(f"device-gateway acquire returned no serial: {lease}")
            self._leased = True
        if build_id:
            self.client.call("app", {"serial": self.serial, "action": "install", "build_id": build_id})
        self._last_tree: Any = None
        self._observe_count = 0
        self.install_verified: bool | None = None
        if build_id and bundle_id:
            try:
                self.verify_installed(bundle_id)
            except Exception:
                self.close()
                raise

    def capabilities(self) -> dict[str, Any]:
        return {"screenshot": True, "tree": True, "actions": ["tap", "type", "key", "swipe"]}

    def installed_packages_text(self) -> str:
        result = self.client.call_raw("app", {"serial": self.serial, "action": "list"})
        parts: list[str] = []
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            if isinstance(structured.get("text"), str):
                parts.append(structured["text"])
            parts.append(json.dumps(structured))
        for block in result.get("content", []) or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(p for p in parts if p)

    def verify_installed(self, bundle_id: str) -> bool:
        """Confirm the package is really on the device; gateway `install` may no-op silently."""
        text = self.installed_packages_text()
        if bundle_id in text:
            self.install_verified = True
            return True
        self.install_verified = False
        listing = text.strip()[:400] or "empty app list"
        raise BackendUnavailable(
            f"app install did not take effect: package {bundle_id} is not installed on "
            f"{self.serial} (gateway app list: {listing})"
        )

    def elements(self) -> Any:
        result = self.client.call("look", {"serial": self.serial, "what": "elements"})
        self._last_tree = result
        return result

    def screenshot(self, path: Path) -> bool:
        result = self.client.call_raw("look", {"serial": self.serial, "what": "screenshot"})
        for block in result.get("content", []):
            if isinstance(block, dict) and block.get("type") == "image" and block.get("data"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(base64.b64decode(block["data"]))
                return True
        return False

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        kind = action.get("type")
        if kind == "screenshot":
            target = Path(str(action.get("path") or self.artifact_dir / "screenshot.png"))
            return {"saved": self.screenshot(target), "path": str(target)}
        if kind == "launch":
            app_id = action.get("app_id") or self.bundle_id
            return self.client.call(
                "app", {"serial": self.serial, "action": "launch", "bundle_id": app_id}
            )
        if kind == "tap":
            actions: list[dict[str, Any]] = []
            if action.get("x") is not None and action.get("y") is not None:
                actions.append({"type": "tap", "x": action["x"], "y": action["y"]})
            elif action.get("ref"):
                actions.append({"type": "tap", "ref": action["ref"]})
            else:
                raise RuntimeError("tap needs x/y or ref")
            return self.client.call("act", {"serial": self.serial, "actions": actions})
        if kind == "type":
            return self.client.call(
                "act", {"serial": self.serial, "actions": [{"type": "type", "text": str(action.get("text", ""))}]}
            )
        if kind == "key":
            return self.client.call(
                "act", {"serial": self.serial, "actions": [{"type": "key", "button": str(action.get("key", ""))}]}
            )
        if kind == "swipe":
            entry: dict[str, Any] = {"type": "swipe"}
            for key in ("direction", "distance"):
                if action.get(key) is not None:
                    entry[key] = action[key]
            return self.client.call("act", {"serial": self.serial, "actions": [entry]})
        raise RuntimeError(f"unsupported device-gateway action: {kind!r}")

    def run_flow(self, yaml_text: str, *, timeout_s: int = 600, env: dict[str, str] | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"serial": self.serial, "yaml": yaml_text, "timeout_s": int(timeout_s)}
        if env:
            args["env"] = env
        return self.client.call_raw("flow", args)

    def observe(self) -> dict[str, Any]:
        self._observe_count += 1
        shot = self.artifact_dir / f"observe-{self._observe_count}.png"
        try:
            saved = self.screenshot(shot)
        except Exception:
            saved = False
        return {
            "screenshot": str(shot) if saved else None,
            "tree": self.elements(),
        }

    def close(self) -> None:
        if self._leased and self.serial:
            try:
                self.client.call("release", {"serial": self.serial})
            except Exception:
                pass
            self._leased = False
