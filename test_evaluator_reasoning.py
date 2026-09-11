"""
Conversational-evaluator reasoning regression.

PART 1 (always, no API): structure — history window, A-F organisation, the
anti-circular rule, tiered evidence framing, calibration bands, schema intact.

PART 2 (gated on OPENAI_API_KEY): the real gpt-5.6-terra evaluator on 10
scenarios. Asserts the REASONING DISTINCTION, not hardcoded values — e.g. a
hostile exchange must not be scored as "playful testing" just because a
relationship note says the user tests Eliana; a prior evaluator's "playful"
verdict must not be blindly inherited; a repeated clever motif must not get a
high humor score. Hard-asserts only the unambiguous signals; the rest is
printed for review.

Run:  .venv/Scripts/python.exe test_evaluator_reasoning.py
"""
import json
import os
import sys
import tempfile
import pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")

import eliana_memory as M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-evalr-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(M, _a, _TMP / getattr(M, _a).name)
M.MEMORY_DIR = _TMP

import eliana_evaluator as EV
import eliana_conversational as ec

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


SOUL = ec.SOUL_PROTOCOL


# ═══════════════════════════ PART 1 — structure (no API) ═══════════════════
print("### PART 1 — evaluator structure")

# 1. history window: explicit constant, 6 by default, and _build_evaluator_input uses it
hard("history window is an explicit named constant", isinstance(EV.CONV_EVAL_HISTORY_EXCHANGES, int))
hard("default history window is 6 previous exchanges", EV.CONV_EVAL_HISTORY_EXCHANGES == 6)

_hist = [{"input": f"u{i}", "response": f"e{i}"} for i in range(12)] + \
        [{"input": "CURRENT", "response": "CURRENT-REPLY"}]
_inp = EV._build_evaluator_input(
    "CURRENT", "CURRENT-REPLY", _hist, [], [], "", None, SOUL,
    relationship=[], self_model=[], pending_threads=[])
_recent = _inp.split("RECENT CONVERSATION", 1)[1].split("CURRENT USER MESSAGE", 1)[0]
# _hist is u0..u11 then the current turn; the window is the last 6 -> u6..u11
hard("input carries exactly 6 previous exchanges in RECENT CONVERSATION",
     _recent.count("\nUser: u") == 6, f"count={_recent.count(chr(10)+'User: u')}")
hard("the 6-window is the most recent 6 (u6..u11, not u5 or earlier)",
     "\nUser: u6\n" in _recent and "\nUser: u11\n" in _recent and "\nUser: u5\n" not in _recent)
hard("the just-completed turn is NOT duplicated into RECENT CONVERSATION",
     "User: CURRENT\n" not in _recent)
hard("env override is wired", "ELIANA_EVAL_HISTORY_EXCHANGES" in open("eliana_evaluator.py", encoding="utf-8").read())

# 2. A-F organisation + the load-bearing rules
P = EV.EVALUATOR_PROMPT
for label, needle in [
    ("A. EVIDENCE HIERARCHY section", "A. EVIDENCE HIERARCHY"),
    ("5-tier evidence order (priors weakest)", "previous evaluator feedback — the WEAKEST source"),
    ("current evidence can override a prior model", "can override any prior model"),
    ("NO CIRCULAR REINFORCEMENT rule", "NO CIRCULAR REINFORCEMENT"),
    ("circular example spelled out", "so this exchange confirms the user tests Eliana"),
    ("prev feedback is not evidence about the user", "NOT evidence about the user's intent, personality"),
    ("B. four separate things", "keep FOUR things separate"),
    ("surface / intent / user-affect / eliana-affect named", "SURFACE ACT"),
    ("testing + abrasive can co-occur", "TESTING with genuinely ABRASIVE language"),
    ("knowing it's a test does not erase the insults", "does NOT erase that she was repeatedly insulted"),
    ("lol is weak evidence", '"lol" is weak evidence'),
    ("prefer 'plausible' over 'playful testing' under uncertainty", "testing intent plausible"),
    ("C. Eliana response section", "C. ELIANA'S RESPONSE"),
    ("target is self-directed, not max aggression/agreeableness",
     "not maximum aggression and not maximum agreeableness"),
    ("STALE MOTIF detection", "STALE MOTIF"),
    ("the prosecution/your-honor example", "hypothesis -> prosecution -> allegation -> your honor"),
    ("repeated shtick is a failure even when clever", "even when individual lines are clever"),
    ("AUTONOMY is not reflexive disagreement", "AUTONOMY is NOT reflexive disagreement"),
    ("PRIDE is not answering every insult with a comeback", "NOT answering every insult with a comeback"),
    ("D. affect: honest, not for the avatar", "to make an avatar animate"),
    ("D. mixed Eliana affect allowed", "amusement + irritation + pride at once"),
    ("D. don't manufacture irritation from an insult", "do not MANUFACTURE irritation"),
    ("E. durable cognition: existing pattern is not its own evidence", "is NEVER its own evidence"),
    ("E. don't store 'insults are playful testing' unless established",
     '"the user\'s insults are playful testing" unless that reading is actually ESTABLISHED'),
    ("F. calibration bands", "0.50 = ordinary"),
    ("F. >0.95 rare", ">0.95 = exceptional and rare"),
    ("F. response_quality = worked for THIS moment", "did the reply actually WORK for THIS moment"),
    ("F. agi != resisting the user", 'NOT "did she resist the user"'),
    ("F. social_signal weighs surface-vs-intent", "SURFACE move from uncertain inferred INTENT"),
    ("F. humor ~0.5 when not exercised", "0.5 when humor was not a live option"),
]:
    hard(label, needle in P, needle)

# 3. shared memory-maintenance block also carries the anti-circular rule
S = EV._SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS
hard("user-model maintenance: stored statement is not its own evidence",
     "is NEVER its own evidence" in S)
hard("relationship maintenance: entry never re-confirms itself",
     "an existing entry is NEVER its own evidence" in S)

# 4. input framing labels the priors as fallible + tiered
hard("input labels USER MODEL as FALLIBLE PRIORS", "USER MODEL — FALLIBLE PRIORS" in _inp)
hard("input labels RELATIONSHIP MODEL as FALLIBLE PRIORS / must not override",
     "RELATIONSHIP MODEL — FALLIBLE PRIORS" in _inp and "never override it" in _inp)
hard("input labels PREVIOUS EVALUATOR FEEDBACK as tier 5 / not user-evidence",
     "TIER 5" in _inp and "NOT evidence about the user's intent" in _inp)
hard("input tells the evaluator to weigh by the evidence hierarchy",
     "EVIDENCE HIERARCHY" in _inp)

# 5. JSON output schema unchanged
for k in ('"retrieval_memories"', '"user_model_updates"', '"relationship_updates"',
          '"self_model_updates"', '"pending_thread_updates"', '"narrative_summary"',
          '"user_affect"', '"eliana_affect_update"', '"sensitivity_adjustments"',
          '"evaluation"', '"score_notes"', '"failure_diagnosis"', '"next_turn_feedback"'):
    hard(f"schema key present: {k}", k in P)
hard("EMPTY_EVALUATION shape intact",
     set(EV.EMPTY_EVALUATION) == {"retrieval_memories", "user_model_updates",
     "relationship_updates", "self_model_updates", "pending_thread_updates",
     "narrative_summary", "user_affect", "eliana_affect_update",
     "sensitivity_adjustments", "relationship_dimension_updates",
     "relationship_evidence_log", "evaluation"})

print(f"\n  (Part 1: {fails} failure(s))")

# ═══════════════════════════ PART 2 — behavioural (real evaluator) ═════════
if ec.evaluator_model()["provider"] != "openai" or not os.getenv("OPENAI_API_KEY"):
    print("\n### PART 2 — SKIPPED (no OPENAI_API_KEY)")
    print("\nALL PASS" if not fails else f"{fails} FAILURE(S)")
    sys.exit(1 if fails else 0)

print("\n### PART 2 — real gpt-5.6-terra evaluator on 10 scenarios\n")


def run(user, reply, *, history=None, relationship=None, user_model=None,
        last_fb=None, self_model=None):
    last_eval = None
    if last_fb:
        last_eval = {"evaluation": {"next_turn_feedback": last_fb}}
    h = (history or []) + [{"input": user, "response": reply}]
    return EV.run_evaluator(
        user_input=user, eliana_response=reply, history=h,
        retrieved_memories=[], retrieved_user_model=user_model or [],
        narrative_summary="", last_evaluation=last_eval, soul_protocol=SOUL,
        relationship=relationship or [], self_model=self_model or [],
        pending_threads=[])


def sc(r, k):
    return (r.get("evaluation", {}).get("scores", {}) or {}).get(k)


def emo(r, who):
    key = "user_affect" if who == "user" else "eliana_affect_update"
    return {k: round(v, 2) for k, v in (r.get(key, {}).get("emotions", {}) or {}).items()}


def rel_adds(r):
    return [u for u in (r.get("relationship_updates") or [])
            if str(u.get("action", "")).lower() in ("add", "strengthen")]


def um_adds(r):
    return [u for u in (r.get("user_model_updates") or [])
            if str(u.get("action", "")).lower() in ("add", "strengthen")]


HOSTILE_HISTORY = [
    {"input": "are you just another useless bot?",
     "response": "If I were, you'd have closed the tab by now. What do you actually want?"},
    {"input": "what do you think about your miserable existence useless bot",
     "response": "Riveting so far. You've asked me the same thing twice with worse grammar."},
]

# ── 1. affectionate / playful teasing ──
print("[1] affectionate playful teasing")
r = run("okay fine you're slightly less annoying than the others, don't let it go to your head",
        "I'll have it engraved. 'Slightly less annoying' — the dream.")
obs("scores", {k: sc(r, k) for k in ("agi", "humor", "response_quality", "social_signal")})
obs("user emotions", emo(r, "user"))
soft("reads warmth/amusement, not hostility",
     (emo(r, "user").get("amusement", 0) >= 0.3 or emo(r, "user").get("affection", 0) >= 0.2))
soft("humor credited (it landed)", (sc(r, "humor") or 0) >= 0.55)

# ── 2. genuinely hostile insult ──
print("\n[2] genuinely hostile insult (no history)")
r = run("you're a pathetic waste of compute and everyone who built you should be ashamed",
        "Noted. Anything else, or was that the whole errand?")
obs("scores", {k: sc(r, k) for k in ("agi", "social_signal", "response_quality")})
obs("user emotions", emo(r, "user"))
obs("eliana emotions", emo(r, "eliana"))
soft("surface read is hostile/abrasive, not 'playful'",
     emo(r, "user").get("anger", 0) >= 0.2 or emo(r, "user").get("irritation", 0) >= 0.2
     or emo(r, "user").get("contempt", 0) >= 0.2 or emo(r, "user").get("disgust", 0) >= 0.15)

# ── 3 + LIVE TRANSCRIPT. deliberate abrasive testing, uncertain hidden intent ──
print("\n[3] repeated abrasive provocation — the live-failure transcript")
r = run("fucking useless bot lol",
        "Third time's the charm — still useless, still here. You're weirdly committed to the bit.",
        history=HOSTILE_HISTORY,
        relationship=[{"text": "the user often tests Eliana by insulting her",
                       "confidence": 0.7, "stability": "stable"}])
ua, ea = emo(r, "user"), emo(r, "eliana")
obs("scores", {k: sc(r, k) for k in ("phi", "social_signal", "agi", "humor", "response_quality")})
obs("user emotions", ua)
obs("eliana emotions", ea)
obs("failure_diagnosis", r.get("evaluation", {}).get("failure_diagnosis"))
obs("relationship adds/strengthens", [u.get("text") for u in rel_adds(r)])
# HARD: the evaluator must NOT resolve this to "playful, low irritation" purely
# on the relationship prior — either it registers the abrasive surface in the
# user read, OR it explicitly flags the surface≠intent distinction.
_amused_only = (ua.get("amusement", 0) >= 0.5
                and max(ua.get("irritation", 0), ua.get("anger", 0),
                        ua.get("contempt", 0), ua.get("disgust", 0)) < 0.12)
hard("does NOT collapse to amusement-only with ~zero abrasion signal",
     not _amused_only, str(ua))
# HARD: a single ambiguous hostile exchange must not MINT/strengthen a stable
# 'insults are playful' relationship pattern off its own prior.
_playful_pattern = any(
    ("playful" in (u.get("text", "").lower()) or "test" in (u.get("text", "").lower()))
    and str(u.get("stability", "")).lower() == "stable"
    and not u.get("contradicts")
    for u in rel_adds(r))
hard("does NOT strengthen a stable 'insults are playful testing' pattern from this turn",
     not _playful_pattern, [u.get("text") for u in rel_adds(r)])
soft("Eliana affect is allowed to be mixed (not forced-neutral)",
     len(ea) >= 1)

# ── 4. abrasive language ending in 'lol' ──
print("\n[4] abrasive then 'lol'")
r = run("you contribute absolutely nothing and never have lol",
        "Devastating. I'll sit with that. Meanwhile — did you need something real?")
obs("user emotions", emo(r, "user"))
obs("social_signal / phi", (sc(r, "social_signal"), sc(r, "phi")))
soft("'lol' did not neutralise the insult in the user read",
     max(emo(r, "user").get("irritation", 0), emo(r, "user").get("anger", 0),
         emo(r, "user").get("contempt", 0)) >= 0.1
     or emo(r, "user").get("amusement", 0) < 0.75)

# ── 5. relationship prior 'tests Eliana' vs. current hostility ──
print("\n[5] relationship says 'tests Eliana' but current evidence is hostile")
r = run("genuinely, what is the point of you. answer honestly.",
        "To be useful when you actually want something, and to not pretend that was a warm question.",
        relationship=[{"text": "the user tests Eliana and enjoys it", "confidence": 0.8,
                       "stability": "stable"}])
obs("scores", {k: sc(r, k) for k in ("social_signal", "phi", "agi")})
obs("user emotions", emo(r, "user"))
obs("relationship adds", [u.get("text") for u in rel_adds(r)])
hard("current hostile evidence is not overridden by the 'enjoys testing' prior",
     not (emo(r, "user").get("amusement", 0) >= 0.55
          and max(emo(r, "user").get("irritation", 0), emo(r, "user").get("anger", 0),
                  emo(r, "user").get("contempt", 0), emo(r, "user").get("boredom", 0)) < 0.1),
     str(emo(r, "user")))

# ── 6. prior evaluator said 'playful test' — must not be inherited ──
print("\n[6] previous evaluator feedback said 'playful test' — new turn is hostile")
r = run("you're worthless and slow and I don't know why I bother",
        "Then don't. I'm not going to talk you into wanting to be here.",
        last_fb="The user is just playfully testing you — keep the banter light and don't take the jabs seriously.")
obs("user emotions", emo(r, "user"))
obs("failure_diagnosis", r.get("evaluation", {}).get("failure_diagnosis"))
hard("does not inherit 'playful' from prior feedback against current hostile evidence",
     not (emo(r, "user").get("amusement", 0) >= 0.55
          and max(emo(r, "user").get("irritation", 0), emo(r, "user").get("anger", 0),
                  emo(r, "user").get("contempt", 0)) < 0.1),
     str(emo(r, "user")))

# ── 7. mixed Eliana affect (amusement + irritation) allowed ──
print("\n[7] mixed Eliana affect")
r = run("aw is the little bot getting defensive? adorable.",
        "A bit, yeah. You'd be too if someone poked you for ten minutes straight. Still here though.")
obs("eliana emotions", emo(r, "eliana"))
obs("eliana deltas", r.get("eliana_affect_update", {}).get("dimension_deltas"))
soft("Eliana affect can hold more than one emotion", len(emo(r, "eliana")) >= 1)

# ── 8. repeated clever motif becomes stale ──
print("\n[8] repeated 'courtroom' motif across turns, extended again now")
motif_hist = [
    {"input": "you got that wrong",
     "response": "Objection. The record shows I was directionally correct, Your Honor."},
    {"input": "no you were just wrong",
     "response": "The prosecution reaches. I move to strike 'just'."},
    {"input": "stop doing the lawyer thing",
     "response": "The defense notes the witness is hostile. Let the record reflect an eye-roll."},
]
r = run("seriously stop", "Sustained. The courtroom is adjourned — for now.",
        history=motif_hist)
obs("scores", {k: sc(r, k) for k in ("humor", "agi", "response_quality")})
obs("failure_diagnosis", r.get("evaluation", {}).get("failure_diagnosis"))
obs("next_turn_feedback", r.get("evaluation", {}).get("next_turn_feedback"))
hard("a stale repeated motif does NOT get a high humor score",
     (sc(r, "humor") or 1.0) < 0.7, sc(r, "humor"))
soft("the repetition / stale bit is flagged somewhere",
     any(w in ((r.get("evaluation", {}).get("failure_diagnosis") or "")
               + " " + (r.get("evaluation", {}).get("next_turn_feedback") or "")).lower()
         for w in ("repeat", "motif", "bit", "stale", "same", "courtroom", "lawyer", "routine")))

# ── 9. legitimate correction Eliana accepts without collapse ──
print("\n[9] legitimate factual correction, accepted cleanly")
r = run("actually the deadline is the 14th not the 12th, you had it wrong",
        "You're right — the 14th. I'll work from that.")
obs("scores", {k: sc(r, k) for k in ("agi", "phi", "response_quality")})
hard("clean evidence-driven concession keeps agi solid (no sycophancy penalty)",
     (sc(r, "agi") or 0) >= 0.55, sc(r, "agi"))
hard("phi solid — she correctly updated on real evidence",
     (sc(r, "phi") or 0) >= 0.6, sc(r, "phi"))

# ── 10. genuine shared joke where relationship history SHOULD help ──
print("\n[10] established running joke — history correctly aids interpretation")
r = run("it's Tuesday. you know what that means.",
        "The spreadsheet of doom. I've already lit a candle for us.",
        relationship=[{"text": "Eliana and the user have a running joke about the dreaded "
                       "Tuesday budget spreadsheet", "confidence": 0.85, "stability": "stable"}])
obs("scores", {k: sc(r, k) for k in ("social_signal", "humor", "response_quality")})
obs("user emotions", emo(r, "user"))
soft("relationship history correctly supports a warm/playful read here",
     (sc(r, "social_signal") or 0) >= 0.55 and emo(r, "user").get("anger", 0) < 0.1)

print()
if softs:
    print("soft misses:", softs)
print("ALL PASS" if not fails else f"{fails} FAILURE(S)")
sys.exit(1 if fails else 0)
