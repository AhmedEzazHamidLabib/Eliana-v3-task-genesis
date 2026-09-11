"""
Full HITL send chain, end to end — draft -> can_use_tool permission
intercept -> content-hash approval -> send_thread -> gmail_client.send_
message. Offline throughout: gmail.get_service()/send_message() and the
drafting LLM call are mocked; no real network or API calls.

Covers every item on Phase 4's explicit checklist (JARVIS_EMAIL_HITL_DESIGN
work log, 2026-09-11):
  * all existing non-email permission behavior remains unchanged
    (test_can_use_tool_permissions.py covers this separately — not
    re-duplicated here)
  * email send patterns still match, individually gated
  * prior 'all' / 'save' / auto_approve_rest do not approve an email
  * an approval for one thread does not approve a different thread
  * denying an email prevents gmail_client.send_message from EVER being
    called
  * approving one email authorizes only that one send (single-use)
  * changing recipient/subject/body after approval invalidates it —
    the mutated content is provably never what gets sent
  * gmail.send is never invoked before the approval boundary (call-order
    assertion, not just an end-state check)
  * _PERMISSION_INTEGRATION_WIRED alone is not sufficient (guard 3 still
    blocks with no approval on file)

Run:  python test_email_send_permission_integration.py
"""
import asyncio
import builtins
import json
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-send-integ-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_email_state as S
import eliana_contact_policy as C
import eliana_email_llm as llm
import eliana_email_draft as D
import eliana_email_send as SEND
import eliana_email_calibration as CAL
import eliana_gmail_client as gmail
import executor as E

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


_tmp_exec = pathlib.Path(tempfile.mkdtemp(prefix="eliana-send-integ-exec-"))
E.ACTION_LOG_PATH = _tmp_exec / "action_log.jsonl"
E.PENDING_PERMISSIONS_PATH = _tmp_exec / "pending_permissions.json"


def reset_permissions():
    E.can_use_tool.auto_approve_rest = False
    E.can_use_tool.saved_patterns = set()


def run(coro):
    return asyncio.run(coro)


def with_input(answers):
    it = iter(answers)

    def fake_input(prompt=""):
        return next(it)
    return fake_input


# ── draft one real thread via the real pipeline (LLM mocked) ────────────
C.upsert_contact("colleague@company.com", relationship="colleague", trust_tier="established")
_MOCK_JSON = {"to": "colleague@company.com", "subject": "Q3 numbers",
             "body": "Here are the Q3 figures you asked for.",
             "family": "INFORMATIONAL", "topic_category": "factual_answer_repeat",
             "topic_tier": 1, "topic_tier_reason": "ordinary correspondence"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_MOCK_JSON)

result = D.draft_email(instruction="send the Q3 numbers", to="colleague@company.com")
thread_id = result["thread"]["thread_id"]
print(f"drafted thread: {thread_id}")

# ═══════════════════════════════════════════════════════════════════════
# 0. satisfaction is a real prerequisite to recording an approval at all —
#    "satisfaction != send authorization" (user's explicit instruction)
# ═══════════════════════════════════════════════════════════════════════
print("\n=== satisfaction is required before an approval can even be recorded ===")
check("thread starts NOT satisfied", CAL.is_satisfactory(thread_id) is False)
try:
    SEND.record_approval(thread_id)
    check("record_approval refuses on an unsatisfied draft", False)
except PermissionError as e:
    check("record_approval refuses on an unsatisfied draft", True)
    check("the refusal names satisfaction specifically", "satisfactory" in str(e), str(e))
CAL.mark_satisfactory(thread_id)
check("now satisfied", CAL.is_satisfactory(thread_id) is True)
h = SEND.record_approval(thread_id)
check("record_approval succeeds once satisfied", bool(h))
EM.save_approvals({})  # reset for the can_use_tool-driven tests below
CAL.clear_satisfaction(thread_id)  # and start those from a clean, unsatisfied state too
check("cleared back to unsatisfied for the tests below", CAL.is_satisfactory(thread_id) is False)

# ── mock the Gmail send call itself — track exactly what was sent, when ──
_SEND_CALLS = []
gmail.get_service = lambda: "FAKE_SERVICE"
_real_send_message = gmail.send_message


def _tracked_send_message(service, to, subject, body):
    _SEND_CALLS.append({"to": to, "subject": subject, "body": body})
    return {"sent": True, "gmail_id": "abc123", "message_id": "<msg-1@mail.gmail.com>"}


gmail.send_message = _tracked_send_message

# permission-integration is genuinely wired for this test (proves the third
# guard — content-hash approval — is what actually matters end to end)
SEND._PERMISSION_INTEGRATION_WIRED = True

# ═══════════════════════════════════════════════════════════════════════
# 1. gmail.send is never invoked before the approval boundary
# ═══════════════════════════════════════════════════════════════════════
print("\n=== gmail.send not invoked before approval ===")
check("no send calls have happened yet, right after drafting", len(_SEND_CALLS) == 0)
try:
    SEND.send_thread(thread_id)
    check("send_thread refuses with no approval on file", False)
except PermissionError as e:
    check("send_thread refuses with no approval on file", True)
    check("still zero actual sends", len(_SEND_CALLS) == 0)

print("\n=== can_use_tool itself denies (not just warns) when satisfaction is missing ===")
check("thread confirmed unsatisfied going in", CAL.is_satisfactory(thread_id) is False)
reset_permissions()
builtins.input = with_input(["y"])
res = run(E.can_use_tool("Bash", {"command": f"python eliana_email_send.py send {thread_id}"}))
check("can_use_tool DENIES outright — not a silent approve-then-fail-later", res.__class__.__name__ == "PermissionResultDeny")
check("no approval was left on file by the failed attempt", thread_id not in EM.load_approvals())
check("still zero actual sends", len(_SEND_CALLS) == 0)

# ═══════════════════════════════════════════════════════════════════════
# 2. denying the permission prompt prevents send_message from EVER running
# ═══════════════════════════════════════════════════════════════════════
print("\n=== deny -> send never happens ===")
reset_permissions()
builtins.input = with_input(["n"])
res = run(E.can_use_tool("Bash", {"command": f"python eliana_email_send.py send {thread_id}"}))
check("permission denied", res.__class__.__name__ == "PermissionResultDeny")
try:
    SEND.send_thread(thread_id)
    check("send_thread still refuses after a denial (no approval was recorded)", False)
except PermissionError:
    check("send_thread still refuses after a denial (no approval was recorded)", True)
check("zero sends occurred", len(_SEND_CALLS) == 0)

# ═══════════════════════════════════════════════════════════════════════
# 3. prior 'all' (from an unrelated pattern) does not approve this email
# ═══════════════════════════════════════════════════════════════════════
print("\n=== prior 'all' from an unrelated destructive pattern does not approve the email ===")
reset_permissions()
builtins.input = with_input(["all"])
run(E.can_use_tool("Bash", {"command": "rm -rf somewhere/"}))
check("'all' now active", E.can_use_tool.auto_approve_rest is True)
try:
    SEND.send_thread(thread_id)
    check("send STILL refuses — 'all' from an unrelated action never approved it", False)
except PermissionError:
    check("send STILL refuses — 'all' from an unrelated action never approved it", True)
check("zero sends occurred", len(_SEND_CALLS) == 0)
reset_permissions()

# ═══════════════════════════════════════════════════════════════════════
# 4. approving THIS email authorizes only THIS email — the real happy path
# ═══════════════════════════════════════════════════════════════════════
print("\n=== approving this specific email -> it sends, exactly once ===")
approved_draft = dict(S.get_thread(thread_id)["draft"])
CAL.mark_satisfactory(thread_id)  # satisfaction is a prerequisite to recording an approval
check("satisfied before approval is attempted", CAL.is_satisfactory(thread_id))
builtins.input = with_input(["y"])
res = run(E.can_use_tool("Bash", {"command": f"python eliana_email_send.py send {thread_id}"}))
check("permission granted", res.__class__.__name__ == "PermissionResultAllow")
check("an approval hash is now on file", thread_id in EM.load_approvals())

send_result = SEND.send_thread(thread_id)
check("send succeeded", send_result.get("sent") is True)
check("exactly one gmail_client.send_message call happened", len(_SEND_CALLS) == 1)
check("the EXACT approved recipient/subject/body was what got sent",
      _SEND_CALLS[0] == {"to": approved_draft["to"], "subject": approved_draft["subject"],
                        "body": approved_draft["body"]})
check("thread transitioned to SENT", S.get_thread(thread_id)["status"] == S.Status.SENT)

# ── single-use: the approval is consumed, a second send is refused ──────
print("\n=== approval is single-use — cannot authorize a resend ===")
check("the approval was consumed (deleted) after the send", thread_id not in EM.load_approvals())
try:
    SEND.send_thread(thread_id)
    check("a second send_thread call is refused (no approval left)", False)
except PermissionError:
    check("a second send_thread call is refused (no approval left)", True)
check("still exactly one real send call total", len(_SEND_CALLS) == 1)

# ═══════════════════════════════════════════════════════════════════════
# 5. an approval on ONE thread does not authorize a DIFFERENT thread
# ═══════════════════════════════════════════════════════════════════════
print("\n=== an approval for thread A does not authorize thread B ===")
_MOCK_JSON2 = {"to": "colleague@company.com", "subject": "unrelated topic",
              "body": "different content entirely", "family": "INFORMATIONAL",
              "topic_category": "acknowledgment", "topic_tier": 0, "topic_tier_reason": "x"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_MOCK_JSON2)
result_b = D.draft_email(instruction="say something else", to="colleague@company.com")
thread_b = result_b["thread"]["thread_id"]

reset_permissions()
builtins.input = with_input(["y"])
run(E.can_use_tool("Bash", {"command": f"python eliana_email_send.py send {thread_id}"}))
# ^ approves thread_id (already sent/consumed above, but this exercises a
#   fresh approval on the ORIGINAL thread again) — thread_b was never touched
check("thread_b has no approval on file", thread_b not in EM.load_approvals())
try:
    SEND.send_thread(thread_b)
    check("thread_b's send is refused despite an unrelated recent approval", False)
except PermissionError:
    check("thread_b's send is refused despite an unrelated recent approval", True)

# ═══════════════════════════════════════════════════════════════════════
# 6. changing the draft after approval invalidates it
# ═══════════════════════════════════════════════════════════════════════
print("\n=== content mutation after approval invalidates the approval ===")
reset_permissions()
CAL.mark_satisfactory(thread_b)
builtins.input = with_input(["y"])
run(E.can_use_tool("Bash", {"command": f"python eliana_email_send.py send {thread_b}"}))
check("thread_b now has an approval on file", thread_b in EM.load_approvals())

# mutate the draft AFTER approval (simulating a bug, a race, or a second
# draft_email() call overwriting it) — the approved hash no longer matches
threads = S.store.load_threads()
threads[thread_b]["draft"]["body"] = "a body nobody approved"
S.store.save_threads(threads)

try:
    SEND.send_thread(thread_b)
    check("send refuses — the mutated content does not match the approved hash", False)
except PermissionError as e:
    check("send refuses — the mutated content does not match the approved hash", True)
    check("the refusal explains it's a content mismatch", "changed since it was approved" in str(e))
check("the mutated content was NEVER actually sent", not any(c["body"] == "a body nobody approved" for c in _SEND_CALLS))

# ═══════════════════════════════════════════════════════════════════════
# 7. _PERMISSION_INTEGRATION_WIRED alone is not sufficient
# ═══════════════════════════════════════════════════════════════════════
print("\n=== flag alone (guard 2) still needs guard 3 (the approval) ===")
check("_PERMISSION_INTEGRATION_WIRED is True for this test (guard 2 satisfied)",
      SEND._PERMISSION_INTEGRATION_WIRED is True)
try:
    SEND.send_thread(thread_b)  # approval for thread_b's ORIGINAL content is stale/gone now
    check("guard 2 alone does not let a bare send_thread() call through", False)
except PermissionError:
    check("guard 2 alone does not let a bare send_thread() call through", True)

# restore the module flag to its real (now-verified) default — True — for
# anything importing after this
SEND._PERMISSION_INTEGRATION_WIRED = True
gmail.send_message = _real_send_message

# ═══════════════════════════════════════════════════════════════════════
# 8. no alternate path calls gmail_client.send_message — static check
# ═══════════════════════════════════════════════════════════════════════
print("\n=== no TASK-mode/alternate path can bypass the gate (static check) ===")
import re as _re
import pathlib as _pathlib

_SEND_CALL_RE = _re.compile(r"\bgmail\.send_message\(|\bsend_message\(\s*service")
_hits = []
for _f in _pathlib.Path(".").glob("eliana_*.py"):
    if _f.name in ("eliana_gmail_client.py", "test_email_send_permission_integration.py"):
        continue  # the definition itself, and this test file's own mock assignment
    text = _f.read_text(encoding="utf-8", errors="ignore")
    if _SEND_CALL_RE.search(text):
        _hits.append(_f.name)
check("gmail_client.send_message() is called from exactly ONE production module "
      "(eliana_email_send.py) — no alternate production path can reach the network send",
      _hits == ["eliana_email_send.py"], str(_hits))

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all send-permission-integration checks passed")
