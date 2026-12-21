"""Small stdlib JSON-Schema-subset validator and schema loader.

The project keeps `jsonschema` out of the core so it stays stdlib-only. This
validator implements the keywords used by `schemas/*.schema.json`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    py_type = _TYPES.get(expected)
    if py_type is None:
        raise ValueError(f"unsupported schema type: {expected}")
    if expected in ("object", "array", "string", "boolean"):
        return isinstance(value, py_type)
    return isinstance(value, py_type)


def _resolve_ref(ref: str, root: dict[str, Any]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"unsupported $ref: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part]
    if not isinstance(node, dict):
        raise ValueError(f"$ref does not resolve to a schema: {ref}")
    return node


def validate(instance: Any, schema: dict[str, Any], root: dict[str, Any] | None = None, path: str = "$") -> list[str]:
    """Return a list of human-readable validation errors (empty means valid)."""
    if root is None:
        root = schema
    errors: list[str] = []

    if "$ref" in schema:
        return validate(instance, _resolve_ref(schema["$ref"], root), root, path)

    if "const" in schema:
        if instance != schema["const"] or type(instance) is not type(schema["const"]):
            errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")
            return errors

    if "enum" in schema:
        if not any(instance == opt and type(instance) is type(opt) for opt in schema["enum"]):
            errors.append(f"{path}: value {instance!r} not in {schema['enum']!r}")
            return errors

    expected_type = schema.get("type")
    if expected_type is not None:
        types = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_type_matches(instance, t) for t in types):
            errors.append(f"{path}: expected type {expected_type}, got {type(instance).__name__}")
            return errors

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(f"{path}: missing required property {req!r}")
        props = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in props:
                errors.extend(validate(value, props[key], root, f"{path}.{key}"))
            elif additional is False:
                errors.append(f"{path}: additional property {key!r} is not allowed")
            elif isinstance(additional, dict):
                errors.extend(validate(value, additional, root, f"{path}.{key}"))

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: expected at least {schema['minItems']} items, got {len(instance)}")
        if schema.get("uniqueItems") and len(instance) > 1:
            seen: list[Any] = []
            for item in instance:
                if item in seen:
                    errors.append(f"{path}: duplicate item {item!r}")
                    break
                seen.append(item)
            # JSON-typed duplicates of booleans and ints compare equal in Python.
            if len({json.dumps(i, sort_keys=True, default=str) for i in instance}) != len(instance):
                if not errors:
                    errors.append(f"{path}: items are not unique")
        if "items" in schema:
            for idx, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], root, f"{path}[{idx}]"))

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: string shorter than {schema['minLength']} characters")
        if "pattern" in schema:
            import re

            if re.search(schema["pattern"], instance) is None:
                errors.append(f"{path}: {instance!r} does not match pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: {instance} is less than minimum {schema['minimum']}")

    return errors


def is_valid(instance: Any, schema: dict[str, Any]) -> bool:
    return not validate(instance, schema)


def schema_dir() -> Path:
    override = os.environ.get("REQVERIFY_SCHEMA_DIR")
    if override:
        return Path(override)
    here = Path(__file__).resolve().parent
    packaged = here / "schemas"
    if packaged.is_dir():
        return packaged
    # Running from a source checkout without packaged schemas.
    return here.parents[1] / "schemas"


def load_schema(name: str) -> dict[str, Any]:
    """Load a schema by short name, e.g. 'run-record' or 'verification'."""
    filename = name if name.endswith(".json") else f"{name}.schema.json"
    path = schema_dir() / filename
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
