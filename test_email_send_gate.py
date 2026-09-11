"""
eliana_email_send.py — the send gate, offline (no real Gmail/API calls).

UPDATED 2026-09-11 (second pass): both `eliana_gmail_client.SCOPES` (gmail.
send authorized) and `_PERMISSION_INTEGRATION_WIRED` (flipped True after the
full chain was verified end to end — see test_email_send_permission_
integration.py) now reflect the REAL, current production state. This file
was rewritten again, not patched, so it keeps testing real current
behavior rather than a stale "nothing is wired yet" snapshot. Full chain
coverage lives in test_email_send_permission_integration.py; this file
stays focused on send_thread()'s own guard logic in isolation, including
proving guard 2 still works as a real, independent check (by flipping it
off temporarily) even though it's on by default now.

Proves:
  * _PERMISSION_INTEGRATION_WIRED reflects the real wired-and-verified
    state (True) — but guard 3 (content-hash approval) STILL blocks with
    zero recorded approvals, even with guard 2 satisfied. This is the
    real, current default behavior: capability is wired, authority per
    send is still required.
  * guard 2 is a real, independent check — temporarily flipping it False
    blocks send_thread() regardless of guard 3
  * record_review_outcome() works right now, independent of all guards
  * an edited draft is recorded with provenance

Run:  python test_email_send_gate.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-email-send-"))
for _p in ("EMAIL_THREADS_PATH", "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH",
          "CONTACT_POLICY_PATH", "EMAIL_APPROVALS_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_email_state as S
import eliana_email_risk as R
import eliana_email_send as SEND
import eliana_gmail_client as gmail

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


S.create_thread("t-1", S.Family.INFORMATIONAL, contact="a@b.com",
                draft={"to": "a@b.com", "subject": "hi", "body": "hello"})

print("=== scope guard reflects the real, authorized state ===")
check("gmail.send IS in SCOPES (explicit user authorization, 2026-09-11)",
      gmail._has_send_scope() is True)

print("\n=== _PERMISSION_INTEGRATION_WIRED reflects the real, verified state (True) ===")
check("_PERMISSION_INTEGRATION_WIRED is True (wired + verified end to end)",
      SEND._PERMISSION_INTEGRATION_WIRED is True)

print("\n=== guard 3 (content-hash approval) still blocks with no approval on file ===")
try:
    SEND.send_thread("t-1")
    check("send_thread refuses with zero recorded approvals, even though guards 1+2 both pass", False)
except PermissionError as e:
    check("send_thread refuses with zero recorded approvals, even though guards 1+2 both pass", True)
    check("the refusal names the APPROVAL guard specifically (not guard 1 or 2)",
          "no recorded approval" in str(e), str(e))

print("\n=== guard 2 is a real, independent check (proven by temporarily disabling it) ===")
SEND._PERMISSION_INTEGRATION_WIRED = False
try:
    SEND.send_thread("t-1")
    check("with guard 2 forced off, send_thread refuses on THAT guard first", False)
except PermissionError as e:
    check("with guard 2 forced off, send_thread refuses on THAT guard first", True)
    check("this refusal names the permission-integration guard, not the approval guard",
          "permission-system" in str(e), str(e))
finally:
    SEND._PERMISSION_INTEGRATION_WIRED = True  # restore the real, current state

print("\n=== record_review_outcome works right now, independent of all send guards ===")
result = R.assign_gate("t-1", "acknowledgment", 0, {"trust_tier": "established", "sensitivity_flags": []})
check("classification logged", result["shadow"] is True)
SEND.record_review_outcome("t-1", "approved_unmodified")
check("outcome fed into the risk track record", R.graduation_streak("acknowledgment") == 1)

print("\n=== an edited draft is recorded with provenance ===")
SEND.record_review_outcome("t-1", "edited", edited_body="a rewritten body")
check("thread's draft body updated to the edited version", S.get_thread("t-1")["draft"]["body"] == "a rewritten body")
check("human_edited flag set for provenance", S.get_thread("t-1")["draft"]["human_edited"] is True)
check("the edit resets the graduation streak (an edit is not approved_unmodified)",
      R.graduation_streak("acknowledgment") == 0)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-send-gate checks passed")
