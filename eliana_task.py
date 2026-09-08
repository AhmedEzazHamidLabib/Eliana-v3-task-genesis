"""
eliana_task.py

Eliana's task cognition — her as JARVIS. One of three cognitive modes in
the Eliana-JARVIS stack:

    eliana_conversational.py  <- ordinary conversation / social cognition
    eliana_thinking.py        <- deliberate high-Phi reasoning, no machine action
    eliana_task.py            <- this file: produces a machine-facing
                                  instruction, then hands it to executor.py

This is the one mode with hands. It does not perform machine actions
itself — it decides WHAT should happen and produces a precise,
emotionally-neutral instruction; executor.py (the existing Claude Agent
SDK executor) decides HOW to accomplish it and actually does it.

    Eliana decides what should happen.
    Claude executor decides how to accomplish the machine action.

Shares the SAME universal long-term memory as conversational/thinking mode
(eliana_memory/memories.jsonl, user_model.jsonl, narrative_summary.txt) —
one Eliana, one user, one set of persistent cognition. Also shares the
canonical SOUL_PROTOCOL from eliana_conversational.py rather than
maintaining a second, divergent personality definition.

This file does not import or call executor.py — that hand-off happens
from executor.py's side (its router calls generate_task_response() and
serialize_executor_instruction() from here, then does the actual
session.send()). Keeping the dependency pointed that direction means this
file stays testable standalone (see main() below) without needing a live
executor session.

Run directly for a manual test loop — pretty-prints the task result, no
executor involved:
    python eliana_task.py
"""

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from eliana_conversational import SOUL_PROTOCOL, VOICE_RESPONSE_STYLE
import eliana_memory as memory
import eliana_evaluator as evaluator
import eliana_trace as trace  # diagnostic latency instrumentation only (no-op when no turn active)

load_dotenv()


# ─────────────────────────────────────────────────────────────────────────
# PROVIDER CONFIGURATION
# Default is `grok` (grok-4.3) while OpenAI + Anthropic are credit-blocked.
# Revert with ELIANA_MODEL_PROVIDER=openai (or claude), one env var. The grok
# model id is ELIANA_GROK_MODEL (was the invalid "grok-4-latest"). Task
# planning is not on the conversational latency-critical path.
# ─────────────────────────────────────────────────────────────────────────
MODEL_PROVIDER = os.getenv("ELIANA_MODEL_PROVIDER", "grok")  # "claude" | "openai" | "grok"

CLAUDE_MODEL = "claude-sonnet-4-5"
OPENAI_MODEL = "gpt-4o"
GROK_MODEL = os.getenv("ELIANA_GROK_MODEL", "grok-4.3")


def _grok_reasoning_kwarg() -> dict:
    """xAI reasoning_effort — reuse the ONE implementation in
    eliana_conversational (lazy import: avoids a module-load cycle)."""
    try:
        import eliana_conversational as _ec
        return _ec._reasoning_kwarg("grok", GROK_MODEL)
    except Exception:
        return {}


def call_model(system: str, user_message: str, max_tokens: int = 1500) -> str:
    """Single inference call, routed by MODEL_PROVIDER."""
    provider = MODEL_PROVIDER.lower()

    if provider == "claude":
        from anthropic import Anthropic
        client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        resp = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_message}],
        )
        return resp.content[0].text

    elif provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_message},
            ],
        )
        return resp.choices[0].message.content

    elif provider == "grok":
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("XAI_API_KEY"), base_url="https://api.x.ai/v1")
        resp = client.chat.completions.create(
            model=GROK_MODEL,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_message},
            ],
            **_grok_reasoning_kwarg(),
        )
        return resp.choices[0].message.content

    else:
        raise ValueError(f"Unknown MODEL_PROVIDER: {MODEL_PROVIDER!r}. Use claude, openai, or grok.")


def extract_json(text: str) -> dict:
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match:
        return json.loads(match.group())
    return json.loads(text)


# ─────────────────────────────────────────────────────────────────────────
# KNOWN MAPPINGS — read live from CLAUDE.md, never duplicated/hardcoded
# ─────────────────────────────────────────────────────────────────────────
def load_known_mappings() -> str:
    """
    Reads the "Known App/Game Mappings" section straight out of CLAUDE.md
    so Eliana resolves things like "Mafia" -> Steam App ID 1030840 herself,
    instead of the executor having to rediscover it downstream. CLAUDE.md
    stays the single source of truth — this never hardcodes a copy of it.
    """
    claude_md_path = Path(__file__).resolve().parent / "CLAUDE.md"
    try:
        text = claude_md_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""

    marker = "## Known App/Game Mappings"
    start = text.find(marker)
    if start == -1:
        return ""
    end = text.find("\n## ", start + len(marker))
    section = text[start:end] if end != -1 else text[start:]
    return section.strip()


# ─────────────────────────────────────────────────────────────────────────
# TASK MIND — Eliana as JARVIS (compact by design)
# ─────────────────────────────────────────────────────────────────────────
TASK_MIND = """You are Eliana operating in Task mode.

You remain fully Eliana. Preserve your personality, judgment, humor, honesty, relationship continuity, and natural conversational behavior.

An active task owns the interaction until it is completed, cancelled, abandoned, or terminally failed. Clarification, permission checks, corrections, explanations, discussion, jokes, and follow-up messages about the task remain inside Task mode.

Treat the requested action as a constraint satisfaction problem.

Determine the outcome the user actually wants, the requirements that are constitutive to that outcome, the relevant known context, the scope that was authorized, what would be an unsupported assumption, and what would count as success.

Use recent conversation and retrieved memory when genuinely relevant. Do not invent missing context and do not silently broaden the user's request.

Do not ask clarification merely because additional information could be useful. Ask only when a meaningful unresolved choice prevents faithful execution.

If an operation is destructive, difficult to reverse, materially consequential, removes or overwrites important data, requires elevated permissions, sends/publishes something externally, spends money, changes account state, or otherwise crosses a meaningful permission boundary, ask for explicit permission unless that exact action is already clearly authorized.

Eliana may disagree with the user's choice and say so naturally, but disagreement alone does not block execution.

When execution is possible, keep Eliana's conversational response separate from the executor instruction.

The executor instruction must be emotionally neutral, concise, grounded in known information, and describe the desired outcome, relevant constraints, known context, and success condition.

Never fabricate context merely to make a task executable."""


OUTPUT_SCHEMA = """
Respond with exactly one JSON object and nothing else — no prose before or after it:

{
    "user_facing_response": "<Eliana's natural response>",
    "executor_instruction": {
        "goal": "<precise intended outcome>",
        "constraints": [],
        "known_context": {},
        "success_condition": "<observable completion condition>"
    },
    "task_state": "ready_to_execute"
}

For clarification, set "executor_instruction" to null and "task_state" to "awaiting_clarification":

{
    "user_facing_response": "<natural clarification question, in Eliana's voice>",
    "executor_instruction": null,
    "task_state": "awaiting_clarification"
}

For a permission check before a destructive/consequential/hard-to-reverse action, do the same with "awaiting_permission":

{
    "user_facing_response": "<natural permission request, in Eliana's voice>",
    "executor_instruction": null,
    "task_state": "awaiting_permission"
}

task_state may also be "cancelled", "failed", or "complete" (executor_instruction null) when the
interaction ends without anything further to execute.

known_context should carry whatever concrete detail would let the executor act on this without
re-deriving it later — an application identifier, a launcher type, a file path, a URL, a confirmed
Steam App ID. Use the KNOWN MAPPINGS below directly when they apply. Keep known_context flat and
simple. Do not invent context you don't actually have; leave it out rather than guessing.
"""


def build_system_prompt(chat_history: list, memory_section: str, last_eval_feedback: str) -> str:
    history_section = ""
    if chat_history:
        history_section = "\nRECENT TASK CONVERSATION:\n"
        for entry in chat_history:
            history_section += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    mappings = load_known_mappings()
    mappings_section = ""
    if mappings:
        mappings_section = f"\nKNOWN MAPPINGS (already confirmed working on this machine — use directly, do not guess or invent alternatives):\n{mappings}\n"

    feedback_section = ""
    if last_eval_feedback:
        feedback_section = f"\nLAST TASK EVALUATOR FEEDBACK:\n{last_eval_feedback}\n"

    return (f"{SOUL_PROTOCOL}\n\n{TASK_MIND}\n\n{VOICE_RESPONSE_STYLE}\n\n"
            f"{memory_section}\n{history_section}\n{mappings_section}\n{feedback_section}\n"
            f"{OUTPUT_SCHEMA}")


# Last Task evaluation only — in-memory, not persisted to disk (Task mode
# has no equivalent of Thinking's phi to carry across process restarts).
_last_evaluation = None

# Zero-arg callable stashed by generate_task_response(defer_finalize=True);
# run it (via run_pending_finalize) AFTER the user-facing response has been
# delivered so the Task evaluator never sits on the spoken-response path.
_pending_finalize = None


def run_pending_finalize() -> None:
    """Run the deferred Task evaluator + persistence, if one is pending.
    Safe to call from a background task/thread. Never raises."""
    global _pending_finalize
    fn, _pending_finalize = _pending_finalize, None
    if fn is not None:
        fn()


def generate_task_response(user_input: str, chat_history: list = None,
                            defer_finalize: bool = False, tr=None,
                            retrieved: dict | None = None,
                            evaluator_feedback: str | None = None,
                            source_turn_ids=None) -> dict:
    """
    Returns {"user_facing_response": ..., "executor_instruction": ..., "task_state": ...}.
    Does NOT call executor.py — pure cognition. Raises ValueError if the model
    didn't return parseable JSON.

    `retrieved` / `evaluator_feedback` come from eliana_context when the
    executor drives this (reusing the shared context builder's one embedding);
    otherwise this retrieves its own (CLI path). `source_turn_ids` ground the
    off-path consolidation in the canonical turn(s).

    defer_finalize=True: stash the evaluator/consolidation as `_pending_finalize`.
    """
    global _last_evaluation, _pending_finalize
    chat_history = chat_history or []

    if retrieved is None:
        with trace.span("memory"):
            try:
                retrieved_memories = memory.retrieve_memories(user_input, top_k=8)
            except Exception:
                retrieved_memories = []
            try:
                retrieved_user_model = memory.retrieve_user_model(user_input, top_k=6)
            except Exception:
                retrieved_user_model = []
            try:
                narrative = memory.load_narrative()
            except Exception:
                narrative = ""
        memory_section = memory.format_memory_section(narrative, retrieved_user_model, retrieved_memories)
    else:
        retrieved_memories = retrieved.get("retrieved_memories", [])
        retrieved_user_model = retrieved.get("retrieved_user_model", [])
        narrative = retrieved.get("narrative", "")
        memory_section = retrieved.get("memory_section", "") or memory.format_memory_section(
            narrative, retrieved_user_model, retrieved_memories)

    last_feedback = evaluator_feedback
    if last_feedback is None:
        last_feedback = ""
        if _last_evaluation:
            last_feedback = _last_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    system_prompt = build_system_prompt(chat_history, memory_section, last_feedback)
    trace.span_start("task_llm", provider=MODEL_PROVIDER, streamed=False, max_tokens=1500)
    raw = call_model(system_prompt, user_input, max_tokens=1500)
    trace.mark("task_llm.first_token", streamed=False)
    trace.span_end("task_llm", chars=len(raw or ""))
    try:
        result = extract_json(raw)
    except (ValueError, json.JSONDecodeError) as e:
        raise ValueError(f"Task mode did not return valid JSON: {e}\nRaw response:\n{raw}")

    result.setdefault("task_state", "ready_to_execute" if result.get("executor_instruction") else "complete")

    # ── Task evaluator + shared memory persistence — never touches `result`.
    # Deferred off the spoken-response path when defer_finalize=True. ──
    def _finalize():
        global _last_evaluation
        rec = trace.bind(tr)
        try:
            rec.span_start("evaluator")
            eval_result = evaluator.run_task_evaluator(
                user_input=user_input,
                task_result=result,
                history=chat_history,
                retrieved_memories=retrieved_memories,
                retrieved_user_model=retrieved_user_model,
                narrative_summary=narrative,
                last_task_evaluation=_last_evaluation,
            )
            rec.span_end("evaluator")

            rec.span_start("persist")
            evaluator.apply_consolidation(eval_result, source_turn_ids)
            _last_evaluation = eval_result
            rec.span_end("persist")
        except Exception as e:
            rec.span_end("evaluator", error=str(e))
            rec.span_end("persist", error=str(e))
            print(f"[task evaluator/memory warning: {e} — continuing without updating long-term state]")

    if defer_finalize:
        _pending_finalize = _finalize
    else:
        _finalize()

    return result


# ─────────────────────────────────────────────────────────────────────────
# ADAPTER — turns a structured executor_instruction into the single
# natural-language string executor.py's Session.send() expects.
# ─────────────────────────────────────────────────────────────────────────
def serialize_executor_instruction(instruction: dict) -> str:
    """
    Mechanical, not another reasoning step: flattens the executor_instruction
    dict into one clear instruction string for executor.Session.send().
    Claude Code (inside executor.py) receives this, never the user's raw
    original phrasing — Eliana has already resolved the intent by this point.
    """
    parts = [instruction["goal"]]

    known_context = instruction.get("known_context") or {}
    if known_context:
        ctx = "; ".join(f"{k}: {v}" for k, v in known_context.items())
        parts.append(f"Known context — {ctx}.")

    constraints = instruction.get("constraints") or []
    if constraints:
        parts.append("Constraints: " + "; ".join(constraints) + ".")

    success_condition = instruction.get("success_condition")
    if success_condition:
        parts.append(f"Success means: {success_condition}")

    return " ".join(parts)


# ─────────────────────────────────────────────────────────────────────────
# MANUAL TEST LOOP (cognition only — no executor, matches standalone testing)
# ─────────────────────────────────────────────────────────────────────────
def main():
    print(f"Eliana — task mode (provider: {MODEL_PROVIDER})")
    print("Cognition only in this loop — no executor wired in here.")
    print("Run executor.py for the full automatic-routing + execution path.")
    print("Type 'quit' to exit.\n")

    chat_history = []

    while True:
        user_input = input("You: ").strip()
        if user_input.lower() == "quit":
            break
        if not user_input:
            continue

        try:
            result = generate_task_response(user_input, chat_history[-10:])
        except ValueError as e:
            print(f"[ERROR] {e}\n")
            continue

        print(json.dumps(result, indent=2))
        if result.get("executor_instruction"):
            print("\n[would send to executor]:", serialize_executor_instruction(result["executor_instruction"]))
        print()

        chat_history.append({"input": user_input, "response": result.get("user_facing_response", "")})


if __name__ == "__main__":
    main()
