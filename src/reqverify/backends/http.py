"""`http` backend: local HTTP requests with a loopback-only default host policy."""

from __future__ import annotations

import json as jsonlib
import socket
from typing import Any
from urllib import error, parse, request

from .base import Backend

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def host_allowed(url: str, base_url: str = "", allow_external: bool = False) -> bool:
    parsed = parse.urlparse(url)
    if not parsed.scheme and base_url:
        parsed = parse.urlparse(parse.urljoin(base_url, url))
    host = (parsed.hostname or "").lower()
    if host in LOOPBACK_HOSTS:
        return True
    return bool(allow_external)


class HttpBackend(Backend):
    name = "http"

    def __init__(self, base_url: str = "", allow_external_hosts: bool = False, timeout: float = 15.0):
        self.base_url = base_url
        self.allow_external_hosts = allow_external_hosts
        self.timeout = timeout
        self.last: dict[str, Any] | None = None

    def capabilities(self) -> dict[str, Any]:
        return {"screenshot": False, "tree": False, "actions": ["request"]}

    def _resolve(self, action: dict[str, Any]) -> str:
        url = str(action.get("url", ""))
        if not parse.urlparse(url).scheme:
            if not self.base_url:
                raise ValueError(f"relative request URL {url!r} requires a base_url")
            url = parse.urljoin(self.base_url.rstrip("/") + "/", url.lstrip("/"))
        return url

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        if action.get("type") != "request":
            raise ValueError(f"http backend does not support action {action.get('type')!r}")
        url = self._resolve(action)
        allow_external = bool(action.get("allow_external_hosts", self.allow_external_hosts))
        if not host_allowed(url, "", allow_external):
            raise PermissionError(
                f"refusing non-loopback host for {url!r}; set allow_external_hosts for this journey/platform"
            )
        method = str(action.get("method", "GET")).upper()
        headers = {str(k): str(v) for k, v in (action.get("headers") or {}).items()}
        body: bytes | None = None
        if "json" in action:
            body = jsonlib.dumps(action["json"]).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif action.get("body") is not None:
            raw = action["body"]
            body = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        req = request.Request(url, data=body, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                status = resp.status
                resp_headers = dict(resp.headers.items())
                text = resp.read().decode("utf-8", errors="replace")
        except error.HTTPError as exc:
            status = exc.code
            resp_headers = dict(exc.headers.items()) if exc.headers else {}
            text = exc.read().decode("utf-8", errors="replace")
        except (error.URLError, socket.timeout, OSError) as exc:
            raise ConnectionError(f"request to {url} failed: {exc}") from exc
        parsed_json: Any = None
        try:
            parsed_json = jsonlib.loads(text) if text else None
        except jsonlib.JSONDecodeError:
            parsed_json = None
        result = {
            "status": status,
            "headers": resp_headers,
            "body": text,
            "json": parsed_json,
            "url": url,
        }
        self.last = result
        return result

    def observe(self) -> dict[str, Any]:
        return {"screenshot": None, "tree": dict(self.last) if self.last else {"status": None}}
