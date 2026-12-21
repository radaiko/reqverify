"""Screenshot baseline comparison hook (opt-in, reports diff artifacts)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


def _digest(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def compare_to_baseline(
    root: Path, platform: str, name: str, screenshot_path: Path, run_dir: Path
) -> tuple[dict[str, Any], dict[str, str] | None]:
    """Compare a screenshot with `verification/baselines/<platform>/<name>.png`.

    Returns (assertion, optional_diff_artifact). Mismatch or a missing baseline
    writes `screenshot_diff.txt` next to the record rather than failing silently.
    """
    baseline = Path(root) / "verification" / "baselines" / platform / f"{name}.png"
    if not baseline.exists():
        diff_path = Path(run_dir) / "screenshot_diff.txt"
        diff_path.write_text(
            f"baseline missing: {baseline.as_posix()}\nactual: {screenshot_path.as_posix()}\n",
            encoding="utf-8",
        )
        return (
            {
                "name": f"baseline {name}",
                "result": "failed",
                "detail": f"baseline missing at {baseline.as_posix()}",
            },
            {"kind": "screenshot_diff", "path": "screenshot_diff.txt"},
        )
    base_hash, base_size = _digest(baseline)
    actual_path = Path(screenshot_path)
    if not actual_path.exists():
        diff_path = Path(run_dir) / "screenshot_diff.txt"
        diff_path.write_text(f"actual screenshot missing: {actual_path}\n", encoding="utf-8")
        return (
            {"name": f"baseline {name}", "result": "failed", "detail": "actual screenshot missing"},
            {"kind": "screenshot_diff", "path": "screenshot_diff.txt"},
        )
    actual_hash, actual_size = _digest(actual_path)
    if base_hash == actual_hash:
        return (
            {"name": f"baseline {name}", "result": "passed", "detail": f"sha256={base_hash[:12]}"},
            None,
        )
    diff_path = Path(run_dir) / "screenshot_diff.txt"
    diff_path.write_text(
        f"baseline: {baseline.as_posix()} sha256={base_hash} size={base_size}\n"
        f"actual:   {actual_path.as_posix()} sha256={actual_hash} size={actual_size}\n",
        encoding="utf-8",
    )
    return (
        {
            "name": f"baseline {name}",
            "result": "failed",
            "detail": f"screenshot differs from {baseline.as_posix()} (see screenshot_diff.txt)",
        },
        {"kind": "screenshot_diff", "path": "screenshot_diff.txt"},
    )
