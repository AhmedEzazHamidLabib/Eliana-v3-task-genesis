"""
eliana_email_send.py — send mechanics + the gate (JARVIS_EMAIL_HITL_DESIGN.md
2.5, 2.8; permission wiring per user authorization 2026-09-11).

STATUS: three INDEPENDENT guards stand between any call and an actual
Gmail transmission. All three must hold at once; each is checked and
reported separately so a failure always says exactly which one blocked it:

  1. SCOPE — `eliana_gmail_client._has_send_scope()`. Requires gmail.send
     to actually be in SCOPES (authorized 2026-09-11, on a dedicated
     Eliana-JARVIS OAuth client — see that module).
  2. PERMISSION-SYSTEM WIRING — `_PERMISSION_INTEGRATION_WIRED`. Set True
     only once `executor.py`'s DESTRUCTIVE_PATTERNS/ALWAYS_ASK_INDIVIDUALLY/
     can_use_tool integration is genuinely wired AND verified end-to-end
     (regression-tested) — never flipped merely because the Gmail client
     itself can technically send.
  3. PER-SEND CONTENT-HASH APPROVAL — `record_approval()` /
     `_content_hash()`. The load-bearing invariant for "capability !=
     authority": passing guards 1 and 2 makes sending POSSIBLE, never
     AUTHORIZED. `send_thread()` additionally refuses unless a human's
     specific "y" answer to THIS exact recipient/subject/body (hashed at
     approval time by executor.py's can_use_tool, via `record_approval()`)
     is on record. A bare `send_thread(thread_id)` call — from anywhere,
     including direct Python — with no prior approval hash on file is
     refused. If the draft mutates after approval (edited, or a second
     draft_email() call overwrote it), the hash no longer matches and the
     send is refused — no silent rewrite can ride on an old approval. Each
     approval is single-use: consumed (deleted) the instant a send
     succeeds, so approving one email never authorizes a resend.

`record_review_outcome()` remains usable independent of all three guards —
it's how a human's decision on a draft (approved-unmodified / edited /
rejected) feeds the Tier-0 track record, whether or not the email is ever
actually transmitted.
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Optional

import eliana_email_state as state
import eliana_email_risk as risk
import eliana_email_memory as store
import eliana_gmail_client as gmail

# Flipped True 2026-09-11 after: (a) the executor.py diff was shown to,
# approved by, and applied for the user; (b) gmail.send was added to
# eliana_gmail_client.SCOPES on the user's explicit authorization;
# (c) the full chain (can_use_tool -> record_approval -> send_thread ->
# gmail_client.send_message) was verified end to end by
# test_email_send_permission_integration.py + test_can_use_tool_
# permissions.py (59 + 9 checks, all green — no regression in the 15
# pre-existing DESTRUCTIVE_PATTERNS entries' behavior).
# This flag alone is STILL never sufficient to send anything — guard 3
# (the per-send content-hash approval, bound to one human's "y" on one
# exact recipient/subject/body at one specific prompt) is independent of
# it and is what actually authorizes any given transmission.
_PERMISSION_INTEGRATION_WIRED = True


def record_review_outcome(thread_id: str, outcome: str, *, edited_body: Optional[str] = None) -> None:
    """A human reviewed a drafted email (at whatever gate tier it landed at)
    and approved it as-is, edited it, or rejected it. Feeds the Tier-0
    shadow track record (eliana_email_risk.graduation_streak) regardless of
    whether this module can currently send anything. `edited_body`, if
    given, is recorded on the thread for provenance but does not itself
    send anything — and does NOT itself count as an approval to send (see
    `record_approval`)."""
    if outcome not in ("approved_unmodified", "edited", "rejected"):
        raise ValueError(f"unknown outcome {outcome!r}")
    risk.record_review_outcome(thread_id, outcome)
    if edited_body is not None:
        record = state.get_thread(thread_id)
        if record and record.get("draft"):
            threads = store.load_threads()
            threads[thread_id]["draft"]["body"] = edited_body
            threads[thread_id]["draft"]["human_edited"] = True
            store.save_threads(threads)


# ─────────────────────────────────────────────────────────────────────────
# guard 3: per-send content-hash approval
# ─────────────────────────────────────────────────────────────────────────
def _content_hash(draft: dict) -> str:
    payload = {"to": draft.get("to"), "subject": draft.get("subject"), "body": draft.get("body")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def record_approval(thread_id: str) -> str:
    """Called ONLY from executor.py's can_use_tool, the moment a human
    answers 'y' to an email-send permission prompt for this thread — and
    ONLY after the prompt has already displayed the exact recipient/
    subject/body being approved. Snapshots the draft's content hash right
    then, so any later mutation of the draft cannot silently ride on this
    approval. Returns the hash (for logging).

    Requires satisfaction (eliana_email_calibration.is_satisfactory) on the
    CURRENT draft version first — "satisfaction != send authorization"
    (user's explicit instruction) means the send-approval gate must not
    even be reachable until the calibration step has separately confirmed
    the content is right. A revision automatically un-satisfies (the
    stored satisfaction version stops matching), so this can never be
    satisfied by a stale mark on since-superseded content."""
    record = state.get_thread(thread_id)
    if not record or not record.get("draft"):
        raise ValueError(f"cannot record an approval for thread {thread_id}: no draft on file")
    import eliana_email_calibration as calibration
    if not calibration.is_satisfactory(thread_id):
        raise PermissionError(
            f"cannot record an approval for thread {thread_id}: it has not been marked "
            "satisfactory on its current draft version. Satisfaction ('this sounds right') "
            "and send authorization ('send it') are separate steps — satisfaction must be "
            "established first.")
    h = _content_hash(record["draft"])
    approvals = store.load_approvals()
    approvals[thread_id] = {"content_hash": h, "approved_at": store._now_iso()}
    store.save_approvals(approvals)
    print(f"[email_send] approval recorded for {thread_id} (content_hash={h[:12]}...)")
    return h


def get_pending_approval_details(thread_id: str) -> dict:
    """What executor.py's can_use_tool shows at the permission prompt
    (Phase 3's minimum: recipient, subject, complete body; plus risk tier,
    style/context bucket, and the negative constraints that affected
    drafting, when available). Raises if there's nothing to show — a
    permission prompt should never render an empty/broken block."""
    record = state.get_thread(thread_id)
    if not record or not record.get("draft"):
        raise ValueError(f"no draft found for thread {thread_id}")
    draft = record["draft"]
    risk_rows = [r for r in store.load_risk_log()
                if r.get("kind") == "classification" and r.get("thread_id") == thread_id]
    last_risk = risk_rows[-1] if risk_rows else {}
    contact_rel = None
    try:
        import eliana_contact_policy as contacts
        contact_rel = contacts.get_contact(draft.get("to", "")).get("relationship")
    except Exception:
        pass
    violations = []
    try:
        import eliana_email_draft as draft_mod
        profile = store.load_style_profile()
        violations = draft_mod.check_negative_constraints(draft.get("body", ""), profile, contact_rel or "unknown")
    except Exception:
        pass
    return {
        "thread_id": thread_id,
        "to": draft.get("to"),
        "subject": draft.get("subject"),
        "body": draft.get("body"),
        "risk_tier": record.get("risk_tier"),
        "category": last_risk.get("category"),
        "style_bucket": contact_rel or "unknown",
        "negative_constraint_violations": [v.get("pattern") for v in violations],
    }


def render_approval_prompt(details: dict) -> str:
    """The human-readable block executor.py prints before asking y/all/save/n.
    Kept here (not duplicated in executor.py) so there is exactly one place
    that decides what an email-send approval prompt looks like."""
    lines = [
        "=" * 62,
        "EMAIL SEND — APPROVAL REQUIRED",
        "=" * 62,
        f"RECIPIENT:    {details['to']}",
        f"SUBJECT:      {details['subject']}",
        f"RISK TIER:    {details['risk_tier']}   CATEGORY: {details.get('category')}",
        f"STYLE BUCKET: {details['style_bucket']}",
    ]
    if details.get("negative_constraint_violations"):
        lines.append(f"NEGATIVE CONSTRAINTS FLAGGED: {details['negative_constraint_violations']}")
    lines.append("-" * 62)
    lines.append("BODY:")
    lines.append(details["body"])
    lines.append("=" * 62)
    return "\n".join(lines)


def send_thread(thread_id: str) -> dict:
    """The real entrypoint. All three guards checked, in order, each with
    its own explicit refusal message."""
    if not _PERMISSION_INTEGRATION_WIRED:
        raise PermissionError(
            f"eliana_email_send.send_thread({thread_id!r}) refused: the permission-system "
            "integration (executor.py) has not been verified and wired yet — "
            "_PERMISSION_INTEGRATION_WIRED is False.")
    if not gmail._has_send_scope():
        raise PermissionError(
            f"eliana_email_send.send_thread({thread_id!r}) refused: 'gmail.send' is not in "
            "eliana_gmail_client.SCOPES.")

    record = state.get_thread(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")
    draft = record.get("draft")
    if not draft:
        raise ValueError(f"Thread {thread_id} has no drafted content to send")

    approvals = store.load_approvals()
    approval = approvals.get(thread_id)
    if not approval:
        raise PermissionError(
            f"eliana_email_send.send_thread({thread_id!r}) refused: no recorded approval for "
            "this thread. An approval is only created by executor.py's can_use_tool at the "
            "moment a human answers 'y' to the specific email-send permission prompt.")
    if _content_hash(draft) != approval["content_hash"]:
        raise PermissionError(
            f"eliana_email_send.send_thread({thread_id!r}) refused: the draft's content has "
            "changed since it was approved (recipient/subject/body no longer match the hash "
            "recorded at approval time). The exact content a human approved is the only thing "
            "this function will ever send — re-approve the current draft to proceed.")

    service = gmail.get_service()
    result = gmail.send_message(service, draft["to"], draft["subject"], draft["body"])
    if result.get("sent"):
        to_status = state.Status.SENT if record["family"] == state.Family.INFORMATIONAL else state.Status.PROPOSED
        state.transition(thread_id, to_status, note=f"Sent via Gmail (message_id: {result.get('message_id')})")
        # single-use: this exact approval can never authorize a second send.
        del approvals[thread_id]
        store.save_approvals(approvals)
    return result


# ─────────────────────────────────────────────────────────────────────────
# CLI — the shape a TASK-mode agent (or a human) actually invokes via Bash.
# `send` is the only subcommand that ever reaches gmail.send; it is always
# caught by executor.py's DESTRUCTIVE_PATTERNS ("eliana_email_send",
# "send_thread") + ALWAYS_ASK_INDIVIDUALLY before this process even starts
# in a TASK-mode context — can_use_tool intercepts the tool call itself.
# ─────────────────────────────────────────────────────────────────────────
def _cli():
    if len(sys.argv) < 3 or sys.argv[1] != "send":
        print("usage: python eliana_email_send.py send <thread_id>")
        sys.exit(2)
    thread_id = sys.argv[2]
    try:
        result = send_thread(thread_id)
    except (PermissionError, ValueError) as e:
        print(f"[email_send] REFUSED: {e}")
        sys.exit(1)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result.get("sent") else 1)


if __name__ == "__main__":
    _cli()
