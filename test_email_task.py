"""
eliana_email_task.py — the conversational email TASK driver. Offline; every
LLM call is mocked (routed by which system prompt was passed, since a real
conversational turn now touches three different email-subsystem prompts:
intake, drafting/revision, and — occasionally — calibration interpretation).
`can_use_tool` is exercised for real (executor.py, unmocked) so the send
path is proven to go through the actual gate, with only the network-facing
Gmail call mocked (gmail.send_message) and stdin never touched
(preauthorized_answer= is how this module supplies the "y").

Does NOT re-prove invariants already covered by lower-level tests
(test_email_send_gate.py, test_email_calibration.py, test_can_use_tool_
permissions.py, test_email_positive_evidence.py) — only the NEW wiring:
intent entry, multi-turn state retention, follow-up-question gating,
natural-language -> real-pipeline-call mapping, satisfaction != send
through conversation, and the compact-context invariant surviving TASK mode.

Run:  python test_email_task.py
"""
import asyncio
import json
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-emailtask-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "INTERPRETATION_CANDIDATES_PATH", "CLARIFICATIONS_PATH", "APPROVED_EVIDENCE_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_contact_policy as C
import eliana_email_state as S
import eliana_email_calibration as CAL
import eliana_email_llm as llm
import eliana_email_task as ET
import eliana_prompts as P

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def run(coro):
    return asyncio.run(coro)


TO = "khalil@university.edu"
C.upsert_contact(TO, relationship="colleague", trust_tier="established")

_DRAFT_MOCK = {
    "to": TO, "subject": "Reconnecting", "body": "Dear Professor,\n\nGood to reconnect.\n\nBest,\nAhmed",
    "family": "INFORMATIONAL", "topic_category": "reconnection", "topic_tier": 1,
    "topic_tier_reason": "personal reconnection",
}
_INTAKE_READY = {"ready": True, "question": None}
_INTAKE_NOT_READY = {"ready": False, "question": "What's the occasion for reaching out now?"}
_ANALYSIS_NONE = {"recurring": False, "global_candidate": None, "contextual_candidate": None,
                  "ambiguous": False, "should_ask_clarification": False,
                  "clarification_question": None, "event_ids": []}

# Router: dispatch the mock reply by which system prompt was used, so one
# mock covers intake + drafting/revision + calibration interpretation calls
# without the test needing to patch three different functions.
_intake_queue = [_INTAKE_READY]


_NATURAL_PHRASING_STUB = ("I think there may be two things going on here — you seem to dislike "
                         "writing that feels overly engineered in general, while the extra warmth "
                         "seems more specific to reconnecting with someone you already know.")


def _router_call_model(system, user, *, model, max_tokens=1800):
    if system == P.EMAIL_TASK_INTAKE_SYSTEM:
        return json.dumps(_intake_queue.pop(0) if _intake_queue else _INTAKE_READY)
    if system == P.EMAIL_DRAFT_SYSTEM:
        return json.dumps(_DRAFT_MOCK)
    if system == P.RECURRING_FEEDBACK_INTERPRETATION_SYSTEM:
        return json.dumps(_ANALYSIS_NONE)
    if system == P.EMAIL_CALIBRATION_QUESTION_PHRASING_SYSTEM:
        return _NATURAL_PHRASING_STUB
    raise AssertionError(f"unexpected system prompt routed to mock: {system[:60]!r}")


llm.call_model = _router_call_model


from claude_agent_sdk import PermissionResultDeny

# The REAL gate (executor.py, unmocked) — proves eliana_email_task.py cannot
# reach send_thread() through anything but the actual can_use_tool decision
# (DESTRUCTIVE_PATTERNS match, ALWAYS_ASK_INDIVIDUALLY, record_approval()).
# Only the network-facing gmail.send_message/get_service calls are mocked
# below; nothing about the permission chain itself is stubbed.
import executor as EX
_fake_can_use_tool_allow = EX.can_use_tool


async def _fake_can_use_tool_deny(tool_name, tool_input, context=None, preauthorized_answer=None):
    return PermissionResultDeny(message="stubbed deny")


# ══════════════════════════════════════════════════════════════════════
# 1. entry detection is deterministic — no LLM call spent on it
# ══════════════════════════════════════════════════════════════════════
print("=== looks_like_email_task: deterministic entry detection ===")
check("'Draft an email to X' is recognized", ET.looks_like_email_task("Draft an email to Professor Khalil."))
check("'I need to email a recruiter' is recognized",
     ET.looks_like_email_task("I need to email a recruiter about something."))
check("unrelated request is NOT recognized as an email task", not ET.looks_like_email_task("open mafia"))
check("'e-mail' spelling also recognized", ET.looks_like_email_task("Can you e-mail her the update?"))

# ══════════════════════════════════════════════════════════════════════
# 2. missing recipient address is asked for deterministically (no LLM call
#    needed to know an address is missing — a hard technical requirement)
# ══════════════════════════════════════════════════════════════════════
print("\n=== multi-turn: missing recipient triggers a deterministic follow-up ===")
es = {"active": False}
r1 = run(ET.handle_turn("I need to email a recruiter about something.", es, _fake_can_use_tool_allow))
check("first turn asks for the address, not a drafted email",
     "address" in r1["user_facing_response"].lower() and "To:" not in r1["user_facing_response"])
check("task stays open awaiting the address", r1["task_state"] == "awaiting_clarification")
check("original context was retained into the task state",
     "recruiter" in es.get("context_text", ""))

r2 = run(ET.handle_turn(f"It's {TO}, I want to ask about the software engineering role.", es,
                        _fake_can_use_tool_allow))
check("second turn resolved the address from the reply", es.get("to") == TO)
check("second turn produced a real draft (intake said ready)",
     "To:" in r2["user_facing_response"] and "Subject:" in r2["user_facing_response"])
check("a real thread now exists", es.get("thread_id") is not None)
check("original request text is not required to be repeated — accumulated context carried the intent",
     "recruiter" in S.get_thread(es["thread_id"])["instruction"])

# ══════════════════════════════════════════════════════════════════════
# 3. genuinely missing MATERIAL context triggers ONE follow-up question
#    before drafting; sufficient context skips it entirely
# ══════════════════════════════════════════════════════════════════════
print("\n=== intake: a materially missing dimension asks before drafting ===")
_intake_queue[:] = [_INTAKE_NOT_READY, _INTAKE_READY]
es2 = {"active": False}
r3 = run(ET.handle_turn(f"Draft an email to {TO}.", es2, _fake_can_use_tool_allow))
check("intake asked a follow-up instead of drafting immediately",
     r3["user_facing_response"] == _INTAKE_NOT_READY["question"])
check("no thread created yet", es2.get("thread_id") is None)
r4 = run(ET.handle_turn("I haven't spoken to him in a year, just want to reconnect.", es2,
                        _fake_can_use_tool_allow))
check("after the answer, drafting proceeded", "To:" in r4["user_facing_response"])

print("\n=== intake: sufficient context skips the follow-up entirely ===")
_intake_queue[:] = [_INTAKE_READY]
es3 = {"active": False}
r5 = run(ET.handle_turn(f"Draft an email to {TO} reconnecting after a year and mentioning my new project.",
                        es3, _fake_can_use_tool_allow))
check("draft produced on the FIRST turn — no unnecessary question asked",
     "To:" in r5["user_facing_response"] and es3.get("thread_id") is not None)

# ══════════════════════════════════════════════════════════════════════
# 4/5. natural-language feedback reaches the REAL revise_draft path;
# "polish it" creates a proper new version; revision invalidates
# satisfaction (already-existing invariant — proven to survive THIS path)
# ══════════════════════════════════════════════════════════════════════
print("\n=== natural-language feedback -> real revise_draft path ===")
thread_id = es3["thread_id"]
v_before = S.get_thread(thread_id)["draft_version"]
r6 = run(ET.handle_turn("Make it warmer.", es3, _fake_can_use_tool_allow))
v_after = S.get_thread(thread_id)["draft_version"]
check("feedback created a NEW draft version (real revise_draft, not a UI-only rewrite)",
     v_after == v_before + 1)
check("feedback was logged verbatim in the real calibration store",
     any(f["raw_text"] == "Make it warmer." for f in CAL.load_feedback(thread_id)))
check("stage returned to 'drafted' — still open, not sent", r6["task_state"] == "awaiting_clarification")

r7 = run(ET.handle_turn("Polish it.", es3, _fake_can_use_tool_allow))
v_after2 = S.get_thread(thread_id)["draft_version"]
check("'polish it' also creates a proper new version through the real path", v_after2 == v_after + 1)
check("'polish it' was logged as real feedback, not silently turned into a preference",
     any(f["raw_text"] == "Polish it." for f in CAL.load_feedback(thread_id)))
check("no preference was silently created by ordinary revision feedback", CAL.get_preferences() == [])

# ══════════════════════════════════════════════════════════════════════
# 6. satisfaction marks the draft satisfactory but NEVER sends by itself
# ══════════════════════════════════════════════════════════════════════
print("\n=== natural-language satisfaction marks satisfactory but does NOT send ===")
check("not satisfactory before saying so", not CAL.is_satisfactory(thread_id))
r8 = run(ET.handle_turn("That's good.", es3, _fake_can_use_tool_allow))
check("now marked satisfactory for real", CAL.is_satisfactory(thread_id))
check("status is still DRAFT — satisfaction alone never sends", S.get_thread(thread_id)["status"] == "DRAFT")
check("task remains open, now awaiting an EXPLICIT separate send confirmation",
     r8["task_state"] == "awaiting_clarification" and "send it" in r8["user_facing_response"].lower())
check("exact current content was shown again before asking to send",
     "To:" in r8["user_facing_response"] and "Subject:" in r8["user_facing_response"])

# ══════════════════════════════════════════════════════════════════════
# 7. send authorization is a SEPARATE, later, explicit step — and only
#    succeeds by going through the REAL executor.can_use_tool gate
# ══════════════════════════════════════════════════════════════════════
print("\n=== send authorization is separate, and goes through the real gate ===")
import eliana_gmail_client as gmail
gmail.send_message = lambda service, to, subject, body: {
    "sent": True, "gmail_id": "fake_gid_1", "message_id": "<fake@mail.gmail.com>"}
gmail.get_service = lambda: object()

r9 = run(ET.handle_turn("Send it.", es3, _fake_can_use_tool_allow))
check("send succeeded and task is now complete", r9["task_state"] == "complete")
check("confirmation names the real recipient and subject",
     TO in r9["user_facing_response"] and "Reconnecting" in r9["user_facing_response"])
check("thread status actually transitioned to SENT", S.get_thread(thread_id)["status"] == "SENT")
check("the one-use approval was consumed", thread_id not in EM.load_approvals())
check("positive calibration evidence recorded for the sent version",
     len(CAL.load_approved_evidence(thread_id)) >= 1)
check("email_task_state was cleared (task no longer active)", es3.get("active") is False)

# ══════════════════════════════════════════════════════════════════════
# 7b. THE REPORTED BUG (2026-09-11 real UI test): PENDING_EXACT_SEND_
#    CONFIRMATION must take routing priority over generic feedback
#    classification. Root cause was a too-narrow phrase set — a bare
#    "yeah"/"send" fell through to the catch-all feedback default and
#    silently re-ran revise_draft() ("Updated: ... How's this?") instead
#    of authorizing the pending send. Reproduces the EXACT reported
#    sequence end-to-end through the same routing path the real UI uses.
# ══════════════════════════════════════════════════════════════════════
print("\n=== PENDING_EXACT_SEND_CONFIRMATION: bare affirmatives authorize the exact pending send ===")
import eliana_email_draft as draft_mod

_revise_calls = []
_real_revise_draft = draft_mod.revise_draft


def _spy_revise_draft(*a, **kw):
    _revise_calls.append((a, kw))
    return _real_revise_draft(*a, **kw)


def _new_thread(seed_text):
    es = {"active": False}
    run(ET.handle_turn(f"Draft an email to {TO} about {seed_text}.", es, _fake_can_use_tool_allow))
    run(ET.handle_turn("send this", es, _fake_can_use_tool_allow))  # -> PENDING_EXACT_SEND_CONFIRMATION
    return es


# --- exact reported sequence: "send this" -> confirmation -> "yeah" ---
es_bug = _new_thread("the reported bug repro")
tid_bug = es_bug["thread_id"]
v_pending = S.get_thread(tid_bug)["draft_version"]
draft_mod.revise_draft = _spy_revise_draft
_revise_calls.clear()
r_yeah = run(ET.handle_turn("yeah", es_bug, _fake_can_use_tool_allow))
draft_mod.revise_draft = _real_revise_draft
check("bare 'yeah' after the exact-content confirmation SENDS (the reported bug)",
     r_yeah["task_state"] == "complete" and "Sent to" in r_yeah["user_facing_response"],
     extra=r_yeah["user_facing_response"])
check("'yeah' never reached revise_draft()", _revise_calls == [])
check("draft_version was NOT bumped by the confirmation reply", S.get_thread(tid_bug)["draft_version"] == v_pending)
check("response is NOT the drafting/revision echo", "How's this?" not in r_yeah["user_facing_response"]
     and "Updated:" not in r_yeah["user_facing_response"])
check("thread actually transitioned to SENT", S.get_thread(tid_bug)["status"] == "SENT")

# --- "send this" -> confirmation -> "send" (bare) ---
es_a = _new_thread("case A")
draft_mod.revise_draft = _spy_revise_draft
_revise_calls.clear()
r_a = run(ET.handle_turn("send", es_a, _fake_can_use_tool_allow))
draft_mod.revise_draft = _real_revise_draft
check("bare 'send' authorizes and sends exactly once",
     r_a["task_state"] == "complete" and S.get_thread(es_a["thread_id"])["status"] == "SENT")
check("'send' never reached revise_draft()", _revise_calls == [])

# --- "send this" -> confirmation -> "yes, send it" ---
es_b = _new_thread("case B")
draft_mod.revise_draft = _spy_revise_draft
_revise_calls.clear()
r_b = run(ET.handle_turn("yes, send it", es_b, _fake_can_use_tool_allow))
draft_mod.revise_draft = _real_revise_draft
check("'yes, send it' authorizes and sends exactly once",
     r_b["task_state"] == "complete" and S.get_thread(es_b["thread_id"])["status"] == "SENT")
check("'yes, send it' never reached revise_draft()", _revise_calls == [])

# --- "send this" -> confirmation -> "no" : cancels the PENDING SEND only,
#     draft/task survive, nothing is sent ---
es_c = _new_thread("case C")
tid_c = es_c["thread_id"]
v_before_no = S.get_thread(tid_c)["draft_version"]
r_c = run(ET.handle_turn("no", es_c, _fake_can_use_tool_allow))
check("'no' does not send", S.get_thread(tid_c)["status"] == "DRAFT")
check("'no' returns to the draft stage, task still open/active",
     r_c["task_state"] == "awaiting_clarification" and es_c.get("active") is True)
check("declining the send did not touch the draft content/version",
     S.get_thread(tid_c)["draft_version"] == v_before_no)
check("still satisfactory — declining to SEND is not the same as un-satisfying the draft",
     CAL.is_satisfactory(tid_c))
# the draft can still be sent afterward with a fresh, real confirmation
# (re-enter the confirmation stage, then confirm again — declining once
# never permanently blocks a real later send):
run(ET.handle_turn("yes, send it", es_c, _fake_can_use_tool_allow))  # -> back to PENDING_EXACT_SEND_CONFIRMATION
r_c2 = run(ET.handle_turn("send", es_c, _fake_can_use_tool_allow))   # -> actually sends
check("a later real confirmation on the same thread still sends correctly",
     S.get_thread(tid_c)["status"] == "SENT", extra=r_c2["user_facing_response"])

# --- "send this" -> confirmation -> "actually change the subject to X":
#     genuinely changes content -> invalidates the pending approval,
#     goes through the REAL revision path, does not send ---
es_d = _new_thread("case D")
tid_d = es_d["thread_id"]
v_before_edit = S.get_thread(tid_d)["draft_version"]
draft_mod.revise_draft = _spy_revise_draft
_revise_calls.clear()
r_d = run(ET.handle_turn("actually, change the subject to Quick question", es_d, _fake_can_use_tool_allow))
draft_mod.revise_draft = _real_revise_draft
check("a genuine content-change request DOES reach the real revision path",
     len(_revise_calls) == 1)
check("nothing was sent", S.get_thread(tid_d)["status"] == "DRAFT")
check("draft_version advanced (pending approval invalidated by a real edit)",
     S.get_thread(tid_d)["draft_version"] == v_before_edit + 1)
check("satisfaction was cleared by the edit (revise_draft's own invariant, still true through this path)",
     not CAL.is_satisfactory(tid_d))

# --- duplicate-send protection: the completed task can't be re-sent by
#     replaying the same confirmation word against the same, now-inactive
#     email_task_state ---
r_dup = run(ET.handle_turn("yeah", es_bug, _fake_can_use_tool_allow))
check("thread already SENT is unaffected by a stray follow-up 'yeah' after completion",
     S.get_thread(tid_bug)["status"] == "SENT")
check("the stray follow-up did not re-send (no new approval/consumption on the SENT thread)",
     tid_bug not in EM.load_approvals())

# ══════════════════════════════════════════════════════════════════════
# 7c. calibration questions are phrased NATURALLY in conversation — the
#    rich internal analysis (candidate labels, condition objects, an
#    "(Uncertainty: ...)" line) must never leak into what the user reads.
# ══════════════════════════════════════════════════════════════════════
print("\n=== calibration question presentation: natural language only ===")
_ANALYSIS_ASK = {
    "recurring": True,
    "global_candidate": {"text": "GLOBAL_STYLE_SIGNAL: avoid over-engineered prose", "confidence": "medium"},
    "contextual_candidate": {"text": "extra warmth with established contacts",
                             "conditions_description": "relationship in [colleague, friend] AND "
                                                       "trust_tier=established AND can_redirect_outcome=False",
                             "confidence": "low"},
    "ambiguous": True, "ambiguity_reason": "thin sample, only two threads observed",
    "should_ask_clarification": True,
    "clarification_question": "internal-only — never shown to the user directly", "event_ids": [],
}


def _router_with_ask(system, user, *, model, max_tokens=1800):
    if system == P.RECURRING_FEEDBACK_INTERPRETATION_SYSTEM:
        return json.dumps(_ANALYSIS_ASK)
    return _router_call_model(system, user, model=model, max_tokens=max_tokens)


llm.call_model = _router_with_ask
es_cal = _new_thread("a calibration-question repro")
r_cal = run(ET.handle_turn("make it a bit warmer", es_cal, _fake_can_use_tool_allow))
llm.call_model = _router_call_model
check("a natural-language note was appended", _NATURAL_PHRASING_STUB in r_cal["user_facing_response"])
check("no raw internal field/candidate labels leaked into the conversation",
     "GLOBAL_STYLE_SIGNAL" not in r_cal["user_facing_response"]
     and "conditions_description" not in r_cal["user_facing_response"]
     and "can_redirect_outcome" not in r_cal["user_facing_response"])
check("no mechanical 'Uncertainty:' diagnostic line leaked",
     "Uncertainty:" not in r_cal["user_facing_response"])
check("the rich internal version was still logged for audit, unchanged",
     any("can_redirect_outcome" in (row.get("question") or "") for row in CAL.load_clarifications()))

# ══════════════════════════════════════════════════════════════════════
# 8. a DENIED gate must never send — proves this path can't bypass the
#    real permission decision
# ══════════════════════════════════════════════════════════════════════
print("\n=== a real gate denial blocks the send, never bypassed ===")
es4 = {"active": False}
run(ET.handle_turn(f"Draft an email to {TO} about a quick update.", es4, _fake_can_use_tool_allow))
tid2 = es4["thread_id"]
run(ET.handle_turn("That's good.", es4, _fake_can_use_tool_allow))
r10 = run(ET.handle_turn("Send it.", es4, _fake_can_use_tool_deny))
check("denial produced a clean failure message, not a crash",
     "couldn't send" in r10["user_facing_response"].lower())
check("task stays open on a denial rather than silently disappearing",
     r10["task_state"] == "awaiting_clarification")
check("thread was NEVER transitioned to SENT on a denied gate", S.get_thread(tid2)["status"] == "DRAFT")

# ══════════════════════════════════════════════════════════════════════
# 9. cancel mid-review never sends, leaves the draft intact
# ══════════════════════════════════════════════════════════════════════
print("\n=== cancel ends the task without sending ===")
es5 = {"active": False}
run(ET.handle_turn(f"Draft an email to {TO} about the quarterly report.", es5, _fake_can_use_tool_allow))
tid3 = es5["thread_id"]
r11 = run(ET.handle_turn("Never mind.", es5, _fake_can_use_tool_allow))
check("cancel completes the task", r11["task_state"] == "complete")
check("draft thread is left untouched, still DRAFT", S.get_thread(tid3)["status"] == "DRAFT")
check("nothing was sent", "sent" not in (EM.load_approvals().get(tid3) or {}))

# ══════════════════════════════════════════════════════════════════════
# 10. "learn richly, render sparsely" survives the conversational TASK
#    path too — accumulated history must not bloat the drafting call.
# ══════════════════════════════════════════════════════════════════════
print("\n=== compact drafting context invariant holds through TASK mode ===")
captured = []


def _capturing_router(system, user, *, model, max_tokens=1800):
    if system == P.EMAIL_DRAFT_SYSTEM:
        captured.append(user)
        return json.dumps(_DRAFT_MOCK)
    if system == P.EMAIL_TASK_INTAKE_SYSTEM:
        return json.dumps(_INTAKE_READY)
    if system == P.RECURRING_FEEDBACK_INTERPRETATION_SYSTEM:
        return json.dumps(_ANALYSIS_NONE)
    raise AssertionError("unexpected system prompt")


llm.call_model = _capturing_router
es6 = {"active": False}
run(ET.handle_turn(f"Draft an email to {TO} about a baseline check.", es6, _fake_can_use_tool_allow))
baseline_len = len(captured[-1])

for i in range(40):
    CAL.log_feedback(es6["thread_id"], f"long-ish accumulated feedback round {i} " * 5)
for i in range(40):
    S.create_thread(f"hist2-{i}", S.Family.INFORMATIONAL, contact=TO,
                    draft={"to": TO, "subject": f"s{i}", "body": "an approved body of text " * 10})
    CAL.mark_satisfactory(f"hist2-{i}")

captured.clear()
es7 = {"active": False}
run(ET.handle_turn(f"Draft an email to {TO} about a follow-up check.", es7, _fake_can_use_tool_allow))
after_len = len(captured[-1])
check("drafting-call prompt length essentially unchanged after 40+ feedback/approval records "
     "accumulated via the conversational path",
     abs(after_len - baseline_len) < 50, f"baseline={baseline_len} after={after_len}")
check("no accumulated feedback text leaked into the TASK-mode drafting call",
     "accumulated feedback round" not in captured[-1])

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-task checks passed")
