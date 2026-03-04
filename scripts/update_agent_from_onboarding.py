#!/usr/bin/env python3
"""Update an existing Account Memo (v1) using an onboarding transcript to produce v2.

Approach:
- Load v1 memo.json
- Extract candidate updates from onboarding transcript (Ollama optional; otherwise rule-based)
- Apply updates conservatively: only overwrite fields when transcript provides a non-empty value
- Write v2 memo.json and regenerated agent_spec.json
- Generate changelog.md between v1 and v2

CLI:
  python scripts/update_agent_from_onboarding.py \
    --v1-memo outputs/accounts/<id>/v1/memo.json \
    --onboarding data/onboarding_calls/account_<id>_onboarding.txt \
    --out-dir outputs/accounts/<id>/v2
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict, List, Optional, Tuple

# Local modules (scripts/ directory on PYTHONPATH when run as module, or via sys.path hack in run_pipeline.py)
from extract_account_memo import ACCOUNT_MEMO_FIELDS, compute_questions_from_memo, extract_account_memo
from generate_agent_spec import build_agent_spec
from diff_versions import diff_json, changes_to_markdown


def load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        obj = json.load(f)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return obj


def load_updates_from_onboarding_input(path: str, use_ollama: bool) -> Dict[str, Any]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        # Structured onboarding form submission (already JSON)
        return load_json(path)
    # Otherwise treat as transcript text
    return extract_account_memo(path, use_ollama=use_ollama)


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def write_json(path: str, obj: Dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        _ensure_dir(parent)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def write_text(path: str, content: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        _ensure_dir(parent)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def _is_non_empty_value(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, list):
        return any(_is_non_empty_value(x) for x in val)
    if isinstance(val, dict):
        return bool(val)
    return True


def _normalize_scalar(val: Any) -> Any:
    if isinstance(val, str):
        return val.strip()
    return val


def _lists_equal(a: Any, b: Any) -> bool:
    if not isinstance(a, list) or not isinstance(b, list):
        return False
    a_norm = [str(x).strip() for x in a if str(x).strip()]
    b_norm = [str(x).strip() for x in b if str(x).strip()]
    return a_norm == b_norm


def detect_conflicts(v1: Dict[str, Any], updates: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Detect conflicts where updates attempt to change an existing non-empty v1 value.

    Intended for onboarding form merges, but works for any onboarding input.
    """
    conflicts: List[Dict[str, Any]] = []

    for k in ACCOUNT_MEMO_FIELDS:
        if k in ("questions_or_unknowns",):
            continue
        if k not in updates:
            continue

        old = v1.get(k)
        new = updates.get(k)
        if not _is_non_empty_value(old):
            continue
        if not _is_non_empty_value(new):
            continue

        # Special handling: business_hours is an object with subfields
        if k == "business_hours" and isinstance(old, dict) and isinstance(new, dict):
            for sub in ("days", "start", "end", "timezone"):
                old_sub = old.get(sub)
                new_sub = new.get(sub)
                if not _is_non_empty_value(old_sub) or not _is_non_empty_value(new_sub):
                    continue
                if isinstance(old_sub, list) or isinstance(new_sub, list):
                    if isinstance(old_sub, list) and isinstance(new_sub, list) and _lists_equal(old_sub, new_sub):
                        continue
                else:
                    if _normalize_scalar(old_sub) == _normalize_scalar(new_sub):
                        continue
                conflicts.append(
                    {
                        "field": f"business_hours.{sub}",
                        "old": old_sub,
                        "new": new_sub,
                        "reason": "Onboarding update contradicts existing v1 value",
                    }
                )
            continue

        # Lists: compare normalized sequence
        if isinstance(old, list) or isinstance(new, list):
            if isinstance(old, list) and isinstance(new, list) and _lists_equal(old, new):
                continue
            conflicts.append(
                {
                    "field": k,
                    "old": old,
                    "new": new,
                    "reason": "Onboarding update contradicts existing v1 value",
                }
            )
            continue

        # Scalars / dicts
        if isinstance(old, (str, int, float, bool)) and isinstance(new, (str, int, float, bool)):
            if _normalize_scalar(old) == _normalize_scalar(new):
                continue
        else:
            if old == new:
                continue

        conflicts.append(
            {
                "field": k,
                "old": old,
                "new": new,
                "reason": "Onboarding update contradicts existing v1 value",
            }
        )

    return conflicts


def merge_memos(v1: Dict[str, Any], updates: Dict[str, Any]) -> Dict[str, Any]:
    # Start from v1; apply updates conservatively.
    merged: Dict[str, Any] = {k: v1.get(k) for k in ACCOUNT_MEMO_FIELDS}

    # Ensure required keys exist
    for k in ACCOUNT_MEMO_FIELDS:
        if k not in merged:
            merged[k] = None

    # services_supported should remain list
    if merged.get("services_supported") is None:
        merged["services_supported"] = []

    # business_hours should remain an object with expected keys
    bh = merged.get("business_hours")
    if not isinstance(bh, dict):
        merged["business_hours"] = {"days": None, "start": None, "end": None, "timezone": None}
    else:
        for sub in ("days", "start", "end", "timezone"):
            if sub not in bh:
                bh[sub] = None

    # emergency_definition should remain a list
    if merged.get("emergency_definition") is None:
        merged["emergency_definition"] = []

    # Apply update fields
    for k in ACCOUNT_MEMO_FIELDS:
        if k in ("questions_or_unknowns",):
            continue
        if k not in updates:
            continue

        new_val = updates.get(k)
        if _is_non_empty_value(new_val):
            merged[k] = new_val

    # Recompute questions based on the merged memo state.
    merged["questions_or_unknowns"] = compute_questions_from_memo(merged)

    # Keep notes from v1 unless updates has a non-empty notes block
    if _is_non_empty_value(updates.get("notes")):
        merged["notes"] = updates.get("notes")

    return merged


def update_from_onboarding(
    v1_memo_path: str,
    onboarding_transcript_path: str,
    out_dir: str,
    use_ollama: bool = True,
) -> Tuple[str, str, str]:
    """Returns paths: (v2_memo_path, v2_agent_spec_path, changelog_path)."""

    v1 = load_json(v1_memo_path)
    updates = load_updates_from_onboarding_input(onboarding_transcript_path, use_ollama=use_ollama)

    # Detect conflicts only for structured onboarding forms.
    # Onboarding call transcripts are expected to override/refine v1 and are tracked via changelog.
    conflicts: List[Dict[str, Any]] = []
    if os.path.splitext(onboarding_transcript_path)[1].lower() == ".json":
        conflicts = detect_conflicts(v1, updates)

    # Keep the original account_id if present; only set from updates if v1 missing
    if v1.get("account_id") and not updates.get("account_id"):
        updates["account_id"] = v1.get("account_id")

    v2 = merge_memos(v1, updates)

    _ensure_dir(out_dir)
    v2_memo_path = os.path.join(out_dir, "memo.json")
    v2_agent_spec_path = os.path.join(out_dir, "agent_spec.json")
    changelog_path = os.path.join(out_dir, "changelog.md")
    conflicts_path = os.path.join(out_dir, "conflicts.json")

    write_json(v2_memo_path, v2)

    spec = build_agent_spec(v2, version="v2")
    write_json(v2_agent_spec_path, spec)

    changes = diff_json(v1, v2)
    md = changes_to_markdown(changes)
    write_text(changelog_path, md)

    if conflicts:
        write_json(
            conflicts_path,
            {
                "account_id": v2.get("account_id"),
                "source": os.path.basename(onboarding_transcript_path),
                "conflicts": conflicts,
            },
        )

    return v2_memo_path, v2_agent_spec_path, changelog_path


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v1-memo", required=True, help="Path to v1 memo.json")
    parser.add_argument("--onboarding", required=True, help="Path to onboarding transcript .txt")
    parser.add_argument("--out-dir", required=True, help="Directory to write v2 outputs")
    parser.add_argument("--no-ollama", action="store_true", help="Disable Ollama extraction")
    args = parser.parse_args(argv)

    v2_memo, v2_spec, changelog = update_from_onboarding(
        v1_memo_path=args.v1_memo,
        onboarding_transcript_path=args.onboarding,
        out_dir=args.out_dir,
        use_ollama=not args.no_ollama,
    )

    print("Wrote:")
    print("-", v2_memo)
    print("-", v2_spec)
    print("-", changelog)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
