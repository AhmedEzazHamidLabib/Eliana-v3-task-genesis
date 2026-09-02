"""
Regression: a live Hume voice session crashed mid-interruption with

    TypeError: TurnTrace.mark() got multiple values for argument 'label'

from executor.note_hume_interruption(): the AEC verdict dict carries its own
`label` key, which collided with TurnTrace.mark()'s positional `label` param
when the verdict metadata was spread into the trace call.

This test drives that exact path and asserts:
  - no exception escapes note_hume_interruption()
  - the AEC diagnostic classification is still recorded on the trace
  - interrupt / turn processing continues (verdict is honored / dropped as before)
  - a trace object that ITSELF raises cannot kill note_hume_interruption()

No API, no server, no audio device. Run:  python test_aec_trace_crash.py
"""
import sys

import executor
import eliana_trace

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def fresh_turn(state, text="tell me about jupiter"):
    t = executor.TurnContext(text, source="voice")
    t.route = "CONVERSATIONAL"
    t.response_buffer = ["Jupiter is big. "]
    t.trace = eliana_trace.begin("voice", text)
    state.turn_ledger.append(t)
    state.active_turn = t
    return t


def marks(turn, label):
    return [e for e in (turn.trace.events if turn.trace else []) if e["label"] == label]


# ── 1. THE crash: verdict dict contains `label` (exact live-log shape) ──
print("=== verdict metadata collision (label) ===")
st = executor.ElianaState()
t = fresh_turn(st)
# from the crash log: ref_active=True apm_voice=False echo_score=0.0 removed_db=0.9 -> UNCLEAR
executor._aec_echo_verdict = lambda: {
    "label": "UNCLEAR", "echo_score": 0.0, "ref_active": True,
    "apm_voice": False, "removed_db": 0.9, "voice_frac": 0.0, "resid_rms": 300.0,
}
raised = None
try:
    out = executor.note_hume_interruption(st)
except BaseException as e:  # the bug raised TypeError here
    raised = e
check("note_hume_interruption() does not raise on a verdict containing 'label'",
      raised is None, repr(raised))
check("classification still recorded on the trace (aec.interruption_class)",
      len(marks(t, "aec.interruption_class")) == 1)
cls = marks(t, "aec.interruption_class")
check("the verdict's label survived (namespaced, not dropped)",
      bool(cls) and any("UNCLEAR" in str(v) for v in cls[0]["meta"].values()), str(cls))
check("UNCLEAR verdict is HONORED -> turn flagged interrupted, processing continues",
      t.interrupted is True and t.status == "interrupted")
check("note_hume_interruption returned the active turn", out is t)

# ── 2. LIKELY_ECHO drop path also carries `label` and must not crash ──
print("\n=== LIKELY_ECHO drop path ===")
st = executor.ElianaState()
t = fresh_turn(st)
executor._aec_echo_verdict = lambda: {
    "label": "LIKELY_ECHO", "echo_score": 0.95, "ref_active": True,
    "apm_voice": False, "removed_db": 22.0,
}
raised = None
try:
    executor.note_hume_interruption(st)
except BaseException as e:
    raised = e
check("LIKELY_ECHO path does not raise", raised is None, repr(raised))
check("LIKELY_ECHO high-score interruption dropped (turn NOT flagged)",
      t.interrupted is False and t.status == "in_flight")
check("drop was still traced", len(marks(t, "aec.interruption_dropped_as_echo")) == 1)

# ── 3. NEAR_FIELD (genuine double-talk) still honored, no crash ──
print("\n=== NEAR_FIELD genuine barge-in ===")
st = executor.ElianaState()
t = fresh_turn(st)
executor._aec_echo_verdict = lambda: {
    "label": "NEAR_FIELD", "echo_score": 0.0, "ref_active": True,
    "apm_voice": True, "removed_db": 3.0,
}
executor.note_hume_interruption(st)
check("NEAR_FIELD interruption honored (double-talk preserved)", t.interrupted is True)

# ── 4. a trace object that ITSELF raises cannot kill the interrupt handler ──
print("\n=== trace recording failure is non-fatal ===")


class ExplodingTrace:
    turn_id = "boom"
    events = []

    def mark(self, *a, **k):
        raise RuntimeError("simulated trace backend failure")

    def first_t(self, *a, **k):
        return None


st = executor.ElianaState()
t = executor.TurnContext("keep going", source="voice")
t.route = "CONVERSATIONAL"
t.trace = ExplodingTrace()
st.turn_ledger.append(t)
st.active_turn = t
executor._aec_echo_verdict = lambda: {
    "label": "UNCLEAR", "echo_score": 0.0, "ref_active": True, "apm_voice": False,
}
raised = None
try:
    executor.note_hume_interruption(st)
except BaseException as e:
    raised = e
check("note_hume_interruption() survives a trace that raises on every mark()",
      raised is None, repr(raised))
check("interrupt bookkeeping still applied despite the trace failure",
      t.interrupted is True)

# ── 5. _safe_mark directly: a literal `label` kwarg collision ──
print("\n=== _safe_mark hardening ===")
tr = eliana_trace.begin("typed", "x")
raised = None
try:
    executor._safe_mark(tr, "some.event", **{"label": "collides", "echo_score": 0.1})
except BaseException as e:
    raised = e
check("_safe_mark swallows a colliding 'label' meta key", raised is None, repr(raised))
check("_safe_mark still recorded the event (namespaced)",
      any(e["label"] == "some.event" for e in tr.events))
executor._safe_mark(None, "noop")  # None trace -> no-op, no raise
check("_safe_mark(None, ...) is a safe no-op", True)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
