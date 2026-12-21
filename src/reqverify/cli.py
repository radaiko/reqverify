"""`reqverify` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .discover import discover_all
from .manifest import ManifestError, find_manifest, load_manifest
from .records import (
    RecordError,
    collect_provenance,
    load_records,
    write_record,
)
from .report import build_report, failing_rows, format_report
from .results import VALID_FORMATS, ResultsError, build_unit_records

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
    inputs = [(Path(p).resolve(), args.format) for p in args.input]
    records, unmatched = build_unit_records(
        inputs, discovery.tags, provenance, layer=args.layer
    )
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


def _report_payload(root: Path) -> dict[str, Any]:
    manifest = _load(root)
    discovery = discover_all(root, manifest)
    records, invalid = load_records(root / RUNS_DIR)
    return build_report(
        manifest,
        discovery.requirements,
        discovery.tags,
        records,
        invalid_records=invalid,
    )


def cmd_report(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    report = _report_payload(root)
    if args.json:
        _emit(report, True)
    else:
        print(format_report(report))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    report = _report_payload(root)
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


def cmd_init(args: argparse.Namespace) -> int:
    print("reqverify init is not implemented yet (planned for Milestone 2)", file=sys.stderr)
    return 2


def cmd_run(args: argparse.Namespace) -> int:
    print("reqverify run is not implemented yet (planned for Milestone 2)", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reqverify", description="Requirement-to-evidence verification")
    parser.add_argument("--version", action="version", version=f"reqverify {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_discover = sub.add_parser("discover", help="discover requirements and @req traceability")
    p_discover.add_argument("--root", default=".")
    p_discover.add_argument("--json", action="store_true")
    p_discover.set_defaults(func=cmd_discover)

    p_record = sub.add_parser("record", help="ingest existing test results as unit-layer records")
    p_record.add_argument("--root", default=".")
    p_record.add_argument("--input", action="append", required=True, help="result file")
    p_record.add_argument("--format", choices=VALID_FORMATS, required=True)
    p_record.add_argument("--layer", default="unit")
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
    p_report.add_argument("--json", action="store_true")
    p_report.set_defaults(func=cmd_report)

    p_check = sub.add_parser("check", help="exit non-zero when a required layer is missing")
    p_check.add_argument("--root", default=".")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=cmd_check)

    p_init = sub.add_parser("init", help="scaffold verification.yaml (Milestone 2)")
    p_init.add_argument("--root", default=".")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="run journeys (Milestone 2)")
    p_run.add_argument("journey", nargs="?")
    p_run.add_argument("--root", default=".")
    p_run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ManifestError, RecordError, ResultsError, ValueError, OSError) as exc:
        print(f"reqverify: error: {exc}", file=sys.stderr)
        return 2
