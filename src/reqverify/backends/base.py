"""Backend contract: observe / act / capabilities."""

from __future__ import annotations

from typing import Any


class BackendUnavailable(RuntimeError):
    """Raised when a backend's toolchain or optional dependency is missing."""


class Backend:
    """Base class for all backends."""

    name = "backend"

    def capabilities(self) -> dict[str, Any]:
        raise NotImplementedError

    def observe(self) -> dict[str, Any]:
        """Return `{screenshot: str|None, tree: Any}` for the current surface."""
        raise NotImplementedError

    def act(self, action: dict[str, Any]) -> dict[str, Any]:
        """Perform one structured action and return its observation."""
        raise NotImplementedError
