#!/usr/bin/env python3
"""Extract an Account Memo JSON from a transcript.

Zero-cost, local-only.

Extraction strategy:
- Preferred: Ollama local LLM (optional) for structured JSON.
- Fallback: rule-based regex/keyword matching.

If a field is missing/unclear, it is not guessed; it is listed under
`questions_or_unknowns`.

CLI:
  python scripts/extract_account_memo.py path/to/transcript.txt --out memo.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError


ACCOUNT_MEMO_FIELDS: List[str] = [
    "account_id",
    "company_name",
    "business_hours",
    "office_address",
    "services_supported",
    "emergency_definition",
    "emergency_routing_rules",
    "non_emergency_routing_rules",
    "call_transfer_rules",
    "integration_constraints",
    "after_hours_flow_summary",
    "office_hours_flow_summary",
    "questions_or_unknowns",
    "notes",
]


def load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_account_id_from_filename(path: str) -> Optional[str]:
    base = os.path.basename(path)
    stem = os.path.splitext(base)[0]

    # Common patterns: account_123, acct-123, 123-company, company-123
    patterns = [
        r"(?i)account[_-]?(?P<id>[a-z0-9]+)",
        r"(?i)acct[_-]?(?P<id>[a-z0-9]+)",
        r"(?P<id>[a-z0-9]{6,})",  # last resort: long-ish token
    ]
    for pat in patterns:
        m = re.search(pat, stem)
        if m:
            return m.group("id")
    return None


def _extract_labeled_value(text: str, labels: List[str]) -> Optional[str]:
    # Looks for lines like "Company Name: Foo" or "Company - Foo".
    # Returns the first match.
    for label in labels:
        # Multi-line friendly: capture until line end.
        m = re.search(rf"(?im)^[ \t]*{re.escape(label)}[ \t]*[:\-][ \t]*(?P<val>[^\n\r]+?)\s*$", text)
        if m:
            value = m.group("val").strip()
            if value:
                return value
    return None


def _extract_block_after_heading(text: str, headings: List[str], max_chars: int = 1200) -> Optional[str]:
    # Finds a heading line and returns the following paragraph-ish block.
    # Stops at the next "Label:"-style line (common in transcripts).
    for heading in headings:
        # Allow inline value only for explicitly labeled headings: "Heading: value" or "Heading - value".
        # This avoids false positives like "After hours, transfer ...".
        m = re.search(
            rf"(?im)^[ \t]*{re.escape(heading)}[ \t]*(?:(?P<sep>[:\-])[ \t]*(?P<inline>[^\n\r]*))?[ \t]*$",
            text,
        )
        if not m:
            continue
        start = m.end()
        inline = (m.group("inline") or "").strip() if m.group("sep") else ""

        window = text[start : start + max_chars]

        # Stop at the next line that looks like a labeled field heading:
        #   "Call Transfer Rules:" or "Integration Constraints:"
        # Also stop at ALL-CAPS headings.
        stop = re.search(
            r"(?m)^[ \t]*(?:[A-Z][A-Za-z0-9 /()_\-]{2,80}[ \t]*:[ \t]*|[A-Z][A-Z \t0-9_\-]{3,}[ \t]*[:\-]?[ \t]*$)",
            window,
        )
        if stop:
            window = window[: stop.start()]

        cleaned = "\n".join([s for s in [inline, window.strip()] if s]).strip()
        if cleaned:
            return cleaned
    return None


def _extract_business_hours(text: str) -> Optional[str]:
    labeled = _extract_labeled_value(text, ["Business Hours", "Hours", "Office Hours"])
    if labeled:
        return labeled

    # Heuristic patterns like "Mon-Fri 9am-5pm" or "Monday to Friday 8:00-17:00"
    patterns = [
        r"(?i)(mon|monday)\s*(\-|to)\s*(fri|friday)[^\n]{0,60}(\d{1,2}(:\d{2})?\s*(am|pm)?)[^\n]{0,20}(\-|to)\s*(\d{1,2}(:\d{2})?\s*(am|pm)?)",
        r"(?i)(mon|tue|wed|thu|fri|sat|sun)[^\n]{0,10}(\d{1,2}(:\d{2})?\s*(am|pm)?)[^\n]{0,10}(\-|to)\s*(\d{1,2}(:\d{2})?\s*(am|pm)?)",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return _normalize_whitespace(m.group(0))
    return None


def _extract_timezone(text: str) -> Optional[str]:
    labeled = _extract_labeled_value(text, ["Timezone", "Time Zone", "TZ"])
    if labeled:
        return labeled

    # Common abbreviations
    m = re.search(r"(?i)\b(PT|PST|PDT|MT|MST|MDT|CT|CST|CDT|ET|EST|EDT)\b", text)
    if m:
        return m.group(1).upper()
    return None


def _parse_time_token(tok: str) -> Optional[str]:
    tok = tok.strip().lower().replace(" ", "")
    # Accept 8am, 8:30pm, 17:00
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?(am|pm)?$", tok)
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2) or "0")
    ampm = m.group(3)
    if ampm:
        if hh == 12:
            hh = 0
        if ampm == "pm":
            hh += 12
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return None


def _parse_days_token(days_text: str) -> Optional[List[str]]:
    days_text = days_text.strip()
    if not days_text:
        return None
    # Normalize common ranges like Mon-Fri
    day_map = {
        "mon": "Mon",
        "monday": "Mon",
        "tue": "Tue",
        "tues": "Tue",
        "tuesday": "Tue",
        "wed": "Wed",
        "wednesday": "Wed",
        "thu": "Thu",
        "thurs": "Thu",
        "thursday": "Thu",
        "fri": "Fri",
        "friday": "Fri",
        "sat": "Sat",
        "saturday": "Sat",
        "sun": "Sun",
        "sunday": "Sun",
    }
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    m = re.search(r"(?i)\b(mon|monday)\b\s*(?:-|to)\s*\b(fri|friday)\b", days_text)
    if m:
        start = "Mon"
        end = "Fri"
        s_i = order.index(start)
        e_i = order.index(end)
        return order[s_i : e_i + 1]

    tokens = re.split(r"[,/]|\band\b", days_text, flags=re.IGNORECASE)
    days: List[str] = []
    for t in tokens:
        t = t.strip().lower()
        if not t:
            continue
        # handle ranges like Tue-Thu
        r = re.match(r"^(mon|tue|tues|wed|thu|thurs|fri|sat|sun)\s*[-–]\s*(mon|tue|tues|wed|thu|thurs|fri|sat|sun)$", t)
        if r:
            a = day_map.get(r.group(1), "")
            b = day_map.get(r.group(2), "")
            if a in order and b in order:
                s_i = order.index(a)
                e_i = order.index(b)
                if s_i <= e_i:
                    for d in order[s_i : e_i + 1]:
                        if d not in days:
                            days.append(d)
            continue
        if t in day_map:
            d = day_map[t]
            if d not in days:
                days.append(d)
    return days or None


def _business_hours_object(text: str) -> Dict[str, Any]:
    """Return structured business_hours: days/start/end/timezone.

    Never invents values. If parsing fails, values remain null.
    """
    raw = _extract_business_hours(text)
    tz = _extract_timezone(text)

    out: Dict[str, Any] = {"days": None, "start": None, "end": None, "timezone": tz}
    if not raw:
        return out

    # Try to parse days + time range from the raw string
    # Examples: "Mon-Fri 8am-6pm", "Monday to Friday 8:00-17:00"
    m = re.search(
        r"(?i)^(?P<days>[^\d]{2,30})\s+(?P<start>\d{1,2}(:\d{2})?\s*(am|pm)?)\s*(?:-|to)\s*(?P<end>\d{1,2}(:\d{2})?\s*(am|pm)?)\b",
        raw.strip(),
    )
    if m:
        out["days"] = _parse_days_token(m.group("days"))
        out["start"] = _parse_time_token(m.group("start"))
        out["end"] = _parse_time_token(m.group("end"))
        return out

    # Fallback: parse any time range found anywhere
    m2 = re.search(
        r"(?i)(?P<start>\d{1,2}(:\d{2})?\s*(am|pm)?)\s*(?:-|to)\s*(?P<end>\d{1,2}(:\d{2})?\s*(am|pm)?)",
        raw,
    )
    if m2:
        out["start"] = _parse_time_token(m2.group("start"))
        out["end"] = _parse_time_token(m2.group("end"))
    # Days: attempt loose parse on prefix
    out["days"] = _parse_days_token(raw)
    return out


def _emergency_triggers(text: str) -> Optional[List[str]]:
    raw = _extract_emergency_definition(text)
    if not raw:
        return None
    # Split by commas/semicolons/newlines; do not guess beyond provided text.
    parts = re.split(r"[,;\n]+", raw)
    triggers = [p.strip(" \t.-").strip() for p in parts if p.strip()]
    return triggers or None


def compute_questions_from_memo(memo: Dict[str, Any]) -> List[str]:
    questions: List[str] = []
    for k in ACCOUNT_MEMO_FIELDS:
        if k in ("questions_or_unknowns", "notes"):
            continue
        val = memo.get(k)
        if k == "business_hours":
            if not isinstance(val, dict):
                questions.append("business_hours")
                continue
            # For onboarding, timezone may be expected; for demo it may be missing.
            # We still flag missing subfields to be explicit.
            for sub in ("days", "start", "end", "timezone"):
                if val.get(sub) is None or (isinstance(val.get(sub), list) and len(val.get(sub)) == 0):
                    questions.append(f"business_hours.{sub}")
            continue
        if k == "services_supported":
            if not isinstance(val, list) or len(val) == 0:
                questions.append(k)
            continue
        if k == "emergency_definition":
            if not isinstance(val, list) or len(val) == 0:
                questions.append(k)
            continue
        if val is None:
            questions.append(k)
        elif isinstance(val, str) and not val.strip():
            questions.append(k)
    return questions


def _extract_address(text: str) -> Optional[str]:
    labeled = _extract_labeled_value(text, ["Office Address", "Address", "Location"])
    if labeled:
        return labeled

    # Very conservative US address-ish pattern
    m = re.search(
        r"(?i)\b\d{1,6}\s+[A-Za-z0-9 .#-]+,\s*[A-Za-z .'-]+,\s*[A-Z]{2}\s*\d{5}(-\d{4})?\b",
        text,
    )
    if m:
        return m.group(0).strip()
    return None


def _extract_services(text: str) -> Optional[List[str]]:
    block = _extract_block_after_heading(text, ["Services Supported", "Services", "Supported Services"])
    if block:
        # Split by commas / bullets
        items = re.split(r"\n|\r|•|\-|\*|,", block)
        cleaned = [i.strip() for i in items if i.strip()]
        if cleaned:
            # Avoid capturing huge paragraphs
            return cleaned[:30]

    labeled = _extract_labeled_value(text, ["Services Supported", "Services"])
    if labeled:
        items = [s.strip() for s in labeled.split(",") if s.strip()]
        if items:
            return items[:30]

    return None


def _extract_routing_rules(text: str, kind: str) -> Optional[str]:
    if kind == "emergency":
        headings = ["Emergency Routing Rules", "Emergency Routing", "Emergency Escalation"]
    else:
        headings = ["Non-Emergency Routing Rules", "Non Emergency Routing", "Routine Routing"]

    block = _extract_block_after_heading(text, headings)
    if block:
        return block

    labeled = _extract_labeled_value(text, headings)
    if labeled:
        return labeled

    return None


def _extract_transfer_rules(text: str) -> Optional[str]:
    block = _extract_block_after_heading(text, ["Call Transfer Rules", "Transfer Rules", "Transfer Protocol"])
    if block:
        return block

    labeled = _extract_labeled_value(text, ["Call Transfer Rules", "Transfer Rules"])
    if labeled:
        return labeled

    # Catch mentions of "transfer" and phone numbers near it
    m = re.search(r"(?is)(transfer[^\n]{0,200})", text)
    if m:
        snippet = _normalize_whitespace(m.group(1))
        if len(snippet) >= 15:
            return snippet

    return None


def _extract_integration_constraints(text: str) -> Optional[str]:
    block = _extract_block_after_heading(text, ["Integration Constraints", "Integrations", "CRM", "Scheduling"])
    if block:
        return block

    # Heuristic: look for common tool names
    tools = ["Salesforce", "HubSpot", "ServiceTitan", "Google Calendar", "Calendly", "Zendesk", "Shopify"]
    hits = [t for t in tools if re.search(rf"(?i)\b{re.escape(t)}\b", text)]
    if hits:
        return "Mentions integrations/tools: " + ", ".join(hits)

    return None


def _extract_flow_summary(text: str, kind: str) -> Optional[str]:
    if kind == "after":
        headings = ["After Hours Flow", "After-hours Flow", "After Hours", "Afterhours"]
    else:
        headings = ["Office Hours Flow", "Business Hours Flow", "During Hours", "Office Hours"]

    block = _extract_block_after_heading(text, headings)
    if block:
        return block

    return None


def _extract_emergency_definition(text: str) -> Optional[str]:
    block = _extract_block_after_heading(text, ["Emergency Definition", "What counts as an emergency", "Emergency"])
    if block and len(block) <= 500:
        return block

    labeled = _extract_labeled_value(text, ["Emergency Definition", "Emergency"])
    if labeled and len(labeled) <= 500:
        return labeled

    # Heuristic sentence capture
    m = re.search(r"(?i)(emergency\s+means[^\.]{0,200}\.)", text)
    if m:
        return _normalize_whitespace(m.group(1))

    return None


def _extract_company_name(text: str) -> Optional[str]:
    labeled = _extract_labeled_value(text, ["Company", "Company Name", "Customer", "Client"])
    if labeled:
        return labeled

    # Conservative heuristic: accept only lines that look like a proper name
    # (Title Case / uppercase words). Avoid capturing instruction sentences.
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    stop_first_words = {
        "try",
        "collect",
        "if",
        "we",
        "onboarding",
        "demo",
        "account",
        "call",
        "emergency",
        "non-emergency",
        "non",
        "routing",
        "transfer",
        "integration",
        "updates",
    }
    for ln in lines[:10]:
        if re.search(r"(?i)\btranscript\b", ln):
            continue
        # Skip labeled fields like "Account ID: ..." or "Notes: ..."
        if re.match(r"(?i)^\s*(account\s*id|account|acct|notes|onboarding|demo)\s*[:\-]", ln):
            continue
        if ":" in ln:
            continue
        if len(ln) > 80 or re.search(r"(?i)\b(speaker|agent|host|caller)\b", ln):
            continue

        words = [w for w in re.split(r"\s+", ln) if w]
        if not (2 <= len(words) <= 6):
            continue
        if words and words[0].lower().strip(".,") in stop_first_words:
            continue

        # All words should look like NameCase or UPPERCASE (allow &, ., ')
        def looks_namey(w: str) -> bool:
            w = w.strip(".,")
            if not w:
                return False
            if re.search(r"\d", w):
                return False
            return bool(re.match(r"^[A-Z][a-z]+([&.'-][A-Za-z]+)*$", w) or re.match(r"^[A-Z]{2,}([&.'-][A-Z]{2,})*$", w))

        if all(looks_namey(w) for w in words):
            return ln
    return None


def _extract_notes(text: str) -> Optional[str]:
    block = _extract_block_after_heading(text, ["Notes", "Additional Notes", "Misc"])
    if block:
        return block
    return None


def rule_based_extract(transcript_text: str, source_path: str) -> Dict[str, Any]:
    memo: Dict[str, Any] = {k: None for k in ACCOUNT_MEMO_FIELDS}

    account_id = _extract_labeled_value(transcript_text, ["Account ID", "Account", "Acct ID"]) or _extract_account_id_from_filename(
        source_path
    )
    memo["account_id"] = account_id

    company = _extract_company_name(transcript_text)
    memo["company_name"] = company

    memo["business_hours"] = _business_hours_object(transcript_text)

    office_address = _extract_address(transcript_text)
    memo["office_address"] = office_address

    services = _extract_services(transcript_text)
    memo["services_supported"] = services if services is not None else []

    triggers = _emergency_triggers(transcript_text)
    memo["emergency_definition"] = triggers if triggers is not None else []

    emergency_rules = _extract_routing_rules(transcript_text, "emergency")
    memo["emergency_routing_rules"] = emergency_rules

    non_emergency_rules = _extract_routing_rules(transcript_text, "non_emergency")
    memo["non_emergency_routing_rules"] = non_emergency_rules

    transfer_rules = _extract_transfer_rules(transcript_text)
    memo["call_transfer_rules"] = transfer_rules

    integration = _extract_integration_constraints(transcript_text)
    memo["integration_constraints"] = integration

    after_flow = _extract_flow_summary(transcript_text, "after")
    memo["after_hours_flow_summary"] = after_flow

    office_flow = _extract_flow_summary(transcript_text, "office")
    memo["office_hours_flow_summary"] = office_flow

    memo["questions_or_unknowns"] = compute_questions_from_memo(memo)

    notes = _extract_notes(transcript_text)
    memo["notes"] = notes or ""

    return memo


@dataclass
class OllamaConfig:
    base_url: str
    model: str
    timeout_seconds: int = 60


def _ollama_post_json(url: str, payload: Dict[str, Any], timeout_seconds: int) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(req, timeout=timeout_seconds) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    return json.loads(body)


def _extract_first_json_object(text: str) -> Optional[Dict[str, Any]]:
    # Best-effort: find the first {...} block that parses.
    # Avoid heavy parsing; keep it robust.
    start = text.find("{")
    if start == -1:
        return None

    for end in range(len(text), start + 1, -1):
        if text[end - 1] != "}":
            continue
        chunk = text[start:end]
        try:
            obj = json.loads(chunk)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def ollama_extract(transcript_text: str, source_path: str, cfg: OllamaConfig) -> Optional[Dict[str, Any]]:
    prompt = f"""
You are extracting configuration data from a call transcript.
Return ONLY a JSON object with exactly these keys:
{ACCOUNT_MEMO_FIELDS}

Rules:
- If a value is not explicitly stated, set it to null.
- business_hours MUST be an object with keys: days, start, end, timezone (null if unknown).
- emergency_definition MUST be a list of triggers (empty list if none stated).
- services_supported MUST be a list (empty list if none stated).
- NEVER invent or guess values.
- Put missing/unclear items as strings in questions_or_unknowns.
- Keep routing/transfer rules as concise bullet-like strings.

Transcript source: {os.path.basename(source_path)}

TRANSCRIPT:
{transcript_text}
""".strip()

    payload = {
        "model": cfg.model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.0},
    }

    try:
        resp = _ollama_post_json(f"{cfg.base_url.rstrip('/')}/api/generate", payload, timeout_seconds=cfg.timeout_seconds)
    except (URLError, HTTPError, TimeoutError, ValueError):
        return None

    # Ollama generate returns { response: "..." }
    text = resp.get("response")
    if not isinstance(text, str) or not text.strip():
        return None

    obj = _extract_first_json_object(text)
    if not obj:
        return None

    # Normalize keys and ensure completeness
    memo: Dict[str, Any] = {k: None for k in ACCOUNT_MEMO_FIELDS}
    for k in ACCOUNT_MEMO_FIELDS:
        if k in obj:
            memo[k] = obj[k]

    # services_supported: ensure list
    if memo.get("services_supported") is None:
        memo["services_supported"] = []
    if not isinstance(memo.get("services_supported"), list):
        memo["services_supported"] = [str(memo["services_supported"])]

    # business_hours: ensure object
    bh = memo.get("business_hours")
    if not isinstance(bh, dict):
        memo["business_hours"] = {"days": None, "start": None, "end": None, "timezone": None}
    else:
        for key in ("days", "start", "end", "timezone"):
            if key not in memo["business_hours"]:
                memo["business_hours"][key] = None

    # emergency_definition: ensure list
    ed = memo.get("emergency_definition")
    if ed is None:
        memo["emergency_definition"] = []
    elif isinstance(ed, str):
        parts = re.split(r"[,;\n]+", ed)
        memo["emergency_definition"] = [p.strip(" \t.-").strip() for p in parts if p.strip()]
    elif not isinstance(ed, list):
        memo["emergency_definition"] = [str(ed)]

    # questions_or_unknowns: ensure list
    q = memo.get("questions_or_unknowns")
    if q is None:
        memo["questions_or_unknowns"] = []
    elif not isinstance(q, list):
        memo["questions_or_unknowns"] = [str(q)]

    # account_id fallback
    if not memo.get("account_id"):
        memo["account_id"] = _extract_account_id_from_filename(source_path)
        if not memo["account_id"]:
            memo["questions_or_unknowns"].append("account_id (missing; include in transcript or filename like account_123.txt)")

    # Recompute questions based on memo state for consistency
    memo["questions_or_unknowns"] = compute_questions_from_memo(memo)

    return memo


def extract_account_memo(transcript_path: str, use_ollama: bool = True) -> Dict[str, Any]:
    text = load_text(transcript_path)

    if use_ollama:
        model = os.getenv("OLLAMA_MODEL")
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        if model:
            cfg = OllamaConfig(base_url=base_url, model=model)
            memo = ollama_extract(text, transcript_path, cfg)
            if memo is not None:
                return memo

    return rule_based_extract(text, transcript_path)


def _ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def write_json(path: str, obj: Dict[str, Any]) -> None:
    _ensure_parent_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("transcript", help="Path to transcript .txt")
    parser.add_argument("--out", required=False, help="Write memo JSON to this path")
    parser.add_argument("--no-ollama", action="store_true", help="Disable Ollama extraction")
    args = parser.parse_args(argv)

    memo = extract_account_memo(args.transcript, use_ollama=not args.no_ollama)

    if args.out:
        write_json(args.out, memo)
    else:
        print(json.dumps(memo, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
