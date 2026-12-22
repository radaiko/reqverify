"""Driver registry. Optional drivers import third-party packages lazily."""

from __future__ import annotations

from .base import Driver, DriverResult, DriverUnavailable


def get_driver(name: str) -> Driver:
    if name == "command":
        from .command import CommandDriver

        return CommandDriver()
    if name == "playwright":
        from .playwright import PlaywrightDriver

        return PlaywrightDriver()
    if name == "maestro":
        from .maestro import MaestroDriver

        return MaestroDriver()
    if name == "maestro-gateway":
        from .maestro_gateway import MaestroGatewayDriver

        return MaestroGatewayDriver()
    if name == "vision_agent":
        from .vision_agent import VisionAgentDriver

        return VisionAgentDriver()
    raise DriverUnavailable(f"unknown driver {name!r}")


__all__ = ["Driver", "DriverResult", "DriverUnavailable", "get_driver"]
