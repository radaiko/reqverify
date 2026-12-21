"""Manifest loading and validation (`verification.yaml`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import yaml_lite
from .schema import load_schema, validate

DEFAULT_MANIFEST = "verification.yaml"
DEFAULT_ID_PATTERN = r"REQ-[A-Z]+-\d+"


class ManifestError(ValueError):
    pass


@dataclass
class Manifest:
    schema_version: int
    requirements_source: str
    requirements_path: str
    id_pattern: str
    test_roots: list[str] = field(default_factory=list)
    layers: list[str] = field(default_factory=list)
    journeys: list[dict[str, Any]] = field(default_factory=list)
    not_applicable: dict[str, str] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None

    def journeys_for(self, req_id: str) -> list[dict[str, Any]]:
        return [j for j in self.journeys if req_id in j.get("reqs", [])]

    def required_layers_for(self, req_id: str) -> list[str]:
        layers: list[str] = []
        for journey in self.journeys_for(req_id):
            for layer in journey.get("required", []):
                if layer not in layers:
                    layers.append(layer)
        return layers

    def current_commit(self) -> str | None:
        return self.raw.get("_commit")


def load_manifest(path: Path | str) -> Manifest:
    path = Path(path)
    if not path.exists():
        raise ManifestError(f"manifest not found: {path}")
    try:
        data = yaml_lite.parse(path.read_text(encoding="utf-8"))
    except yaml_lite.YamlError as exc:
        raise ManifestError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError(f"manifest must be a mapping: {path}")
    errors = validate(data, load_schema("verification"))
    if errors:
        raise ManifestError("manifest failed validation:\n  " + "\n  ".join(errors))
    reqs = data["requirements"]
    not_applicable = {entry["req"]: entry["reason"] for entry in data.get("not_applicable", [])}
    return Manifest(
        schema_version=data["schema_version"],
        requirements_source=reqs["source"],
        requirements_path=reqs["path"],
        id_pattern=reqs.get("id_pattern", DEFAULT_ID_PATTERN),
        test_roots=list(data.get("test_roots", [])),
        layers=list(data.get("layers", [])),
        journeys=list(data.get("journeys", [])),
        not_applicable=not_applicable,
        raw=data,
        path=path,
    )


def find_manifest(root: Path | str) -> Path:
    root = Path(root)
    path = root / DEFAULT_MANIFEST
    if not path.exists():
        raise ManifestError(f"no {DEFAULT_MANIFEST} in {root}")
    return path
