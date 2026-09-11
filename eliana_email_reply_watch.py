"""
eliana_email_reply_watch.py — poll/match/classify replies and drive
eliana_email_state transitions (JARVIS_EMAIL_HITL_DESIGN.md 2.7, 2.8).
Descendant of Scheduler's reply_interpreter.py + coordinator.py's reply
half, generalized past scheduling-only classifications.

`poll_and_process()` (the live orchestration loop) is scaffolding for now —
it depends on threads actually having been SENT, which depends on
eliana_email_send.py, which is not wired yet (readonly-only guardrail).
`classify_reply()` and `apply_reply()` are the real, independently-correct,
independently-tested logic; wiring the poll loop to real sent-message
records is a one-function follow-up once send exists.

can_redirect_outcome enforcement (2.3, generalizing can_counter_propose):
a COUNTER_PROPOSED-shaped reply from a contact without that authority is
NOT honored as a negotiation move — same as Scheduler's DECLINED-not-
COUNTER_PROPOSED rule — it escalates instead, with the attempted redirect
preserved in the escalation note so a human reviewing it can see what was
actually asked for.
"""

from __future__ import annotations

from typing import Optional

import eliana_email_llm as llm
import eliana_email_state as state
import eliana_contact_policy as contacts
import eliana_gmail_client as gmail
import eliana_prompts as _prompts


def classify_reply(original_email_text: str, reply_text: str, family: str,
                   can_redirect_outcome: bool) -> dict:
    """One LLM call. Never raises — a failure returns a conservative
    NEEDS_RESPONSE/DECLINED-leaning result rather than silently doing
    nothing, since an unclassified reply is itself a signal something
    needs a human's eyes."""
    user_msg = f"""ORIGINAL EMAIL SENT:
{original_email_text}

THREAD FAMILY: {family}
CAN_REDIRECT_OUTCOME for this contact: {can_redirect_outcome}

REPLY TEXT:
{reply_text}

Return the JSON now."""
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_REPLY_CLASSIFIER", "ELIANA_EMAIL_REPLY_MODEL")
        raw = llm.call_model(_prompts.EMAIL_REPLY_CLASSIFIER_SYSTEM, user_msg, model=model, max_tokens=600)
        result = llm.extract_json(raw)
    except Exception as e:
        print(f"[reply_watch] classification call failed ({e}) — conservative fallback")
        fallback = "NEEDS_RESPONSE" if family == "INFORMATIONAL" else "DECLINED"
        return {"classification": fallback, "confidence": "LOW",
               "summary": f"classification call failed: {e}", "counter_text": None}
    result.setdefault("classification", "NEEDS_RESPONSE" if family == "INFORMATIONAL" else "DECLINED")
    result.setdefault("confidence", "LOW")
    result.setdefault("summary", "")
    result.setdefault("counter_text", None)
    return result


def apply_reply(thread_id: str, classification: dict) -> dict:
    """Pure state-transition logic given an already-classified reply. No
    LLM call here — deterministic, so it's fully unit-testable."""
    record = state.get_thread(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")

    family = state.Family(record["family"])
    label = classification.get("classification", "")
    contact_profile = contacts.get_contact(record.get("contact", ""))

    if family == state.Family.INFORMATIONAL:
        if label == "ACKNOWLEDGED":
            return state.transition(thread_id, state.Status.CLOSED, note="Reply acknowledged, thread closed")
        if label == "NEEDS_RESPONSE":
            # Per 2.2: a reply needing a response spawns a NEW thread rather
            # than looping this one — this function only reports that; the
            # caller (whatever originates new drafts) decides what to draft.
            print(f"[reply_watch] {thread_id}: reply needs a response — spawn a new thread, "
                 f"not a loop of this one (2.2)")
            return record
        # NO_RESPONSE: no-op, thread stays SENT
        return record

    # NEGOTIATION family
    if label == "CONFIRMED":
        return state.transition(thread_id, state.Status.CONFIRMED, note=classification.get("summary", ""))
    if label == "COUNTER_PROPOSED":
        if not contact_profile.get("can_redirect_outcome", False):
            # not honored as a negotiation move — mirrors Scheduler's
            # can_counter_propose enforcement exactly.
            note = (f"Contact attempted to redirect outcome without authority "
                   f"(can_redirect_outcome=False): {classification.get('counter_text') or classification.get('summary')}")
            return state.transition(thread_id, state.Status.ESCALATED, note=note)
        return state.set_counter_proposal(thread_id, classification.get("counter_text") or classification.get("summary", ""))
    if label == "DECLINED":
        return state.transition(thread_id, state.Status.ESCALATED, note=classification.get("summary", ""))
    # NO_RESPONSE: no-op, thread stays PROPOSED
    return record


def poll_and_process(service, sent_index: dict) -> list:
    """`sent_index`: {message_id: thread_id} for every thread currently
    awaiting a reply (populated by eliana_email_send.py once wired — not
    yet). Scaffolding: correct shape, not exercised end-to-end until send
    exists. Returns the list of threads that changed state."""
    if not sent_index:
        print("[reply_watch] no sent messages on record yet — nothing to poll for")
        return []
    changed = []
    try:
        inbox = gmail.list_recent_inbox(service)
    except Exception as e:
        print(f"[reply_watch] inbox poll failed: {e}")
        return []
    for msg in inbox:
        in_reply_to = gmail.get_header(service, msg["id"], "In-Reply-To")
        if not in_reply_to or in_reply_to not in sent_index:
            continue
        thread_id = sent_index[in_reply_to]
        record = state.get_thread(thread_id)
        if not record or state.is_terminal(thread_id):
            continue
        reply_text = gmail.get_message_body(service, msg["id"])
        contact_profile = contacts.get_contact(record.get("contact", ""))
        result = classify_reply(record.get("summary", ""), reply_text, record["family"],
                                contact_profile.get("can_redirect_outcome", False))
        updated = apply_reply(thread_id, result)
        changed.append(updated)
    return changed
