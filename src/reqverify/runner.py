"""Journey execution plumbing shared by `run` and direct driver use."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .backends.base import BackendUnavailable
from .drivers import get_driver
from .drivers.base import DriverResult, DriverUnavailable
from .manifest import Manifest
from .records import make_run_id, write_record

DEFAULT_LAYERS = {
    "process": "unit",
    "http": "network-contract",
    "browser": "ui",
    "simulator": "simulator",
    "emulator": "emulator",
    "window": "ui",
    "device": "physical-device",
}


class RunError(RuntimeError):
    pass


def default_layer(surface: str) -> str:
    return DEFAULT_LAYERS.get(surface, surface or "unit")


def execute_platform(
    root: Path,
    manifest: Manifest,
    journey: dict[str, Any],
    platform_name: str,
    platform_cfg: dict[str, Any],
    provenance: dict[str, Any],
    runs_dir: Path,
) -> dict[str, Any]:
    driver_name = platform_cfg.get("driver")
    if not driver_name:
        raise RunError(f"journey {journey['id']}/{platform_name}: platform config missing 'driver'")
    flow_path = platform_cfg.get("flow") or f"verification/journeys/{journey['id']}.yaml"
    layer = platform_cfg.get("layer") or default_layer(str(platform_cfg.get("surface", "")))
    driver = get_driver(str(driver_name))
    run_id = make_run_id(f"{journey['id']}::{platform_name}", layer, provenance["commit"])
    run_dir = Path(runs_dir) / run_id
    workdir = run_dir / "work"
    run_dir.mkdir(parents=True, exist_ok=True)
    variables = {
        "journey_id": journey["id"],
        "platform": platform_name,
        "root": str(root),
        "run_dir": str(run_dir),
        "workdir": str(workdir),
        "requirement_ids": ",".join(str(r) for r in journey.get("reqs", [])),
    }
    try:
        result: DriverResult = driver.execute(
            str(flow_path),
            root=root,
            platform=platform_name,
            config=dict(platform_cfg),
            variables=variables,
            run_dir=run_dir,
            workdir=workdir,
        )
    except (DriverUnavailable, BackendUnavailable, FileNotFoundError) as exc:
        raise RunError(f"journey {journey['id']}/{platform_name}: {exc}") from exc

    record = {
        "schema_version": 1,
        "run_id": run_id,
        "journey_id": journey["id"],
        "requirement_ids": list(journey.get("reqs", []))
        + [r for r in result.requirement_ids if r not in journey.get("reqs", [])],
        "layer": layer,
        "platform": platform_name,
        "result": result.result,
        "assertions": result.assertions,
        "artifacts": result.artifacts,
        "commit": provenance["commit"],
        "dirty": provenance["dirty"],
        "pushed": provenance["pushed"],
        "build_id": provenance.get("build_id") or str(provenance["commit"])[:12],
        "host": provenance["host"],
        "device_id": provenance["device_id"],
        "os_version": provenance["os_version"],
        "tool_versions": provenance["tool_versions"],
        "started_at": provenance["started_at"],
        "ended_at": provenance["ended_at"],
    }
    if result.error:
        record["error"] = result.error
    if result.device_id:
        record["device_id"] = result.device_id
    if result.host:
        record["host"] = result.host
    if result.os_version:
        record["os_version"] = result.os_version
    write_record(record, runs_dir)
    # Store a convenience copy of the record path for callers/tests.
    record["_path"] = (run_dir / "record.json").as_posix()
    return record


def run_selected(
    root: Path,
    manifest: Manifest,
    provenance: dict[str, Any],
    *,
    journey_id: str | None = None,
    platform_filter: str | None = None,
    variables: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    runs_dir = root / "verification" / "runs"
    records: list[dict[str, Any]] = []
    journeys = manifest.journeys
    if journey_id:
        journeys = [j for j in journeys if j.get("id") == journey_id]
        if not journeys:
            raise RunError(f"journey not found in manifest: {journey_id}")
    for journey in journeys:
        platforms = journey.get("platforms") or {}
        if not platforms:
            raise RunError(f"journey {journey['id']} declares no platforms")
        for platform_name, cfg in platforms.items():
            if platform_filter and platform_name != platform_filter:
                continue
            records.append(execute_platform(root, manifest, journey, platform_name, cfg, provenance, runs_dir))
    return records


def tool_versions() -> dict[str, str]:
    import platform as platform_mod

    from . import __version__

    return {"reqverify": __version__, "python": platform_mod.python_version()}
