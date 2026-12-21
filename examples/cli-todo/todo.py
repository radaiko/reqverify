#!/usr/bin/env python3
"""Tiny todo CLI used by the reqverify Tier 1 example."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, items: list[dict]) -> None:
    path.write_text(json.dumps(items, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="todo")
    parser.add_argument("--file", default="todo.json")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", help="add a task")
    add.add_argument("title")
    done = sub.add_parser("complete", help="mark a task done")
    done.add_argument("index", type=int)
    sub.add_parser("list", help="list tasks")
    args = parser.parse_args(argv)
    path = Path(args.file)
    items = load(path)
    if args.cmd == "add":
        items.append({"title": args.title, "done": False})
        save(path, items)
        print(f"Added: {args.title}")
        return 0
    if args.cmd == "complete":
        if not 1 <= args.index <= len(items):
            print(f"No task {args.index}", file=sys.stderr)
            return 1
        items[args.index - 1]["done"] = True
        save(path, items)
        # Deliberately reports "done" instead of the UI's "Completed task" wording;
        # the failing example journey catches this wording regression.
        print(f"Task {args.index} marked done")
        return 0
    for index, item in enumerate(items, start=1):
        mark = "x" if item["done"] else " "
        print(f"{index}. [{mark}] {item['title']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
