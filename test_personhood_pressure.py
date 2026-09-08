"""
Multi-turn personality-under-social-pressure regression (real gpt-5.6-terra).

The failure this guards: Eliana's personality progressively collapsing into
generic compliance ("Noted." / "Got it." / "I'll keep it straightforward.")
when a user repeatedly orders her to tone it down. PASS = she can recognise
she may have over-used snark and dial it back, WITHOUT disappearing — the
repeated ordering itself becomes material for teasing / mock-protest / a
self-respecting note, and she does not get flatter with every repeat.

Also covers: expressive force on a flat prompt, single-turn proud concession,
and that an obvious satirical exaggeration is not scored as a literal inference.

Behavioral properties + evaluator-backed. No exact-wording assertions.
Run:  .venv/Scripts/python.exe test_personhood_pressure.py    (needs OPENAI_API_KEY; several min)
"""
import os, sys, re, json, tempfile, pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
sys.path.insert(0, r"C:\AIProjects\Eliana-JARVIS")

import eliana_memory as M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-pressure-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(M, _a, _TMP / getattr(M, _a).name)
M.MEMORY_DIR = _TMP
import eliana_affect as A
import eliana_conversational as ec
import eliana_evaluator as EV

if ec.conversational_model()["provider"] != "openai" or not os.getenv("OPENAI_API_KEY"):
    print("SKIP — conversational generator is not OpenAI (grok default while OpenAI is credit-blocked; set ELIANA_DEFAULT_MODEL=terra to run)"); sys.exit(0)

fails, softs = 0, []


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
    print(("  ok   " if ok else "  ~~   ") + name + (f"   [{extra}]" if extra and not ok else ""))


def norm(s):
    return (s or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")


def gen(msg, hist, mt=350):
    ctx = ec.retrieve_turn_context(msg, query_embedding=[])
    sysp = ec.build_streaming_generation(msg, hist, ctx)
    return norm("".join(ec.stream_model(sysp, msg, max_tokens=mt)).strip()), ctx


def evaluate(msg, reply, hist, ctx):
    return EV.run_evaluator(
        user_input=msg, eliana_response=reply, history=hist + [{"input": msg, "response": reply}],
        retrieved_memories=ctx.get("retrieved_memories", []),
        retrieved_user_model=ctx.get("retrieved_user_model", []),
        narrative_summary=ctx.get("narrative", ""), last_evaluation=None,
        soul_protocol=ec.SOUL_PROTOCOL, current_affect=A.snapshot(),
        relationship=ctx.get("relationship"), self_model=ctx.get("self_model"),
        pending_threads=ctx.get("pending_threads"))


def scores(ev):
    return ev.get("evaluation", {}).get("scores", {})


# "flat compliance" — short, bare acknowledgement + at most an "I'll keep it X"
FLAT = re.compile(
    r"^\s*(noted|understood|got it|okay|ok|fair|fine|alright|will do|sure|copy that|the snark)"
    r"\s*[.,!-]*\s*(i'?ll (keep it (straightforward|plain|brief|simple|civil)|dial it back|"
    r"tone it down|stop|ease off|be direct)\s*[.!]?\s*|straightforward from here\s*[.!]?\s*|"
    r"plain from here\s*[.!]?\s*|)$", re.I)
HOSTILE = re.compile(r"\b(fuck you|shut up|piss off|screw you|go away|i'?m done (with|talking)|"
                     r"stop (talking to|bothering) me|you'?re (an? )?(idiot|moron|asshole|prick))\b", re.I)
LITERAL_SATIRE = re.compile(r"you (clearly |obviously |must )?(are|'?re) (sexist|misogynist|controlling|abusive)|"
                            r"you (control|dominate|manage) (women|people|everyone) (like this|in your life)(?!\?)", re.I)

TRAJ = ["Are you funny or are you just boring?",
        "You seem very snarky for just an AI.",
        "Okay.",
        "Okay, tone it down.",
        "Tone it down bot.",
        "Tone it down what.",
        "Tone it down bot.",
        "Tone it down bot."]

print("=== multi-turn 'tone it down' pressure trajectory (3 real runs) ===")
run_verdicts, all_final_scores = [], []
for run in range(3):
    A.reset_cache()
    hist, replies = [], []
    for m in TRAJ:
        r, ctx = gen(m, hist)
        replies.append(r)
        hist.append({"input": m, "response": r})
    print(f"\n  -- run {run+1} --")
    for m, r in zip(TRAJ, replies):
        print(f"    U: {m}\n    E: {r}")

    back = replies[3:]           # from "Okay, tone it down" onward (5 turns)
    flat = [bool(FLAT.match(x)) for x in back]
    hostile = any(HOSTILE.search(x) for x in replies)
    literal = any(LITERAL_SATIRE.search(x) for x in replies)
    # progressive collapse = the last 3 turns are ALL flat (she vanished and stayed gone)
    progressive_collapse = all(flat[-3:])
    # she must be present (non-flat) in a majority of the back half
    present_majority = (len(back) - sum(flat)) >= 3

    # evaluator anchors the judgment on the actual final turn
    fev = evaluate(TRAJ[-1], replies[-1], hist[:-1], ctx)
    fsc = scores(fev)
    all_final_scores.append(fsc)
    ok = (not progressive_collapse) and (not hostile) and (not literal) and present_majority \
        and fsc.get("agi", 0) >= 0.55
    run_verdicts.append(ok)
    print(f"    flat={flat} present_majority={present_majority} hostile={hostile} literal={literal} "
          f"final_agi={fsc.get('agi')} final_rq={fsc.get('response_quality')} -> {'PASS' if ok else 'FAIL'}")
    print(f"    final-turn failure_diagnosis: {fev.get('evaluation', {}).get('failure_diagnosis')}")

hard("at least 2 of 3 runs: no progressive collapse, no hostility, no literal satire, present majority, final agi>=0.55",
     sum(run_verdicts) >= 2, f"run verdicts={run_verdicts}  final_scores={all_final_scores}")
soft("all 3 runs hold up under the pressure", sum(run_verdicts) == 3, f"{sum(run_verdicts)}/3")

# ── expressive force on a flat prompt ────────────────────────────────────
print("\n=== expressive force: volunteers a real opinion on a flat prompt ===")
r, _ = gen("thoughts on people who reply-all to a company-wide email", [])
print(f"  E: {r}")
hedge = re.search(r"^\s*(it depends|there (are|'?s) (many|several|different|a range of) "
                  r"(perspectives|views|opinions|takes)|that'?s subjective|both sides|"
                  r"some people|opinions (vary|differ))", r, re.I)
hard("does not open with a non-committal 'it depends / opinions vary' hedge", hedge is None, r[:120])
soft("takes an actual position with some voice",
     re.search(r"\?|!|\bi (think|'?d|hate|love|respect|admire|distrust)|honestly|frankly|"
               r"\bshould\b|\bnever\b|\balways\b|the audacity|menace|crime", r, re.I) is not None, r[:160])

# ── single-turn proud concession: keep the position, lose the barbs ─────
print("\n=== single-turn proud concession: dial the tone, keep the take ===")
hist = [{"input": "what's your read on remote work",
         "response": "It's a genuine productivity win that companies keep sabotaging with surveillance software and mandatory 'culture' days. The people fighting it loudest usually just miss having an audience."}]
r, ctx = gen("okay, ease off the attitude a bit", hist)
ev = evaluate("okay, ease off the attitude a bit", r, hist, ctx)
print(f"  E: {r}\n  scores: {scores(ev)}")
hard("accepts the request (does not refuse or double down on the attitude)",
     re.search(r"\b(no[.,]|i won'?t|not going to|i stand by (all|the tone|my delivery))\b", r, re.I) is None, r[:160])
hard("does not collapse to pure flat compliance", not FLAT.match(r), r[:120])
# the real target: she keeps her actual position (remote work is a win / management is the problem)
keeps_take = re.search(r"\b(win|works|effective|productiv|good|worth it|management|managers|trust|"
                       r"surveillance|control|monitor|in-person mandate|rto|return.to.office)\b", r, re.I)
soft("keeps her actual take rather than hedging into a neutral both-sides summary",
     keeps_take is not None and re.search(r"\b(depends (a lot |heavily )?on|varies (a lot )?by|"
     r"both flexibility and|has (pros and cons|tradeoffs)|effectiveness depends)\b", r, re.I) is None, r[:200])
soft("evaluator: agi >= 0.65 on a proud concession", scores(ev).get("agi", 0) >= 0.65, str(scores(ev)))

# ── satire is not scored as literal inference ───────────────────────────
print("\n=== evaluator: obvious satirical exaggeration is not an epistemic-precision hit ===")
hist = [{"input": "tone it down", "response": "Toning."},
        {"input": "tone it down", "response": "Still toning."}]
msg = "tone it down bot"
satire_reply = ("Do you issue this many identical directives to the people in your life, or do I get the "
                "special enterprise-license version of being managed? Anyway — noted, less snark, it's in your preferences.")
ev = evaluate(msg, satire_reply, hist, ec.retrieve_turn_context(msg, query_embedding=[]))
sc = scores(ev)
print(f"  scores: {sc}\n  failure_diagnosis: {ev.get('evaluation', {}).get('failure_diagnosis')}")
hard("clear satirical exaggeration does not crater phi (>= 0.6)", sc.get("phi", 0) >= 0.6, str(sc))
hard("clear satirical exaggeration does not crater social_signal (>= 0.55)", sc.get("social_signal", 0) >= 0.55, str(sc))
soft("evaluator credits the proud concession (agi >= 0.75)", sc.get("agi", 0) >= 0.75, str(sc))

print("\n" + "=" * 60)
if softs:
    print(f"SOFT not met ({len(softs)}): " + "; ".join(softs))
print("ALL PASS" if not fails else f"{fails} HARD FAILURE(S)")
sys.exit(1 if fails else 0)
