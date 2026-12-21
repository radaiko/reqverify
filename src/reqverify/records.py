"""Run-record validation, provenance and persistence."""

from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .schema import load_schema
from .schema import validate as validate_against_schema

SCREENSHOT_LAYERS = {"ui", "simulator", "emulator", "physical-device"}
REQUIRED_SCREENSHOT_KINDS = ("screenshot_before", "screenshot_after")

_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "cookie",
    "authorization",
    "api_key",
    "apikey",
    "private_key",
    "credential",
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b(?:password|passwd|pwd|api[_-]?key|token|secret|cookie)\s*[=:]\s*\S+"),
    re.compile(r"(?i)\bset-cookie\s*:"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


class RecordError(ValueError):
    pass


def is_provisional(record: dict[str, Any]) -> bool:
    return bool(record.get("dirty")) or not bool(record.get("pushed"))


def secret_errors(instance: Any, path: str = "$") -> list[str]:
    errors: list[str] = []
    if isinstance(instance, dict):
        for key, value in instance.items():
            norm = re.sub(r"[^a-z0-9]", "_", str(key).lower())
            if any(part in norm for part in _SECRET_KEY_PARTS):
                errors.append(f"{path}.{key}: secret-bearing key is not allowed in a run record")
            errors.extend(secret_errors(value, f"{path}.{key}"))
    elif isinstance(instance, list):
        for idx, value in enumerate(instance):
            errors.extend(secret_errors(value, f"{path}[{idx}]"))
    elif isinstance(instance, str):
        for pat in _SECRET_VALUE_PATTERNS:
            if pat.search(instance):
                errors.append(f"{path}: secret-shaped value is not allowed in a run record")
                break
    return errors


def validate_record(
    record: dict[str, Any], *, base_dir: Path | None = None, schema: dict[str, Any] | None = None
) -> list[str]:
    """Validate one run record: schema, secrets, screenshots and artifact paths."""
    if schema is None:
        schema = load_schema("run-record")
    errors = validate_against_schema(record, schema)
    errors.extend(secret_errors(record))
    if errors:
        return errors

    artifacts = record.get("artifacts", [])
    kinds = {a.get("kind") for a in artifacts if isinstance(a, dict)}
    if record.get("result") == "passed" and record.get("layer") in SCREENSHOT_LAYERS:
        for needed in REQUIRED_SCREENSHOT_KINDS:
            if needed not in kinds:
                errors.append(
                    f"$: passed {record['layer']} record must include a {needed!r} artifact"
                )

    if base_dir is not None:
        base_dir = Path(base_dir)
        for idx, artifact in enumerate(artifacts):
            rel = artifact.get("path", "")
            candidate = Path(rel)
            if not candidate.is_absolute():
                candidate = base_dir / candidate
            if not candidate.exists():
                errors.append(f"$.artifacts[{idx}]: artifact file not found: {rel}")
    return errors


def check_record(record: dict[str, Any], *, base_dir: Path | None = None) -> None:
    errors = validate_record(record, base_dir=base_dir)
    if errors:
        raise RecordError("invalid run record:\n  " + "\n  ".join(errors))


def make_run_id(journey_id: str, layer: str, commit: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", journey_id).strip("-") or "run"
    return f"{layer}-{slug}-{commit[:7]}-{uuid.uuid4().hex[:8]}"


def write_record(record: dict[str, Any], runs_dir: Path | str) -> Path:
    """Validate and persist a record to `runs_dir/<run_id>/record.json`."""
    runs_dir = Path(runs_dir)
    run_id = record.get("run_id")
    if not isinstance(run_id, str) or not run_id or "/" in run_id or "\\" in run_id or run_id in (".", ".."):
        raise RecordError("run_id must be a simple non-empty directory name")
    record_dir = runs_dir / run_id
    target = record_dir / "record.json"
    if target.exists():
        raise RecordError(f"run record already exists (immutable): {target}")
    # Artifact existence is checked relative to the future record directory.
    errors = validate_record(record, base_dir=record_dir)
    if errors:
        raise RecordError("invalid run record:\n  " + "\n  ".join(errors))
    record_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    target.write_text(payload, encoding="utf-8")
    return target


def load_records(runs_dir: Path | str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load records from `runs_dir/*/record.json`.

    Returns (valid_records_with_path, invalid_entries).
    """
    runs_dir = Path(runs_dir)
    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    if not runs_dir.is_dir():
        return valid, invalid
    for record_file in sorted(runs_dir.glob("*/record.json")):
        try:
            record = json.loads(record_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            invalid.append({"path": record_file.as_posix(), "errors": [f"cannot read record: {exc}"]})
            continue
        errors = validate_record(record, base_dir=record_file.parent)
        if errors:
            invalid.append({"path": record_file.as_posix(), "errors": errors})
            continue
        record["_path"] = record_file.as_posix()
        valid.append(record)
    return valid, invalid


def _git(root: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def git_provenance(root: Path) -> dict[str, Any]:
    """Commit/dirty/pushed from the local git checkout (no network calls)."""
    root = Path(root)
    commit = _git(root, "rev-parse", "HEAD")
    if not commit:
        raise RecordError(f"cannot determine git commit in {root}; pass --commit explicitly")
    status = _git(root, "status", "--porcelain")
    dirty = bool(status)
    branches = _git(root, "branch", "-r", "--contains", "HEAD")
    pushed = bool(branches)
    return {"commit": commit.lower(), "dirty": dirty, "pushed": pushed}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def collect_provenance(root: Path, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the provenance fields shared by every run record.

    Explicit overrides win over git/environment detection so CI and tests can
    pin provenance deterministically.
    """
    overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
    git = {}
    if any(k in overrides for k in ("commit", "dirty", "pushed")) is False:
        git = git_provenance(root)
    else:
        # Fill any missing git field individually.
        try:
            detected = git_provenance(root)
        except RecordError:
            detected = {}
        git = {
            "commit": overrides.get("commit", detected.get("commit")),
            "dirty": overrides.get("dirty", detected.get("dirty")),
            "pushed": overrides.get("pushed", detected.get("pushed")),
        }
    commit = overrides.get("commit", git.get("commit"))
    if not commit:
        raise RecordError("commit is required (git detection failed and no --commit given)")
    commit = str(commit).lower()
    dirty = bool(overrides.get("dirty", git.get("dirty", True)))
    pushed = bool(overrides.get("pushed", git.get("pushed", False)))
    host = overrides.get("host") or socket.gethostname()
    build_id = overrides.get("build_id") or os.environ.get("REQVERIFY_BUILD_ID") or commit[:12]
    started = overrides.get("started_at") or now_iso()
    ended = overrides.get("ended_at") or started
    return {
        "commit": commit,
        "dirty": dirty,
        "pushed": pushed,
        "build_id": str(build_id),
        "host": str(host),
        "device_id": str(overrides.get("device_id") or "local"),
        "platform": str(overrides.get("platform") or "local"),
        "os_version": str(overrides.get("os_version") or f"{platform.system()} {platform.release()}"),
        "tool_versions": {
            "reqverify": __version__,
            "python": platform.python_version(),
        },
        "started_at": str(started),
        "ended_at": str(ended),
    }
