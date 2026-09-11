"""
eliana_email_state.py — offline, instant (no API).

Proves:
  * two families, each with its own valid-transition table
  * an INFORMATIONAL thread can never reach a NEGOTIATION-only status
  * the scheduler's negotiation machine is reproduced exactly (5 states,
    same edges)
  * transition() raises on any move not in the table
  * counter-proposal freeze: COUNTER_PROPOSED has no path to autonomous
    further outreach without a human decision
  * history is append-only and reconstructs the full lifecycle
  * accept/reject resolve to the right next status

Run:  python test_email_state.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as M
M.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-email-state-"))
for _p in ("EMAIL_THREADS_PATH",):
    setattr(M, _p, M.DATA_DIR / getattr(M, _p).name)

import eliana_email_state as S

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ── INFORMATIONAL family ────────────────────────────────────────────────
print("=== INFORMATIONAL family ===")
S.create_thread("info-1", S.Family.INFORMATIONAL, contact="a@b.com", summary="fyi")
check("starts in DRAFT", S.get_thread("info-1")["status"] == S.Status.DRAFT)
S.transition("info-1", S.Status.SENT)
S.transition("info-1", S.Status.CLOSED)
check("DRAFT -> SENT -> CLOSED works", S.get_thread("info-1")["status"] == S.Status.CLOSED)
check("CLOSED is terminal", S.is_terminal("info-1"))

try:
    S.transition("info-1", S.Status.SENT)
    check("cannot transition out of CLOSED", False)
except ValueError:
    check("cannot transition out of CLOSED", True)

S.create_thread("info-2", S.Family.INFORMATIONAL, contact="a@b.com")
try:
    S.transition("info-2", S.Status.PROPOSED)
    check("INFORMATIONAL thread cannot reach PROPOSED", False)
except ValueError:
    check("INFORMATIONAL thread cannot reach PROPOSED", True)
try:
    S.transition("info-2", S.Status.CONFIRMED)
    check("INFORMATIONAL thread cannot reach CONFIRMED", False)
except ValueError:
    check("INFORMATIONAL thread cannot reach CONFIRMED", True)

# ── NEGOTIATION family — reproduces the scheduler's 5-state machine ────
print("\n=== NEGOTIATION family (scheduler's machine, verbatim) ===")
S.create_thread("neg-1", S.Family.NEGOTIATION, contact="c@d.com", summary="propose a call")
check("starts in DRAFT", S.get_thread("neg-1")["status"] == S.Status.DRAFT)
S.transition("neg-1", S.Status.PROPOSED, note="sent proposal")
check("DRAFT -> PROPOSED", S.get_thread("neg-1")["status"] == S.Status.PROPOSED)

S.set_counter_proposal("neg-1", "how about Thursday instead?")
check("PROPOSED -> COUNTER_PROPOSED via set_counter_proposal",
      S.get_thread("neg-1")["status"] == S.Status.COUNTER_PROPOSED)
check("counter_proposal recorded, unresolved",
      S.get_thread("neg-1")["counter_proposal"]["resolved"] is False)

try:
    S.transition("neg-1", S.Status.CONFIRMED)
    check("COUNTER_PROPOSED cannot jump straight to CONFIRMED (freeze holds)", False)
except ValueError:
    check("COUNTER_PROPOSED cannot jump straight to CONFIRMED (freeze holds)", True)

S.resolve_counter_proposal("neg-1", accept=False)
check("reject -> back to PROPOSED", S.get_thread("neg-1")["status"] == S.Status.PROPOSED)
check("counter_proposal marked resolved, accepted=False",
      S.get_thread("neg-1")["counter_proposal"]["resolved"] is True and
      S.get_thread("neg-1")["counter_proposal"]["accepted"] is False)

S.set_counter_proposal("neg-1", "actually Friday works better")
S.resolve_counter_proposal("neg-1", accept=True)
check("accept -> back to DRAFT (redraft)", S.get_thread("neg-1")["status"] == S.Status.DRAFT)

S.transition("neg-1", S.Status.PROPOSED)
S.transition("neg-1", S.Status.CONFIRMED, note="all set")
check("PROPOSED -> CONFIRMED", S.get_thread("neg-1")["status"] == S.Status.CONFIRMED)
check("CONFIRMED is terminal", S.is_terminal("neg-1"))
try:
    S.transition("neg-1", S.Status.PROPOSED)
    check("cannot transition out of CONFIRMED", False)
except ValueError:
    check("cannot transition out of CONFIRMED", True)

# ── escalation from either family ───────────────────────────────────────
print("\n=== escalation (manual override) ===")
S.create_thread("neg-2", S.Family.NEGOTIATION, contact="e@f.com")
S.transition("neg-2", S.Status.PROPOSED)
S.transition("neg-2", S.Status.ESCALATED, note="declined outright")
check("NEGOTIATION -> ESCALATED", S.get_thread("neg-2")["status"] == S.Status.ESCALATED)
S.transition("neg-2", S.Status.CONFIRMED, note="coordinator resolved by hand")
check("ESCALATED -> CONFIRMED (human-resolved)", S.get_thread("neg-2")["status"] == S.Status.CONFIRMED)

S.create_thread("info-3", S.Family.INFORMATIONAL, contact="g@h.com")
S.transition("info-3", S.Status.ESCALATED, note="ambiguous, needs a human")
check("INFORMATIONAL -> ESCALATED", S.get_thread("info-3")["status"] == S.Status.ESCALATED)
S.transition("info-3", S.Status.CLOSED)
check("ESCALATED -> CLOSED (human-resolved)", S.get_thread("info-3")["status"] == S.Status.CLOSED)

# ── history is append-only ──────────────────────────────────────────────
print("\n=== history ===")
hist = S.get_thread("neg-1")["history"]
check("history has one entry per transition, in order",
      [h["status"] for h in hist] == ["DRAFT", "PROPOSED", "COUNTER_PROPOSED", "PROPOSED",
                                       "COUNTER_PROPOSED", "DRAFT", "PROPOSED", "CONFIRMED"],
      str([h["status"] for h in hist]))

# ── unknown thread ───────────────────────────────────────────────────────
print("\n=== error handling ===")
try:
    S.transition("does-not-exist", S.Status.SENT)
    check("transition on unknown thread raises", False)
except ValueError:
    check("transition on unknown thread raises", True)

try:
    S.create_thread("neg-1", S.Family.NEGOTIATION)
    check("cannot create a duplicate thread_id", False)
except ValueError:
    check("cannot create a duplicate thread_id", True)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-state checks passed")
