"""Ingestion of existing test results (JUnit XML, cargo/libtest JSON, pytest JUnit)."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .records import make_run_id

VALID_FORMATS = ("junit", "libtest")

_STATUS_ALIASES = {
    "passed": "passed",
    "ok": "passed",
    "success": "passed",
    "failed": "failed",
    "failure": "failed",
    "error": "error",
    "skipped": "skipped",
    "ignored": "skipped",
    "pending": "skipped",
}


class ResultsError(ValueError):
    pass


def parse_junit(path: Path | str) -> list[dict[str, Any]]:
    """Parse JUnit XML (including pytest's JUnit output)."""
    path = Path(path)
    # Stdlib XML parsing is only safe here after rejecting DTD/entity
    # declarations, which would enable XXE or entity-expansion attacks.
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ResultsError(f"cannot read JUnit XML {path}: {exc}") from exc
    head = raw[:4096]
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise ResultsError(f"JUnit XML with DTD/entity declarations is rejected: {path}")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ResultsError(f"cannot parse JUnit XML {path}: {exc}") from exc
    cases: list[dict[str, Any]] = []
    for case in root.iter("testcase"):
        name = case.get("name") or ""
        classname = case.get("classname") or ""
        status = "passed"
        if case.find("failure") is not None:
            status = "failed"
        elif case.find("error") is not None:
            status = "error"
        elif case.find("skipped") is not None:
            status = "skipped"
        time_s = case.get("time")
        aliases = _aliases(name, classname)
        cases.append(
            {
                "name": name,
                "classname": classname,
                "status": status,
                "time": float(time_s) if time_s else None,
                "aliases": aliases,
            }
        )
    return cases


def _aliases(name: str, classname: str) -> list[str]:
    aliases = [name]
    if classname:
        aliases.extend(
            [
                f"{classname}.{name}",
                f"{classname}::{name}",
                f"{classname.rsplit('.', 1)[-1]}::{name}",
                f"{classname.rsplit('.', 1)[-1]}.{name}",
            ]
        )
    if "::" in name:
        aliases.append(name.rsplit("::", 1)[-1])
    if "." in name:
        aliases.append(name.rsplit(".", 1)[-1])
    seen: set[str] = set()
    out: list[str] = []
    for alias in aliases:
        if alias and alias not in seen:
            seen.add(alias)
            out.append(alias)
    return out


def parse_libtest_json(path: Path | str) -> list[dict[str, Any]]:
    """Parse cargo test / cargo-nextest libtest JSON lines."""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ResultsError(f"cannot read libtest JSON {path}: {exc}") from exc
    cases: list[dict[str, Any]] = []
    for lineno, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ResultsError(f"invalid JSON line {lineno} in {path}: {exc}") from exc
        if not isinstance(event, dict):
            continue
        if event.get("type") != "test":
            continue
        if "event" not in event and "status" not in event:
            continue
        name = event.get("name") or event.get("test_name") or ""
        if not name:
            continue
        raw_status = event.get("event") or event.get("status")
        if raw_status in ("started", "start"):
            continue
        status = _STATUS_ALIASES.get(str(raw_status).lower())
        if status is None:
            raise ResultsError(f"unknown libtest status {raw_status!r} at line {lineno} in {path}")
        cases.append(
            {
                "name": str(name),
                "classname": "",
                "status": status,
                "time": None,
                "aliases": _aliases(str(name), ""),
            }
        )
    return cases


def parse_results(path: Path | str, fmt: str) -> list[dict[str, Any]]:
    fmt = fmt.lower()
    if fmt == "junit":
        return parse_junit(path)
    if fmt == "libtest":
        return parse_libtest_json(path)
    raise ResultsError(f"unknown result format {fmt!r}; expected one of {', '.join(VALID_FORMATS)}")


def match_tags_to_results(
    tags: Iterable[dict[str, Any]], results: Iterable[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Return (tag, result) pairs where a test result satisfies the tagged test id."""
    by_alias: dict[str, list[dict[str, Any]]] = {}
    for result in results:
        for alias in result.get("aliases", [result["name"]]):
            by_alias.setdefault(alias, []).append(result)
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for tag in tags:
        for result in by_alias.get(tag["test_id"], []):
            pairs.append((tag, result))
    return pairs


def build_unit_records(
    inputs: list[tuple[Path | str, str]],
    tags: list[dict[str, Any]],
    provenance: dict[str, Any],
    *,
    layer: str = "unit",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Map result files + @req tags to unit-layer run records.

    Returns (records, unmatched_results). One record is emitted per
    requirement × test result.
    """
    records: list[dict[str, Any]] = []
    seen_records: set[tuple[str, str, str]] = set()
    matched_result_names: set[str] = set()

    for input_path, fmt in inputs:
        cases = parse_results(input_path, fmt)
        for tag, result in match_tags_to_results(tags, cases):
            key = (tag["req"], result["name"], result["classname"])
            if key in seen_records:
                continue
            seen_records.add(key)
            matched_result_names.add(result["name"])
            journey_id = f"{layer}::{result['name']}"
            record = {
                "schema_version": 1,
                "run_id": make_run_id(journey_id, layer, str(provenance["commit"])),
                "journey_id": journey_id,
                "requirement_ids": [tag["req"]],
                "layer": layer,
                "platform": provenance.get("platform", "local"),
                "result": result["status"],
                "assertions": [
                    {
                        "name": result["name"],
                        "result": result["status"],
                        "detail": f"source={tag['file']}:{tag['line']}",
                    }
                ],
                "artifacts": [],
                "commit": provenance["commit"],
                "dirty": provenance["dirty"],
                "pushed": provenance["pushed"],
                "build_id": provenance["build_id"],
                "host": provenance["host"],
                "device_id": provenance["device_id"],
                "os_version": provenance["os_version"],
                "tool_versions": provenance["tool_versions"],
                "started_at": provenance["started_at"],
                "ended_at": provenance["ended_at"],
            }
            records.append(record)

    unmatched: list[dict[str, Any]] = []
    for input_path, fmt in inputs:
        for result in parse_results(input_path, fmt):
            if result["name"] not in matched_result_names:
                unmatched.append(
                    {
                        "name": result["name"],
                        "classname": result["classname"],
                        "status": result["status"],
                        "input": str(input_path),
                    }
                )
    return records, unmatched
