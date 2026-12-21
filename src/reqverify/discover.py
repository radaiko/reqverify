"""Requirement discovery and `@req` test-tag scanning (Tier 0)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import yaml_lite
from .manifest import Manifest

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "target",
    "build",
    "dist",
    "out",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".tox",
    ".gradle",
    "DerivedData",
    ".next",
    "coverage",
    "htmlcov",
    ".idea",
    ".vscode",
}

CODE_SUFFIXES = {".rs", ".py", ".kt", ".kts", ".swift", ".sh", ".bash"}
FLOW_SUFFIXES = {".yaml", ".yml"}


@dataclass
class Discovery:
    requirements: list[dict[str, Any]] = field(default_factory=list)
    tags: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    @property
    def requirement_ids(self) -> set[str]:
        return {r["id"] for r in self.requirements}


def _iter_files(path: Path, suffixes: set[str] | None = None, glob: str | None = None) -> Iterator[Path]:
    if path.is_file():
        yield path
        return
    if not path.is_dir():
        return
    if glob is not None:
        return
    for p in sorted(path.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(path).parts
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel_parts[:-1]):
            continue
        if suffixes is None or p.suffix.lower() in suffixes:
            yield p


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def discover_markdown(path: Path, pattern: re.Pattern[str], root: Path) -> list[dict[str, Any]]:
    heading_re = re.compile(r"^(#{1,6})\s+(.*)$")
    results: list[dict[str, Any]] = []
    for file in _iter_files(path, suffixes={".md", ".markdown"}):
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, line in enumerate(lines):
            m = heading_re.match(line)
            if not m:
                continue
            heading = m.group(2).strip()
            idm = re.match(rf"^({pattern.pattern})(?:\b|[:.\-\s])(.*)$", heading)
            if not idm:
                idm = re.match(rf"^({pattern.pattern})$", heading)
                if not idm:
                    continue
                req_id, rest = idm.group(1), ""
            else:
                req_id, rest = idm.group(1), idm.group(2).strip(" :-\u2013\u2014")
            body: list[str] = []
            for j in range(idx + 1, len(lines)):
                nxt = heading_re.match(lines[j])
                if nxt:
                    break
                body.append(lines[j].strip())
            text = rest
            body_text = " ".join(part for part in body if part)
            if body_text:
                text = f"{text} {body_text}".strip() if text else body_text
            results.append(
                {
                    "id": req_id,
                    "text": text.strip(),
                    "source_path": _rel(file, root),
                    "line": idx + 1,
                }
            )
    return results


def discover_yaml(path: Path, pattern: re.Pattern[str], root: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    files = list(_iter_files(path, suffixes={".yaml", ".yml"}))
    for file in files:
        raw = file.read_text(encoding="utf-8", errors="replace")
        try:
            data = yaml_lite.parse(raw)
        except yaml_lite.YamlError as exc:
            raise ValueError(f"cannot parse requirement YAML {file}: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("requirements", [])
        if not isinstance(data, list):
            raise TypeError(f"YAML requirement file must be a list of {{id, text}}: {file}")
        lines = raw.splitlines()
        for item in data:
            if not isinstance(item, dict) or "id" not in item:
                raise ValueError(f"YAML requirement entry missing id in {file}")
            req_id = str(item["id"])
            if not pattern.fullmatch(req_id):
                continue
            text = str(item.get("text", ""))
            line_no = 1
            for idx, line in enumerate(lines, start=1):
                if re.search(rf"\bid\s*:\s*['\"]?{re.escape(req_id)}['\"]?\s*$", line):
                    line_no = idx
                    break
            results.append(
                {
                    "id": req_id,
                    "text": text,
                    "source_path": _rel(file, root),
                    "line": line_no,
                }
            )
    return results


def discover_openspec(path: Path, pattern: re.Pattern[str], root: Path) -> list[dict[str, Any]]:
    heading_re = re.compile(rf"^(#{{1,6}})\s*Requirement:\s*({pattern.pattern})(?:\b|[:.\-\s])(.*)$")
    any_heading = re.compile(r"^(#{1,6})\s+(.*)$")
    results: list[dict[str, Any]] = []
    for file in _iter_files(path, suffixes={".md"}):
        if file.name.lower() != "spec.md":
            continue
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, line in enumerate(lines):
            m = heading_re.match(line)
            if not m:
                continue
            level = len(m.group(1))
            req_id = m.group(2)
            rest = m.group(3).strip(" :-\u2013\u2014")
            body: list[str] = []
            for j in range(idx + 1, len(lines)):
                hm = any_heading.match(lines[j])
                if hm and len(hm.group(1)) <= level:
                    break
                body.append(lines[j].strip())
            body_text = "\n".join(body).strip()
            text = f"{rest}\n\n{body_text}".strip() if body_text else rest
            results.append(
                {
                    "id": req_id,
                    "text": text,
                    "source_path": _rel(file, root),
                    "line": idx + 1,
                }
            )
    return results


def discover_glob(root: Path, pattern_str: str, id_pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    """Glob adapter: first matching line per file carrying an ID."""
    results: list[dict[str, Any]] = []
    marker = re.compile(rf"(?:^|\s)({id_pattern.pattern})(?:\b|[:.\-\s])(.*)$")
    for file in sorted(root.glob(pattern_str)):
        if not file.is_file() or file.suffix.lower() in FLOW_SUFFIXES:
            continue
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        for idx, line in enumerate(lines):
            stripped = re.sub(r"^\s*#+\s*", "", line).strip()
            m = marker.search(stripped)
            if not m:
                continue
            req_id = m.group(1)
            text = m.group(2).strip(" :-\u2013\u2014")
            results.append(
                {"id": req_id, "text": text, "source_path": _rel(file, root), "line": idx + 1}
            )
    return results


def discover_requirements(root: Path, manifest: Manifest) -> list[dict[str, Any]]:
    pattern = re.compile(manifest.id_pattern)
    base = (root / manifest.requirements_path).resolve() if not Path(manifest.requirements_path).is_absolute() else Path(manifest.requirements_path)
    source = manifest.requirements_source
    if source == "markdown":
        reqs = discover_markdown(base, pattern, root)
    elif source == "yaml":
        reqs = discover_yaml(base, pattern, root)
    elif source == "openspec":
        reqs = discover_openspec(base, pattern, root)
    elif source == "glob":
        reqs = discover_glob(root, manifest.requirements_path, pattern)
    else:
        raise ValueError(f"unknown requirement source: {source}")
    # Deduplicate by id, keeping first occurrence in file order.
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for req in sorted(reqs, key=lambda r: (r["source_path"], r["line"])):
        if req["id"] in seen:
            continue
        seen.add(req["id"])
        unique.append(req)
    return unique


# --- test-tag scanning ----------------------------------------------------


def _comment_part(line: str, lang: str | None = None) -> str | None:
    """Return the comment portion of a line, or None."""
    stripped = line.lstrip()
    if stripped.startswith(("/*", "*")):
        return line
    if stripped.startswith("--"):
        return line
    markers = ("#",) if lang in ("python", "shell", "flow") else ("#", "//")
    if lang == "rust":
        markers = ("//",)
    quote: str | None = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                quote = None
        elif quote == "'":
            if ch == "\\":
                i += 2
                continue
            if ch == "'":
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch in markers or (
                ch == "/" and i + 1 < len(line) and line[i + 1] == "/" and "//" in markers
            ):
                return line[i:]
        i += 1
    return None


def _extract_tags(text: str, pattern: re.Pattern[str]) -> list[str]:
    return re.findall(rf"@req\s+({pattern.pattern})\b", text)


def _walk_test_roots(root: Path, manifest: Manifest) -> Iterator[tuple[Path, str]]:
    for root_str in manifest.test_roots:
        base = root / root_str
        if base.is_file():
            yield base, base.suffix.lower()
            continue
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(base).parts
            if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel[:-1]):
                continue
            suffix = p.suffix.lower()
            if suffix in CODE_SUFFIXES or suffix in FLOW_SUFFIXES:
                yield p, suffix


def _language(suffix: str) -> str:
    return {
        ".rs": "rust",
        ".py": "python",
        ".kt": "kotlin",
        ".kts": "kotlin",
        ".swift": "swift",
        ".sh": "shell",
        ".bash": "shell",
        ".yaml": "flow",
        ".yml": "flow",
    }[suffix]


def scan_tags(
    root: Path, manifest: Manifest, requirement_ids: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    pattern = re.compile(manifest.id_pattern)
    tags: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []

    for file, suffix in _walk_test_roots(root, manifest):
        lang = _language(suffix)
        rel = _rel(file, root)
        lines = file.read_text(encoding="utf-8", errors="replace").splitlines()

        if lang == "flow":
            test_id = file.stem
            for idx, line in enumerate(lines, start=1):
                comment = _comment_part(line, lang)
                if not comment:
                    continue
                for req_id in _extract_tags(comment, pattern):
                    tags.append(
                        {
                            "req": req_id,
                            "test_id": test_id,
                            "file": rel,
                            "line": idx,
                            "language": lang,
                        }
                    )
            continue

        pending: list[tuple[str, int]] = []
        has_test_marker = False

        def flush_unattached(rel: str = rel) -> None:
            nonlocal pending
            for req_id, line_no in pending:
                diagnostics.append(
                    {
                        "kind": "tag_on_non_test",
                        "req": req_id,
                        "file": rel,
                        "line": line_no,
                        "detail": "tag is not attached to a test definition",
                    }
                )
            pending = []

        def attach(test_id: str, rel: str = rel, lang: str = lang) -> None:
            nonlocal pending
            for req_id, line_no in pending:
                tags.append(
                    {
                        "req": req_id,
                        "test_id": test_id,
                        "file": rel,
                        "line": line_no,
                        "language": lang,
                    }
                )
            pending = []

        for idx, line in enumerate(lines, start=1):
            comment = _comment_part(line, lang)
            line_tags = _extract_tags(comment, pattern) if comment else []
            code = line[: len(line) - len(comment)].strip() if comment else line.strip()

            if comment and not code:
                pending.extend((t, idx) for t in line_tags)
                continue

            if not code:
                continue

            # Decorators / attributes interleave with pending tags.
            if lang == "python" and code.startswith("@"):
                pending.extend((t, idx) for t in line_tags)
                continue
            if lang == "rust" and code.startswith("#["):
                pending.extend((t, idx) for t in line_tags)
                if re.search(r"#\[(?:[\w:]+::)?test\b|#\[rstest\b|#\[test_case\b", code):
                    has_test_marker = True
                continue
            if lang in ("kotlin", "swift") and code.startswith("@"):
                pending.extend((t, idx) for t in line_tags)
                if re.search(r"@\w*Test\b", code):
                    has_test_marker = True
                continue

            # Definition lines.
            test_id: str | None = None
            is_test = False
            if lang == "rust":
                m = re.match(r"^(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)", code)
                if m:
                    test_id = m.group(1)
                    is_test = has_test_marker
            elif lang == "python":
                m = re.match(r"^(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", code)
                if m:
                    test_id = m.group(1)
                    is_test = test_id.startswith("test")
            elif lang == "kotlin":
                m = re.match(r"^(?:[\w<>?,\s]*\s)?fun\s+(?:`([^`]+)`|([A-Za-z_][A-Za-z0-9_]*))\s*\(", code)
                if m:
                    test_id = m.group(1) or m.group(2)
                    is_test = has_test_marker
            elif lang == "swift":
                m = re.match(r"^(?:[\w\s]*\s)?func\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", code)
                if m:
                    test_id = m.group(1)
                    is_test = test_id.startswith("test")
            elif lang == "shell":
                m = re.match(r'^@test\s+"([^"]+)"', code)
                if m:
                    test_id = m.group(1)
                    is_test = True
                else:
                    m = re.match(r"^(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\)", code)
                    if m:
                        test_id = m.group(1)
                        is_test = test_id.startswith("test")

            if line_tags:
                pending.extend((t, idx) for t in line_tags)

            if test_id is not None:
                if is_test:
                    attach(test_id)
                else:
                    flush_unattached()
                has_test_marker = False
                continue

            if code:
                flush_unattached()
                has_test_marker = False

        if pending:
            flush_unattached()

    # Dangling tags reference unknown requirements.
    for tag in tags:
        if tag["req"] not in requirement_ids:
            diagnostics.append(
                {
                    "kind": "dangling_tag",
                    "req": tag["req"],
                    "file": tag["file"],
                    "line": tag["line"],
                    "detail": "tag references a requirement not found in the requirement source",
                }
            )
    # Tags attached to unknown requirement IDs still appear in the tag list.
    tags.sort(key=lambda t: (t["file"], t["line"], t["req"]))
    return tags, diagnostics


def discover_all(root: Path, manifest: Manifest) -> Discovery:
    requirements = discover_requirements(root, manifest)
    req_ids = {r["id"] for r in requirements}
    tags, diagnostics = scan_tags(root, manifest, req_ids)
    return Discovery(requirements=requirements, tags=tags, diagnostics=diagnostics)
