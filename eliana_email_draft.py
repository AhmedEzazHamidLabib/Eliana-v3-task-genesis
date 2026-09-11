"""
eliana_email_draft.py — composition (JARVIS_EMAIL_HITL_DESIGN.md 2.2, 2.5,
2.6). The one place a drafted email actually gets written, and — as of
2026-09-11 — revised, under real calibration (eliana_email_calibration.py).

ONE LLM call (eliana_prompts.EMAIL_DRAFT_SYSTEM) does both drafting and
classification (family / topic_category / topic_tier) — see eliana_email_
risk.py's docstring for why this is bundled rather than split into two
calls. Every draft or revision then:
  1. runs the negative-constraint validation pass on the finished body
     (deterministic, NOT part of the LLM call — 2.6: "a separate validation
     pass on the finished draft, not just prose in the prompt"),
  2. asks eliana_email_risk to combine tiers + apply the Tier-0 gate,
  3. creates/updates the eliana_email_state thread.

A revision (`revise_draft`) additionally: logs the feedback (always, per
calibration's append-only contract), re-runs drafting against the ORIGINAL
instruction + the current draft + the new feedback (so it revises rather
than starting over), creates a NEW draft version (the old one is archived,
never discarded), and clears any stale satisfaction mark — a human hasn't
seen this content yet, so nothing about it can already be "satisfactory."

Persistent style preferences (eliana_email_calibration.get_preferences)
apply to every draft/revision automatically once confirmed; feedback given
on THIS call only (never saved) goes through `local_style_override` and
never touches the persistent store.

Never sends anything — that's eliana_email_send.py, gated by its own
independent guards. Drafting/revision themselves are NOT gated — neither
matches a DESTRUCTIVE_PATTERNS entry in executor.py.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from typing import Optional

import eliana_email_llm as llm
import eliana_email_memory as store
import eliana_email_state as state
import eliana_contact_policy as contacts
import eliana_email_risk as risk
import eliana_email_calibration as calibration
import eliana_email_format as fmt
import eliana_prompts as _prompts


def _new_thread_id() -> str:
    return f"eml_{uuid.uuid4().hex[:10]}"


def check_negative_constraints(body: str, profile: Optional[dict], relationship_type: str) -> list:
    """Deterministic substring check of the finished draft against this
    contact-context's promoted (hard) negative constraints. Returns the
    list of violated constraint dicts (empty if none / no profile yet).
    Intentionally simple (substring / light regex, not an LLM judgment) —
    a hard gate should be mechanically checkable, not another model call
    that could itself misjudge."""
    if not profile:
        return []
    body_l = (body or "").lower()
    violations = []
    for n in (profile.get("negative_constraints") or []):
        if n.get("context") not in (relationship_type, "all", None):
            continue
        probe = (n.get("probe_substring") or "").strip().lower()
        if probe and probe in body_l:
            violations.append(n)
    return violations


def _style_context(relationship_type: str, style_profile: Optional[dict],
                   local_style_override: Optional[str], contact_profile: dict) -> str:
    """Everything that shapes VOICE for this call: the empirical style
    profile block, confirmed persistent preferences (global always apply;
    contextual apply ONLY when `contact_profile` matches their conditions —
    this is the actual enforcement point for "contextual preferences only
    activate when their conditions match"), and a local override (THIS call
    only, never persisted). Composed into one block for the drafting prompt."""
    parts = [_prompts.render_style_csp(style_profile, relationship_type)]
    prefs_block = calibration.render_preferences_for_prompt(contact_profile)
    if prefs_block:
        parts.append(prefs_block)
    if local_style_override:
        parts.append("[THIS-EMAIL-ONLY INSTRUCTION — applies to this draft, do NOT treat as a "
                     f"standing preference]\n- {local_style_override}")
    return "\n\n".join(parts)


def _run_draft_call(user_msg: str, to: str) -> dict:
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_DRAFT", "ELIANA_EMAIL_DRAFT_MODEL")
        raw = llm.call_model(_prompts.EMAIL_DRAFT_SYSTEM, user_msg, model=model, max_tokens=1200)
        return llm.extract_json(raw)
    except Exception as e:
        print(f"[email_draft] draft call failed ({e}) — falling back to a safe empty draft, Tier 2")
        return {"to": to, "subject": "", "body": "", "family": "INFORMATIONAL",
               "topic_category": "draft_call_failed", "topic_tier": None,
               "topic_tier_reason": f"drafting call failed: {e}"}


def _finalize(thread_id: str, to: str, result: dict, style_profile: Optional[dict],
             relationship_type: str, contact_profile: dict) -> dict:
    # Formatting normalization happens HERE — the one choke point both
    # draft_email() and revise_draft() pass through before a body is ever
    # stored, hashed for approval, or marked satisfactory (eliana_email_
    # format.py). Nothing downstream may alter the body after this.
    body = fmt.normalize_email_body(result.get("body", "") or "")
    subject = fmt.normalize_email_subject(result.get("subject", "") or "")
    violations = check_negative_constraints(body, style_profile, relationship_type)
    gate = risk.assign_gate(
        thread_id, result.get("topic_category", "uncategorized"), result.get("topic_tier"),
        contact_profile, negative_constraint_forced=bool(violations),
        topic_tier_reason=result.get("topic_tier_reason", ""))
    family = state.Family.NEGOTIATION if result.get("family") == "NEGOTIATION" else state.Family.INFORMATIONAL
    draft_content = {"to": result.get("to", to), "subject": subject, "body": body}
    return {"draft": draft_content, "family": family, "risk": gate, "violations": violations}


def draft_email(*, instruction: str, to: str, thread_context: str = "",
                local_style_override: Optional[str] = None) -> dict:
    """The initial-draft entrypoint. Returns the created thread record plus
    the draft content and the risk-gate decision — nothing is sent. Never
    raises past this function: any failure lands the thread at the safe
    Tier-2 fallback rather than silently losing the request."""
    contact_profile = contacts.get_contact(to)
    relationship_type = contact_profile.get("relationship", "unknown")

    try:
        style_profile = store.load_style_profile()
    except Exception:
        style_profile = None

    user_msg = f"""WHAT NEEDS TO BE COMMUNICATED:
{instruction}

RECIPIENT: {to}
RECIPIENT CONTACT POLICY:
  relationship: {relationship_type}
  trust_tier: {contact_profile.get('trust_tier')}
  can_redirect_outcome: {contact_profile.get('can_redirect_outcome')}
  sensitivity_flags: {contact_profile.get('sensitivity_flags') or []}

{_style_context(relationship_type, style_profile, local_style_override, contact_profile)}

THREAD CONTEXT (if any prior exchange):
{thread_context or "None — this starts a new thread."}

Return the JSON now."""

    thread_id = _new_thread_id()
    result = _run_draft_call(user_msg, to)
    out = _finalize(thread_id, to, result, style_profile, relationship_type, contact_profile)

    record = state.create_thread(thread_id, out["family"], contact=to,
                                 summary=result.get("subject", ""), risk_tier=out["risk"]["final_tier"],
                                 draft=out["draft"], instruction=instruction)

    return {"thread": record, "draft": out["draft"], "risk": out["risk"],
           "negative_constraint_violations": out["violations"]}


def revise_draft(thread_id: str, feedback_text: str, *, category: Optional[str] = None,
                 local_style_override: Optional[str] = None) -> dict:
    """Apply calibration feedback to an existing thread's CURRENT draft.
    Always logs the feedback first (append-only, regardless of what
    happens next). Re-runs drafting against the original instruction PLUS
    the current draft PLUS this feedback, so the model revises rather than
    starting over. Creates a NEW draft version — the prior one is archived,
    never discarded. Clears any stale satisfaction mark: a human hasn't
    seen this content yet."""
    record = state.get_thread(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")

    fb_row = calibration.log_feedback(thread_id, feedback_text, category=category, applied=True)

    to = record["contact"]
    contact_profile = contacts.get_contact(to)
    relationship_type = contact_profile.get("relationship", "unknown")
    try:
        style_profile = store.load_style_profile()
    except Exception:
        style_profile = None

    current_draft = record.get("draft") or {}
    user_msg = f"""WHAT NEEDS TO BE COMMUNICATED (unchanged from the original draft):
{record.get('instruction', '')}

RECIPIENT: {to}
RECIPIENT CONTACT POLICY:
  relationship: {relationship_type}
  trust_tier: {contact_profile.get('trust_tier')}
  can_redirect_outcome: {contact_profile.get('can_redirect_outcome')}
  sensitivity_flags: {contact_profile.get('sensitivity_flags') or []}

{_style_context(relationship_type, style_profile, local_style_override, contact_profile)}

CURRENT DRAFT (revise this — do not start over from nothing; keep everything about it that
the feedback below does not ask you to change):
SUBJECT: {current_draft.get('subject', '')}
BODY:
{current_draft.get('body', '')}

FEEDBACK TO APPLY NOW — this is a real, specific correction from the person JARVIS is drafting
for. Apply it precisely; do not overcorrect into a different problem:
{feedback_text}

Return the JSON now — the FULL revised email, not just the changed part."""

    result = _run_draft_call(user_msg, to)
    out = _finalize(thread_id, to, result, style_profile, relationship_type, contact_profile)

    record = state.new_draft_version(thread_id, out["draft"], risk_tier=out["risk"]["final_tier"],
                                     note=f"revision: {feedback_text[:80]}")
    calibration.clear_satisfaction(thread_id)

    return {"thread": record, "draft": out["draft"], "risk": out["risk"],
           "negative_constraint_violations": out["violations"], "feedback_event": fb_row}


# ─────────────────────────────────────────────────────────────────────────
# CLI — the shape a TASK-mode agent invokes via Bash to create a draft.
# Never gated (drafting matches no DESTRUCTIVE_PATTERNS entry) — the actual
# send, via eliana_email_send.py's CLI, is what's individually gated.
# ─────────────────────────────────────────────────────────────────────────
def _cli():
    if len(sys.argv) < 2 or sys.argv[1] != "draft":
        print('usage: python eliana_email_draft.py draft --to <email> --instruction "<text>"')
        sys.exit(2)
    args = sys.argv[2:]
    to, instruction = None, None
    i = 0
    while i < len(args):
        if args[i] == "--to" and i + 1 < len(args):
            to = args[i + 1]; i += 2
        elif args[i] == "--instruction" and i + 1 < len(args):
            instruction = args[i + 1]; i += 2
        else:
            i += 1
    if not to or not instruction:
        print("both --to and --instruction are required")
        sys.exit(2)
    result = draft_email(instruction=instruction, to=to)
    print(json.dumps({
        "thread_id": result["thread"]["thread_id"],
        "draft": result["draft"],
        "risk": result["risk"],
        "negative_constraint_violations": result["negative_constraint_violations"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    _cli()
