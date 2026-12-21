"""Generic `mcp-http` backend: one MCP-over-HTTP tool-call endpoint from env."""

from __future__ import annotations

import itertools
import json
import os
from typing import Any
from urllib import error, request

from .base import Backend, BackendUnavailable


class McpHttpBackend(Backend):
    name = "mcp-http"

    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
        tool_aliases: dict[str, str] | None = None,
    ):
        self.url = url or os.environ.get("REQVERIFY_MCP_URL")
        if not self.url:
            raise BackendUnavailable("mcp-http backend requires an endpoint; set REQVERIFY_MCP_URL")
        self.url = str(self.url)
        # Token stays in memory only; never written to records or transcripts.
        self._token = token if token is not None else os.environ.get("REQVERIFY_MCP_TOKEN")
        self.timeout = timeout
        self.tool_aliases = tool_aliases or {}
        self._ids = itertools.count(1)
        self.last_result: Any = None
        self.last_screenshot: str | None = None

    def capabilities(self) -> dict[str, Any]:
        return {"screenshot": True, "tree": True, "actions": ["tool"]}

    def call_tool(self, tool: str, arguments: dict[str, Any] | None = None) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": "tools/call",
            "params": {"name": self.tool_aliases.get(tool, tool), "arguments": arguments or {}},
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        req = request.Request(self.url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (error.URLError, OSError, json.JSONDecodeError) as exc:
            raise ConnectionError(f"mcp-http call failed: {exc}") from exc
        if isinstance(body, dict) and body.get("error"):
            raise RuntimeError(f"MCP error: {body['error']}")
        result = body.get("result") if isinstance(body, dict) else body
        self.last_result = result
        if isinstance(result, dict) and result.get("screenshot"):
            self.last_screenshot = str(result["screenshot"])
        return result

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        if action.get("type") == "tool":
            tool = str(action.get("tool", ""))
            result = self.call_tool(tool, action.get("arguments") or {})
        else:
            tool = str(action.get("type", ""))
            args = {k: v for k, v in action.items() if k != "type"}
            result = self.call_tool(tool, args)
        return {"result": result, "screenshot": self.last_screenshot}

    def observe(self) -> dict[str, Any]:
        return {
            "screenshot": self.last_screenshot,
            "tree": self.last_result if isinstance(self.last_result, dict) else {"result": self.last_result},
        }
