"""
eliana_email_reply_watch.py's apply_reply() — offline, instant, no API
(classify_reply's LLM call is exercised via a mock in a separate check).

Proves:
  * INFORMATIONAL: ACKNOWLEDGED -> CLOSED; NEEDS_RESPONSE / NO_RESPONSE
    never loop the same thread (no transition)
  * NEGOTIATION: CONFIRMED -> CONFIRMED
  * NEGOTIATION: COUNTER_PROPOSED from an AUTHORIZED contact -> the freeze
    (COUNTER_PROPOSED state, via set_counter_proposal)
  * NEGOTIATION: COUNTER_PROPOSED from an UNAUTHORIZED contact is NOT
    honored — escalates instead, preserving what they actually asked for
    (generalizes Scheduler's can_counter_propose enforcement exactly)
  * NEGOTIATION: DECLINED -> ESCALATED
  * a classify_reply() call failure falls back conservatively, never silently

Run:  python test_email_reply_watch.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-reply-watch-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_email_state as S
import eliana_contact_policy as C
import eliana_email_llm as llm
import eliana_email_reply_watch as RW

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


C.upsert_contact("authorized@x.com", relationship="colleague", can_redirect_outcome=True)
C.upsert_contact("unauthorized@x.com", relationship="colleague", can_redirect_outcome=False)

# ── INFORMATIONAL ─────────────────────────────────────────────────────
print("=== INFORMATIONAL replies ===")
S.create_thread("info-1", S.Family.INFORMATIONAL, contact="authorized@x.com")
S.transition("info-1", S.Status.SENT)
RW.apply_reply("info-1", {"classification": "ACKNOWLEDGED"})
check("ACKNOWLEDGED -> CLOSED", S.get_thread("info-1")["status"] == S.Status.CLOSED)

S.create_thread("info-2", S.Family.INFORMATIONAL, contact="authorized@x.com")
S.transition("info-2", S.Status.SENT)
RW.apply_reply("info-2", {"classification": "NEEDS_RESPONSE"})
check("NEEDS_RESPONSE does NOT loop the same thread (stays SENT)",
      S.get_thread("info-2")["status"] == S.Status.SENT)

S.create_thread("info-3", S.Family.INFORMATIONAL, contact="authorized@x.com")
S.transition("info-3", S.Status.SENT)
RW.apply_reply("info-3", {"classification": "NO_RESPONSE"})
check("NO_RESPONSE is a no-op", S.get_thread("info-3")["status"] == S.Status.SENT)

# ── NEGOTIATION: confirmed ────────────────────────────────────────────
print("\n=== NEGOTIATION: CONFIRMED ===")
S.create_thread("neg-1", S.Family.NEGOTIATION, contact="authorized@x.com")
S.transition("neg-1", S.Status.PROPOSED)
RW.apply_reply("neg-1", {"classification": "CONFIRMED", "summary": "sounds good"})
check("CONFIRMED -> CONFIRMED", S.get_thread("neg-1")["status"] == S.Status.CONFIRMED)

# ── NEGOTIATION: counter-proposal, authorized ─────────────────────────
print("\n=== NEGOTIATION: COUNTER_PROPOSED, authorized contact ===")
S.create_thread("neg-2", S.Family.NEGOTIATION, contact="authorized@x.com")
S.transition("neg-2", S.Status.PROPOSED)
RW.apply_reply("neg-2", {"classification": "COUNTER_PROPOSED", "counter_text": "how about Friday"})
check("authorized counter -> COUNTER_PROPOSED (the freeze)",
      S.get_thread("neg-2")["status"] == S.Status.COUNTER_PROPOSED)
check("the counter text is preserved", "Friday" in S.get_thread("neg-2")["counter_proposal"]["text"])

# ── NEGOTIATION: counter-proposal, UNAUTHORIZED — not honored ────────
print("\n=== NEGOTIATION: COUNTER_PROPOSED, UNAUTHORIZED contact (generalizes can_counter_propose) ===")
S.create_thread("neg-3", S.Family.NEGOTIATION, contact="unauthorized@x.com")
S.transition("neg-3", S.Status.PROPOSED)
RW.apply_reply("neg-3", {"classification": "COUNTER_PROPOSED", "counter_text": "let's do Tuesday instead"})
check("unauthorized counter is NOT honored as a negotiation move -> ESCALATED, not COUNTER_PROPOSED",
      S.get_thread("neg-3")["status"] == S.Status.ESCALATED)
check("what they actually asked for is preserved in the escalation note",
      "Tuesday" in S.get_thread("neg-3")["history"][-1]["note"])

# ── NEGOTIATION: declined ─────────────────────────────────────────────
print("\n=== NEGOTIATION: DECLINED ===")
S.create_thread("neg-4", S.Family.NEGOTIATION, contact="authorized@x.com")
S.transition("neg-4", S.Status.PROPOSED)
RW.apply_reply("neg-4", {"classification": "DECLINED", "summary": "can't make it, no alternative offered"})
check("DECLINED -> ESCALATED", S.get_thread("neg-4")["status"] == S.Status.ESCALATED)

# ── classify_reply call-failure fallback ──────────────────────────────
print("\n=== classify_reply: conservative fallback on failure ===")


def _boom(*a, **k):
    raise RuntimeError("model down")


llm.call_model = _boom
r1 = RW.classify_reply("original", "reply text", "INFORMATIONAL", False)
check("INFORMATIONAL failure falls back to NEEDS_RESPONSE (never silently ACKNOWLEDGED)",
      r1["classification"] == "NEEDS_RESPONSE")
r2 = RW.classify_reply("original", "reply text", "NEGOTIATION", False)
check("NEGOTIATION failure falls back to DECLINED (never silently CONFIRMED)",
      r2["classification"] == "DECLINED")

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all reply-watch checks passed")
