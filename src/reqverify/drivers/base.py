"""Driver contract: execute one journey on one platform and emit evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class DriverUnavailable(RuntimeError):
    """Raised when a driver or its optional dependency is not installed."""


@dataclass
class DriverResult:
    result: str  # passed | failed | skipped | error
    assertions: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, str]] = field(default_factory=list)
    error: str | None = None
    requirement_ids: list[str] = field(default_factory=list)
    device_id: str | None = None
    host: str | None = None
    os_version: str | None = None


class Driver:
    name = "driver"

    def execute(
        self,
        flow_path: str,
        *,
        root: Any,
        platform: str,
        config: dict[str, Any],
        variables: dict[str, str],
        run_dir: Any,
        workdir: Any,
    ) -> DriverResult:
        raise NotImplementedError
