"""`reqverify` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .backends.base import BackendUnavailable
from .discover import discover_all
from .drivers.base import DriverUnavailable
from .manifest import ManifestError, find_manifest, load_manifest
from .records import (
    RecordError,
    collect_provenance,
    load_records,
    make_run_id,
    write_record,
)
from .report import build_report, failing_rows, format_report
from .results import VALID_FORMATS, ResultsError, build_unit_records
from .runner import RunError, run_selected

RUNS_DIR = Path("verification") / "runs"


def _emit(data: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(data)


def _load(root: Path):
    manifest = load_manifest(find_manifest(root))
    return manifest


def cmd_discover(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    manifest = _load(root)
    discovery = discover_all(root, manifest)
    payload = {
        "requirements": discovery.requirements,
        "tags": discovery.tags,
        "diagnostics": discovery.diagnostics,
    }
    if args.json:
        _emit(payload, True)
        return 0
    print(f"Requirements ({len(discovery.requirements)}):")
    for req in discovery.requirements:
        print(f"  {req['id']}  [{req['source_path']}:{req['line']}] {req['text'][:80]}")
    print(f"\nTags ({len(discovery.tags)}):")
    for tag in discovery.tags:
        print(f"  {tag['req']} <- {tag['test_id']} ({tag['file']}:{tag['line']})")
    if discovery.diagnostics:
        print(f"\nDiagnostics ({len(discovery.diagnostics)}):")
        for diag in discovery.diagnostics:
            print(f"  {diag['kind']}: {diag['req']} ({diag['file']}:{diag['line']}) {diag.get('detail', '')}")
    return 0


def _record_checklist(args: argparse.Namespace, root: Path, provenance: dict[str, Any]) -> int:
    path = Path(args.checklist)
    if not path.is_absolute() and not path.exists():
        path = root / path
    if not path.exists():
        raise RecordError(f"checklist not found: {args.checklist}")
    try:
        checklist = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RecordError(f"cannot read checklist {path}: {exc}") from exc
    if not isinstance(checklist, dict):
        raise RecordError("checklist must be a JSON object")
    items = checklist.get("items")
    if not isinstance(items, list) or not items:
        raise RecordError("checklist has no items")
    unchecked = [
        item.get("name", str(i))
        for i, item in enumerate(items)
        if not (isinstance(item, dict) and item.get("checked") is True)
    ]
    if unchecked:
        raise RecordError("checklist items not checked: " + ", ".join(map(str, unchecked)))
    signer = checklist.get("signer")
    if not isinstance(signer, str) or not signer.strip():
        raise RecordError("checklist requires a non-empty signer")
    requirement_ids = checklist.get("requirement_ids") or []
    if not isinstance(requirement_ids, list) or not requirement_ids:
        raise RecordError("checklist requires non-empty requirement_ids")
    journey_id = str(checklist.get("journey_id") or "manual")
    platform_name = str(checklist.get("platform") or "manual")
    layer = args.layer or "manual"
    run_id = make_run_id(f"{journey_id}::{platform_name}", layer, provenance["commit"])
    runs_dir = root / RUNS_DIR
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    target = run_dir / "checklist.json"
    target.write_text(json.dumps(checklist, indent=2, sort_keys=True), encoding="utf-8")
    assertions = [
        {
            "name": str(item.get("name", f"item {i}")),
            "result": "passed",
            "detail": str(item.get("note") or "") or f"checked by {signer}",
        }
        for i, item in enumerate(items)
    ]
    assertions.append(
        {
            "name": "checklist_signed",
            "result": "passed",
            "detail": f"signed by {signer}" + (f" at {checklist['signed_at']}" if checklist.get("signed_at") else ""),
        }
    )
    record = {
        "schema_version": 1,
        "run_id": run_id,
        "journey_id": journey_id,
        "requirement_ids": [str(r) for r in requirement_ids],
        "layer": layer,
        "platform": platform_name,
        "result": "passed",
        "assertions": assertions,
        "artifacts": [{"kind": "manual_checklist", "path": "checklist.json"}],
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
    written = write_record(record, runs_dir)
    payload = {"records_written": 1, "records": [written.as_posix()], "unmatched_results": []}
    if args.json:
        _emit(payload, True)
    else:
        print(f"Wrote 1 record to {runs_dir}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    manifest = _load(root)
    discovery = discover_all(root, manifest)
    overrides: dict[str, Any] = {
        "commit": args.commit,
        "dirty": args.dirty,
        "pushed": args.pushed,
        "build_id": args.build_id,
        "host": args.host,
        "device_id": args.device_id,
        "platform": args.platform,
    }
    provenance = collect_provenance(root, overrides)
    if args.checklist:
        return _record_checklist(args, root, provenance)
    if not args.input or not args.format:
        raise RecordError("record requires --input and --format, or --checklist")
    inputs = [(Path(p).resolve(), args.format) for p in args.input]
    records, unmatched = build_unit_records(inputs, discovery.tags, provenance, layer=args.layer or "unit")
    runs_dir = root / RUNS_DIR
    written: list[str] = []
    for record in records:
        path = write_record(record, runs_dir)
        written.append(path.as_posix())
    payload = {
        "records_written": len(written),
        "records": written,
        "unmatched_results": unmatched,
    }
    if args.json:
        _emit(payload, True)
    else:
        print(f"Wrote {len(written)} record(s) to {runs_dir}")
        if unmatched:
            print(f"Unmatched test results ({len(unmatched)}):")
            for item in unmatched:
                print(f"  {item['name']} ({item['status']})")
    return 0


def _report_payload(root: Path, target_commit: str | None = None) -> dict[str, Any]:
    manifest = _load(root)
    discovery = discover_all(root, manifest)
    records, invalid = load_records(root / RUNS_DIR)
    return build_report(
        manifest,
        discovery.requirements,
        discovery.tags,
        records,
        invalid_records=invalid,
        target_commit=target_commit,
    )


def cmd_report(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    report = _report_payload(root, getattr(args, "commit", None))
    if args.json:
        _emit(report, True)
    else:
        print(format_report(report))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    report = _report_payload(root, args.commit)
    failures = failing_rows(report)
    invalid = report.get("invalid_records", [])
    if args.json:
        _emit(
            {
                "ok": not failures and not invalid,
                "failures": failures,
                "invalid_records": invalid,
                "summary": report["summary"],
            },
            True,
        )
    else:
        print(format_report(report))
        if invalid:
            print(f"\n{len(invalid)} invalid run record(s) found")
        if failures:
            print(f"\nFAIL: {len(failures)} requirement(s) not verified:")
            for row in failures:
                print(f"  {row['id']} status={row['status']} missing={','.join(row['missing_layers']) or '-'}")
        else:
            print("\nOK: all in-scope requirements verified")
    return 0 if (not failures and not invalid) else 1


INIT_JOURNEY = """# Passing example journey for the scaffolded requirement.
steps:
  - run: "printf '%s' 'hello from reqverify' > greeting.txt"
    assert_exit: 0
  - read_file: greeting.txt
    assert_file_contains: "hello from reqverify"
"""

INIT_REQUIREMENTS = """# REQ-DEMO-1 Example requirement
This requirement is verified by the example command journey.
"""

INIT_OPENSPEC = """# Demo specification

### Requirement: REQ-DEMO-1
The example command journey succeeds.
"""


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    manifest_path = root / "verification.yaml"
    if manifest_path.exists():
        print(f"reqverify: error: {manifest_path} already exists", file=sys.stderr)
        return 2
    root.mkdir(parents=True, exist_ok=True)
    openspec_dir = root / "openspec" / "specs"
    if openspec_dir.is_dir():
        source, req_path = "openspec", "openspec/specs"
        spec_files = list(openspec_dir.rglob("spec.md"))
        if not spec_files:
            target = openspec_dir / "demo" / "spec.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(INIT_OPENSPEC, encoding="utf-8")
            spec_files = [target]
        from .discover import discover_requirements
        from .manifest import Manifest

        probe = Manifest(1, "openspec", req_path, r"REQ-[A-Z]+-\d+")
        found = discover_requirements(root, probe)
        req_id = found[0]["id"] if found else "REQ-DEMO-1"
    else:
        source, req_path = "markdown", "requirements.md"
        req_id = "REQ-DEMO-1"
        req_file = root / req_path
        if not req_file.exists():
            req_file.write_text(INIT_REQUIREMENTS, encoding="utf-8")
        else:
            from .discover import discover_requirements
            from .manifest import Manifest

            probe = Manifest(1, "markdown", req_path, r"REQ-[A-Z]+-\d+")
            found = discover_requirements(root, probe)
            req_id = found[0]["id"] if found else "REQ-DEMO-1"

    manifest_text = (
        "schema_version: 1\n"
        "requirements:\n"
        f"  source: {source}\n"
        f"  path: {req_path}\n"
        '  id_pattern: "REQ-[A-Z]+-\\\\d+"\n'
        "test_roots:\n  - tests\n"
        "layers: [unit, ui, simulator, emulator, physical-device, release, network-contract]\n"
        "journeys:\n"
        "  - id: example\n"
        f'    reqs: ["{req_id}"]\n'
        "    required: [unit]\n"
        "    platforms:\n"
        "      local:\n"
        "        surface: process\n"
        "        driver: command\n"
        "        flow: verification/journeys/example.yaml\n"
        "        backend: command\n"
    )
    manifest_path.write_text(manifest_text, encoding="utf-8")
    journey_path = root / "verification" / "journeys" / "example.yaml"
    journey_path.parent.mkdir(parents=True, exist_ok=True)
    journey_path.write_text(INIT_JOURNEY, encoding="utf-8")
    if args.json:
        _emit(
            {
                "created": [str(manifest_path), str(journey_path)],
                "requirement_source": source,
                "requirement_id": req_id,
            },
            True,
        )
    else:
        print(f"Created {manifest_path}")
        print(f"Created {journey_path}")
        print(f"Requirement source: {source} ({req_path}), example requirement: {req_id}")
        print("Next: reqverify run && reqverify check")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    manifest = _load(root)
    provenance = collect_provenance(
        root,
        {
            "commit": args.commit,
            "dirty": args.dirty,
            "pushed": args.pushed,
            "build_id": args.build_id,
            "host": args.host,
        },
    )
    try:
        records = run_selected(
            root,
            manifest,
            provenance,
            journey_id=args.journey,
            platform_filter=args.platform,
        )
    except RunError as exc:
        print(f"reqverify: error: {exc}", file=sys.stderr)
        return 2
    payload = {
        "runs": [
            {
                "run_id": r["run_id"],
                "journey_id": r["journey_id"],
                "platform": r["platform"],
                "layer": r["layer"],
                "result": r["result"],
                "requirement_ids": r["requirement_ids"],
                "record": r.get("_path"),
            }
            for r in records
        ],
        "passed": sum(1 for r in records if r["result"] == "passed"),
        "failed": sum(1 for r in records if r["result"] in ("failed", "error")),
    }
    if args.json:
        _emit(payload, True)
    else:
        for run in payload["runs"]:
            print(f"{run['journey_id']} [{run['platform']}] -> {run['result']} ({run['record']})")
        print(f"{payload['passed']} passed, {payload['failed']} failed/error")
    return 0 if payload["failed"] == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reqverify", description="Requirement-to-evidence verification")
    parser.add_argument("--version", action="version", version=f"reqverify {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_discover = sub.add_parser("discover", help="discover requirements and @req traceability")
    p_discover.add_argument("--root", default=".")
    p_discover.add_argument("--json", action="store_true")
    p_discover.set_defaults(func=cmd_discover)

    p_record = sub.add_parser("record", help="ingest test results or a signed checklist as run records")
    p_record.add_argument("--root", default=".")
    p_record.add_argument("--input", action="append", default=[], help="result file")
    p_record.add_argument("--format", choices=VALID_FORMATS)
    p_record.add_argument("--checklist", help="signed manual checklist JSON")
    p_record.add_argument("--layer", default=None)
    p_record.add_argument("--commit")
    p_record.add_argument("--dirty", action="store_true", default=None)
    p_record.add_argument("--clean", dest="dirty", action="store_false")
    p_record.add_argument("--pushed", action="store_true", default=None)
    p_record.add_argument("--unpushed", dest="pushed", action="store_false")
    p_record.add_argument("--build-id")
    p_record.add_argument("--host")
    p_record.add_argument("--device-id")
    p_record.add_argument("--platform")
    p_record.add_argument("--json", action="store_true")
    p_record.set_defaults(func=cmd_record)

    p_report = sub.add_parser("report", help="print the per-requirement verdict matrix")
    p_report.add_argument("--root", default=".")
    p_report.add_argument("--commit", help="only count records of this commit as evidence")
    p_report.add_argument("--json", action="store_true")
    p_report.set_defaults(func=cmd_report)

    p_check = sub.add_parser("check", help="exit non-zero when a required layer is missing")
    p_check.add_argument("--root", default=".")
    p_check.add_argument("--commit", help="only count records of this commit as evidence")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=cmd_check)

    p_init = sub.add_parser("init", help="scaffold verification.yaml, a requirement and an example journey")
    p_init.add_argument("--root", default=".")
    p_init.add_argument("--json", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="run journeys and write run records")
    p_run.add_argument("journey", nargs="?")
    p_run.add_argument("--root", default=".")
    p_run.add_argument("--platform")
    p_run.add_argument("--commit")
    p_run.add_argument("--dirty", action="store_true", default=None)
    p_run.add_argument("--clean", dest="dirty", action="store_false")
    p_run.add_argument("--pushed", action="store_true", default=None)
    p_run.add_argument("--unpushed", dest="pushed", action="store_false")
    p_run.add_argument("--build-id")
    p_run.add_argument("--host")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (
        ManifestError,
        RecordError,
        ResultsError,
        RunError,
        DriverUnavailable,
        BackendUnavailable,
        ValueError,
        OSError,
    ) as exc:
        print(f"reqverify: error: {exc}", file=sys.stderr)
        return 2
