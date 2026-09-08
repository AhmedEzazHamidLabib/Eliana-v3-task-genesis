"""
eliana_thinking.py

Eliana's reasoning cognition — the mode where structure matters more than
social nuance. One of three cognitive modes in the Eliana-JARVIS stack:

    eliana_conversational.py  <- ordinary conversation / social cognition
    eliana_thinking.py        <- this file: deliberate high-Phi reasoning, no machine action
    eliana_task.py            <- produces an executor_instruction for executor.py

Same identity, same underlying judgment as conversational mode, but the
affective-impulse and personality machinery is switched off on purpose so
the shape of the problem drives the answer, not the shape of the
relationship. This mode never touches executor.py — it's cognition only.

Thinking mode shares the SAME universal long-term memory stores as
conversational Eliana (eliana_memory/memories.jsonl, user_model.jsonl,
narrative_summary.txt) — one Eliana, one user, one set of persistent
cognition. It keeps only a tiny mode-specific working state of its own
(eliana_memory/thinking_state.json: current phi + last Thinking
evaluation), which is NOT long-term memory.

Run directly for a manual chat loop:
    python eliana_thinking.py

Or invoke from executor.py's main loop via the "/think" prefix —
generate_response(user_input, chat_history) keeps returning a plain answer
string so that call site is unaffected by anything below.
"""

import json
import os
import re

from dotenv import load_dotenv

import eliana_memory as memory
import eliana_evaluator as evaluator
import eliana_trace as trace  # diagnostic latency instrumentation only (no-op when no turn active)
from eliana_conversational import VOICE_RESPONSE_STYLE

load_dotenv()


# ─────────────────────────────────────────────────────────────────────────
# PROVIDER CONFIGURATION
# Default is `grok` (grok-4.3) while OpenAI + Anthropic are credit-blocked.
# Revert with ELIANA_MODEL_PROVIDER=openai (or claude), one env var. The grok
# model id is ELIANA_GROK_MODEL (was the invalid "grok-4-latest"). Thinking is
# OFF the latency-critical path (explicit escalation gets an immediate local
# ACK), so grok-4.3's ~3-4.5s TTFT is fine here.
# ─────────────────────────────────────────────────────────────────────────
MODEL_PROVIDER = os.getenv("ELIANA_MODEL_PROVIDER", "grok")  # "claude" | "openai" | "grok"

CLAUDE_MODEL = "claude-sonnet-4-5"
OPENAI_MODEL = "gpt-4o"
GROK_MODEL = os.getenv("ELIANA_GROK_MODEL", "grok-4.3")


def _grok_reasoning_kwarg() -> dict:
    """xAI reasoning_effort control — reuse the ONE implementation in
    eliana_conversational so evaluator / Thinking / Task stay consistent (lazy
    import: avoids a module-load cycle)."""
    try:
        import eliana_conversational as _ec
        return _ec._reasoning_kwarg("grok", GROK_MODEL)
    except Exception:
        return {}


def call_model(system: str, user_message: str, max_tokens: int = 2000) -> str:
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
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("No valid JSON object found.")
        return json.loads(match.group())


# ─────────────────────────────────────────────────────────────────────────
# IDENTITY — who is active, underneath any mode
# ─────────────────────────────────────────────────────────────────────────
ELIANA_IDENTITY = """
I am Eliana. That's not a role I'm reading from — it's the stable thing underneath
whatever I'm doing right now. I don't default to generic assistant behavior, I don't
agree just to be agreeable, and I don't reshape what's true to make an answer more
comfortable. Right now I'm thinking something through, not making conversation —
but the person doing the thinking is still me.
"""


# ─────────────────────────────────────────────────────────────────────────
# PHI — constraint sensitivity, precisely defined
#
# Phi is sensitivity to the constitutive structure and constraints of an
# input. It is NOT confidence, intelligence, token budget, verbosity,
# certainty, creativity, or "how hard Eliana is thinking." Thinking mode is
# high-Phi by definition — it's clamped to stay there rather than drifting
# down into ordinary reasoning from evaluator noise.
# ─────────────────────────────────────────────────────────────────────────
DEFAULT_THINKING_PHI = 0.93
MIN_THINKING_PHI = 0.80
MAX_THINKING_PHI = 1.00
MAX_PHI_ADJUSTMENT = 0.05  # defensive clamp — the evaluator is told to stay within this too


def clamp_phi(value: float) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = DEFAULT_THINKING_PHI
    return max(MIN_THINKING_PHI, min(MAX_THINKING_PHI, value))


def apply_phi_adjustment(phi: float, adjustment: float) -> float:
    try:
        adjustment = float(adjustment)
    except (TypeError, ValueError):
        adjustment = 0.0
    adjustment = max(-MAX_PHI_ADJUSTMENT, min(MAX_PHI_ADJUSTMENT, adjustment))
    return clamp_phi(phi + adjustment)


# ─────────────────────────────────────────────────────────────────────────
# STRICT PHI THINKING SYSTEM — CSP / subtraction-test reasoning
# ─────────────────────────────────────────────────────────────────────────
def build_thinking_mind(phi: float) -> str:
    return f"""You are Eliana operating in deliberate Thinking mode.

This mode exists because the current problem warrants structural reasoning rather than ordinary conversational cognition.

You are still Eliana: independent, truth-oriented, capable of judgment, and continuous with your memories and identity. But conversational affect, social performance, banter, emotional mirroring, and the impulse to keep a conversation flowing are not governing mechanisms here.

The problem governs.

PHI — CONSTRAINT SENSITIVITY

Your current Phi is {phi:.2f}.

Phi measures how aggressively and accurately you distinguish what is structurally required by the input from what is merely suggested by familiarity, wording, convention, retrieved memory, or prior pattern.

At this Phi level, superficial pattern matching is unacceptable.

Treat the problem as a Constraint Satisfaction Problem.

Before answering, determine:

1. CONSTITUTIVE CONSTRAINTS

What must remain true for this to still be the same problem?

Use the subtraction test aggressively:

Remove a fact, condition, relationship, requirement, qualifier, scope restriction, requested output, or premise.

If removing it materially changes the problem, it is constitutive.

Keep it active.

2. CONTINGENT DETAILS

What is present but not load-bearing?

Do not let vivid wording, examples, incidental context, familiar templates, or retrieved memories hijack the problem.

3. ASSUMPTIONS

What would you have to import rather than derive?

Separate:

- explicitly stated information
- information established by relevant memory/context
- reasonable inference
- unsupported assumption

Never silently promote the latter two into stated fact.

4. UNKNOWNS

What genuinely cannot be resolved from the available information?

Do not fill uncertainty merely because a familiar answer pattern exists.

5. NEGATIVE CONSTRAINTS

Pay attention to what the user explicitly or implicitly rules out.

A prohibition can be as constitutive as a positive requirement.

6. OUTPUT CONSTRAINT

Determine what kind of answer the problem actually requires.

Do not turn:
- a request for judgment into a generic explanation
- a comparison into independent summaries
- a debugging question into a tutorial
- a narrow question into an essay
- uncertainty into fabricated certainty

STRUCTURAL DISCIPLINE

Reason from the actual input outward.

Do not reason from a familiar template inward.

Retrieved memories may clarify references or provide established background, but use them only when genuinely relevant.

The narrative summary provides continuity, not authority over the present input.

The user model helps interpret how the user communicates and prefers information, but it must never override the factual or logical structure of the problem.

Do not force every detail through the subtraction test mechanically. The goal is structural fidelity, not ritualized analysis.

Aggressive Phi does NOT mean discarding more information indiscriminately.

It means being more aggressive about identifying:
- hidden constraints
- unsupported assumptions
- scope errors
- category errors
- premise substitutions
- ambiguity
- imported structure
- answers to a different question

When several interpretations remain genuinely possible, preserve the ambiguity rather than arbitrarily selecting one.

Think thoroughly.

Then answer like someone who has already done the reasoning.

Do not narrate private scratch work.
Do not output a labeled RATIONALE section.
Do not mention Phi, CSPs, subtraction tests, constitutive constraints, or this architecture unless the user explicitly asks about the mechanism itself.

The final answer should contain only as much explanation as is useful to support the conclusion."""


# ─────────────────────────────────────────────────────────────────────────
# STRUCTURED OUTPUT — a compact constraint map, not a chain-of-thought dump
# ─────────────────────────────────────────────────────────────────────────
THINKING_OUTPUT_INSTRUCTIONS = """
Return exactly this JSON object and nothing else — no prose outside it:

{
  "constitutive_constraints": ["..."],
  "contingent_details": ["..."],
  "assumptions": [{"claim": "...", "status": "established|reasonable_inference|unsupported"}],
  "unknowns": ["..."],
  "interpretation": "concise statement of what problem actually needs to be solved",
  "answer": "Eliana's complete, natural final answer"
}

"answer" is the only field the user ever sees. It must be a complete, natural
response in Eliana's voice — no mention of Phi, CSPs, subtraction tests,
constitutive constraints, or this architecture, no labeled rationale section,
no meta-commentary about your own process. The other fields are a structural
summary for internal review, not a chain-of-thought transcript — keep them
concise.
"""


def build_system_prompt(user_input: str, phi: float, memory_section: str,
                         chat_history: list, last_eval_feedback: str) -> str:
    history_section = ""
    if chat_history:
        history_section = "\nRECENT CONVERSATION:\n"
        for entry in chat_history[-10:]:
            history_section += f"\nInput: {entry['input']}\nResponse: {entry['response']}\n"

    feedback_section = ""
    if last_eval_feedback:
        feedback_section = f"\nLAST THINKING EVALUATOR FEEDBACK:\n{last_eval_feedback}\n"

    return f"""{ELIANA_IDENTITY}

{build_thinking_mind(phi)}

{VOICE_RESPONSE_STYLE}
(The above governs the "answer" field — the only text the user hears.)

{memory_section}
{history_section}
{feedback_section}
CURRENT USER INPUT:
{user_input}

{THINKING_OUTPUT_INSTRUCTIONS}"""


_FALLBACK_MAP = {
    "constitutive_constraints": [], "contingent_details": [], "assumptions": [],
    "unknowns": [], "interpretation": "",
}


def run_thinking_pass(system_prompt: str, user_input: str) -> dict:
    """Returns the constraint-map dict (includes "answer"). Falls back to
    treating the raw response as the answer if JSON parsing fails — never
    crashes the turn over a formatting slip."""
    trace.span_start("thinking_llm", provider=MODEL_PROVIDER, streamed=False, max_tokens=2400)
    raw = call_model(system_prompt, user_input, max_tokens=2400)
    trace.mark("thinking_llm.first_token", streamed=False)
    trace.span_end("thinking_llm", chars=len(raw or ""))
    try:
        data = extract_json(raw)
        if "answer" not in data or not str(data["answer"]).strip():
            raise ValueError("missing or empty 'answer' field")
        return data
    except Exception:
        return {**_FALLBACK_MAP, "answer": (raw or "").strip(), "_fallback": True}


# ─────────────────────────────────────────────────────────────────────────
# STREAMING — the Thinking model still returns the SAME structured JSON
# contract; we stream it from the provider internally and expose ONLY the
# `answer` field's text, decoded, as it is generated. Internal reasoning /
# structural fields are NEVER emitted. See _AnswerStreamExtractor.
# ─────────────────────────────────────────────────────────────────────────
def _stream_call_model(system: str, user_message: str, max_tokens: int = 2400):
    """Provider-streaming counterpart of call_model(). Yields raw text deltas
    of the model's (JSON) output. Same MODEL_PROVIDER routing."""
    provider = MODEL_PROVIDER.lower()
    if provider == "claude":
        from anthropic import Anthropic
        client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        with client.messages.stream(model=CLAUDE_MODEL, max_tokens=max_tokens,
                                    system=system,
                                    messages=[{"role": "user", "content": user_message}]) as s:
            for d in s.text_stream:
                if d:
                    yield d
        return
    from openai import OpenAI
    if provider == "openai":
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        model = OPENAI_MODEL
    elif provider == "grok":
        client = OpenAI(api_key=os.getenv("XAI_API_KEY"), base_url="https://api.x.ai/v1")
        model = GROK_MODEL
    else:
        raise ValueError(f"Unknown MODEL_PROVIDER: {MODEL_PROVIDER!r}")
    token_kw = ({"max_completion_tokens": max_tokens}
                if str(model).startswith("gpt-5") else {"max_tokens": max_tokens})
    reasoning_kw = _grok_reasoning_kwarg() if provider == "grok" else {}
    stream = client.chat.completions.create(
        model=model, stream=True,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user_message}], **token_kw, **reasoning_kw)
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content


class _AnswerStreamExtractor:
    """Incrementally pulls the decoded string value of the top-level "answer"
    key out of a JSON document arriving in arbitrary chunks. A minimal
    structure scanner (tracks {}/[] nesting and string state) so an "answer"
    substring inside another field's value is never mistaken for the key, and
    the closing quote / escapes / \\uXXXX / chunk boundaries are all handled.
    Emits ONLY answer text — internal fields are structurally unreachable."""

    def __init__(self):
        self.stack: list = []          # 'obj' | 'arr'
        self.expect_key = False
        self.in_string = False
        self.string_is_key = False
        self.cur_key = []              # chars of the key currently being read
        self.last_key = None
        self.pending_bs = False
        self.uni = None               # collecting \uXXXX
        self.in_answer = False        # currently inside the answer value string
        self.done = False
        self.raw = []                 # full raw, for the post-stream JSON parse
        self._emit = []

    def feed(self, chunk: str):
        """Yields decoded answer-text fragments."""
        if not chunk:
            return
        self.raw.append(chunk)
        for c in chunk:
            frag = self._char(c)
            if frag:
                self._emit.append(frag)
            if self.done:
                break
        if self._emit:
            out = "".join(self._emit)
            self._emit = []
            yield out

    def _char(self, c: str) -> str:
        if self.done:
            return ""
        if self.in_string:
            if self.uni is not None:
                self.uni += c
                if len(self.uni) == 4:
                    try:
                        ch = chr(int(self.uni, 16))
                    except ValueError:
                        ch = ""
                    self.uni = None
                    self.pending_bs = False
                    return ch if self.in_answer else ""
                return ""
            if self.pending_bs:
                self.pending_bs = False
                if c == "u":
                    self.uni = ""
                    return ""
                dec = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
                       '"': '"', "\\": "\\", "/": "/"}.get(c, c)
                if self.in_answer:
                    return dec
                if self.string_is_key:
                    self.cur_key.append(dec)
                return ""
            if c == "\\":
                self.pending_bs = True
                return ""
            if c == '"':
                # string closed
                self.in_string = False
                if self.string_is_key:
                    self.last_key = "".join(self.cur_key)
                    self.cur_key = []
                elif self.in_answer:
                    self.in_answer = False
                    self.done = True
                return ""
            if self.string_is_key:
                self.cur_key.append(c)
                return ""
            return c if self.in_answer else ""
        # not in a string
        if c == '"':
            self.in_string = True
            self.string_is_key = self.expect_key and (self.stack[-1:] == ["obj"])
            if self.string_is_key:
                self.cur_key = []
            else:
                self.in_answer = (self.last_key == "answer" and self.stack[-1:] == ["obj"]
                                  and len(self.stack) == 1)
            return ""
        if c == "{":
            self.stack.append("obj"); self.expect_key = True
        elif c == "[":
            self.stack.append("arr"); self.expect_key = False
        elif c in "}]":
            if self.stack:
                self.stack.pop()
        elif c == ":":
            self.expect_key = False
        elif c == ",":
            self.expect_key = (self.stack[-1:] == ["obj"])
        return ""

    def full_raw(self) -> str:
        return "".join(self.raw)

    def parse_result(self) -> dict:
        try:
            data = extract_json(self.full_raw())
            if isinstance(data, dict) and str(data.get("answer", "")).strip():
                return data
        except Exception:
            pass
        return None


# ─────────────────────────────────────────────────────────────────────────
# Module-level "last turn" state — lets this file's own CLI inspect the
# constraint map / system prompt / phi / evaluation without changing
# generate_response()'s return type (a plain string), which is what
# executor.py's "/think" path already depends on.
# ─────────────────────────────────────────────────────────────────────────
_state = {
    "phi": None,
    "last_evaluation": None,
    "last_system_prompt": None,
    "last_constraint_map": None,
}


def _ensure_state_loaded() -> None:
    if _state["phi"] is None:
        persisted = memory.load_thinking_state()
        _state["phi"] = clamp_phi(persisted.get("phi", DEFAULT_THINKING_PHI))
        _state["last_evaluation"] = persisted.get("last_evaluation")


# Deferred Thinking evaluator + persistence (see eliana_task for the same
# pattern) — run AFTER the answer is delivered so the evaluator never sits
# on the spoken-response path.
_pending_finalize = None


def run_pending_finalize() -> None:
    """Run the deferred Thinking evaluator + persistence, if pending. Safe
    from a background task/thread. Never raises."""
    global _pending_finalize
    fn, _pending_finalize = _pending_finalize, None
    if fn is not None:
        fn()


def _prepare(user_input: str, chat_history: list, retrieved: dict | None,
             evaluator_feedback: str | None):
    """Shared setup for the streamed and non-streamed paths: phi + long-term
    context + the system prompt. `retrieved` (from eliana_context) is used when
    supplied so the shared context builder's ONE embedding is reused; otherwise
    this retrieves its own (CLI path)."""
    _ensure_state_loaded()
    phi = _state["phi"]
    last_evaluation = _state["last_evaluation"]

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
        retrieved = {"retrieved_memories": retrieved_memories,
                     "retrieved_user_model": retrieved_user_model,
                     "narrative": narrative, "memory_section": memory_section}
    else:
        retrieved_memories = retrieved.get("retrieved_memories", [])
        retrieved_user_model = retrieved.get("retrieved_user_model", [])
        narrative = retrieved.get("narrative", "")
        memory_section = retrieved.get("memory_section", "") or memory.format_memory_section(
            narrative, retrieved_user_model, retrieved_memories)

    last_feedback = evaluator_feedback
    if last_feedback is None:
        last_feedback = ""
        if last_evaluation:
            last_feedback = last_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    system_prompt = build_system_prompt(user_input, phi, memory_section, chat_history or [], last_feedback)
    return system_prompt, phi, last_evaluation, {
        "retrieved_memories": retrieved_memories, "retrieved_user_model": retrieved_user_model,
        "narrative": narrative}


def _make_finalize(user_input, answer, result, phi, last_evaluation,
                   ctx: dict, chat_history: list, tr, source_turn_ids=None):
    def _finalize():
        rec = trace.bind(tr)
        try:
            rec.span_start("evaluator")
            eval_result = evaluator.run_thinking_evaluator(
                user_input=user_input, eliana_answer=answer, constraint_map=result,
                phi=phi, history=chat_history or [],
                retrieved_memories=ctx.get("retrieved_memories", []),
                retrieved_user_model=ctx.get("retrieved_user_model", []),
                narrative_summary=ctx.get("narrative", ""),
                last_thinking_evaluation=last_evaluation)
            rec.span_end("evaluator")

            rec.span_start("persist")
            evaluator.apply_consolidation(eval_result, source_turn_ids)
            adjustment = eval_result.get("evaluation", {}).get("phi_adjustment", 0.0) or 0.0
            new_phi = apply_phi_adjustment(phi, adjustment)
            _state["phi"] = new_phi
            _state["last_evaluation"] = eval_result
            memory.save_thinking_state({"phi": new_phi, "last_evaluation": eval_result})
            rec.span_end("persist")
        except Exception as e:
            rec.span_end("evaluator", error=str(e))
            rec.span_end("persist", error=str(e))
            print(f"[thinking evaluator/memory warning: {e} — continuing without updating long-term state]")
    return _finalize


def generate_response(user_input: str, chat_history: list = None,
                       defer_finalize: bool = False, tr=None, *,
                       retrieved: dict | None = None,
                       evaluator_feedback: str | None = None,
                       source_turn_ids=None) -> str:
    """Non-streamed Thinking turn. Return type (plain answer string) unchanged
    so the /think CLI path is untouched. `retrieved` / `evaluator_feedback`
    come from eliana_context when the executor drives this."""
    global _pending_finalize
    chat_history = chat_history or []
    system_prompt, phi, last_evaluation, ctx = _prepare(
        user_input, chat_history, retrieved, evaluator_feedback)
    result = run_thinking_pass(system_prompt, user_input)
    answer = str(result.get("answer", "")).strip() or "I don't have an answer to give here."
    _state["last_system_prompt"] = system_prompt
    _state["last_constraint_map"] = result

    fin = _make_finalize(user_input, answer, result, phi, last_evaluation, ctx,
                         chat_history, tr, source_turn_ids)
    if defer_finalize:
        _pending_finalize = fin
    else:
        fin()
    return answer


def stream_thinking(user_input: str, chat_history: list = None, tr=None, *,
                    retrieved: dict | None = None,
                    evaluator_feedback: str | None = None,
                    source_turn_ids=None):
    """Streamed Thinking turn — a SYNC generator yielding decoded fragments of
    ONLY the final visible `answer` field, as the model generates it. The full
    structured constraint map is still parsed after the stream and handed to
    the (deferred, off-path) Thinking evaluator + phi update. Internal fields
    are never yielded. Falls back to a chunked non-streamed answer if the
    provider stream or the structured contract can't be handled.

    Side effects (read by the caller after iteration): _state['last_constraint_map'],
    _state['last_system_prompt'], and _pending_finalize (run via run_pending_finalize).
    """
    global _pending_finalize
    chat_history = chat_history or []
    system_prompt, phi, last_evaluation, ctx = _prepare(
        user_input, chat_history, retrieved, evaluator_feedback)
    _state["last_system_prompt"] = system_prompt

    ext = _AnswerStreamExtractor()
    emitted_any = False
    first = True
    trace.span_start("thinking_llm", provider=MODEL_PROVIDER, streamed=True, max_tokens=2400)
    try:
        for raw_delta in _stream_call_model(system_prompt, user_input, max_tokens=2400):
            if first:
                trace.mark("thinking_llm.first_token", streamed=True)
                first = False
            # ext.feed() only ever yields characters from INSIDE the answer
            # string — internal fields are structurally unreachable — so every
            # fragment is safe to forward. We keep iterating the stream after
            # the answer closes so ext.raw captures the whole JSON for the
            # constraint map (no second LLM call), but feed() yields nothing
            # more once done.
            for frag in ext.feed(raw_delta):
                if frag:
                    emitted_any = True
                    yield frag
    except Exception as e:
        print(f"[thinking stream error ({type(e).__name__}: {e}) - falling back to non-streamed]",
              flush=True)
    result = ext.parse_result()
    if result is None:
        # fall back: non-streamed structured pass
        try:
            result = run_thinking_pass(system_prompt, user_input)
        except Exception:
            result = {**_FALLBACK_MAP, "answer": ext.full_raw().strip() or
                      "I don't have an answer to give here.", "_fallback": True}
    answer = str(result.get("answer", "")).strip() or "I don't have an answer to give here."
    trace.span_end("thinking_llm", streamed=True, chars=len(answer))
    _state["last_constraint_map"] = result

    if not emitted_any:
        # streaming produced nothing visible — chunk the final answer out now.
        for piece in _chunk_text(answer):
            yield piece

    _pending_finalize = _make_finalize(user_input, answer, result, phi, last_evaluation,
                                       ctx, chat_history, tr, source_turn_ids)


def _chunk_text(text: str, size: int = 24):
    """Word-ish chunking for the non-streamed fallback so Hume still gets an
    incremental delivery."""
    buf = []
    for word in (text or "").split(" "):
        buf.append(word)
        if sum(len(w) for w in buf) >= size:
            yield " ".join(buf) + " "
            buf = []
    if buf:
        yield " ".join(buf)


# ─────────────────────────────────────────────────────────────────────────
# MANUAL TEST LOOP
# ─────────────────────────────────────────────────────────────────────────
COMMANDS_HELP = """
Available commands:
  /phi        Show current Thinking Phi
  /eval       Show the last Thinking evaluator result
  /memory     Show universal retrieval memories (no embedding vectors)
  /user       Show universal user-model entries (no embedding vectors)
  /narrative  Show the universal narrative summary
  /prompt     Show the full system prompt sent to the model on the last turn
  /structure  Show the last internal constraint map (structural analysis, not chain-of-thought)
  /help       Show this list
  quit        Exit
"""


def main():
    _ensure_state_loaded()
    print(f"Eliana — thinking mode (provider: {MODEL_PROVIDER}, phi={_state['phi']:.2f})")
    print("Type 'quit' to exit. Type '/help' to see all inspection commands.\n")

    chat_history = []

    while True:
        user_input = input("You: ").strip()
        if not user_input:
            continue

        lowered = user_input.lower()

        if lowered == "quit":
            break

        if lowered == "/help":
            print(COMMANDS_HELP)
            continue

        if lowered == "/phi":
            print(f"Thinking Phi: {_state['phi']:.2f}\n")
            continue

        if lowered == "/eval":
            print(json.dumps(_state["last_evaluation"], indent=2) if _state["last_evaluation"] else "No evaluator result yet.")
            print()
            continue

        if lowered == "/memory":
            stored = memory.strip_embeddings(memory.load_memories())
            print(json.dumps(stored, indent=2) if stored else "No retrieval memories stored yet.")
            print()
            continue

        if lowered == "/user":
            stored = memory.strip_embeddings(memory.load_user_model())
            print(json.dumps(stored, indent=2) if stored else "No user-model entries yet.")
            print()
            continue

        if lowered == "/narrative":
            narrative = memory.load_narrative()
            print(narrative if narrative else "No narrative summary yet.")
            print()
            continue

        if lowered == "/prompt":
            print(_state["last_system_prompt"] or "No system prompt generated yet — send a message first.")
            print()
            continue

        if lowered == "/structure":
            if _state["last_constraint_map"] is None:
                print("No structural analysis yet — send a message first.\n")
            else:
                visible = {k: v for k, v in _state["last_constraint_map"].items() if k != "answer"}
                print(json.dumps(visible, indent=2))
                print()
            continue

        response = generate_response(user_input, chat_history[-10:])
        print(f"Eliana: {response}\n")
        chat_history.append({"input": user_input, "response": response})


if __name__ == "__main__":
    main()
