"""Minimal, dependency-free YAML subset parser.

Supports what reqverify manifests, requirement lists and journey files need:
indentation-based mappings and sequences, inline flow lists/maps, quoted and
plain scalars, comments, and literal/folded block scalars. It is intentionally
not a full YAML implementation.
"""

from __future__ import annotations

import re
from typing import Any


class YamlError(ValueError):
    def __init__(self, message: str, line: int | None = None):
        self.line = line
        if line is not None:
            message = f"line {line}: {message}"
        super().__init__(message)


_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$")


def _strip_comment(line: str) -> str:
    """Remove a trailing `# comment`, respecting single/double quotes."""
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
            if ch == "'":
                if i + 1 < len(line) and line[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


def _split_key(content: str, lineno: int) -> tuple[str, str] | None:
    """Split `key: value` at the first unquoted colon followed by space/EOL."""
    quote: str | None = None
    i = 0
    while i < len(content):
        ch = content[i]
        if quote == '"':
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                quote = None
        elif quote == "'":
            if ch == "'":
                if i + 1 < len(content) and content[i + 1] == "'":
                    i += 2
                    continue
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
            elif ch == ":" and (i + 1 == len(content) or content[i + 1] in " \t"):
                key = _parse_scalar(content[:i].strip(), lineno)
                if not isinstance(key, (str, int, float, bool)) or key is None:
                    raise YamlError("mapping key must be a scalar", lineno)
                return str(key), content[i + 1 :].strip()
        i += 1
    return None


def _parse_scalar(text: str, lineno: int) -> Any:
    text = text.strip()
    if text == "":
        return None
    if text[0] in "[{":
        value, pos = _parse_flow(text, 0, lineno)
        if text[pos:].strip():
            raise YamlError(f"unexpected trailing content: {text[pos:]!r}", lineno)
        return value
    if text[0] == '"':
        value, pos = _parse_double_quoted(text, 0, lineno)
        if text[pos:].strip():
            raise YamlError(f"unexpected trailing content: {text[pos:]!r}", lineno)
        return value
    if text[0] == "'":
        value, pos = _parse_single_quoted(text, 0, lineno)
        if text[pos:].strip():
            raise YamlError(f"unexpected trailing content: {text[pos:]!r}", lineno)
        return value
    low = text.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text):
        return float(text)
    return text


def _parse_single_quoted(text: str, pos: int, lineno: int) -> tuple[str, int]:
    assert text[pos] == "'"
    pos += 1
    out: list[str] = []
    while pos < len(text):
        ch = text[pos]
        if ch == "'":
            if pos + 1 < len(text) and text[pos + 1] == "'":
                out.append("'")
                pos += 2
                continue
            return "".join(out), pos + 1
        out.append(ch)
        pos += 1
    raise YamlError("unterminated single-quoted string", lineno)


def _parse_double_quoted(text: str, pos: int, lineno: int) -> tuple[str, int]:
    assert text[pos] == '"'
    pos += 1
    out: list[str] = []
    escapes = {
        "n": "\n",
        "t": "\t",
        "r": "\r",
        "\\": "\\",
        '"': '"',
        "/": "/",
        "b": "\b",
        "f": "\f",
    }
    while pos < len(text):
        ch = text[pos]
        if ch == '"':
            return "".join(out), pos + 1
        if ch == "\\":
            if pos + 1 >= len(text):
                raise YamlError("unterminated escape", lineno)
            esc = text[pos + 1]
            if esc in escapes:
                out.append(escapes[esc])
                pos += 2
                continue
            if esc == "u" and pos + 5 < len(text):
                try:
                    out.append(chr(int(text[pos + 2 : pos + 6], 16)))
                except ValueError as exc:
                    raise YamlError("bad unicode escape", lineno) from exc
                pos += 6
                continue
            raise YamlError(f"unsupported escape \\{esc}", lineno)
        out.append(ch)
        pos += 1
    raise YamlError("unterminated double-quoted string", lineno)


def _skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos] in " \t":
        pos += 1
    return pos


def _parse_flow(text: str, pos: int, lineno: int, stop: str | None = None) -> tuple[Any, int]:
    """Parse a flow value starting at pos. stop is a set of terminator chars."""
    pos = _skip_ws(text, pos)
    if pos >= len(text):
        raise YamlError("unexpected end of flow value", lineno)
    ch = text[pos]
    if ch == "[":
        pos += 1
        items: list[Any] = []
        pos = _skip_ws(text, pos)
        if pos < len(text) and text[pos] == "]":
            return items, pos + 1
        while True:
            value, pos = _parse_flow(text, pos, lineno, stop=",]")
            items.append(value)
            pos = _skip_ws(text, pos)
            if pos >= len(text):
                raise YamlError("unterminated flow list", lineno)
            if text[pos] == ",":
                pos += 1
                pos = _skip_ws(text, pos)
                if pos < len(text) and text[pos] == "]":
                    return items, pos + 1
                continue
            if text[pos] == "]":
                return items, pos + 1
            raise YamlError(f"expected ',' or ']' in flow list, got {text[pos]!r}", lineno)
    if ch == "{":
        pos += 1
        mapping: dict[str, Any] = {}
        pos = _skip_ws(text, pos)
        if pos < len(text) and text[pos] == "}":
            return mapping, pos + 1
        while True:
            pos = _skip_ws(text, pos)
            key, pos = _parse_flow_scalar_until_colon(text, pos, lineno)
            pos = _skip_ws(text, pos)
            if pos >= len(text) or text[pos] != ":":
                raise YamlError("expected ':' in flow map", lineno)
            pos += 1
            value, pos = _parse_flow(text, pos, lineno, stop=",}")
            mapping[str(key)] = value
            pos = _skip_ws(text, pos)
            if pos >= len(text):
                raise YamlError("unterminated flow map", lineno)
            if text[pos] == ",":
                pos += 1
                pos = _skip_ws(text, pos)
                if pos < len(text) and text[pos] == "}":
                    return mapping, pos + 1
                continue
            if text[pos] == "}":
                return mapping, pos + 1
            raise YamlError(f"expected ',' or '}}' in flow map, got {text[pos]!r}", lineno)
    # scalar
    start = pos
    quote: str | None = None
    while pos < len(text):
        c = text[pos]
        if quote == '"':
            if c == "\\":
                pos += 2
                continue
            if c == '"':
                quote = None
                pos += 1
                continue
        elif quote == "'":
            if c == "'":
                if pos + 1 < len(text) and text[pos + 1] == "'":
                    pos += 2
                    continue
                quote = None
            pos += 1
            continue
        else:
            if c in ('"', "'"):
                quote = c
            elif stop and c in stop:
                break
        pos += 1
    raw = text[start:pos].strip()
    if raw == "":
        raise YamlError("empty flow value", lineno)
    if raw[0] in "[{":
        # Nested flow already handled above; this is unreachable except odd input.
        raise YamlError("nested flow value", lineno)
    return _parse_scalar(raw, lineno), pos


def _parse_flow_scalar_until_colon(text: str, pos: int, lineno: int) -> tuple[str, int]:
    start = pos
    quote: str | None = None
    while pos < len(text):
        c = text[pos]
        if quote == '"':
            if c == "\\":
                pos += 2
                continue
            if c == '"':
                quote = None
        elif quote == "'":
            if c == "'":
                quote = None
        else:
            if c in ('"', "'"):
                quote = c
            elif c == ":":
                break
        pos += 1
    raw = text[start:pos].strip()
    if raw == "":
        raise YamlError("empty flow map key", lineno)
    value = _parse_scalar(raw, lineno)
    return value, pos


class _Line:
    __slots__ = ("content", "indent", "lineno", "raw")

    def __init__(self, indent: int, content: str, lineno: int, raw: str):
        self.indent = indent
        self.content = content
        self.lineno = lineno
        self.raw = raw


class _Parser:
    def __init__(self, lines: list[_Line]):
        self.lines = lines
        self.i = 0

    def peek(self) -> _Line | None:
        return self.lines[self.i] if self.i < len(self.lines) else None

    def parse_block(self, indent: int) -> Any:
        line = self.peek()
        assert line is not None
        if line.content.startswith("- ") or line.content == "-":
            return self.parse_sequence(indent)
        return self.parse_mapping(indent)

    def parse_sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                break
            if line.indent > indent:
                raise YamlError("unexpected indentation", line.lineno)
            if not (line.content.startswith("- ") or line.content == "-"):
                break
            self.i += 1
            rest = line.content[1:].strip()
            if rest == "":
                nxt = self.peek()
                if nxt is not None and nxt.indent > indent:
                    items.append(self.parse_block(nxt.indent))
                else:
                    items.append(None)
                continue
            if rest[0] in "[{":
                items.append(_parse_scalar(rest, line.lineno))
                continue
            pair = _split_key(rest, line.lineno)
            if pair is not None and not rest.startswith(('"', "'")):
                key, val = pair
                item: dict[str, Any] = {}
                item_indent = indent + 2
                # Re-align nested content to the mapping column (after "- ").
                self._parse_mapping_entry(item, key, val, item_indent, line.lineno)
                # continuation keys of this item
                while True:
                    nxt = self.peek()
                    if nxt is None or nxt.indent <= indent:
                        break
                    if nxt.indent < item_indent:
                        break
                    if nxt.indent > item_indent:
                        raise YamlError("unexpected indentation in sequence mapping", nxt.lineno)
                    if nxt.content.startswith("- ") or nxt.content == "-":
                        break
                    self.i += 1
                    pair2 = _split_key(nxt.content, nxt.lineno)
                    if pair2 is None:
                        raise YamlError("expected 'key: value'", nxt.lineno)
                    self._parse_mapping_entry(item, pair2[0], pair2[1], item_indent, nxt.lineno)
                items.append(item)
                continue
            # simple scalar item
            items.append(_parse_scalar(rest, line.lineno))
        return items

    def _parse_mapping_entry(
        self, mapping: dict[str, Any], key: str, val: str, indent: int, lineno: int
    ) -> None:
        if key in mapping:
            raise YamlError(f"duplicate key {key!r}", lineno)
        if val in ("|", ">", "|-", ">-", "|+", ">+"):
            mapping[key] = self._parse_block_scalar(indent, lineno, val)
            return
        if val == "":
            nxt = self.peek()
            if nxt is not None and nxt.indent > indent:
                mapping[key] = self.parse_block(nxt.indent)
            else:
                mapping[key] = None
            return
        mapping[key] = _parse_scalar(val, lineno)

    def _parse_block_scalar(self, indent: int, lineno: int, indicator: str) -> str:
        folded = indicator.startswith(">")
        keep = indicator.endswith("+")
        strip = indicator.endswith("-")
        collected: list[str] = []
        block_indent: int | None = None
        while True:
            line = self.peek()
            if line is None:
                break
            if line.indent <= indent:
                break
            raw = line.raw
            if block_indent is None:
                block_indent = line.indent
            if len(raw) >= block_indent:
                collected.append(raw[block_indent:])
            else:
                collected.append("")
            self.i += 1
        if folded:
            out = " ".join(part.strip() for part in collected if part.strip())
        else:
            out = "\n".join(collected)
        if not strip:
            out += "\n"
        if keep:
            out += "\n"
        return out

    def parse_mapping(self, indent: int) -> dict[str, Any]:
        mapping: dict[str, Any] = {}
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                break
            if line.indent > indent:
                raise YamlError("unexpected indentation", line.lineno)
            if line.content.startswith("- ") or line.content == "-":
                break
            pair = _split_key(line.content, line.lineno)
            if pair is None:
                raise YamlError("expected 'key: value'", line.lineno)
            self.i += 1
            self._parse_mapping_entry(mapping, pair[0], pair[1], indent, line.lineno)
        return mapping


def _preprocess(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for idx, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.lstrip(" ")
        if stripped.startswith("\t"):
            # Tabs in indentation are not valid YAML; reject clearly.
            if raw[: len(raw) - len(raw.lstrip())].find("\t") != -1 or raw.startswith("\t"):
                raise YamlError("tabs are not allowed for indentation", idx)
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.rstrip() in ("---", "..."):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        content = _strip_comment(raw[indent:])
        if not content:
            continue
        lines.append(_Line(indent, content.strip(), idx, raw.rstrip()))
    return lines


def parse(text: str) -> Any:
    """Parse a YAML subset document into Python objects."""
    lines = _preprocess(text)
    if not lines:
        return None
    parser = _Parser(lines)
    first = lines[0]
    result = parser.parse_block(first.indent)
    trailing = parser.peek()
    if trailing is not None:
        raise YamlError("unexpected trailing content", trailing.lineno)
    return result


def parse_multi(text: str) -> list[Any]:
    """Parse a YAML stream separated by `---` into documents."""
    docs: list[list[str]] = [[]]
    for raw in text.splitlines():
        if raw.strip() == "---":
            if docs[-1]:
                docs.append([])
            continue
        if raw.strip() == "...":
            continue
        docs[-1].append(raw)
    return [
        parse("\n".join(doc))
        for doc in docs
        if any(line.strip() and not line.strip().startswith("#") for line in doc)
    ]
