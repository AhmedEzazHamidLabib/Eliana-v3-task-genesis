"""
Off-path consolidation + evaluator-feedback loop + non-fatal failure.

Mostly offline (mocked evaluator). One optional real-API integration check at
the end (skipped without ANTHROPIC_API_KEY / OPENAI_API_KEY).

Run:  python test_consolidation.py
"""
import os
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
import sys
import json
import tempfile
import pathlib

import eliana_memory as M
import eliana_evaluator as EV
import eliana_conversational as ec

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# isolate stores
tmp = pathlib.Path(tempfile.mkdtemp(prefix="eliana-consol-"))
for a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
          "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
          "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(M, a, tmp / getattr(M, a).name)
M.MEMORY_DIR = tmp
M.embed_text = lambda t: []          # lexical fallback, deterministic offline
import eliana_affect as _AF
_AF.reset_cache()                    # finalize_turn commits affect off-path — keep it isolated too


# ── 1. one evaluator result -> every store gets its update, provenance stamped ──
print("=== consolidation applies all six update types ===")
EV.apply_consolidation({
    "retrieval_memories": [{"text": "user runs a waste project in Chittagong",
                            "retrieval_text": "chittagong waste project", "tags": ["project"],
                            "importance": 0.7, "confidence": 0.8}],
    "user_model_updates": [{"action": "add", "text": "user thinks in systems terms", "confidence": 0.6}],
    "relationship_updates": [{"action": "add", "text": "they debug ideas together, bl-style",
                              "kind": "pattern", "confidence": 0.5}],
    "self_model_updates": [{"action": "add", "text": "Eliana asks for constraints before advising",
                            "kind": "preference", "confidence": 0.7}],
    "pending_thread_updates": [{"action": "add", "topic": "Chittagong waste project plan",
                                "status": "active", "importance": 0.8}],
    "narrative_summary": {"changed": True, "replacement": "User is scoping a Chittagong waste project."},
}, source_turn_ids=["u-11", "a-12"])

check("atomic memory written with provenance",
      any(m["text"].startswith("user runs a waste project")
          and m.get("source_turn_ids") == ["u-11", "a-12"] for m in M.load_memories()))
check("user-model update written", any("systems terms" in e["text"] for e in M.load_user_model()))
check("relationship update written", any("debug ideas" in e["text"] for e in M.load_relationship()))
check("self-model update written", any("constraints before advising" in e["text"]
                                       for e in M.load_self_model()))
check("pending thread opened (active)", any(t["topic"].startswith("Chittagong waste")
                                            and t["status"] == "active" for t in M.load_pending_threads()))
check("narrative updated", "Chittagong waste project" in M.load_narrative())
check("user-model update carries provenance",
      any(e.get("source_turn_ids") == ["u-11", "a-12"] for e in M.load_user_model()))

# a broken single update never blocks the rest
EV.apply_consolidation({
    "user_model_updates": [{"action": "add"}],            # no text -> skipped
    "pending_thread_updates": [{"action": "add", "topic": "second thread", "status": "active"}],
})
check("a malformed update is skipped, the rest still apply",
      any(t["topic"] == "second thread" for t in M.load_pending_threads()))


# ── 2. evaluator FAILURE is non-fatal for the turn ──
print("\n=== evaluator failure does not raise past finalize_turn ===")
_orig = EV.run_evaluator
EV.run_evaluator = lambda **k: (_ for _ in ()).throw(RuntimeError("evaluator exploded"))
ec._last_evaluation = None
ec._last_evaluation_loaded = True
raised = None
try:
    out = ec.finalize_turn("hi", "hey there", [], {"retrieved_memories": [], "narrative": ""},
                            None, 1, ["u-x", "a-y"])
except Exception as e:
    raised = e
EV.run_evaluator = _orig
check("finalize_turn swallows an evaluator exception", raised is None, repr(raised))
check("finalize_turn returns a safe empty dict on failure", out == {}, repr(out))


# ── 3. next_turn_feedback still reaches the NEXT conversational prompt ──
print("\n=== next_turn_feedback -> next-turn awareness ===")
feedback = "Own the non-sequitur plainly next time instead of explaining the concept."
EV.run_evaluator = lambda **k: {
    "retrieval_memories": [], "user_model_updates": [], "relationship_updates": [],
    "self_model_updates": [], "pending_thread_updates": [],
    "narrative_summary": {"changed": False, "replacement": None},
    "evaluation": {"scores": {}, "failure_diagnosis": "explained a concept instead of answering",
                   "next_turn_feedback": feedback},
}
ec._last_evaluation = None
ec._last_evaluation_loaded = True
ec.finalize_turn("why'd you bring that up", "here's what chaos theory is...", [],
                 {"retrieved_memories": [], "narrative": ""}, None, 5, ["u-a", "a-b"])
EV.run_evaluator = _orig

check("evaluator result committed as _last_evaluation",
      ec._last_evaluation and ec._last_evaluation["evaluation"]["next_turn_feedback"] == feedback)
ctx = ec.retrieve_turn_context("so anyway", query_embedding=[])
check("retrieve_turn_context surfaces it as last_feedback", ctx.get("last_feedback") == feedback,
      repr(ctx.get("last_feedback")))
prompt = ec.build_generation_prompt("so anyway", [], ec.normalize_sensitivities(),
                                    last_eval_feedback=ctx["last_feedback"])
check("the next generation prompt contains the feedback (as stale-able self-review note)",
      feedback in prompt and "may be stale" in prompt)
check("normalize_sensitivities() with no args still returns the STATIC baseline (clamp target)",
      ec.normalize_sensitivities() == ec.DEFAULT_SENSITIVITIES)
# adaptation now happens via eliana_affect (committed, bounded, evaluator-driven) —
# see test_affect.py. It is NOT wired through normalize_sensitivities().

import shutil
shutil.rmtree(tmp, ignore_errors=True)

# (evaluator-is-off-path is proven with real API by test_lifecycle.py's
#  L_no_evaluator_barrier and test_presets.py's evalOff=True across all 5 presets.)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
