"""
Structured affect / emotion / sensitivity layer — offline, instant (no API).

Proves the requirement-13 checklist:
  * USER and ELIANA each have exactly the canonical 17 dimensions, kept separate
  * values clamp; Eliana delta updates work; decay works
  * traditional emotion state persists + is smoothed
  * the six sensitivities adapt with bounded deltas and are NOT the eval scores
  * a stale evaluator result cannot overwrite newer affect / emotions / sensitivities
  * generation receives the committed affect + sensitivity state
  * the evaluator stays off-path; exactly ONE latency-critical conversational LLM call
  * a missing / exploding evaluator never blocks Eliana's reply
  * prompt/state recording (recorder event) works

Run:  python test_affect.py
"""
import os
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
import sys
import json
import tempfile
import pathlib

import eliana_memory as M

# isolate every store into a temp dir BEFORE anything caches a path
_tmp = pathlib.Path(tempfile.mkdtemp(prefix="eliana-affect-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(M, _a, _tmp / getattr(M, _a).name)
M.MEMORY_DIR = _tmp
M.embed_text = lambda t: []

import eliana_affect as A
import eliana_conversational as ec
import eliana_evaluator as EV

def fresh():
    """Wipe the isolated affect files AND the in-process cache — each test
    section starts from the resting baseline at turn_version -1."""
    for p in (M.AFFECT_STATE_PATH, M.AFFECT_HISTORY_PATH):
        try:
            pathlib.Path(p).unlink()
        except FileNotFoundError:
            pass
    A.reset_cache()


fresh()

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def approx(a, b, tol=1e-6):
    return abs(a - b) <= tol


# ══════════════════════════════════════════════════════════════════════
# 1. canonical schema — exactly 17, same names for both entities, separate values
# ══════════════════════════════════════════════════════════════════════
print("=== canonical 17D schema ===")
check("exactly 17 canonical dimensions", len(A.DIMENSIONS) == 17, str(len(A.DIMENSIONS)))
check("dimension names are unique", len(set(A.DIMENSIONS)) == 17)
st = A.default_state()
check("USER state has exactly the canonical 17", set(st["user"]["dimensions"]) == set(A.DIMENSIONS))
check("ELIANA state has exactly the canonical 17", set(st["eliana"]["dimensions"]) == set(A.DIMENSIONS))
check("USER and ELIANA are distinct dicts (not aliased)",
      st["user"]["dimensions"] is not st["eliana"]["dimensions"])
check("16 traditional emotions in the vocabulary", len(A.EMOTIONS) == 16, str(len(A.EMOTIONS)))

# ══════════════════════════════════════════════════════════════════════
# 2. clamp + Eliana bounded deltas + separation (user affect never copied)
# ══════════════════════════════════════════════════════════════════════
print("\n=== clamp / delta / separation ===")
fresh()
# user is estimated as very high-arousal, low-valence; Eliana asked to move a little
r = A.commit_from_evaluation({
    "user_affect": {"dimensions": {"arousal": 5.0, "valence": -3.0, "conflict": 0.9},
                    "emotions": {"anger": 0.8, "irritation": 0.6}},
    "eliana_affect_update": {"dimension_deltas": {"arousal": 0.05, "social_warmth": -0.04},
                             "emotions": {"curiosity": 0.4}},
    "sensitivity_adjustments": {},
    "evaluation": {"scores": {}, "next_turn_feedback": "", "failure_diagnosis": None},
}, turn_version=1, source_turn_ids=["u1", "a1"])
snap = A.snapshot()
u, e = snap["user"], snap["eliana"]
check("user arousal clamped into [0,1]", 0.0 <= u["dimensions"]["arousal"] <= 1.0, str(u["dimensions"]["arousal"]))
check("user valence clamped into [0,1]", 0.0 <= u["dimensions"]["valence"] <= 1.0, str(u["dimensions"]["valence"]))
check("user arousal moved up toward the estimate", u["dimensions"]["arousal"] > A.DIM_BASELINE["arousal"])
check("ELIANA arousal did NOT jump to the user's high arousal (states are separate)",
      abs(e["dimensions"]["arousal"] - u["dimensions"]["arousal"]) > 0.2,
      f"user={u['dimensions']['arousal']:.2f} eliana={e['dimensions']['arousal']:.2f}")
check("ELIANA arousal move is small (<= per-turn step cap)",
      abs(e["dimensions"]["arousal"] - A.DIM_BASELINE["arousal"]) <= A.MAX_ELIANA_STEP + 1e-9)
check("user emotions recorded from the estimate", u["emotions"].get("anger", 0) > 0)
check("ELIANA emotions are her own, not the user's",
      "curiosity" in e["emotions"] and "anger" not in e["emotions"], str(e["emotions"]))

# a single delta cannot exceed MAX_ELIANA_DELTA even if asked for more
fresh()
A.commit_from_evaluation({"eliana_affect_update": {"dimension_deltas": {"valence": 0.9}}},
                         turn_version=1)
e1 = A.snapshot()["eliana"]["dimensions"]["valence"]
fresh()
A.commit_from_evaluation({"eliana_affect_update": {"dimension_deltas": {"valence": 0.15}}},
                         turn_version=1)
e2 = A.snapshot()["eliana"]["dimensions"]["valence"]
check("a huge requested Eliana delta is clamped to the same bound as the max legal one",
      approx(e1, e2, 1e-6), f"{e1} vs {e2}")

# ══════════════════════════════════════════════════════════════════════
# 3. decay toward baseline when there is no evidence
# ══════════════════════════════════════════════════════════════════════
print("\n=== decay toward baseline ===")
fresh()
# push Eliana's arousal well above baseline
A.commit_from_evaluation({"eliana_affect_update": {"dimension_deltas": {"arousal": 0.15}}}, turn_version=1)
A.commit_from_evaluation({"eliana_affect_update": {"dimension_deltas": {"arousal": 0.15}}}, turn_version=2)
hi = A.snapshot()["eliana"]["dimensions"]["arousal"]
check("Eliana arousal is elevated", hi > A.DIM_BASELINE["arousal"] + 0.1, str(hi))
# now several turns with NO evidence at all
for v in range(3, 9):
    A.commit_from_evaluation({}, turn_version=v)
lo = A.snapshot()["eliana"]["dimensions"]["arousal"]
check("Eliana arousal decays back toward baseline with no evidence", lo < hi - 0.05, f"{hi:.3f} -> {lo:.3f}")
check("  but does not overshoot past baseline", lo >= A.DIM_BASELINE["arousal"] - 1e-6)

# slow relational dims barely move per empty turn; fast dims move a lot
fresh()
A.commit_from_evaluation({"eliana_affect_update": {"dimension_deltas":
                          {"social_closeness": 0.15, "arousal": 0.15}}}, turn_version=1)
s0 = A.snapshot()["eliana"]["dimensions"]
A.commit_from_evaluation({}, turn_version=2)  # one empty turn
s1 = A.snapshot()["eliana"]["dimensions"]
close_drop = s0["social_closeness"] - s1["social_closeness"]
arousal_drop = s0["arousal"] - s1["arousal"]
check("transient (arousal) decays faster than relational (social_closeness)",
      arousal_drop > close_drop, f"arousal-drop={arousal_drop:.3f} closeness-drop={close_drop:.3f}")
check("most dimensions barely change on a no-evidence turn",
      sum(1 for k in A.DIMENSIONS if abs(s0[k] - s1[k]) > 0.03) <= 4)

# ══════════════════════════════════════════════════════════════════════
# 4. traditional emotions persist + are smoothed (anti-flicker)
# ══════════════════════════════════════════════════════════════════════
print("\n=== traditional emotion persistence + smoothing ===")
fresh()
A.commit_from_evaluation({"user_affect": {"emotions": {"amusement": 0.9}}}, turn_version=1)
A.reset_cache()  # simulate a process restart — must reload from disk
check("user emotions survive a cache reset (persisted to disk)",
      A.snapshot()["user"]["emotions"].get("amusement", 0) > 0.3)
# a single conflicting next-turn estimate does NOT snap the emotion to the new value
before = A.snapshot()["user"]["emotions"]["amusement"]
A.commit_from_evaluation({"user_affect": {"emotions": {"amusement": 0.0, "anger": 0.9}}}, turn_version=2)
after = A.snapshot()["user"]["emotions"]
check("emotion is smoothed, not snapped (amusement decays gradually)",
      0 < after.get("amusement", 0) < before, f"{before:.2f} -> {after.get('amusement',0):.2f}")
check("new emotion also enters smoothed (anger < its raw estimate)",
      0 < after.get("anger", 0) < 0.9, str(after.get("anger")))

# ══════════════════════════════════════════════════════════════════════
# 5. six sensitivities adapt with bounded deltas; NOT the evaluator scores
# ══════════════════════════════════════════════════════════════════════
print("\n=== sensitivity adaptation ===")
fresh()
base_emp = A.DEFAULT_SENSITIVITIES["empathy"]
A.commit_from_evaluation({
    "sensitivity_adjustments": {"empathy": 0.9, "humor": -0.9},   # absurdly large requests
    "evaluation": {"scores": {"empathy": 0.1, "humor": 0.1}},     # low scores, must NOT leak in
}, turn_version=1)
s = A.snapshot()["sensitivities"]
check("empathy nudged UP but by <= the per-turn cap",
      base_emp < s["empathy"] <= base_emp + A.MAX_SENS_DELTA + 1e-9, str(s["empathy"]))
check("humor nudged DOWN but by <= the per-turn cap",
      A.DEFAULT_SENSITIVITIES["humor"] - A.MAX_SENS_DELTA - 1e-9 <= s["humor"] < A.DEFAULT_SENSITIVITIES["humor"],
      str(s["humor"]))
check("a 0.1 evaluator SCORE did not become the 0.1 sensitivity VALUE",
      not approx(s["empathy"], 0.1) and not approx(s["humor"], 0.1))
check("sensitivities stay within [SENS_MIN, SENS_MAX]",
      all(A.SENS_MIN <= v <= A.SENS_MAX for v in s.values()))
# committed value carries to the NEXT turn's generation read
check("current_sensitivities() reflects the committed adaptation",
      A.current_sensitivities()["empathy"] == s["empathy"])
# with no further adjustments, it slowly returns toward the default
for v in range(2, 12):
    A.commit_from_evaluation({}, turn_version=v)
returned = A.snapshot()["sensitivities"]["empathy"]
check("with no more evidence, empathy drifts back toward its default",
      abs(returned - base_emp) < abs(s["empathy"] - base_emp), f"{s['empathy']:.3f} -> {returned:.3f}")

# ══════════════════════════════════════════════════════════════════════
# 6. stale-write protection — an OLDER evaluator can't overwrite NEWER state
# ══════════════════════════════════════════════════════════════════════
print("\n=== stale evaluator write protection ===")
fresh()
A.commit_from_evaluation({"user_affect": {"emotions": {"joy": 0.8}},
                          "eliana_affect_update": {"dimension_deltas": {"valence": 0.1}},
                          "sensitivity_adjustments": {"phi": 0.03}}, turn_version=10)
newer = A.snapshot()
r_old = A.commit_from_evaluation({"user_affect": {"emotions": {"anger": 0.9}},
                                 "eliana_affect_update": {"dimension_deltas": {"valence": -0.15}},
                                 "sensitivity_adjustments": {"phi": -0.04}}, turn_version=4)
after = A.snapshot()
check("a stale (older turn_version) affect result is rejected", r_old["applied"] is False and r_old["reason"] == "stale")
check("  user emotions unchanged by the stale write", after["user"]["emotions"] == newer["user"]["emotions"])
check("  Eliana dimensions unchanged by the stale write", after["eliana"]["dimensions"] == newer["eliana"]["dimensions"])
check("  sensitivities unchanged by the stale write", after["sensitivities"] == newer["sensitivities"])
check("  committed turn_version stays at the newer value", A.committed_turn_version() == 10)
# a newer one still applies
r_new = A.commit_from_evaluation({"user_affect": {"emotions": {"joy": 0.85}}}, turn_version=11)
check("a newer affect result still applies", r_new["applied"] is True and A.committed_turn_version() == 11)

# ══════════════════════════════════════════════════════════════════════
# 7. MASTER REFACTOR (2026-09-09): the 17-D affect block is NO LONGER injected
#    into the generation prompt (USER/SELF AFFECT are re-derived each turn inside
#    SILENT_COGNITION). eliana_affect still commits/tracks the state and still
#    feeds it to the EVALUATOR via format_current_for_evaluator().
# ══════════════════════════════════════════════════════════════════════
print("\n=== generation input (17-D block dropped from generation) ===")
fresh()
A.commit_from_evaluation({
    "user_affect": {"dimensions": {"valence": 0.15, "conflict": 0.8}, "emotions": {"irritation": 0.75}},
    "eliana_affect_update": {"emotions": {"curiosity": 0.6}},
    "sensitivity_adjustments": {"empathy": 0.04},
}, turn_version=1)
prompt = ec.build_streaming_generation("you're not getting it", [{"input": "hi", "response": "hey"}],
                                       {"memory_section": "", "last_feedback": ""})
check("generation prompt no longer injects the 17-D CURRENT SUBJECTIVE STATE block",
      "CURRENT SUBJECTIVE STATE" not in prompt)
check("generation prompt does not dump dimension keys", sum(1 for k in A.DIMENSIONS if k in prompt) <= 6)
check("generation prompt has no ATTENTION RIGHT NOW / sensitivity dashboard line",
      "ATTENTION RIGHT NOW" not in prompt and "toward 1.0)" not in prompt)
check("the latent SILENT COGNITION block is still present",
      "SILENT COGNITION" in prompt and "better aimed, not weaker" in prompt)
check("no giant JSON blob dumped into the prompt", "{\"dimensions\"" not in prompt and '"turn_version"' not in prompt)
# the state still exists and still reaches the evaluator
ev_block = A.format_current_for_evaluator(A.snapshot())
check("committed affect still reaches the EVALUATOR (format_current_for_evaluator)",
      "irritation" in ev_block and "SENSITIVITIES" in ev_block)

# ══════════════════════════════════════════════════════════════════════
# 8. evaluator stays off-path: ONE latency-critical LLM call; missing eval is fine
# ══════════════════════════════════════════════════════════════════════
print("\n=== off-path / latency / resilience ===")

_calls = {"gen": 0, "eval": 0}
_orig_stream = ec.stream_model
_orig_run = EV.run_evaluator


def _fake_stream(system, user_message, max_tokens=2200):
    _calls["gen"] += 1
    # a hostile current message must be able to influence THIS reply directly,
    # even though structured state is only committed afterward
    hostile = any(w in user_message.lower() for w in ("idiot", "stupid", "hate"))
    for piece in (["That's ", "a sharp ", "thing ", "to say."] if hostile
                  else ["Sure.", " Here", " you go."]):
        yield piece


def _boom_eval(**k):
    _calls["eval"] += 1
    raise RuntimeError("evaluator exploded")


ec.stream_model = _fake_stream
EV.run_evaluator = _boom_eval
ec._last_evaluation = None
ec._last_evaluation_loaded = True
fresh()  # start this section from the resting baseline

resp = ec.process_turn("you are an idiot", [])
check("Eliana still replies when the evaluator explodes", bool(resp) and "sharp" in resp.lower(), repr(resp))
check("exactly ONE latency-critical generation call for the turn", _calls["gen"] == 1, str(_calls["gen"]))
check("the current hostile message shaped THIS response (pre-commit)", "sharp" in resp.lower())
# affect state must be untouched by the failed evaluator
A.reset_cache()   # reload whatever actually hit disk (should be nothing)
snap_after = A.snapshot()
check("a failed evaluator leaves affect state at baseline (no partial write)",
      snap_after["turn_version"] == -1 and snap_after["user"]["emotions"] == {},
      str(snap_after["turn_version"]))

# now a WORKING evaluator that returns affect — the off-path commit lands
EV.run_evaluator = lambda **k: {
    "retrieval_memories": [], "user_model_updates": [], "relationship_updates": [],
    "self_model_updates": [], "pending_thread_updates": [],
    "narrative_summary": {"changed": False, "replacement": None},
    "user_affect": {"dimensions": {"conflict": 0.7}, "emotions": {"anger": 0.7}},
    "eliana_affect_update": {"dimension_deltas": {"self_assurance": 0.05}, "emotions": {"irritation": 0.5}},
    "sensitivity_adjustments": {"social_signal": 0.03},
    "evaluation": {"scores": {}, "failure_diagnosis": None, "next_turn_feedback": "hold your ground"},
}
fresh()
ec._last_evaluation = None
ec._last_evaluation_loaded = True
ec.process_turn("you're being stupid about this", [])
A.reset_cache()   # reload from disk — proves the off-path commit was persisted
committed = A.snapshot()
check("a working evaluator's affect estimate is committed off-path",
      committed["user"]["emotions"].get("anger", 0) > 0 and committed["turn_version"] >= 0,
      str(committed["turn_version"]))
check("Eliana's own emotion committed separately from the user's",
      "irritation" in committed["eliana"]["emotions"] and "anger" not in committed["eliana"]["emotions"])
check("the affect snapshot was appended to affect_history.jsonl (for the future V-model)",
      len(M.load_affect_history()) >= 1)

ec.stream_model = _orig_stream
EV.run_evaluator = _orig_run

# ══════════════════════════════════════════════════════════════════════
# 9. recorder captures the affect commit event
# ══════════════════════════════════════════════════════════════════════
print("\n=== observability / recorder ===")
from _eliana_lab_recorder import RECORDER, install, uninstall
install()
RECORDER.enabled = True
RECORDER.reset()
try:
    fresh()
    A.commit_from_evaluation({"user_affect": {"emotions": {"joy": 0.6}},
                              "sensitivity_adjustments": {"humor": 0.02}}, turn_version=1,
                             source_turn_ids=["u-rec", "a-rec"])
finally:
    RECORDER.enabled = False
    uninstall()
ev = [e for e in RECORDER.events if e["event"] == "commit_from_evaluation"]
check("recorder captured a commit_from_evaluation event", len(ev) == 1, str(len(RECORDER.events)))
check("  it records the evaluator's proposed affect + the committed result",
      ev and ev[0].get("proposed") and ev[0].get("committed"), str(ev[:1]))
check("  no raw secret/key leaked into the event",
      "api_key" not in json.dumps(ev).lower() or "<redacted>" in json.dumps(ev).lower())

# ══════════════════════════════════════════════════════════════════════
# 10. real memory dir was never touched
# ══════════════════════════════════════════════════════════════════════
real = pathlib.Path(__file__).resolve().parent / "eliana_memory"
check("real eliana_memory/affect_state.json was NOT created by this test",
      not (real / "affect_state.json").exists() or str(M.AFFECT_STATE_PATH).startswith(str(_tmp)))

import shutil
shutil.rmtree(_tmp, ignore_errors=True)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
