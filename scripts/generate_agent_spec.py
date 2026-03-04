#!/usr/bin/env python3
"""Generate a Retell voice agent draft spec JSON from an Account Memo.

CLI:
  python scripts/generate_agent_spec.py path/to/memo.json --version v1 --out agent_spec.json
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict, List, Optional


def load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        obj = json.load(f)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return obj


def _ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def write_json(path: str, obj: Dict[str, Any]) -> None:
    _ensure_parent_dir(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def _safe_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    return str(val).strip()


def _get_business_hours_parts(memo: Dict[str, Any]) -> Dict[str, Any]:
    bh = memo.get("business_hours")
    if isinstance(bh, dict):
        return {
            "days": bh.get("days"),
            "start": bh.get("start"),
            "end": bh.get("end"),
            "timezone": bh.get("timezone"),
        }
    return {"days": None, "start": None, "end": None, "timezone": None}


def _format_services(services: Any) -> str:
    if not services:
        return "(Not specified)"
    if isinstance(services, list):
        cleaned = [s for s in (str(x).strip() for x in services) if s]
        if not cleaned:
            return "(Not specified)"
        return "\n".join(f"- {s}" for s in cleaned)
    return str(services)


def build_system_prompt(memo: Dict[str, Any]) -> str:
    company_name = _safe_str(memo.get("company_name")) or "the company"
    bh = _get_business_hours_parts(memo)
    business_hours = "(not specified)"
    if any(v is not None for v in bh.values()):
        business_hours = f"days={bh.get('days')}, start={bh.get('start')}, end={bh.get('end')}, timezone={bh.get('timezone')}"
    office_address = _safe_str(memo.get("office_address")) or "(not specified)"
    services_supported = memo.get("services_supported")
    emergency_definition_val = memo.get("emergency_definition")
    if isinstance(emergency_definition_val, list) and emergency_definition_val:
        emergency_definition = "; ".join(str(x) for x in emergency_definition_val if str(x).strip())
    else:
        emergency_definition = "(not specified)"
    emergency_routing = _safe_str(memo.get("emergency_routing_rules")) or "(not specified)"
    non_emergency_routing = _safe_str(memo.get("non_emergency_routing_rules")) or "(not specified)"
    call_transfer_rules = _safe_str(memo.get("call_transfer_rules")) or "(not specified)"
    integration_constraints = _safe_str(memo.get("integration_constraints")) or "(not specified)"

    # Keep prompt clear, operational, and tool-agnostic.
    prompt = f"""
You are the voice receptionist for {company_name}.

PRIMARY GOAL
Handle inbound calls by collecting essential details, determining urgency, and routing or transferring appropriately.

COMPANY CONTEXT
- Business hours: {business_hours}
- Office address: {office_address}
- Services supported:\n{_format_services(services_supported)}
- Emergency definition: {emergency_definition}

ROUTING RULES
- Emergency routing rules: {emergency_routing}
- Non-emergency routing rules: {non_emergency_routing}

CALL TRANSFER RULES
{call_transfer_rules}

INTEGRATION CONSTRAINTS
{integration_constraints}

GENERAL CALL HANDLING RULES
- Always be concise, calm, and professional.
- Ask one question at a time.
- If information is not provided, ask for it.
- Confirm critical details (name, phone number, address) by repeating back.

BUSINESS HOURS FLOW
1) Greet the caller.
2) Ask the purpose of the call.
3) Collect the caller's name and phone number.
4) Route or transfer the call based on the routing rules.
5) If a transfer is attempted and fails, follow the fallback protocol.
6) Ask if the caller needs anything else.
7) Close the call.

AFTER HOURS FLOW
1) Greet the caller.
2) Ask the purpose of the call.
3) Determine whether this is an emergency using the emergency definition.
4) If emergency:
   - Collect name, phone number, and address immediately.
   - Attempt transfer according to the emergency routing rules.
   - If transfer fails, follow the fallback protocol.
5) If non-emergency:
   - Collect details about the issue and the best callback number.
   - Set expectation for follow-up during business hours.
6) Ask if the caller needs anything else.
7) Close the call.
""".strip()

    return prompt


def build_agent_spec(memo: Dict[str, Any], version: str) -> Dict[str, Any]:
    account_id = _safe_str(memo.get("account_id"))
    company_name = _safe_str(memo.get("company_name"))

    agent_name_parts = [p for p in [company_name, "Voice Agent"] if p]
    agent_name = " ".join(agent_name_parts) if agent_name_parts else "Voice Agent"

    bh = _get_business_hours_parts(memo)
    key_variables: Dict[str, Any] = {
        "timezone": bh.get("timezone"),
        "business_hours": {"days": bh.get("days"), "start": bh.get("start"), "end": bh.get("end")},
        "office_address": memo.get("office_address"),
        "emergency_routing_rules": memo.get("emergency_routing_rules"),
    }

    tool_invocation_placeholders: List[str] = [
        "transfer_call(destination)",
        "record_intake(caller_name, caller_phone, caller_address, call_purpose, is_emergency)",
    ]

    call_transfer_protocol = {
        "summary": "Attempt transfers according to call_transfer_rules and routing rules.",
        "steps": [
            "Identify the right destination based on routing rules.",
            "Tell the caller you are transferring them.",
            "Attempt the transfer.",
            "If transfer fails, follow fallback protocol.",
        ],
    }

    fallback_protocol = {
        "summary": "If transfer fails or routing is unclear, gather details and ensure follow-up.",
        "steps": [
            "Apologize briefly and explain you could not complete the transfer.",
            "Collect caller name and callback number (if not already collected).",
            "Collect a short summary of the issue and urgency.",
            "If emergency: instruct caller to contact emergency services if appropriate and re-attempt emergency routing if rules specify.",
            "If non-emergency: promise follow-up during business hours.",
            "Close the call politely.",
        ],
    }

    spec: Dict[str, Any] = {
        "agent_name": agent_name,
        "voice_style": "professional, calm, concise",
        "system_prompt": build_system_prompt(memo),
        "key_variables": key_variables,
        "tool_invocation_placeholders": tool_invocation_placeholders,
        "call_transfer_protocol": call_transfer_protocol,
        "fallback_protocol": fallback_protocol,
        "version": version,
    }

    # Include account_id if present without changing required schema.
    if account_id:
        spec["account_id"] = account_id

    return spec


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("memo", help="Path to memo.json")
    parser.add_argument("--version", required=True, help="Version label, e.g. v1 or v2")
    parser.add_argument("--out", required=False, help="Write agent spec JSON to this path")
    args = parser.parse_args(argv)

    memo = load_json(args.memo)
    spec = build_agent_spec(memo, version=args.version)

    if args.out:
        write_json(args.out, spec)
    else:
        print(json.dumps(spec, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
