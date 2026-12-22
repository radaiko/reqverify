"""Backends implement `observe()` and `act()` for one kind of surface.

Third-party dependencies live behind optional extras and are imported lazily
inside backend implementations.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .base import Backend, BackendUnavailable


def make_backend(name: str, config: dict[str, Any], run_dir: Path) -> Backend:
    options = dict(config.get("options") or {})
    if name == "local-simctl":
        from .local_simctl import LocalSimctlBackend

        return LocalSimctlBackend(udid=options.get("udid"), artifact_dir=run_dir, tool=options.get("tool", "xcrun"))
    if name == "local-adb":
        from .local_adb import LocalAdbBackend

        return LocalAdbBackend(serial=options.get("serial"), artifact_dir=run_dir, tool=options.get("tool", "adb"))
    if name == "device-gateway":
        from .device_gateway import DeviceGatewayBackend

        return DeviceGatewayBackend(
            serial=options.get("serial"),
            platform=options.get("platform"),
            kind=str(options.get("kind") or "simulator"),
            build_id=options.get("build_id") or os.environ.get("REQVERIFY_GATEWAY_BUILD_ID"),
            bundle_id=options.get("bundle_id"),
            artifact_dir=run_dir,
            url=options.get("url"),
        )
    if name == "mcp-http":
        from .mcp_http import McpHttpBackend

        return McpHttpBackend(url=options.get("url"), tool_aliases=options.get("tool_aliases"))
    raise BackendUnavailable(f"unknown backend {name!r}")


__all__ = ["Backend", "BackendUnavailable", "make_backend"]
