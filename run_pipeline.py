#!/usr/bin/env python3
"""Batch pipeline runner.

Pipeline A (Demo -> v1):
- Iterate all transcripts in data/demo_calls/
- Extract memo.json
- Generate agent_spec.json
- Store under outputs/accounts/<account_id>/v1/

Pipeline B (Onboarding -> v2):
- Iterate all transcripts in data/onboarding_calls/
- Load existing v1 memo.json
- Extract updates from onboarding transcript
- Write v2 memo.json and v2 agent_spec.json
- Generate changelog.md between v1 and v2
- Store under outputs/accounts/<account_id>/v2/

Logging:
- prints "Processing account: <id>"

Zero-cost:
- Uses optional local Ollama if env var OLLAMA_MODEL is set.
- Otherwise uses rule-based extraction.

CLI:
  python run_pipeline.py
  python run_pipeline.py --no-ollama
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


# Allow importing scripts/* when running from repo root
REPO_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(REPO_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from extract_account_memo import extract_account_memo
from generate_agent_spec import build_agent_spec
from update_agent_from_onboarding import update_from_onboarding


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def write_json(path: str, obj: Dict[str, Any]) -> None:
    """Write JSON atomically to avoid partial files on interruption."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        _ensure_dir(parent)

    fd, tmp_path = tempfile.mkstemp(prefix="._tmp_", suffix=".json", dir=parent or None)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp_path, path)
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def upsert_task_item(account_id: str, version: str, source_path: str) -> str:
    """Create/update a local task tracker item (mock integration).

    This satisfies the requirement to create a tracking item without using a paid API.
    """
    tasks_path = os.path.join(REPO_DIR, "outputs", "task_tracker.json")
    existing: Dict[str, Any] = {"tasks": []}
    if os.path.exists(tasks_path):
        try:
            with open(tasks_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict) and isinstance(loaded.get("tasks"), list):
                existing = loaded
        except Exception:
            existing = {"tasks": []}

    tasks: List[Dict[str, Any]] = existing.get("tasks", [])
    # Idempotent: one task per account per version
    for t in tasks:
        if t.get("account_id") == account_id and t.get("version") == version:
            return tasks_path

    tasks.append(
        {
            "account_id": account_id,
            "version": version,
            "status": "created",
            "source": os.path.basename(source_path),
            "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
    )
    write_json(tasks_path, {"tasks": tasks})
    return tasks_path


def list_transcripts(dir_path: str) -> List[str]:
    if not os.path.isdir(dir_path):
        return []
    files: List[str] = []
    for name in os.listdir(dir_path):
        if name.startswith("."):
            continue
        full = os.path.join(dir_path, name)
        if os.path.isfile(full) and os.path.splitext(name)[1].lower() in (".txt", ".md"):
            files.append(full)
    return sorted(files)


def list_onboarding_inputs(dir_path: str) -> List[str]:
    if not os.path.isdir(dir_path):
        return []
    files: List[str] = []
    for name in os.listdir(dir_path):
        if name.startswith("."):
            continue
        full = os.path.join(dir_path, name)
        if os.path.isfile(full) and os.path.splitext(name)[1].lower() in (".txt", ".md", ".json"):
            files.append(full)
    return sorted(files)


def account_id_from_filename(path: str) -> Optional[str]:
    base = os.path.basename(path)
    stem = os.path.splitext(base)[0]
    m = re.search(r"(?i)(account|acct)[_-]?(?P<id>[a-z0-9]+)", stem)
    if m:
        return m.group("id")
    return None


def account_id_from_onboarding_input(path: str) -> Optional[str]:
    account_id = account_id_from_filename(path)
    if account_id:
        return account_id
    if os.path.splitext(path)[1].lower() == ".json":
        try:
            with open(path, "r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict) and obj.get("account_id"):
                return str(obj.get("account_id")).strip()
        except Exception:
            return None
    return None


def outputs_dir_for(account_id: str, version: str) -> str:
    return os.path.join(REPO_DIR, "outputs", "accounts", account_id, version)


def run_demo_pipeline(demo_dir: str, use_ollama: bool) -> Dict[str, Any]:
    transcripts = list_transcripts(demo_dir)
    processed = 0
    skipped = 0
    errored = 0
    items: List[Dict[str, Any]] = []

    for path in transcripts:
        item: Dict[str, Any] = {"input": path, "pipeline": "demo", "version": "v1"}
        try:
            memo = extract_account_memo(path, use_ollama=use_ollama)
            account_id = memo.get("account_id") or account_id_from_filename(path)
            if not account_id:
                print("Skipping transcript (missing account_id):", path)
                skipped += 1
                item.update({"status": "skipped", "reason": "missing_account_id"})
                items.append(item)
                continue

            item["account_id"] = account_id
            print("Processing account:", account_id)

            out_dir = outputs_dir_for(account_id, "v1")
            _ensure_dir(out_dir)

            memo_path = os.path.join(out_dir, "memo.json")
            spec_path = os.path.join(out_dir, "agent_spec.json")

            # Never overwrite an existing v1 (idempotent)
            if os.path.exists(memo_path) and os.path.exists(spec_path):
                skipped += 1
                item.update({"status": "skipped", "reason": "already_exists"})
                items.append(item)
                continue

            write_json(memo_path, memo)
            spec = build_agent_spec(memo, version="v1")
            write_json(spec_path, spec)

            upsert_task_item(account_id=account_id, version="v1", source_path=path)
            processed += 1
            item.update({"status": "processed", "outputs": {"memo": memo_path, "agent_spec": spec_path}})
            items.append(item)

        except Exception as e:
            errored += 1
            item.update({"status": "error", "error": f"{type(e).__name__}: {e}"})
            items.append(item)

    return {"processed": processed, "skipped": skipped, "errored": errored, "total": len(transcripts), "items": items}


def run_onboarding_pipeline(onboarding_dir: str, use_ollama: bool) -> Dict[str, Any]:
    transcripts = list_onboarding_inputs(onboarding_dir)
    processed = 0
    skipped = 0
    missing_v1 = 0
    unassigned = 0
    errored = 0
    items: List[Dict[str, Any]] = []

    # Group inputs per account and prefer structured onboarding forms when present.
    by_account: Dict[str, List[str]] = {}
    for path in transcripts:
        aid = account_id_from_onboarding_input(path)
        if not aid:
            unassigned += 1
            items.append({"input": path, "pipeline": "onboarding", "version": "v2", "status": "skipped", "reason": "missing_account_id"})
            continue
        by_account.setdefault(aid, []).append(path)

    def pick_input(paths: List[str]) -> str:
        # Prefer .json forms over transcripts
        paths_sorted = sorted(paths, key=lambda p: (0 if os.path.splitext(p)[1].lower() == ".json" else 1, p))
        return paths_sorted[0]

    for account_id, paths in sorted(by_account.items()):
        path = pick_input(paths)

        item: Dict[str, Any] = {
            "input": path,
            "pipeline": "onboarding",
            "version": "v2",
            "account_id": account_id,
            "candidates": sorted(paths),
            "selected": path,
        }
        try:
            print("Processing account:", account_id)

            v1_memo_path = os.path.join(outputs_dir_for(account_id, "v1"), "memo.json")
            if not os.path.exists(v1_memo_path):
                print("Missing v1 memo for account; skipping onboarding:", account_id)
                missing_v1 += 1
                item.update({"status": "skipped", "reason": "missing_v1"})
                items.append(item)
                continue

            v2_dir = outputs_dir_for(account_id, "v2")
            # Never overwrite v2 if present (idempotent)
            if os.path.exists(os.path.join(v2_dir, "memo.json")):
                skipped += 1
                item.update({"status": "skipped", "reason": "already_exists"})
                items.append(item)
                continue

            v2_memo_path, v2_spec_path, changelog_path = update_from_onboarding(
                v1_memo_path=v1_memo_path,
                onboarding_transcript_path=path,
                out_dir=v2_dir,
                use_ollama=use_ollama,
            )
            upsert_task_item(account_id=account_id, version="v2", source_path=path)
            processed += 1
            item.update(
                {
                    "status": "processed",
                    "outputs": {"memo": v2_memo_path, "agent_spec": v2_spec_path, "changelog": changelog_path},
                }
            )
            items.append(item)
        except Exception as e:
            errored += 1
            item.update({"status": "error", "error": f"{type(e).__name__}: {e}"})
            items.append(item)

    return {
        "processed": processed,
        "skipped": skipped,
        "errored": errored,
        "missing_v1": missing_v1,
        "unassigned": unassigned,
        "total": len(transcripts),
        "items": items,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-dir", default=os.path.join(REPO_DIR, "data", "demo_calls"))
    parser.add_argument("--onboarding-dir", default=os.path.join(REPO_DIR, "data", "onboarding_calls"))
    parser.add_argument("--no-ollama", action="store_true", help="Disable Ollama extraction")
    args = parser.parse_args(argv)

    use_ollama = not args.no_ollama

    demo_report = run_demo_pipeline(args.demo_dir, use_ollama=use_ollama)
    onboarding_report = run_onboarding_pipeline(args.onboarding_dir, use_ollama=use_ollama)

    # Bonus: simple summary report
    report = {
        "demo_pipeline": demo_report,
        "onboarding_pipeline": onboarding_report,
    }

    report_path = os.path.join(REPO_DIR, "outputs", "batch_report.json")
    write_json(report_path, report)

    print("Batch report:", report_path)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
