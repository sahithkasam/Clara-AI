#!/usr/bin/env python3
"""Diff two JSON files and produce a readable changelog.

Goals:
- Stable, human-readable Markdown.
- Works on nested dict/list JSON.
- Zero dependencies.

CLI:
  python scripts/diff_versions.py old.json new.json --out changelog.md
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Change:
    path: str
    change_type: str  # added|removed|modified
    old: Any
    new: Any


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _is_primitive(val: Any) -> bool:
    return val is None or isinstance(val, (str, int, float, bool))


def _format_value(val: Any, max_len: int = 160) -> str:
    if val is None:
        return "null"
    if isinstance(val, str):
        s = val.strip().replace("\n", " ")
        if len(s) > max_len:
            s = s[: max_len - 3] + "..."
        return f"\"{s}\""
    if isinstance(val, (int, float, bool)):
        return json.dumps(val)
    # Compact JSON for lists/dicts
    try:
        s = json.dumps(val, ensure_ascii=False, sort_keys=True)
    except TypeError:
        s = str(val)
    if len(s) > max_len:
        s = s[: max_len - 3] + "..."
    return s


def _join_path(parent: str, key: str) -> str:
    if not parent:
        return key
    return f"{parent}.{key}"


def _join_index(parent: str, idx: int) -> str:
    return f"{parent}[{idx}]" if parent else f"[{idx}]"


def diff_json(old: Any, new: Any, path: str = "") -> List[Change]:
    changes: List[Change] = []

    if type(old) != type(new):
        changes.append(Change(path=path or "<root>", change_type="modified", old=old, new=new))
        return changes

    if _is_primitive(old) and _is_primitive(new):
        if old != new:
            changes.append(Change(path=path or "<root>", change_type="modified", old=old, new=new))
        return changes

    if isinstance(old, dict) and isinstance(new, dict):
        old_keys = set(old.keys())
        new_keys = set(new.keys())

        for k in sorted(new_keys - old_keys):
            changes.append(Change(path=_join_path(path, str(k)), change_type="added", old=None, new=new[k]))

        for k in sorted(old_keys - new_keys):
            changes.append(Change(path=_join_path(path, str(k)), change_type="removed", old=old[k], new=None))

        for k in sorted(old_keys & new_keys):
            changes.extend(diff_json(old[k], new[k], path=_join_path(path, str(k))))

        return changes

    if isinstance(old, list) and isinstance(new, list):
        # Lists: diff by index; if lengths differ, mark add/remove
        min_len = min(len(old), len(new))
        for i in range(min_len):
            changes.extend(diff_json(old[i], new[i], path=_join_index(path, i)))
        for i in range(min_len, len(new)):
            changes.append(Change(path=_join_index(path, i), change_type="added", old=None, new=new[i]))
        for i in range(min_len, len(old)):
            changes.append(Change(path=_join_index(path, i), change_type="removed", old=old[i], new=None))
        return changes

    # Fallback: treat as modified
    if old != new:
        changes.append(Change(path=path or "<root>", change_type="modified", old=old, new=new))
    return changes


def changes_to_markdown(changes: List[Change]) -> str:
    added = [c for c in changes if c.change_type == "added"]
    removed = [c for c in changes if c.change_type == "removed"]
    modified = [c for c in changes if c.change_type == "modified"]

    lines: List[str] = []

    def section(title: str, items: List[str]) -> None:
        lines.append(f"{title}:")
        lines.append("")
        if not items:
            lines.append("* (none)")
        else:
            for it in items:
                lines.append(f"* {it}")
        lines.append("")

    section(
        "Added",
        [f"{c.path} = {_format_value(c.new)}" for c in added],
    )

    section(
        "Modified",
        [f"{c.path} changed from {_format_value(c.old)} to {_format_value(c.new)}" for c in modified],
    )

    section(
        "Removed",
        [f"{c.path} (was {_format_value(c.old)})" for c in removed],
    )

    return "\n".join(lines).rstrip() + "\n"


def _ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def write_text(path: str, content: str) -> None:
    _ensure_parent_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("old", help="Old JSON file")
    parser.add_argument("new", help="New JSON file")
    parser.add_argument("--out", help="Write changelog.md to this path")
    args = parser.parse_args(argv)

    old_obj = load_json(args.old)
    new_obj = load_json(args.new)

    changes = diff_json(old_obj, new_obj)
    md = changes_to_markdown(changes)

    if args.out:
        write_text(args.out, md)
    else:
        print(md, end="")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
