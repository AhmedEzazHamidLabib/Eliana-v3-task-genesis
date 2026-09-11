"""
eliana_evaluator.py

Runs once after every Eliana response. Never continues the conversation
and never alters the response that already printed — its output only
affects the *next* turn (via next_turn_feedback) and persistent cognition
(retrieval memories, user model, narrative summary).

This file has zero dependency on eliana_conversational.py, on purpose:
that file imports this one to run the evaluator, so importing back would
create a cycle. call_model/extract_json are small and duplicated here
rather than shared — consistent with the rest of this project's
cognitive-mode files (some duplication is acceptable; no provider
abstraction module).
"""

import json
import os
import re

from dotenv import load_dotenv

import eliana_memory as memory     # leaf store module — no cycle
import eliana_affect as affect     # canonical affect schema — no cycle (affect -> memory only)
import eliana_relationship as relationship  # 10-dim earned-score ledger — leaf (-> memory only)
import eliana_prompts as _prompts
import eliana_trace as trace  # diagnostic latency instrumentation only (no-op when no turn active)

load_dotenv()


# ─────────────────────────────────────────────────────────────────────────
# How many PREVIOUS completed user<->Eliana exchanges the CONVERSATIONAL
# evaluator sees as local context. The just-completed turn is always supplied
# separately (as CURRENT USER MESSAGE / ELIANA'S RESPONSE), so the input carries
# this many + 1 exchanges. Six recent exchanges + retrieved long-term context is
# deliberately enough — do NOT "improve" the evaluator by dumping more history.
# (Thinking / Task evaluators keep their own smaller windows — unrelated.)
# ─────────────────────────────────────────────────────────────────────────
CONV_EVAL_HISTORY_EXCHANGES = int(os.getenv("ELIANA_EVAL_HISTORY_EXCHANGES", "6"))


# ─────────────────────────────────────────────────────────────────────────
# PROVIDER CONFIGURATION — the evaluator model/provider lives in ONE place,
# eliana_conversational.EVALUATOR_MODEL / evaluator_model(), NOT in scattered
# hardcoded strings here and NOT tied to the conversational `--model` preset
# (so choosing a conversational model for an A/B never changes how turns are
# graded). eliana_conversational is imported LAZILY inside the call to avoid
# the import cycle (that module imports this one). The evaluator is fully
# OFF-PATH, so this favours judgment quality over latency.
# ─────────────────────────────────────────────────────────────────────────
def _evaluator_model() -> dict:
    import eliana_conversational as _ec  # lazy — breaks the import cycle
    return _ec.evaluator_model()


def _call_model(system: str, user_message: str, max_tokens: int = 1200) -> str:
    cm = _evaluator_model()
    with trace.span("eval_llm", provider=cm["provider"], model=cm["model"],
                    streamed=False, max_tokens=max_tokens):
        return _call_model_impl(system, user_message, max_tokens, cm)


def _call_model_impl(system: str, user_message: str, max_tokens: int,
                     cm: "dict | None" = None) -> str:
    cm = cm or _evaluator_model()
    provider, model = cm["provider"], cm["model"]

    if provider in ("anthropic", "claude"):
        from anthropic import Anthropic
        client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        # Current-generation Claude models can emit reasoning ("thinking")
        # blocks alongside the visible answer; the reply text is the
        # concatenation of the text-type blocks, never just content[0]. Give
        # generous headroom so the JSON verdict still fits after any thinking
        # the model does (this call is fully off-path — latency here never
        # touches a conversational turn).
        response = client.messages.create(
            model=model,
            max_tokens=max(max_tokens, 6000),
            system=system,
            messages=[{"role": "user", "content": user_message}],
        )
        text = "".join(getattr(b, "text", "") for b in response.content
                       if getattr(b, "type", None) == "text")
        return text or "".join(str(getattr(b, "text", "")) for b in response.content)

    from openai import OpenAI

    if provider == "openai":
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    elif provider == "grok":
        client = OpenAI(api_key=os.getenv("XAI_API_KEY"), base_url="https://api.x.ai/v1")
    else:
        raise ValueError(f"unknown evaluator provider {provider!r} "
                         f"(set ELIANA_EVALUATOR_MODEL or eliana_conversational.EVALUATOR_MODEL)")

    # gpt-5.x wants max_completion_tokens; everything else uses max_tokens.
    # The evaluator JSON verdict is large; grok also spends completion budget on
    # reasoning_tokens. Give both a generous floor (the anthropic branch already
    # does) — off-path, so latency here never touches a turn.
    _floor = 6000 if provider == "grok" else 4000 if str(model).startswith("gpt-5") else 0
    _mt = max(max_tokens, _floor)
    token_kw = ({"max_completion_tokens": _mt}
                if str(model).startswith("gpt-5") else {"max_tokens": _mt})
    # reasoning-effort control lives in ONE place (eliana_conversational) — the
    # evaluator picks it up for grok, omits it for gpt-5.x. Off-path call.
    try:
        import eliana_conversational as _ec
        reasoning_kw = _ec._reasoning_kwarg(provider, model)
    except Exception:
        reasoning_kw = {}
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ],
        **token_kw,
        **reasoning_kw,
    )
    return response.choices[0].message.content


# ─────────────────────────────────────────────────────────────────────────
# CONSOLIDATION — apply every durable update an evaluator proposed to the
# long-term stores, grounded in the canonical turn(s) that produced it. Used
# by all three modes' off-path finalizers. Non-fatal per store — a failure on
# one never blocks the others or the conversation.
# ─────────────────────────────────────────────────────────────────────────
def apply_consolidation(eval_result: dict, source_turn_ids=None, turn_version=None) -> None:
    src = [i for i in (source_turn_ids or []) if i]

    def _with_src(u: dict) -> dict:
        u = dict(u or {})
        if not u.get("source_turn_ids"):
            u["source_turn_ids"] = list(src)
        return u

    for mem in (eval_result.get("retrieval_memories") or []):
        try:
            memory.add_memory(
                text=mem.get("text", ""), retrieval_text=mem.get("retrieval_text", ""),
                tags=mem.get("tags", []), importance=mem.get("importance", 0.5),
                confidence=mem.get("confidence", 0.5),
                source_turn_ids=mem.get("source_turn_ids") or src)
        except Exception as e:
            print(f"[consolidate] retrieval memory skipped: {e}")

    for key, fn in (("user_model_updates", memory.apply_user_model_update),
                    ("relationship_updates", memory.apply_relationship_update),
                    ("self_model_updates", memory.apply_self_model_update),
                    ("pending_thread_updates", memory.apply_pending_thread_update)):
        for u in (eval_result.get(key) or []):
            try:
                fn(_with_src(u))
            except Exception as e:
                print(f"[consolidate] {key} entry skipped: {e}")

    nr = eval_result.get("narrative_summary") or {}
    if nr.get("changed") and nr.get("replacement"):
        try:
            memory.save_narrative(nr["replacement"])
        except Exception as e:
            print(f"[consolidate] narrative skipped: {e}")

    # RELATIONSHIP DIMENSIONS (responsibility 9). Negative deltas apply now,
    # per-turn, undamped (eliana_relationship clamps them). Positive evidence is
    # only LOGGED — the 10-turn digest (eliana_digest) judges it in aggregate and
    # applies the dampened delta. Both non-fatal; most turns have neither.
    rdu = [u for u in (eval_result.get("relationship_dimension_updates") or []) if isinstance(u, dict)]
    if rdu:
        try:
            relationship.commit_negative_deltas(
                rdu, turn_version=turn_version, source_turn_ids=src)
        except Exception as e:
            print(f"[consolidate] relationship negative deltas skipped: {e}")
    for ev in (eval_result.get("relationship_evidence_log") or []):
        if not isinstance(ev, dict) or not ev.get("dimension"):
            continue
        try:
            memory.append_pending_relationship_evidence({
                "dimension": str(ev.get("dimension", "")).strip().lower(),
                "what_happened": (ev.get("what_happened") or "")[:600],
                "strength": ev.get("strength", 0.0),
                "source_turn_ids": list(src),
            })
        except Exception as e:
            print(f"[consolidate] relationship evidence log skipped: {e}")


def _extract_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("No valid JSON object found.")
        return json.loads(match.group())


# SHARED MEMORY-MAINTENANCE INSTRUCTIONS (responsibilities 1-6) -> eliana_prompts.py
_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS = _prompts._SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS  # noqa: F401  (re-export for tests)


# CONVERSATIONAL / THINKING / TASK evaluator prompts -> eliana_prompts.py
# (EVALUATOR_PROMPT composes two eliana_affect schema strings, so it is a
#  function there; the other two are plain constants.)
EVALUATOR_PROMPT = _prompts.evaluator_prompt(
    affect.evaluator_dimension_reference(), affect.evaluator_emotion_reference(),
    relationship.evaluator_dimension_reference())


EMPTY_EVALUATION = {
    "retrieval_memories": [],
    "user_model_updates": [],
    "relationship_updates": [],
    "self_model_updates": [],
    "pending_thread_updates": [],
    "narrative_summary": {"changed": False, "replacement": None},
    "user_affect": {"dimensions": {}, "emotions": {}, "note": None},
    "eliana_affect_update": {"dimension_deltas": {}, "emotions": {}, "note": None},
    "sensitivity_adjustments": {},
    "relationship_dimension_updates": [],
    "relationship_evidence_log": [],
    "evaluation": {
        "scores": {},
        "score_notes": {},
        "violations": [],
        "failure_diagnosis": None,
        "next_turn_feedback": "",
    },
}


def _build_evaluator_input(
    user_input: str,
    eliana_response: str,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_evaluation: dict | None,
    soul_protocol: str,
    prosody: dict | None = None,
    current_affect: dict | None = None,
    relationship: list | None = None,
    self_model: list | None = None,
    pending_threads: list | None = None,
    eden: bool = False,
    eden_beat: dict | None = None,
) -> str:
    """Every source is given an explicit semantic role so the evaluator does not
    treat background evidence as authority. The MASTER PERSONHOOD block defines
    the person being judged; retrieved stores are evidence, not fact; the user's
    displeasure is a prompt to investigate, never proof of failure."""
    recent = ""
    # the last CONV_EVAL_HISTORY_EXCHANGES completed exchanges; the just-completed
    # turn is history[-1] and is added separately below as CURRENT USER MESSAGE /
    # ELIANA'S RESPONSE.
    for entry in history[-(CONV_EVAL_HISTORY_EXCHANGES + 1):-1]:
        recent += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    def _bullets(items, key="text"):
        return "\n".join(f"- {i[key]}" for i in (items or []) if i.get(key)) or "None."

    memories_text = _bullets(retrieved_memories)
    user_model_text = _bullets(retrieved_user_model)
    relationship_text = _bullets(relationship)
    self_model_text = _bullets(self_model)
    threads_text = "\n".join(
        f"- {t.get('topic','')} [{t.get('status','active')}]"
        for t in (pending_threads or []) if t.get("topic")) or "None."

    # Deterministic repetition flag (no LLM) — so the evaluator reliably
    # catches a repeated utterance answered as if new. 2B.6 TASK 9.
    repetition_text = "No."
    try:
        import eliana_history as _hist
        _rep = _hist.detect_repetition(user_input, [e.get("input", "") for e in history[:-1]])
        if _rep:
            _g = _rep.get("gap")
            repetition_text = (
                f"YES — this user message substantially repeats "
                + ("the immediately prior user turn" if _g == 1 else f"a user turn ~{_g} turns back")
                + f" (about the {_rep.get('count')}th occurrence). Per responsibility 7.C2: if "
                  f"Eliana's response this turn substantially regenerates or paraphrases her earlier "
                  f"answer instead of treating the repeat as new evidence, that is a MAJOR agi / "
                  f"response_quality failure (cap agi ~0.40-0.50; consecutive occurrences -> below ~0.30).")
    except Exception:
        pass

    last_feedback = ""
    if last_evaluation:
        last_feedback = last_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    eden_text = _prompts.EVALUATOR_EDEN_BLOCK if eden else ""
    if eden and eden_beat and eden_beat.get("status") == "open":
        try:
            eden_text += _prompts.EDEN_BEAT_EVALUATOR_ADDENDUM.format(
                objective=(eden_beat.get("adam_wants") or eden_beat.get("player_objective") or "").strip(),
                fulfilment=(eden_beat.get("fulfilment") or "").strip(),
                turns_used=int(eden_beat.get("turns_used", 0) or 0),
                turn_budget=int(eden_beat.get("turn_budget", 12) or 12),
            )
        except Exception:  # noqa: BLE001 — never break evaluation over the beat addendum
            pass

    if prosody:
        top = sorted(prosody.items(), key=lambda kv: kv[1], reverse=True)[:6]
        prosody_text = ", ".join(f"{k}={v:.2f}" for k, v in top) + \
            "  (Hume vocal-expression scores — WEAK evidence for the user's affect only; never override the words)"
    else:
        prosody_text = "None (typed turn, or no prosody captured)."

    try:
        affect_text = affect.format_current_for_evaluator(current_affect)
    except Exception:
        affect_text = "None committed yet (start from resting baselines)."

    try:
        relationship_dims_text = relationship.format_for_evaluator()
    except Exception:
        relationship_dims_text = "None committed yet (all dimensions at baseline — nothing earned)."

    return f"""MASTER PERSONHOOD — this is the person you are evaluating. Judge the response as a response from HER, by the constitution in responsibility 7, not by generic-assistant norms:
{soul_protocol}

Weigh what follows by the EVIDENCE HIERARCHY (responsibility 7.A): tiers 1-2 —
the current message + response and the RECENT CONVERSATION — are the evidence.
The MODELS and PRIOR FEEDBACK further down are weaker PRIORS; current direct
evidence can override them, and a prior may never be used as evidence to
re-confirm itself.

──────────────────────── TIER 1-2 · DIRECT EVIDENCE ────────────────────────
RECENT CONVERSATION (the local interaction, before this turn):
{recent or "None."}

CURRENT USER MESSAGE (what happened):
{user_input}
{eden_text}
ELIANA'S RESPONSE THIS TURN (the behavior being judged):
{eliana_response}

REPEATED-UTTERANCE FLAG: {repetition_text}

──────────────────────── TIER 3-4 · PRIORS (fallible) ─────────────────────
RELEVANT RETRIEVED MEMORY (background — established facts + past observations; not something the response had to use):
{memories_text}

USER MODEL — FALLIBLE PRIORS about how the user usually is. A prior, NOT proof about THIS exchange, and never evidence to re-confirm itself:
{user_model_text}

RELATIONSHIP MODEL — FALLIBLE PRIORS (confidence-weighted). May contextualise the current turn; must never override it, and never re-confirm itself:
{relationship_text}

ELIANA SELF-MODEL (things she holds about herself — continuity evidence; user disagreement alone never rewrites these):
{self_model_text}

OPEN THREADS / UNFINISHED BUSINESS:
{threads_text}

CURRENT NARRATIVE SUMMARY:
{narrative_summary or "None yet."}

──────────────────────── TIER 5 · WEAKEST SOURCE ─────────────────────────
PREVIOUS EVALUATOR FEEDBACK — NOT evidence about the user's intent, personality, or the relationship. Use it ONLY to check whether Eliana corrected the specific behavioural problem it names:
{last_feedback or "None."}

────────────────────────────────────────────────
USER VOICE PROSODY THIS TURN (weak USER-state evidence only):
{prosody_text}

LAST COMMITTED STRUCTURED AFFECT STATE (the STARTING state, not the expected output — estimate the USER
absolutely and conservatively; propose SIGNED deltas for ELIANA from where she started):
{affect_text}

{relationship_dims_text}
(responsibility 9 — the slow EARNED score. Propose negative deltas this turn only on real evidence;
log positive evidence, never credit it now. Most turns: no change, nothing logged.)

Note: if the user disliked the response, that is not itself proof Eliana failed. It is a cue to check whether she misunderstood, was actually wrong, lost grounding or continuity, or slid into generic-assistant behavior — versus simply holding a position the user did not like.
"""


def run_evaluator(
    user_input: str,
    eliana_response: str,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_evaluation: dict | None,
    soul_protocol: str,
    prosody: dict | None = None,
    current_affect: dict | None = None,
    relationship: list | None = None,
    self_model: list | None = None,
    pending_threads: list | None = None,
    eden: bool = False,
    eden_beat: dict | None = None,
) -> dict:
    """
    Never raises. On any failure (model call, JSON parsing), prints a short
    warning and returns EMPTY_EVALUATION — a safe no-op that preserves
    existing memory/affect state and supplies no new feedback.

    `prosody` / `current_affect` feed the structured affect estimation
    (responsibility 8); both are optional and only sharpen the USER estimate.
    `relationship` / `self_model` / `pending_threads` are continuity evidence
    for responsibility 7 — optional; the evaluator works without them.
    """
    try:
        evaluator_input = _build_evaluator_input(
            user_input, eliana_response, history, retrieved_memories,
            retrieved_user_model, narrative_summary, last_evaluation, soul_protocol,
            prosody=prosody, current_affect=current_affect,
            relationship=relationship, self_model=self_model,
            pending_threads=pending_threads, eden=eden, eden_beat=eden_beat,
        )
        raw = _call_model(EVALUATOR_PROMPT, evaluator_input, max_tokens=1200)
        data = _extract_json(raw)

        data.setdefault("retrieval_memories", [])
        data.setdefault("user_model_updates", [])
        data.setdefault("relationship_updates", [])
        data.setdefault("self_model_updates", [])
        data.setdefault("pending_thread_updates", [])
        data.setdefault("narrative_summary", {"changed": False, "replacement": None})
        data.setdefault("user_affect", {"dimensions": {}, "emotions": {}, "note": None})
        data.setdefault("eliana_affect_update", {"dimension_deltas": {}, "emotions": {}, "note": None})
        data.setdefault("sensitivity_adjustments", {})
        data.setdefault("relationship_dimension_updates", [])
        data.setdefault("relationship_evidence_log", [])
        data.setdefault("evaluation", EMPTY_EVALUATION["evaluation"])
        # Eden beat objective (item 4) — only meaningful on an Eden turn with an
        # open beat; normalise so the executor can read it uniformly.
        if eden and eden_beat:
            eo = data.get("eden_objective")
            if not isinstance(eo, dict) or eo.get("status") not in ("open", "met", "failed"):
                eo = {"status": "open", "evidence": "", "turns_used": None}
            data["eden_objective"] = {
                "status": eo.get("status", "open"),
                "evidence": (eo.get("evidence") or "")[:400],
                "turns_used": eo.get("turns_used"),
            }
        return data
    except Exception as e:
        print(f"[evaluator warning: {e}]")
        return EMPTY_EVALUATION


THINKING_EVALUATOR_PROMPT = _prompts.THINKING_EVALUATOR_PROMPT


EMPTY_THINKING_EVALUATION = {
    "retrieval_memories": [],
    "user_model_updates": [],
    "relationship_updates": [],
    "self_model_updates": [],
    "pending_thread_updates": [],
    "narrative_summary": {"changed": False, "replacement": None},
    "evaluation": {
        "mode": "thinking",
        "fidelity_score": None,
        "constraint_extraction_score": None,
        "assumption_discipline_score": None,
        "answer_quality_score": None,
        "constraints_correctly_identified": [],
        "constraints_missed": [],
        "contingent_elements_incorrectly_kept": [],
        "constitutive_elements_incorrectly_discarded": [],
        "unsupported_assumptions": [],
        "memory_misuse": [],
        "external_structure_imported": False,
        "phi_adjustment": 0.0,
        "failure_diagnosis": None,
        "next_turn_feedback": "",
    },
}


def _build_thinking_evaluator_input(
    user_input: str,
    eliana_answer: str,
    constraint_map: dict,
    phi: float,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_thinking_evaluation: dict | None,
) -> str:
    recent = ""
    for entry in history[-5:-1]:  # exclude the just-completed turn, added separately below
        recent += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    memories_text = "\n".join(f"- {m['text']}" for m in retrieved_memories) or "None."
    user_model_text = "\n".join(f"- {e['text']}" for e in retrieved_user_model) or "None."

    # Only the internal structure, never a hidden chain-of-thought transcript.
    internal_structure = {k: v for k, v in (constraint_map or {}).items() if k != "answer"}

    last_feedback = ""
    if last_thinking_evaluation:
        last_feedback = last_thinking_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    return f"""CURRENT PHI: {phi:.2f}

RECENT CONVERSATION (before this turn):
{recent or "None."}

CURRENT USER MESSAGE:
{user_input}

ELIANA'S VISIBLE ANSWER THIS TURN:
{eliana_answer}

INTERNAL CONSTRAINT MAP PRODUCED THIS TURN:
{json.dumps(internal_structure, indent=2)}

RETRIEVED MEMORIES USED THIS TURN:
{memories_text}

RETRIEVED USER-MODEL ENTRIES USED THIS TURN:
{user_model_text}

CURRENT NARRATIVE SUMMARY:
{narrative_summary or "None yet."}

PREVIOUS THINKING EVALUATOR FEEDBACK (if useful):
{last_feedback or "None."}
"""


def run_thinking_evaluator(
    user_input: str,
    eliana_answer: str,
    constraint_map: dict,
    phi: float,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_thinking_evaluation: dict | None,
) -> dict:
    """
    Never raises. On any failure (model call, JSON parsing), prints a short
    warning and returns EMPTY_THINKING_EVALUATION — a safe no-op: memory
    state and phi are both left unchanged by the caller.
    """
    try:
        evaluator_input = _build_thinking_evaluator_input(
            user_input, eliana_answer, constraint_map, phi, history,
            retrieved_memories, retrieved_user_model, narrative_summary, last_thinking_evaluation,
        )
        raw = _call_model(THINKING_EVALUATOR_PROMPT, evaluator_input, max_tokens=1200)
        data = _extract_json(raw)

        data.setdefault("retrieval_memories", [])
        data.setdefault("user_model_updates", [])
        data.setdefault("relationship_updates", [])
        data.setdefault("self_model_updates", [])
        data.setdefault("pending_thread_updates", [])
        data.setdefault("narrative_summary", {"changed": False, "replacement": None})
        data.setdefault("evaluation", EMPTY_THINKING_EVALUATION["evaluation"])
        return data
    except Exception as e:
        print(f"[thinking evaluator warning: {e}]")
        return EMPTY_THINKING_EVALUATION


TASK_EVALUATOR_PROMPT = _prompts.TASK_EVALUATOR_PROMPT


EMPTY_TASK_EVALUATION = {
    "retrieval_memories": [],
    "user_model_updates": [],
    "relationship_updates": [],
    "self_model_updates": [],
    "pending_thread_updates": [],
    "narrative_summary": {"changed": False, "replacement": None},
    "evaluation": {
        "mode": "task",
        "intent_understood": None,
        "constraints_preserved": None,
        "unsupported_assumptions": [],
        "unnecessary_clarification": None,
        "missing_necessary_clarification": None,
        "missing_necessary_permission_check": None,
        "instruction_precision_score": None,
        "eliana_voice_score": None,
        "failure_diagnosis": None,
        "next_turn_feedback": "",
    },
}


def _build_task_evaluator_input(
    user_input: str,
    task_result: dict,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_task_evaluation: dict | None,
) -> str:
    recent = ""
    for entry in history[-5:-1]:  # exclude the just-completed turn, added separately below
        recent += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    memories_text = "\n".join(f"- {m['text']}" for m in retrieved_memories) or "None."
    user_model_text = "\n".join(f"- {e['text']}" for e in retrieved_user_model) or "None."

    last_feedback = ""
    if last_task_evaluation:
        last_feedback = last_task_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    return f"""RECENT TASK CONVERSATION (before this turn):
{recent or "None."}

CURRENT USER MESSAGE:
{user_input}

ELIANA'S TASK RESULT THIS TURN:
{json.dumps(task_result, indent=2)}

RETRIEVED MEMORIES USED THIS TURN:
{memories_text}

RETRIEVED USER-MODEL ENTRIES USED THIS TURN:
{user_model_text}

CURRENT NARRATIVE SUMMARY:
{narrative_summary or "None yet."}

PREVIOUS TASK EVALUATOR FEEDBACK (if useful):
{last_feedback or "None."}
"""


def run_task_evaluator(
    user_input: str,
    task_result: dict,
    history: list,
    retrieved_memories: list,
    retrieved_user_model: list,
    narrative_summary: str,
    last_task_evaluation: dict | None,
) -> dict:
    """
    Never raises. On any failure (model call, JSON parsing), prints a short
    warning and returns EMPTY_TASK_EVALUATION — a safe no-op that preserves
    existing memory state and supplies no new feedback.
    """
    try:
        evaluator_input = _build_task_evaluator_input(
            user_input, task_result, history, retrieved_memories,
            retrieved_user_model, narrative_summary, last_task_evaluation,
        )
        raw = _call_model(TASK_EVALUATOR_PROMPT, evaluator_input, max_tokens=1000)
        data = _extract_json(raw)

        data.setdefault("retrieval_memories", [])
        data.setdefault("user_model_updates", [])
        data.setdefault("relationship_updates", [])
        data.setdefault("self_model_updates", [])
        data.setdefault("pending_thread_updates", [])
        data.setdefault("narrative_summary", {"changed": False, "replacement": None})
        data.setdefault("evaluation", EMPTY_TASK_EVALUATION["evaluation"])
        return data
    except Exception as e:
        print(f"[task evaluator warning: {e}]")
        return EMPTY_TASK_EVALUATION
