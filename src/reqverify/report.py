"""Pure report computation: manifest + discovery + run records -> verdicts."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .manifest import Manifest
from .records import is_provisional

STATUS_TOKENS = (
    "untraced",
    "tagged_not_executed",
    "unit_passed",
    "simulator_emulator_passed",
    "physical_device_passed",
    "release_passed",
    "network_contract_passed",
    "failed",
    "error",
    "unclassified",
    "not_applicable",
)

_UI_LAYERS = {"ui", "simulator", "emulator"}


def _highest_token(layers_passed: list[str]) -> str:
    if "physical-device" in layers_passed:
        return "physical_device_passed"
    if _UI_LAYERS.intersection(layers_passed):
        return "simulator_emulator_passed"
    if "release" in layers_passed:
        return "release_passed"
    if "network-contract" in layers_passed:
        return "network_contract_passed"
    # `unit` and any manifest-defined custom layer fall back to the base token.
    return "unit_passed"


def _common_commit(per_layer_commits: dict[str, set[str]]) -> str | None:
    if not per_layer_commits:
        return None
    sets = list(per_layer_commits.values())
    common = set.intersection(*sets)
    if not common:
        return None
    # Evidence is reported for the newest commit on which every required layer passed;
    # a newer passing run supersedes older passes of the same layers.
    return max(common)


def build_report(
    manifest: Manifest,
    requirements: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    invalid_records: list[dict[str, Any]] | None = None,
    target_commit: str | None = None,
) -> dict[str, Any]:
    """Compute the per-requirement report.

    A requirement is verified only when every layer declared in `required` has
    a non-provisional passing record on one common commit. With `target_commit`
    only records of that commit count, so a stale pass from another revision
    cannot verify the target.
    """
    invalid_records = invalid_records or []
    if target_commit:
        records = [r for r in records if r.get("commit") == target_commit]
    req_by_id = {r["id"]: r for r in requirements}
    tags_by_req: dict[str, list[dict[str, Any]]] = {}
    for tag in tags:
        tags_by_req.setdefault(tag["req"], []).append(tag)

    rows: list[dict[str, Any]] = []
    discovered_ids = set(req_by_id)

    for req in requirements:
        req_id = req["id"]
        req_tags = tags_by_req.get(req_id, [])
        has_entry = bool(manifest.journeys_for(req_id))
        required_layers = manifest.required_layers_for(req_id)
        req_records = [r for r in records if req_id in r.get("requirement_ids", [])]
        non_provisional = [r for r in req_records if not is_provisional(r)]
        provisional = [r for r in req_records if is_provisional(r)]

        passed_layers: list[str] = []
        failed_layers: list[str] = []
        error_layers: list[str] = []
        per_layer_commits: dict[str, set[str]] = {}
        for layer in required_layers:
            layer_records = [r for r in non_provisional if r.get("layer") == layer]
            passes = [r for r in layer_records if r.get("result") == "passed"]
            failures = [r for r in layer_records if r.get("result") == "failed"]
            # An `error` record is an environment/infrastructure failure of the run, not a
            # product assertion failure: it blocks the layer but does not mark the
            # requirement failed. A later passing run of the same layer on the same
            # commit supersedes an error (the environment worked; the result exists).
            infra_errors = []
            for err in (r for r in layer_records if r.get("result") == "error"):
                err_end = str(err.get("ended_at") or "")
                superseded = any(
                    p.get("commit") == err.get("commit") and str(p.get("ended_at") or "") >= err_end
                    for p in passes
                )
                if not superseded:
                    infra_errors.append(err)
            if passes:
                passed_layers.append(layer)
                per_layer_commits[layer] = {r["commit"] for r in passes}
            if failures:
                failed_layers.append(layer)
            if infra_errors and not failures:
                error_layers.append(layer)

        provisional_passes = [
            r for r in provisional if r.get("layer") in required_layers and r.get("result") == "passed"
        ] or [r for r in provisional if r.get("result") == "passed"]

        verified_commit: str | None = None
        if (
            required_layers
            and len(passed_layers) == len(required_layers)
            and not failed_layers
            and not error_layers
        ):
            verified_commit = _common_commit(per_layer_commits)

        if req_id in manifest.not_applicable:
            status = "not_applicable"
            verified = False
        elif not has_entry:
            status = "unclassified" if req_tags else "untraced"
            verified = False
        elif failed_layers:
            status = "failed"
            verified = False
        elif error_layers:
            status = "error"
            verified = False
        elif passed_layers:
            status = _highest_token(passed_layers)
            verified = verified_commit is not None
        else:
            status = "tagged_not_executed"
            verified = False

        rows.append(
            {
                "id": req_id,
                "text": req.get("text", ""),
                "source_path": req.get("source_path"),
                "line": req.get("line"),
                "status": status,
                "verified": verified,
                "verified_commit": verified_commit,
                "in_scope": status != "not_applicable",
                "not_applicable_reason": manifest.not_applicable.get(req_id),
                "required_layers": required_layers,
                "passed_layers": passed_layers,
                "failed_layers": failed_layers,
                "error_layers": error_layers,
                "missing_layers": [layer for layer in required_layers if layer not in passed_layers],
                "provisional": bool(provisional_passes) if status == "tagged_not_executed" else bool(provisional),
                "tags": req_tags,
            }
        )

    # IDs referenced by tags, manifest journeys or waivers but not discovered.
    referenced: list[str] = []
    for tag in tags:
        if tag["req"] not in discovered_ids and tag["req"] not in referenced:
            referenced.append(tag["req"])
    for journey in manifest.journeys:
        for req_id in journey.get("reqs", []):
            if req_id not in discovered_ids and req_id not in referenced:
                referenced.append(req_id)
    for req_id in manifest.not_applicable:
        if req_id not in discovered_ids and req_id not in referenced:
            referenced.append(req_id)
    for req_id in referenced:
        required_layers = manifest.required_layers_for(req_id)
        rows.append(
            {
                "id": req_id,
                "text": "",
                "source_path": None,
                "line": None,
                "status": "unclassified",
                "verified": False,
                "verified_commit": None,
                "in_scope": True,
                "not_applicable_reason": manifest.not_applicable.get(req_id),
                "required_layers": required_layers,
                "passed_layers": [],
                "failed_layers": [],
                "error_layers": [],
                "missing_layers": required_layers,
                "provisional": False,
                "tags": tags_by_req.get(req_id, []),
                "unclassified_reason": "referenced but not present in requirement source",
            }
        )

    counts = Counter(row["status"] for row in rows)
    return {
        "schema_version": 1,
        "target_commit": target_commit,
        "requirements": rows,
        "invalid_records": invalid_records,
        "summary": {
            "total": len(rows),
            "verified": sum(1 for r in rows if r["verified"]),
            "in_scope": sum(1 for r in rows if r["in_scope"]),
            "by_status": dict(sorted(counts.items())),
        },
    }


def failing_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """In-scope requirements that are not verified and invalid records."""
    return [row for row in report["requirements"] if row.get("in_scope") and not row["verified"]]


def format_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    headers = ("REQUIREMENT", "STATUS", "VERIFIED", "REQUIRED", "PASSED", "FAILED", "ERROR", "PROVISIONAL")
    rows: list[tuple[str, ...]] = []
    for row in report["requirements"]:
        rows.append(
            (
                row["id"],
                row["status"],
                "yes" if row["verified"] else "no",
                ",".join(row["required_layers"]) or "-",
                ",".join(row["passed_layers"]) or "-",
                ",".join(row["failed_layers"]) or "-",
                ",".join(row.get("error_layers", [])) or "-",
                "yes" if row.get("provisional") else "no",
            )
        )
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    fmt = "  ".join("{{:<{}}}".format(w) for w in widths)
    lines.append(fmt.format(*headers).rstrip())
    for row in rows:
        lines.append(fmt.format(*row).rstrip())
    summary = report["summary"]
    lines.append("")
    lines.append(
        f"{summary['verified']}/{summary['total']} verified; statuses: "
        + ", ".join(f"{k}={v}" for k, v in summary["by_status"].items())
    )
    for entry in report.get("invalid_records", []):
        lines.append(f"INVALID RECORD {entry['path']}: " + "; ".join(entry["errors"]))
    return "\n".join(lines)
