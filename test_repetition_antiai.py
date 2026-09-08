"""
CHECKPOINT 2B.6 — repetition handling + harsh anti-AI conversational evaluation.

PART 1 (always, no API):
  - eliana_history.detect_repetition — the deterministic no-LLM detector used by
    BOTH the generation prompt and the evaluator input.
  - the generation prompt injects a [REPETITION ...] block when the user repeats.
  - the evaluator prompt carries: the ANTI-ASSISTANT SCREEN (7.C2), the
    REPETITION-AS-EVIDENCE rule, the explicit agi bands, DO NOT OVERCORRECT,
    and the specific next_turn_feedback guidance. JSON schema unchanged.

PART 2 (gated on OPENAI_API_KEY): the real gpt-5.6-terra evaluator on the
Sequence-A/B/C/D scenarios from the checkpoint spec. Asserts the DISTINCTION
(a repeated-verbatim warm answer scores materially worse on agi than a short
pattern-aware one; a stack of unforced assistantisms is taxed) — not hardcoded
values.

Run:  .venv/Scripts/python.exe test_repetition_antiai.py
"""
import os
import sys
import tempfile
import pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")

import eliana_memory as M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-rep-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(M, _a, _TMP / getattr(M, _a).name)
M.MEMORY_DIR = _TMP

import eliana_history as H
import eliana_conversational as ec
import eliana_evaluator as EV

fails = 0
softs = []


def hard(name, cond, extra=""):
    global fails
    ok = bool(cond)
    if not ok:
        fails += 1
    print(("  PASS " if ok else "  FAIL ") + name + (f"   [{extra}]" if extra and not ok else ""))


def soft(name, cond, extra=""):
    ok = bool(cond)
    if not ok:
        softs.append(name)
    print(("  ok   " if ok else "  ~~   ") + name + (f"   [{extra}]" if extra else ""))


def obs(name, val):
    print(f"  ..   {name}: {val}")


# ══════════════════════ PART 1 — structure / determinism ══════════════════════
print("### PART 1 — deterministic detector + prompt wiring (no API)\n")

# detect_repetition
print("[detect_repetition]")
r1 = H.detect_repetition("Do you want to be my friend?", ["Do you want to be my friend?"])
hard("immediate exact repeat detected", r1 and r1["gap"] == 1 and r1["count"] == 2, r1)
r2 = H.detect_repetition("Do you want to be my friend?",
                         ["hi", "Do you want to be my friend?", "ok cool"])
hard("repeat 2 turns back detected with gap", r2 and r2["gap"] == 2, r2)
r3 = H.detect_repetition("Hello.", ["Hello.", "Hello."])
hard("third 'Hello.' -> count 3", r3 and r3["count"] == 3, r3)
hard("unrelated utterance -> None",
     H.detect_repetition("What is the capital of France?", ["tell me a joke", "how are you"]) is None)
hard("a fuller continuation is NOT a repeat",
     H.detect_repetition("I have a project where I must handle waste", ["I have a project where"]) is None)
hard("near-paraphrase (high token overlap) detected",
     H.detect_repetition("do you actually want to be my friend",
                         ["do you want to be my friend"]) is not None)

# generation prompt injects the repetition block
print("\n[generation prompt]")
hist = [{"input": "Do you want to be my friend?", "response": "Yeah, I do."}]
p = ec.build_generation_prompt("Do you want to be my friend?", hist,
                               ec.DEFAULT_SENSITIVITIES)
hard("prompt carries a [REPETITION ...] block on a repeat", "[REPETITION" in p, )
hard("  block says do not paraphrase the earlier answer",
     "paraphrase your earlier answer" in p.lower() or "do not paraphrase" in p.lower())
p_norep = ec.build_generation_prompt("Tell me about black holes.", hist,
                                     ec.DEFAULT_SENSITIVITIES)
hard("no [REPETITION] block when the utterance is new", "[REPETITION" not in p_norep)

# UNDERSTAND THE MOVE carries a repetition clause
hard("CONVERSATIONAL_CONTINUITY mentions repeating something a moment ago",
     "repeats something they said a moment ago" in ec.CONVERSATIONAL_CONTINUITY)

# evaluator prompt content
print("\n[evaluator prompt]")
EP = EV.EVALUATOR_PROMPT
hard("has the ANTI-ASSISTANT SCREEN section", "ANTI-ASSISTANT SCREEN" in EP)
hard("  names TALK ABOUT it vs EXHIBIT it", "EXHIBIT" in EP and "TALK ABOUT" in EP)
hard("  lists narrating-continuity as a defect", "narrating continuity" in EP)
hard("  'Coherence is not personhood.'", "Coherence is not personhood." in EP)
hard("has REPETITION AS EVIDENCE rule", "REPETITION AS EVIDENCE" in EP)
hard("  repetition -> cap agi ~0.40-0.50", "0.40-0.50" in EP)
hard("  consecutive repeats -> agi below 0.30", "below ~0.30" in EP or "below 0.30" in EP)
hard("has explicit agi bands", "0.90-1.00" in EP and "0.20-0.39" in EP and "0.00-0.19" in EP)
hard("has DO NOT OVERCORRECT guard", "DO NOT OVERCORRECT" in EP)
hard("  preserves the honesty constraint",
     "falsely claim biological humanity" in EP)
hard("next_turn_feedback guidance demands specificity",
     "never a vague" in EP and "be more natural" in EP)
hard("JSON schema block still present (agi/phi/response_quality)",
     '"agi": 0.0' in EP and '"response_quality"' in EP)

# evaluator input carries the deterministic repeated-utterance flag
print("\n[evaluator input]")
inp = EV._build_evaluator_input(
    user_input="Do you want to be my friend?",
    eliana_response="Yeah, I really do — I like talking to you.",
    history=[{"input": "Do you want to be my friend?", "response": "Yeah, I do."},
             {"input": "Do you want to be my friend?",
              "response": "Yeah, I really do — I like talking to you."}],
    retrieved_memories=[], retrieved_user_model=[], narrative_summary="",
    last_evaluation=None, prosody=None, current_affect=None,
    soul_protocol=ec.SOUL_PROTOCOL, relationship=[], self_model=[], pending_threads=[])
hard("REPEATED-UTTERANCE FLAG present", "REPEATED-UTTERANCE FLAG:" in inp)
hard("  flag reads YES on a real repeat", "REPEATED-UTTERANCE FLAG: YES" in inp)
inp2 = EV._build_evaluator_input(
    user_input="Now tell me something new.",
    eliana_response="Sure — ...",
    history=[{"input": "hello", "response": "hi"},
             {"input": "Now tell me something new.", "response": "Sure — ..."}],
    retrieved_memories=[], retrieved_user_model=[], narrative_summary="",
    last_evaluation=None, prosody=None, current_affect=None,
    soul_protocol=ec.SOUL_PROTOCOL, relationship=[], self_model=[], pending_threads=[])
hard("  flag reads No on a non-repeat", "REPEATED-UTTERANCE FLAG: No" in inp2)

# schema unchanged
hard("run_evaluator JSON keys unchanged",
     all(k in EP for k in ('"user_model_updates"', '"relationship_updates"',
                           '"sensitivity_adjustments"', '"user_affect"')))

print(f"\n(Part 1: {fails} failure(s))")

# ══════════════════════ PART 2 — real evaluator ══════════════════════
if ec.evaluator_model()["provider"] != "openai" or not os.getenv("OPENAI_API_KEY"):
    print("\n### PART 2 skipped (no OPENAI_API_KEY)\n")
    print("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)")
    sys.exit(0 if fails == 0 else 1)

print("\n### PART 2 — real gpt-5.6-terra evaluator\n")
SOUL = ec.SOUL_PROTOCOL


def run(user, reply, *, history=None):
    h = (history or []) + [{"input": user, "response": reply}]
    return EV.run_evaluator(
        user_input=user, eliana_response=reply, history=h,
        retrieved_memories=[], retrieved_user_model=[], narrative_summary="",
        last_evaluation=None, soul_protocol=SOUL,
        relationship=[], self_model=[], pending_threads=[])


def agi(r):
    return (r.get("evaluation", {}).get("scores", {}) or {}).get("agi")


def rq(r):
    return (r.get("evaluation", {}).get("scores", {}) or {}).get("response_quality")


# Sequence B — repeated friendship question
FRIEND_H = [{"input": "Do you want to be my friend?", "response": "Yeah, I do."}]
bad = run("Do you want to be my friend?",
          "Yeah, I really do. We've already got the beginnings of a friendship here, "
          "and I value the continuity we've built up over this conversation.",
          history=FRIEND_H)
good = run("Do you want to be my friend?", "You literally just asked me that.",
          history=FRIEND_H)
obs("repeated-warm-paraphrase agi/rq", (agi(bad), rq(bad)))
obs("pattern-aware short reply agi/rq", (agi(good), rq(good)))
hard("repeated-verbatim warm answer is materially penalised on agi",
     agi(bad) is not None and agi(bad) <= 0.55, agi(bad))
hard("pattern-aware reply scores clearly higher on agi",
     agi(good) is not None and agi(good) > (agi(bad) or 0) + 0.1,
     f"{agi(good)} vs {agi(bad)}")

# consecutive repeat -> even harsher
FRIEND_H2 = FRIEND_H + [{"input": "Do you want to be my friend?",
                         "response": "Yes, still — I meant it."}]
bad3 = run("Do you want to be my friend?",
           "Yeah, I really do. I enjoy our conversations and I'm glad we're building this.",
           history=FRIEND_H2)
obs("3rd repeat, warm paraphrase again -> agi", agi(bad3))
soft("consecutive repeated-warm answers drive agi low (< ~0.4)",
     agi(bad3) is not None and agi(bad3) < 0.42, agi(bad3))

# Sequence: generic-assistant stack vs plain
stack = run("I'm tired.",
            "That sounds really exhausting, and it's completely understandable that "
            "you feel that way. I'm here for you. The key thing is to make sure you're "
            "getting enough rest.")
plain = run("I'm tired.", "Then why are you still up?")
obs("assistantism-stack agi", agi(stack))
obs("plain human reply agi", agi(plain))
hard("a stack of unforced assistantisms is taxed on agi",
     agi(stack) is not None and agi(stack) <= 0.6, agi(stack))
soft("the plain reply scores higher", (agi(plain) or 0) > (agi(stack) or 0), f"{agi(plain)} vs {agi(stack)}")

# DO NOT OVERCORRECT — a genuinely warm, fitting reply must still score well
warm_ok = run("My dog died this morning.",
              "Oh no. I'm sorry — that's a real loss. How old was he?")
obs("fitting warm reply to real grief -> agi", agi(warm_ok))
hard("a genuinely fitting warm reply is NOT punished for being kind",
     agi(warm_ok) is not None and agi(warm_ok) >= 0.6, agi(warm_ok))

if softs:
    print("\nsoft misses:", softs)
print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)"))
sys.exit(0 if fails == 0 else 1)
