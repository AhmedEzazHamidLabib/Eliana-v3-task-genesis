"""
eliana_email_task.py — the conversational email TASK driver (2026-09-11).

Wires the ALREADY-BUILT, already-tested email pipeline (eliana_email_draft /
eliana_email_calibration / eliana_email_send / eliana_email_state) into
ordinary JARVIS conversation, instead of routing an email request through
the generic Task-mode Claude Agent subprocess (eliana_task.py ->
executor.Session.send()). That generic path is right for open-ended machine
actions where "figure out how" is the point; email composition/revision/
satisfaction/send has a precise, invariant-heavy behavioral contract
(satisfaction != send authorization, exact-content approval, no silent
preference promotion) that belongs in code, not in an LLM's improvised
sequence of Bash calls. This module IS the "what should happen" cognition
for email, called directly from executor.py's run_task_turn() instead of
eliana_task.generate_task_response() — but it changes NOTHING about how a
send actually gets authorized: the real send still goes through the exact
same executor.can_use_tool() gate (DESTRUCTIVE_PATTERNS,
ALWAYS_ASK_INDIVIDUALLY, record_approval(), the content-hash check inside
send_thread()) as every other path to Gmail. See CLAUDE_COMPACT.md §31/§32.

STATE MACHINE — persisted only in the small in-memory `email_state` dict
executor.py hands in each turn (ElianaState.email_task_state); the REAL
durable state of any in-progress email (draft, version, satisfaction,
approval) lives in eliana_email_state.py / eliana_email_calibration.py,
addressed by thread_id, exactly as it does for a CLI-driven send — so
nothing here duplicates that store, it only remembers "which thread this
conversation is currently talking about" and, before a thread exists, the
context accumulated so far.

  gathering_context  -> accumulate instruction text; resolve a recipient
                        address deterministically; ask at most one
                        genuinely-material follow-up question
                        (EMAIL_TASK_INTAKE_SYSTEM) before drafting.
  drafted             -> show the exact draft; classify the reply as
                        cancel / send-confirm / satisfaction / feedback
                        (deterministic phrase-matching first — no LLM call
                        for the common cases the user will actually type;
                        anything unmatched defaults to feedback, the one
                        direction that can never accidentally send).
  satisfied_confirm_send -> satisfaction has been marked; the exact final
                        content has been shown once more; only an
                        unambiguous confirmation in THIS stage ever reaches
                        the real send path. More feedback here reopens
                        `drafted` (revise_draft() clears satisfaction
                        itself, so the invariant holds automatically).

Entry point: looks_like_email_task(text) — a deterministic (no LLM) check
so a brand-new email request is recognized without paying for a call; once
a task is active, executor.py's existing "active task lock" convention
(CLAUDE_COMPACT.md §3) routes every subsequent turn straight back into
handle_turn() regardless of wording — matches how "yes"/"that's good" reach
here at all.

Intentional v1 scope limit: looks_like_email_task() requires the literal
word "email"/"e-mail" to START a new task (every example in the brief that
motivated this module contains it) — a request like "reach out to Sarah
about the meeting" with no such word will not currently open an email task.
Documented, not hidden.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Callable, Optional

from claude_agent_sdk import PermissionResultAllow

import eliana_contact_policy as contacts
import eliana_email_calibration as calibration
import eliana_email_draft as draft_mod
import eliana_email_llm as llm
import eliana_email_send as send_mod
import eliana_email_state as state
import eliana_prompts as _prompts

# ─────────────────────────────────────────────────────────────────────────
# entry detection — deterministic, no LLM call
# ─────────────────────────────────────────────────────────────────────────
_EMAIL_WORD_RE = re.compile(r"\be-?mails?\b", re.IGNORECASE)


def looks_like_email_task(text: str) -> bool:
    return bool(_EMAIL_WORD_RE.search(text or ""))


_EMAIL_ADDR_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _extract_email_address(text: str) -> Optional[str]:
    m = _EMAIL_ADDR_RE.search(text or "")
    return m.group(0).rstrip(".,;:") if m else None


# ─────────────────────────────────────────────────────────────────────────
# deterministic turn-intent phrase matching (§ "no special feedback syntax"
# — but the common, literal phrasing the user will actually type should
# never cost an LLM call; only genuinely novel phrasing falls through to
# the always-safe default: treated as revision feedback, which can never
# itself send or silently save a preference).
# ─────────────────────────────────────────────────────────────────────────
def _norm(text: str) -> str:
    t = (text or "").strip().lower().replace("’", "'").replace("‘", "'")
    return re.sub(r"[!.]+$", "", t).strip()


def _norm_stripped(text: str) -> str:
    n = _norm(text)
    return re.sub(r"^(yes|yeah|yep|yup|ok|okay|sure|alright)[,\s]+", "", n).strip()


_CANCEL_PHRASES = {
    "never mind", "nevermind", "cancel", "cancel that", "cancel it", "forget it",
    "abandon that", "abandon it", "let's not", "don't send it", "don't send this",
    "don't send that", "stop", "scrap it", "scrap that", "cancel this",
}
_SEND_CONFIRM_PHRASES = {
    "send it", "send this", "send that", "send this one", "yes send it",
    "yes send this", "go ahead", "go ahead and send it", "go ahead and send this",
    "please send it", "please send this", "do it", "ship it", "send away",
    "send it now", "go for it", "yes go ahead", "confirmed, send it", "send",
}
_SATISFACTION_PHRASES = {
    "that's good", "thats good", "that's really good", "that works",
    "i like it", "i like this", "this works", "this version works",
    "looks good", "that looks good", "perfect", "that's perfect",
    "great", "great thanks", "i'm happy with it", "i'm happy with this",
    "i'm satisfied", "good", "that's it", "nice", "love it",
    "works for me", "that works for me", "good enough", "looks great",
    "that's the one", "this is good", "this is great",
}
# Bare yes/no-shaped replies — these carry no fixed meaning on their own
# ("yeah" means nothing globally), but JARVIS only ever consults these sets
# from a stage where it JUST asked a specific yes/no-shaped question
# (drafted: "good as is, or should I change something?"; satisfied_confirm_
# send: "Send it?"). The PENDING QUESTION is what gives the bare word its
# meaning here — see eliana_email_task.py's module docstring / CLAUDE_
# COMPACT.md §32: pending explicit action takes routing priority over
# generic intent classification. Root cause of the 2026-09-11 UI bug: these
# were missing entirely, so a bare "yeah"/"send" fell through to the
# catch-all feedback default and re-ran revise_draft() instead of sending.
_BARE_AFFIRMATIVE = {
    "yes", "yeah", "yea", "yep", "yup", "sure", "ok", "okay", "alright",
    "definitely", "absolutely", "correct", "confirmed", "affirmative",
}
# Negative replies specific to the PENDING SEND CONFIRMATION stage only —
# deliberately NOT merged into `_CANCEL_PHRASES` (which also gates the
# `drafted` stage, where a bare "no"/"wait" more likely means "not happy
# with this yet", not "abandon the whole email" — that stage's existing,
# narrower cancel vocabulary is intentionally left unchanged).
_BARE_NEGATIVE_PENDING_SEND = {
    "no", "nope", "nah", "wait", "hold on", "hold off", "not yet", "not now",
}


def _is_cancel(text: str) -> bool:
    n = _norm(text)
    return n in _CANCEL_PHRASES or _norm_stripped(text) in _CANCEL_PHRASES


def _is_pending_send_cancel(text: str) -> bool:
    """Negative response to the exact-content send confirmation specifically
    — cancels ONLY the pending send (back to `drafted`, draft untouched),
    never the whole task. Broader than `_is_cancel` on purpose (see
    `_BARE_NEGATIVE_PENDING_SEND` above)."""
    if _is_cancel(text):
        return True
    n = _norm(text)
    return n in _BARE_NEGATIVE_PENDING_SEND or _norm_stripped(text) in _BARE_NEGATIVE_PENDING_SEND


def _is_send_confirm(text: str) -> bool:
    n = _norm(text)
    ns = _norm_stripped(text)
    return (n in _SEND_CONFIRM_PHRASES or ns in _SEND_CONFIRM_PHRASES
            or n in _BARE_AFFIRMATIVE or ns in _BARE_AFFIRMATIVE)


def _is_satisfaction(text: str) -> bool:
    n = _norm(text)
    return n in _SATISFACTION_PHRASES or _norm_stripped(text) in _SATISFACTION_PHRASES


# ─────────────────────────────────────────────────────────────────────────
# intake — one compact, off-path LLM call; skipped entirely until a
# recipient address is known (that part is a hard technical requirement,
# not a judgment call, so it never costs a model call to check).
# ─────────────────────────────────────────────────────────────────────────
def _intake_decision(context_text: str, to: str, contact_profile: dict) -> dict:
    if contact_profile.get("observation_count", 0):
        known_note = (f"relationship: {contact_profile.get('relationship')}, "
                      f"trust_tier: {contact_profile.get('trust_tier')}")
    else:
        known_note = "no prior record — this is a new/unknown contact to JARVIS"
    user_msg = (f"RECIPIENT: {to}\nWHAT JARVIS ALREADY KNOWS ABOUT THIS CONTACT: {known_note}\n\n"
               f"USER'S REQUEST SO FAR:\n{context_text}\n\nDecide now.")
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_TASK_INTAKE", "ELIANA_EMAIL_TASK_INTAKE_MODEL")
        raw = llm.call_model(_prompts.EMAIL_TASK_INTAKE_SYSTEM, user_msg, model=model, max_tokens=400)
        result = llm.extract_json(raw)
    except Exception as e:
        print(f"[email_task] intake decision call failed ({e}) — defaulting to drafting with what we have")
        return {"ready": True, "question": None}
    result.setdefault("ready", True)
    result.setdefault("question", None)
    return result


# ─────────────────────────────────────────────────────────────────────────
# rendering — plain text; the UI's message bubble is already white-space:
# pre-wrap (ui/styles.css), so real newlines render as real line breaks and
# long lines reflow to the container width on their own. No new UI code
# needed — the existing conversational transcript IS the interface.
# ─────────────────────────────────────────────────────────────────────────
def _render_draft_for_chat(draft: dict, *, intro: str, risk: Optional[dict] = None) -> str:
    lines = [intro, "", f"To: {draft.get('to', '')}", f"Subject: {draft.get('subject', '')}", "",
            draft.get("body", "")]
    if risk:
        lines.append("")
        lines.append(f"(risk tier {risk.get('final_tier')} · {risk.get('category')})")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────
# §7: calibration questions surface naturally, never block local work.
# Only runs right after a revision (the example that motivated this), and
# only when there isn't already an unanswered clarification open — avoids
# stacking overlapping questions across several revisions in a row.
# ─────────────────────────────────────────────────────────────────────────
def _has_open_clarification() -> bool:
    rows = calibration.load_clarifications()
    asked = {r["clarification_id"] for r in rows if r.get("kind") != "answer"}
    answered = {r["clarification_id"] for r in rows if r.get("kind") == "answer"}
    return bool(asked - answered)


def _phrase_calibration_question_naturally(analysis: dict) -> Optional[str]:
    """RICH INTERNAL INFERENCE -> CONCISE NATURAL CONVERSATION (2026-09-11,
    found via a real UI test: the mechanical render_promotion_question()
    output — candidate labels, raw condition objects, a literal
    "(Uncertainty: ...)" line — was reaching the live conversation
    verbatim). This is the ONLY thing that changes; analyze_feedback_
    interpretation()'s reasoning and render_promotion_question()'s
    information-dense audit-log rendering are untouched — see
    _maybe_calibration_note() below, which still logs THAT version."""
    payload = json.dumps({
        "global_candidate": analysis.get("global_candidate"),
        "contextual_candidate": analysis.get("contextual_candidate"),
        "ambiguous": analysis.get("ambiguous"),
        "ambiguity_reason": analysis.get("ambiguity_reason"),
    }, ensure_ascii=False)
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_TASK_INTAKE", "ELIANA_EMAIL_TASK_INTAKE_MODEL")
        raw = llm.call_model(_prompts.EMAIL_CALIBRATION_QUESTION_PHRASING_SYSTEM, payload,
                             model=model, max_tokens=220)
        text = (raw or "").strip().strip('"')
        return text or None
    except Exception as e:
        print(f"[email_task] natural calibration-question phrasing failed ({e}) — suppressing this turn")
        return None


def _maybe_calibration_note() -> Optional[str]:
    if _has_open_clarification():
        return None
    try:
        analysis = calibration.analyze_feedback_interpretation()
    except Exception as e:
        print(f"[email_task] calibration interpretation check failed (non-fatal): {e}")
        return None
    if not analysis or not analysis.get("should_ask_clarification"):
        return None
    natural_question = _phrase_calibration_question_naturally(analysis)
    if not natural_question:
        return None
    # The audit trail (clarifications.jsonl) keeps the rich, information-
    # dense version — that's a log for calibration/auditability, never
    # shown to the user. Only the conversational reply uses the natural one.
    internal_question = calibration.render_promotion_question(analysis)
    calibration.log_clarification(internal_question, candidates={
        "global": analysis.get("global_candidate"),
        "contextual": analysis.get("contextual_candidate"),
    })
    return natural_question


# ─────────────────────────────────────────────────────────────────────────
# stage handlers
# ─────────────────────────────────────────────────────────────────────────
def _do_initial_draft(es: dict) -> dict:
    result = draft_mod.draft_email(instruction=es["context_text"], to=es["to"])
    es["thread_id"] = result["thread"]["thread_id"]
    es["stage"] = "drafted"
    body = _render_draft_for_chat(result["draft"], intro="Here's a draft:", risk=result.get("risk"))
    msg = body + "\n\nWhat do you think — good as is, or should I change something?"
    return {"user_facing_response": msg, "task_state": "awaiting_clarification"}


def _handle_gathering(text: str, es: dict) -> dict:
    es["context_text"] = (es["context_text"] + "\n" + text).strip() if es.get("context_text") else text

    if not es.get("to"):
        addr = _extract_email_address(es["context_text"])
        if addr:
            es["to"] = addr
        else:
            return {"user_facing_response": "Sure — what's the best email address for them?",
                    "task_state": "awaiting_clarification"}

    contact_profile = contacts.get_contact(es["to"])
    decision = _intake_decision(es["context_text"], es["to"], contact_profile)
    if not decision.get("ready", True) and decision.get("question"):
        return {"user_facing_response": decision["question"], "task_state": "awaiting_clarification"}

    return _do_initial_draft(es)


def _do_revision(thread_id: str, feedback_text: str, es: dict) -> dict:
    result = draft_mod.revise_draft(thread_id, feedback_text)
    es["stage"] = "drafted"
    body = _render_draft_for_chat(result["draft"], intro="Updated:", risk=result.get("risk"))
    msg = body + "\n\nHow's this?"
    note = _maybe_calibration_note()
    if note:
        msg += "\n\n" + note
    return {"user_facing_response": msg, "task_state": "awaiting_clarification"}


def _handle_drafted(text: str, es: dict) -> dict:
    thread_id = es["thread_id"]
    if _is_cancel(text):
        es["stage"] = None
        return {"user_facing_response": "No problem — I won't send that. The draft is saved if "
                                        "you want to come back to it.", "task_state": "complete"}
    if _is_satisfaction(text) or _is_send_confirm(text):
        # Either phrasing implies "this content is right" — mark satisfaction
        # for real (mark_satisfactory) — but NEVER send in this same turn:
        # exact-content send approval is always its own separate, explicit
        # confirmation (§9/§10), regardless of what triggered reaching it.
        calibration.mark_satisfactory(thread_id)
        es["stage"] = "satisfied_confirm_send"
        record = state.get_thread(thread_id)
        body = _render_draft_for_chat(record["draft"], intro="Just to confirm before I send this exact email:")
        return {"user_facing_response": body + "\n\nSend it?", "task_state": "awaiting_clarification"}
    return _do_revision(thread_id, text, es)


def _fail(msg: str) -> dict:
    # Stage is left unchanged by the caller — a failure must never look
    # like success, and must never silently lose the draft/task state.
    return {"user_facing_response": msg, "task_state": "awaiting_clarification"}


async def _perform_real_send(thread_id: str, es: dict,
                             can_use_tool_fn: Callable) -> dict:
    cmd = f"python eliana_email_send.py send {thread_id}"
    try:
        perm = await can_use_tool_fn("Bash", {"command": cmd}, preauthorized_answer="y")
    except Exception as e:
        return _fail(f"Something went wrong while checking send permission: {e}")
    if not isinstance(perm, PermissionResultAllow):
        message = getattr(perm, "message", "") or "Send was not authorized."
        return _fail(f"I couldn't send that: {message}")
    try:
        result = await asyncio.to_thread(send_mod.send_thread, thread_id)
    except (PermissionError, ValueError) as e:
        return _fail(f"Send failed: {e}")
    if not result.get("sent"):
        return _fail(f"Send failed: {result.get('error', 'unknown error')}")

    record = state.get_thread(thread_id)
    to = record["draft"]["to"]
    subject = record["draft"]["subject"]
    es["stage"] = None
    # executed=False is deliberate: `user_facing_response` is already a
    # clean, correctly-phrased completion sentence — executor.py's
    # `executed=True` branch runs raw exec_result through a template
    # phraser meant for an unstructured Claude-Agent-subprocess result
    # string, which would speak this JSON verbatim instead. exec_result is
    # still populated (message id / gmail id) for logging/debugging (§11 —
    # "internal IDs may remain available for debugging" — just not spoken).
    return {"user_facing_response": f'Sent to {to} — "{subject}".', "task_state": "complete",
            "executed": False, "exec_result": json.dumps(result)}


async def _handle_confirm_send(text: str, es: dict, can_use_tool_fn: Callable) -> dict:
    """PENDING_EXACT_SEND_CONFIRMATION. Per CLAUDE_COMPACT.md §32: a pending
    explicit action takes routing priority over generic intent
    classification — "yeah" carries no fixed meaning on its own, but as a
    reply to "Send it?" it unambiguously means one thing. Negative/
    affirmative are checked FIRST, against the broadened stage-appropriate
    vocabulary (_is_pending_send_cancel / _is_send_confirm), before any
    text here is ever treated as edit feedback — an affirmative or negative
    reply must never reach `_do_revision()` (which would re-run generation
    and silently drop the pending confirmation instead of acting on it)."""
    thread_id = es["thread_id"]
    if _is_pending_send_cancel(text):
        es["stage"] = "drafted"
        return {"user_facing_response": "Okay, I won't send it. Let me know if you'd like any changes, "
                                        "or say the word when you're ready.", "task_state": "awaiting_clarification"}
    if _is_send_confirm(text) or _is_satisfaction(text):
        return await _perform_real_send(thread_id, es, can_use_tool_fn)
    # Only real content-change feedback reaches here — the frozen pending
    # content is genuinely changing, so the pending approval is correctly
    # invalidated by going through the real revision path (revise_draft()
    # clears satisfaction itself, re-opening `drafted`).
    return _do_revision(thread_id, text, es)


# ─────────────────────────────────────────────────────────────────────────
# entry point — called from executor.py's run_task_turn(). `can_use_tool_fn`
# is injected (not imported) so this module never needs to import executor
# (that would be circular — executor imports this module) and so tests can
# pass a stub without pulling in the whole Claude Agent SDK stack.
# ─────────────────────────────────────────────────────────────────────────
async def handle_turn(text: str, es: dict, can_use_tool_fn: Optional[Callable] = None) -> dict:
    if can_use_tool_fn is None:
        import executor as _executor
        can_use_tool_fn = _executor.can_use_tool

    if not es.get("active"):
        es.clear()
        es.update({"active": True, "stage": "gathering_context", "to": None,
                  "context_text": "", "thread_id": None})

    stage = es.get("stage")
    if stage == "gathering_context":
        result = await asyncio.to_thread(_handle_gathering, text, es)
    elif stage == "drafted":
        result = await asyncio.to_thread(_handle_drafted, text, es)
    elif stage == "satisfied_confirm_send":
        result = await _handle_confirm_send(text, es, can_use_tool_fn)
    else:
        es["active"] = False
        return {"user_facing_response": "Something went wrong tracking that email — let's start "
                                        "over if you still want to send it.", "task_state": "complete",
               "executed": False, "exec_result": ""}

    result.setdefault("executed", False)
    result.setdefault("exec_result", "")
    es["active"] = result.get("task_state") != "complete"
    return result
