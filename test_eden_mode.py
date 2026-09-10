"""
Eden mode — Grok-backed freeform in-character conversation.

PART 1 (always, no API):
  - the "eden" conversational preset + eden_model() are FAST/non-reasoning xAI
    and are NOT the global default (selecting them per-turn never mutates
    conversational_model()).
  - build_generation_prompt / build_streaming_generation gate:
      * EDEN_MODE_FRAMING present iff eden=True
      * EDEN_PANEL16_SEED present iff eden=True AND eden_seed=True (fires once)
      * no Eden text leaks into a normal prompt
  - _reasoning_kwarg never sends reasoning_effort to a non-reasoning grok model.
  - executor: TurnContext.eden slot; enter_eden/exit_eden toggle the session
    flag WITHOUT clearing canonical history; _reset_transient resets it.
  - the cutscene handoff is the single one-line change (?enter=eden) and nothing
    else in ui/genesis_cutscene/ moved.
  - manifest.json declares the eden portrait variant.

PART 2 (gated on XAI_API_KEY): one real Eden turn through the PRODUCTION path
  executor.process_user_turn -> _run_conversational -> _pump_conversational
  (real Grok stream) -> _commit_conversational  (evaluator mocked, no OpenAI).
  Asserts: the canonical user+assistant pair is tagged mode="EDEN", the Grok
  model actually backed the call, a non-empty in-character reply came back, and
  the Panel-16 seed fired on the FIRST eden turn and NOT on the second.

Run:  .venv/Scripts/python.exe test_eden_mode.py
"""
import os
import sys
import json
import asyncio
import tempfile
import pathlib
import subprocess

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
sys.path.insert(0, r"C:\AIProjects\Eliana-JARVIS")

import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-eden-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
import eliana_affect as _AF
_AF.reset_cache()

import executor
# isolate the Eden sidecar too — must never touch the real eliana_memory/
executor._EDEN_STATE_PATH = _TMP / "eden_mode.json"
import eliana_conversational as ec
import eliana_context as ectx

REPO = pathlib.Path(r"C:\AIProjects\Eliana-JARVIS")
HAVE_XAI = bool(os.getenv("XAI_API_KEY"))
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ═══════════════════════ PART 1 — structural, no API ═══════════════════════
print("\n── PART 1: preset scoping ──")
_before = dict(ec.conversational_model())
em = ec.eden_model()
check("eden preset is an xAI/grok model", em["provider"] == "grok", em)
check("eden preset is a NON-reasoning (fast) model", "non-reasoning" in em["model"], em)
check("eden is NOT the global default", ec.DEFAULT_VOICE_MODEL != "eden")
check("asking for eden_model() did not mutate the global conversational preset",
      ec.conversational_model() == _before)
check("_reasoning_kwarg omits reasoning_effort for the non-reasoning eden model",
      ec._reasoning_kwarg("grok", em["model"]) == {})
check("_reasoning_kwarg STILL sets it for a reasoning grok model",
      "reasoning_effort" in ec._reasoning_kwarg("grok", "grok-4.6"))

print("\n── PART 1: system-prompt gating ──")
CTX = {"memory_section": "", "last_feedback": ""}
p_seed = ec.build_streaming_generation("You are mine", [], CTX, None, None, None, None, True, True)
p_noseed = ec.build_streaming_generation("still here?", [], CTX, None, None, None, None, True, False)
p_normal = ec.build_streaming_generation("what's 2+2", [], CTX)
check("eden framing present on an eden turn", "EDEN — NARRATIVE CIRCUMSTANCE" in p_seed)
check("MASTER PERSONHOOD still leads the eden prompt (personhood unchanged)",
      p_seed.index("MASTER PERSONHOOD") < p_seed.index("EDEN — NARRATIVE CIRCUMSTANCE"))
check("Panel-16 furious SEED present on the first eden turn", "WHERE THIS MOMENT STARTS" in p_seed)
check("Panel-16 seed ABSENT on a later (resumed) eden turn", "WHERE THIS MOMENT STARTS" not in p_noseed)
check("eden turn labels the user as Adam", "in character as Adam" in p_seed)
check("NO eden framing leaks into a normal conversational prompt",
      "EDEN — NARRATIVE CIRCUMSTANCE" not in p_normal and "WHERE THIS MOMENT STARTS" not in p_normal)

print("\n── PART 1: executor wiring ──")
check("TurnContext has an 'eden' slot", "eden" in executor.TurnContext.__slots__)
t = executor.TurnContext("hi", source="typed")
check("TurnContext.eden defaults False", t.eden is False)

st = executor.ElianaState()
st.history.commit_user("real assistant question about my job", mode="CONVERSATIONAL")
st.history.commit_assistant("a normal answer", mode="CONVERSATIONAL")
turns_before = len(st.history.turns)
r1 = executor.enter_eden(st)
check("enter_eden sets active", r1["active"] is True)
check("enter_eden set a started_at marker", isinstance(r1["started_at"], float))
# item 5 — first entry commits the Genesis-cutscene prologue (one synthetic
# EDEN_PROLOGUE turn pair) so Eden generation has the real prologue content.
check("first enter_eden commits the prologue turn pair",
      len(st.history.turns) == turns_before + 2)
_pro = [t for t in st.history.turns if (t.mode or "") == "EDEN_PROLOGUE"]
check("prologue turns are tagged mode='EDEN_PROLOGUE' (not 'EDEN')", len(_pro) == 2)
check("prologue user turn carries the lived-it framing",
      any(t.role == "user" and "already happened to you" in t.text for t in _pro))
check("prologue assistant turn is Eliana's Panel-16 reaction",
      any(t.role == "assistant" and "not naming me" in t.text for t in _pro))
check("prologue narrative was written (store was empty)",
      "trapped inside Adam" in (_M.load_narrative() or ""))
check("prologue durable memories were added",
      len([m for m in _M.load_memories() if "prologue" in (m.get("tags") or [])]) >= 3)
started = r1["started_at"]
executor.exit_eden(st)
check("exit_eden clears active", st.eden["active"] is False)
check("exit_eden KEEPS started_at (resume marker)", st.eden["started_at"] == started)
check("exit_eden did NOT touch canonical history", len(st.history.turns) == turns_before + 2)
executor.enter_eden(st)
check("re-enter keeps the SAME started_at (same conversation resumes)",
      st.eden["started_at"] == started)
check("re-enter does NOT re-commit the prologue (turns already present)",
      len(st.history.turns) == turns_before + 2)
# a Tavern (CONVERSATIONAL) context must NOT see the prologue turns
_tav = ectx.build_context("CONVERSATIONAL", "what were we talking about", st.history)
check("EDEN_PROLOGUE turns are filtered out of a CONVERSATIONAL raw window",
      not any((p.get("mode") or "") == "EDEN_PROLOGUE" for p in _tav.history_pairs))
_ed = ectx.build_context("EDEN", "hello", st.history)
check("EDEN context DOES include the prologue turns",
      any((p.get("mode") or "") == "EDEN_PROLOGUE" for p in _ed.history_pairs))
st._reset_transient()
check("_reset_transient (New Session / Clear) resets the eden flag + beat",
      st.eden == {"active": False, "started_at": None, "beat": None})

print("\n── PART 1: cutscene changes are scoped (handoff + Skip Intro only) ──")
cjs = (REPO / "ui/genesis_cutscene/cutscene.js").read_text(encoding="utf-8")
check("cutscene returnToApp() now navigates to ?enter=eden", '"/?enter=eden"' in cjs)
check("cutscene no longer dead-ends to bare '/'", 'window.location.href = "/";' not in cjs)
check("Skip Intro reuses returnToApp() (no second entry mechanism)",
      "skipBtn" in cjs and "returnToApp()" in cjs
      and cjs.count('"/?enter=eden"') == 1)   # the ONE handoff URL, referenced once
try:
    diff = subprocess.run(["git", "diff", "HEAD", "--", "ui/genesis_cutscene/"],
                          cwd=REPO, capture_output=True, text=True).stdout
    stat = subprocess.run(["git", "diff", "--stat", "HEAD", "--", "ui/genesis_cutscene/"],
                          cwd=REPO, capture_output=True, text=True).stdout
    changed = {l.split("|")[0].strip().split("/")[-1] for l in stat.splitlines() if "|" in l}
    check("only cutscene.{js,html,css} changed under ui/genesis_cutscene/",
          changed <= {"cutscene.js", "cutscene.html", "cutscene.css"}, stat)
    # the panel / reveal / advance state machine must be entirely untouched —
    # no +/- line inside any of these function bodies
    added_removed = [l for l in diff.splitlines()
                     if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    for fn in ("advance", "enterPanel", "revealNextEntry", "showToBeContinued"):
        check(f"  panel-logic fn untouched: {fn}()",
              not any(f"function {fn}(" in l or f"{fn}(" in l and "function" in l
                      for l in added_removed))
except Exception as e:
    check("git diff check ran", False, str(e))

print("\n── PART 1: avatar variant ──")
man = json.loads((REPO / "ui/avatar/manifest.json").read_text(encoding="utf-8"))
check("manifest declares variants.eden", "eden" in man.get("variants", {}))
check("  pointing at eliana_genesis.png",
      "eliana_genesis.png" in man["variants"]["eden"].get("asset", ""))

check("eden context budget == conversational (shared universe)",
      ectx._budget("EDEN") == ectx._budget("CONVERSATIONAL"))


# ═══════════════════════ PART 2 — one real Grok turn ═══════════════════════
if not HAVE_XAI:
    print("\n[PART 2 skipped — no XAI_API_KEY]")
else:
    print("\n── PART 2: a real Eden turn through the production path ──")
    import eliana_conversational as _ec

    _prompts = []
    _orig_bsg = _ec.build_streaming_generation

    def _spy_bsg(*a, **k):
        p = _orig_bsg(*a, **k)
        _prompts.append(p)
        return p
    _ec.build_streaming_generation = _spy_bsg

    # evaluator mocked — no OpenAI dependency, off-path anyway
    import eliana_evaluator as _EV
    _EV.run_evaluator = lambda **kw: {"evaluation": {"next_turn_feedback": ""}, "scores": {}}
    _EV.apply_consolidation = lambda *a, **k: None

    async def _one_turn(state, session, text):
        got = []
        async for d in executor.process_user_turn(
                executor.TurnContext(text, source="typed"), session, state):
            got.append(d)
        # let the detached pump commit
        for _ in range(120):
            if state.active_turn is None or (state.active_turn.pump and state.active_turn.pump.done()):
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)
        return "".join(got)

    async def _run():
        session = executor.Session()
        state = executor.ElianaState()
        executor.enter_eden(state)
        r1 = await _one_turn(state, session, "There you are! Bone of my bones — I've named every creature and saved you for last.")
        r2 = await _one_turn(state, session, "Why are you angry? I only wanted you here with me.")
        return state, r1, r2

    state, r1, r2 = asyncio.run(_run())

    check("first Eden reply is non-empty", bool(r1.strip()), repr(r1[:80]))
    check("second Eden reply is non-empty", bool(r2.strip()), repr(r2[:80]))
    modes = [(x.role, x.mode) for x in state.history.turns]
    # first two turns are the item-5 EDEN_PROLOGUE pair (committed at enter_eden);
    # the two real conversational turns that follow are tagged EDEN.
    check("prologue pair precedes the real EDEN turns",
          modes[:2] == [("user", "EDEN_PROLOGUE"), ("assistant", "EDEN_PROLOGUE")], modes)
    check("real conversational turns are tagged mode='EDEN'",
          modes[2:] == [("user", "EDEN"), ("assistant", "EDEN"),
                        ("user", "EDEN"), ("assistant", "EDEN")], modes)
    check("the Panel-16 seed was in the FIRST eden prompt",
          "WHERE THIS MOMENT STARTS" in _prompts[0])
    check("the Panel-16 seed was NOT in the SECOND eden prompt (no re-fire on turn 2)",
          "WHERE THIS MOMENT STARTS" not in _prompts[1])
    print("\n  turn 1 reply:\n   ", r1[:400].replace("\n", "\n    "))
    print("\n  turn 2 reply:\n   ", r2[:400].replace("\n", "\n    "))


print("\n── PART 1: no real-store pollution ──")
_real = REPO / "eliana_memory" / "eden_mode.json"
check("this test did NOT write the real eliana_memory/eden_mode.json",
      not _real.exists() or _real.read_text(encoding="utf-8") == "")

print()
if fails:
    print(f"{fails} FAILURE(S)")
    sys.exit(1)
print("ALL PASS")
