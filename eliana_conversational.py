"""
eliana_conversational.py

Conversational Eliana cognition.

Architecture (as of 2026-08-28 — single generation call):
    user turn
      -> local intent escalation check (executor.py)
      -> universal memory / context retrieval
      -> ONE streamed Eliana generation call, which internally considers:
           affective impulse, reflective deliberation, binding constraints,
           the six sensitivities, the morality gate, memory/history/emotional
           context
      -> streams the natural response straight to the caller / Hume
    AFTERWARD (off-path): evaluator + persistence

Silent affective + reflective cognition is a LATENT reasoning instruction
inside the one generation prompt (SILENT_COGNITION), not a separately
generated JSON artifact. There is no pre-generation internal-state LLM call.
"""

import json
import os
import re
from collections import deque
from typing import Optional

from dotenv import load_dotenv

import eliana_memory as memory
import eliana_evaluator as evaluator
import eliana_affect as affect  # canonical structured affect / emotion / sensitivity layer
import eliana_history as _history  # leaf; deterministic repetition detection only
import eliana_trace as trace  # diagnostic latency instrumentation only (no-op when no turn active)

# Prompt content + provider-assignment defaults: THE source of truth is
# eliana_prompts.py. The strings below are re-exported (byte-identical) so
# `ec.SOUL_PROTOCOL` etc. keep resolving; the model-selection FUNCTIONS
# (conversational_model / evaluator_model / eden_model / _reasoning_kwarg /
# set_conversational_model) stay here and read the data from eliana_prompts.
import eliana_prompts as _prompts
from eliana_prompts import (  # noqa: F401  (re-exported for callers / tests)
    CONVERSATIONAL_MODELS,
    SOUL_PROTOCOL, CONVERSATIONAL_CONTINUITY, SILENT_COGNITION, SILENT_COGNITION_LEGACY,
    AFFECTIVE_REFLECTIVE_COGNITION, EDEN_MODE_FRAMING, EDEN_PANEL16_SEED,
    VOICE_RESPONSE_STYLE, GEN_CLOSING, GEN_CLOSING_EDEN,
    # CSP character-prompt variants (experimental — CSP_CHARACTER_PROMPTS.md).
    # Default-off; build_generation_prompt() reaches them only through the
    # active_* resolvers when ELIANA_CHARACTER_PROMPT / ELIANA_USER_INTERPRETATION
    # is set. Re-exported for callers / tests.
    SOUL_PROTOCOL_CSP, EDEN_MODE_FRAMING_CSP, USER_CSP_INTERPRETATION, CSP_LIVED_IMMEDIACY,
    # MASTER REFACTOR (2026-09-09) — MASTER_REFACTOR_INSPECTION.md. Static
    # identity layers + the csp-prose soul variant + SILENT_COGNITION_V2.
    # build_generation_prompt() reaches the variant-sensitive ones through the
    # _prompts.active_*/origin_layers_active resolvers. Re-exported for tests.
    SOUL_PROTOCOL_CSP_PROSE, SILENT_COGNITION_V2,
    ELIANA_SELF_CSP, TAVERN_ORIGIN_CSP, EDEN_ORIGIN_CSP, ORIGIN_CONTINUITY,
    COGNITION_GROUNDING,
)

load_dotenv()


# ─────────────────────────────────────────────────────────────────────────────


def eden_model() -> dict:
    """{'alias','provider','model'} for the Eden-mode generator. Independent of
    the conversational --model preset — selecting an A/B model for normal Eliana
    must never change which model backs Eden mode."""
    override = (os.getenv("ELIANA_EDEN_MODEL") or "").strip()
    if override:
        if override.lower() in CONVERSATIONAL_MODELS:
            return {"alias": override.lower(), **CONVERSATIONAL_MODELS[override.lower()]}
        if "/" in override:
            provider, model = override.split("/", 1)
            return {"alias": "eden", "provider": provider.strip().lower(), "model": model.strip()}
    return {"alias": _prompts.DEFAULT_EDEN, **CONVERSATIONAL_MODELS[_prompts.DEFAULT_EDEN]}
# The ordinary conversational generator. Default is `grok-fast`
# (grok-4.20-0309-non-reasoning) while OpenAI is credit-blocked;
# `ELIANA_DEFAULT_MODEL=terra` reverts to gpt-5.6-terra. `--model` and
# `ELIANA_VOICE_MODEL` still override per run. Alias-only (a value not in
# CONVERSATIONAL_MODELS raises KeyError at set_conversational_model()).
DEFAULT_VOICE_MODEL = (os.getenv("ELIANA_DEFAULT_MODEL") or _prompts.DEFAULT_CONVERSATIONAL).strip().lower()


# Model families that ACCEPT xAI's `reasoning_effort` (low|medium|high). The
# grok-4.20-0309 family — BOTH the non-reasoning and the reasoning variant —
# reject it with HTTP 400 (confirmed live), so it must never be sent to either.
_GROK_REASONING_EFFORT_OK = ("grok-4.6", "grok-4.5", "grok-4.3")


def _reasoning_kwarg(provider: str, model: str) -> dict:
    """Provider-local reasoning-effort control for the OpenAI-compatible path —
    the ONE place this lives (evaluator / consolidation / Thinking / Task all
    route through here). Anthropic uses its own thinking mechanism and never
    reaches here; gpt-5.x reject `reasoning_effort` entirely.

    xAI: `grok-4.3` / `grok-4.5` / `grok-4.6` accept `low|medium|high`. The
    `grok-4.20-0309` family (non-reasoning AND reasoning) reject it with HTTP
    400 — never sent. Default effort `low`: every call site that reaches here
    uses a heavily-scaffolded prompt (numbered evaluator responsibilities,
    explicit Thinking rubric, structured consolidation schema) that does the
    structural work itself, this is all OFF the latency-critical path but CAN
    stack concurrently, and the measured TTFT delta low->high was negligible
    (~3.3s vs ~4.0s on grok-4.3). Override with ELIANA_GROK_REASONING_EFFORT
    (`medium` / `high`, or `default`/`omit`/`none` to send nothing)."""
    if provider != "grok":
        return {}
    m = model or ""
    if not any(ok in m for ok in _GROK_REASONING_EFFORT_OK):
        return {}
    eff = (os.getenv("ELIANA_GROK_REASONING_EFFORT") or "low").strip().lower()
    return {} if eff in ("", "default", "omit", "none") else {"reasoning_effort": eff}

# ─────────────────────────────────────────────────────────────────────────────
# EVALUATOR MODEL — the post-turn evaluator + consolidator (eliana_evaluator.py)
# reads THIS, not CONVERSATIONAL_MODELS. Still deliberately independent of the
# conversational `--model` preset: selecting a conversational model for an A/B
# must never change how turns are graded. It is fully OFF-PATH (no conversational
# turn ever waits on it).
#
# The evaluator + consolidator run OFF-PATH (no conversational turn ever waits
# on them) and are independent of the conversational `--model` preset. Baked
# default is the `grok-reasoning` preset (grok-4.3) while OpenAI is
# credit-blocked; `ELIANA_DEFAULT_EVALUATOR=<preset-alias | provider/model>`
# selects the baked default, and `ELIANA_EVALUATOR_MODEL=...` still overrides
# per run (highest priority). `ELIANA_DEFAULT_EVALUATOR=terra` reverts to
# gpt-5.6-terra. The evaluator JSON schema is UNCHANGED.
# ─────────────────────────────────────────────────────────────────────────────
def _default_evaluator_model() -> dict:
    d = (os.getenv("ELIANA_DEFAULT_EVALUATOR") or _prompts.DEFAULT_EVALUATOR).strip()
    if d.lower() in CONVERSATIONAL_MODELS:
        return dict(CONVERSATIONAL_MODELS[d.lower()])
    if "/" in d:
        provider, model = d.split("/", 1)
        return {"provider": provider.strip().lower(), "model": model.strip()}
    return dict(CONVERSATIONAL_MODELS[_prompts.DEFAULT_EVALUATOR])


EVALUATOR_MODEL = _default_evaluator_model()


def evaluator_model() -> dict:
    """{'provider', 'model'} for the post-turn evaluator. Independent of
    conversational_model() / set_conversational_model()."""
    override = (os.getenv("ELIANA_EVALUATOR_MODEL") or "").strip()
    if override:
        if override.lower() in CONVERSATIONAL_MODELS:
            return dict(CONVERSATIONAL_MODELS[override.lower()])
        if "/" in override:
            provider, model = override.split("/", 1)
            return {"provider": provider.strip().lower(), "model": model.strip()}
    return dict(EVALUATOR_MODEL)

_conv_alias: Optional[str] = None
_conv_preset: Optional[dict] = None
_conv_alias_explicit: bool = False   # True when --model was passed (disables the voice/text split)


def set_conversational_model(alias: Optional[str] = None):
    """Resolve and lock the conversational preset. `alias` (from --model) wins;
    then ELIANA_VOICE_MODEL; then DEFAULT_VOICE_MODEL. Raises KeyError with the
    bad alias for an unknown preset — the caller prints the available list."""
    global _conv_alias, _conv_preset, _conv_alias_explicit
    a = (alias or os.getenv("ELIANA_VOICE_MODEL") or DEFAULT_VOICE_MODEL).strip().lower()
    if a not in CONVERSATIONAL_MODELS:
        raise KeyError(a)
    _conv_alias = a
    _conv_preset = dict(CONVERSATIONAL_MODELS[a])
    _conv_alias_explicit = alias is not None
    return a, dict(_conv_preset)


def _sonnet_effort() -> str:
    """Effort level for the Anthropic (Sonnet 5) conversational branch. Default
    'low' — measured ~1s TTFT vs ~12s at the adaptive/high default. Adaptive
    thinking still lets Sonnet think when a turn genuinely needs it."""
    e = (os.getenv("ELIANA_SONNET_EFFORT") or "low").strip().lower()
    return e if e in ("low", "medium", "high", "xhigh", "max") else "low"


def text_model() -> "dict | None":
    """{'alias','provider','model'} for a TYPED conversational turn, or None to
    fall through to conversational_model() (the voice / global path).

    Provider split (2026-09-09): voice turns need low TTFT and stay on the fast
    Grok generator; typed turns can afford a stronger model for multi-turn
    narrative coherence -> Claude Sonnet 5. Independent of the Eden preset.

    Returns None (no split) when an explicit global conversational choice is in
    play — `--model`, ELIANA_VOICE_MODEL, or ELIANA_DEFAULT_MODEL — so that
    deliberate override wins for every turn. ELIANA_TEXT_MODEL overrides the
    text slot directly; ELIANA_TEXT_MODEL=off disables the split for text only.
    """
    ov = (os.getenv("ELIANA_TEXT_MODEL") or "").strip().lower()
    if ov in ("off", "none", "voice", "0", "false"):
        return None
    if ov:
        if ov in CONVERSATIONAL_MODELS:
            return {"alias": ov, **CONVERSATIONAL_MODELS[ov]}
        if "/" in ov:
            provider, model = ov.split("/", 1)
            return {"alias": "text", "provider": provider.strip().lower(), "model": model.strip()}
        # unrecognised value -> ignore, fall through to the default below
    # a deliberate global conversational choice wins for every turn
    if _conv_alias_explicit or (os.getenv("ELIANA_VOICE_MODEL") or "").strip() \
            or (os.getenv("ELIANA_DEFAULT_MODEL") or "").strip():
        return None
    return {"alias": _prompts.DEFAULT_TEXT, **CONVERSATIONAL_MODELS[_prompts.DEFAULT_TEXT]}


def conversational_model() -> dict:
    """{'alias', 'provider', 'model'} for the active conversational preset.
    Lazily resolves from env / default the first time it's asked."""
    if _conv_preset is None:
        set_conversational_model()
    return {"alias": _conv_alias, **_conv_preset}


# Cached provider clients. Building `OpenAI(...)` / `Anthropic(...)` per call
# re-does DNS + TLS + connection-pool setup every turn (seconds of cold latency
# on the critical path). A generous per-request timeout still guards a genuine
# hang without the SDK default of ~10 min. Keyed by api-key so a key change /
# test monkeypatch still takes effect.
_CLIENTS: dict = {}


def _openai_client(provider: str):
    from openai import OpenAI
    if provider == "openai":
        key, base = os.getenv("OPENAI_API_KEY") or "", None
    elif provider == "grok":
        key, base = os.getenv("XAI_API_KEY") or "", "https://api.x.ai/v1"
    else:
        raise ValueError(f"unknown OpenAI-compatible conversational provider {provider!r}")
    ck = ("openai-compat", provider, key, base)
    if ck not in _CLIENTS:
        kwargs = {"api_key": key, "timeout": 60.0, "max_retries": 1}
        if base:
            kwargs["base_url"] = base
        _CLIENTS[ck] = OpenAI(**kwargs)
    return _CLIENTS[ck]


def _anthropic_client():
    from anthropic import Anthropic
    key = os.getenv("ANTHROPIC_API_KEY") or ""
    ck = ("anthropic", key)
    if ck not in _CLIENTS:
        _CLIENTS[ck] = Anthropic(api_key=key, timeout=60.0, max_retries=1)
    return _CLIENTS[ck]


def _anthropic_conv_kwargs(model: str) -> dict:
    """thinking + effort for a conversational Anthropic call. Sonnet 5 (and the
    4.6+ Opus/Sonnet family) take adaptive thinking + output_config.effort; the
    adaptive/high default runs ~12s TTFT on a full conversational prompt, so pin
    effort:low (~1s TTFT measured) — adaptive still lets it think when a turn
    genuinely needs it. Haiku 4.5 / older models: send nothing (they reject
    output_config.effort and a conversational turn wants no extended thinking)."""
    m = (model or "").lower()
    if "haiku" in m:
        return {}
    if any(t in m for t in ("sonnet-5", "opus-5", "sonnet-4-6", "sonnet-4-7", "sonnet-4-8",
                            "opus-4-6", "opus-4-7", "opus-4-8", "fable-5")):
        return {"thinking": {"type": "adaptive"},
                "output_config": {"effort": _sonnet_effort()}}
    return {}


def _token_kwarg(model: str, max_tokens: int) -> dict:
    """gpt-5.x rejects `max_tokens` — it wants `max_completion_tokens`.
    Everything else (gpt-4o, grok) uses `max_tokens`. Narrow, provider-local."""
    if model.startswith("gpt-5"):
        return {"max_completion_tokens": max_tokens}
    return {"max_tokens": max_tokens}


def call_model(system: str, user_message: str, max_tokens: int = 1800,
               preset: Optional[dict] = None) -> str:
    """Buffered single call. Uses the active conversational preset unless
    `preset` ({'provider','model'}) overrides it for this one call — the Eden
    path passes CONVERSATIONAL_MODELS['eden'] so normal Eliana's model is
    untouched. Global state is never mutated."""
    cm = preset or conversational_model()
    provider, model = cm["provider"], cm["model"]

    if provider == "anthropic":
        client = _anthropic_client()
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_message}],
            **_anthropic_conv_kwargs(model),
        )
        return next((b.text for b in response.content if b.type == "text"), "")

    client = _openai_client(provider)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ],
        **_token_kwarg(model, max_tokens),
        **_reasoning_kwarg(provider, model),
    )
    return response.choices[0].message.content


def stream_model(system: str, user_message: str, max_tokens: int = 2200, tr=None,
                 preset: Optional[dict] = None):
    """Generator of text deltas on the active conversational preset — same
    prompts and same messages as call_model(), but with true upstream token
    streaming. Every provider yields plain str fragments through this one
    interface, so eliana_voice.py / Hume never care which provider is active.
    Never buffers the full response.

    `tr` (optional bound TurnTrace) records:
      final_llm.provider_dispatch  — just before the HTTP request is issued
      final_llm.stream_open        — response object returned (headers received)
      final_llm.first_token        — first content delta yielded
    so the trace can split LOCAL dispatch prep from UPSTREAM provider TTFT
    (2B.6 TASK 5). Any exception here is swallowed — instrumentation must never
    break generation."""
    def _m(label, **meta):
        try:
            if tr is not None:
                tr.mark(label, **meta)
        except Exception:
            pass

    cm = preset or conversational_model()
    provider, model = cm["provider"], cm["model"]

    if provider == "anthropic":
        client = _anthropic_client()
        _m("final_llm.provider_dispatch", provider=provider, model=model)
        with client.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_message}],
            **_anthropic_conv_kwargs(model),
        ) as stream:
            _m("final_llm.stream_open")
            _first = True
            for delta in stream.text_stream:
                if delta:
                    if _first:
                        _m("final_llm.first_token")
                        _first = False
                    yield delta
        return

    client = _openai_client(provider)
    _m("final_llm.provider_dispatch", provider=provider, model=model)
    stream = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ],
        stream=True,
        **_token_kwarg(model, max_tokens),
        **_reasoning_kwarg(provider, model),
    )
    _m("final_llm.stream_open")
    _first = True
    for chunk in stream:
        if not chunk.choices:
            continue
        piece = chunk.choices[0].delta.content
        if piece:
            if _first:
                _m("final_llm.first_token")
                _first = False
            yield piece


def extract_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("No valid JSON object found.")
        return json.loads(match.group())


def clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


# ─────────────────────────────────────────────────────────────────────────────
# SIX SENSITIVITIES
#
# These are current cognitive sensitivities, not personality scores and not
# voting weights.
#
# Phi + response_quality optimize toward 1.
# Empathy/social_signal/humor/agi are balance dimensions, normally ~0.4–0.7.
# Morality is always active and is not a scalar.
#
# The canonical defaults + clamp bounds now live in eliana_affect (to avoid an
# import cycle and keep affect + sensitivities in one place). DEFAULT_SENSITIVITIES
# here is a re-export — it remains the STATIC baseline / clamp target. The
# COMMITTED (evaluator-adapted) values are affect.current_sensitivities().
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_SENSITIVITIES = affect.DEFAULT_SENSITIVITIES


def normalize_sensitivities(values: Optional[dict] = None) -> dict:
    return affect.normalize_sensitivities(values)


# ─────────────────────────────────────────────────────────────────────────────
# RESPONSE GENERATION — one call
# ─────────────────────────────────────────────────────────────────────────────

def _format_prosody(prosody: Optional[dict]) -> str:
    """Structured vocal-expression evidence, kept SEPARATE from the literal
    transcript. Weak scores must exert weak influence."""
    if not prosody:
        return ""
    items = prosody.items() if isinstance(prosody, dict) else []
    top = sorted(items, key=lambda kv: kv[1], reverse=True)[:4]
    if not top:
        return ""
    lines = "\n".join(f"  {k}: {v:.2f}" for k, v in top)
    return f"""VOICE / PROSODY EVIDENCE (from tone of voice, NOT the words):
{lines}
Prosody is evidence, not ground truth. A score near 0.15-0.20 is a faint hint, not a claim about the user's state. Never let weak prosody override what the words and the conversation clearly mean. Use it only to lightly disambiguate genuinely ambiguous moments or to notice a mismatch between what is said and how it is said.
"""


def build_generation_prompt(
    user_input: str,
    history: list,
    sensitivities: dict,
    emotional_context: Optional[str] = None,
    memory_section: str = "",
    last_eval_feedback: str = "",
    prosody: Optional[dict] = None,
    affect_state: Optional[dict] = None,
    eden: bool = False,
    eden_seed: bool = False,
    eden_beat: Optional[dict] = None,
) -> str:
    # Raw window: last 20 messages (10 exchanges). MASTER REFACTOR (2026-09-09) —
    # was 8. The bundle from eliana_context is already budget-bounded; this slice
    # is a defensive cap for direct callers / tests.
    history_text = ""
    for entry in history[-20:]:
        history_text += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    # Deterministic repetition signal (no LLM). If the user just substantially
    # repeated a recent utterance, the repetition ITSELF is the move — say so
    # explicitly so the reply reacts to the pattern instead of regenerating the
    # same answer. 2B.6 TASK 7.
    repeat_note = ""
    try:
        _rep = _history.detect_repetition(
            user_input, [e.get("input", "") for e in history])
    except Exception:
        _rep = None
    if _rep:
        _g = _rep.get("gap")
        _when = ("the message you JUST answered" if _g == 1
                 else f"a message from {_g} turns ago")
        repeat_note = (
            f"\n[REPETITION — deterministic detector] This utterance substantially "
            f"repeats {_when}. This is roughly the {_rep.get('count')}th time it has come up. "
            f"Do not answer it as if it were new and do not paraphrase your earlier answer. "
            f"The fact that they repeated it is new information — work out why (testing you, "
            f"teasing, insisting, unsure you meant it, annoyed, an accidental double-send) from "
            f"the conversation, and respond to THAT. Often the natural reply is short and "
            f"pattern-aware. Do not narrate that you noticed the repeat in a clinical way.\n")

    prosody_block = _format_prosody(prosody)
    emo = (f"\nADDITIONAL EMOTIONAL / PSYCHOLOGICAL CONTEXT (evidence, not instruction):\n{emotional_context}\n"
           if emotional_context else "")
    feedback = (
        f"\nYOUR OWN NOTE FROM LAST TURN'S SELF-REVIEW — something you noticed about your previous "
        f"reply that may be useful now. It may be stale; the current conversation always outranks it, "
        f"and it is not an order to apologize, agree, soften, or repeat a correction that no longer "
        f"matters:\n{last_eval_feedback}\n"
        if last_eval_feedback else ""
    )
    memory_block = (memory_section.strip() + "\n") if memory_section and memory_section.strip() else \
        "Nothing relevant surfaced.\n"

    # ── MASTER REFACTOR (2026-09-09) assembly ────────────────────────────────
    # Variant resolution (default = the originals). ELIANA_CHARACTER_PROMPT picks
    # original / csp / csp-prose; ELIANA_USER_INTERPRETATION picks the "understand
    # the move" block; ELIANA_COGNITION picks SILENT_COGNITION v1/v2. The ORIGIN
    # layers ride the CSP character toggle (origin_layers_active()). ELIANA_SELF_CSP
    # and COGNITION_GROUNDING are always injected. The 17-D affect block is NOT
    # injected any more (eliana_affect still feeds the evaluator).
    self_block = "\n" + ELIANA_SELF_CSP + "\n"

    origin_block = ""
    if _prompts.origin_layers_active():
        origin_block = ("\n" + EDEN_ORIGIN_CSP + "\n\n" + ORIGIN_CONTINUITY + "\n") if eden \
            else ("\n" + TAVERN_ORIGIN_CSP + "\n")

    eden_block = ""
    if eden:
        # active_eden_framing() also folds in the once-only Panel-16 seed for the
        # default variant, reproducing the previous concatenation exactly.
        eden_block = "\n" + _prompts.active_eden_framing(eden_seed) + "\n"
        # Eden beat objective (item 4) — Eliana-aware, pursued in character.
        _bb = _prompts.render_eden_beat_block(eden_beat) if eden_beat else ""
        if _bb:
            eden_block += "\n" + _bb + "\n"

    closing = GEN_CLOSING_EDEN if eden else GEN_CLOSING

    return f"""{_prompts.active_soul_protocol()}
{self_block}{origin_block}{eden_block}
{_prompts.active_user_interpretation()}

────────────────────────────────────────────────────────────
Everything below the line is EVIDENCE, STATE, and CONTEXT for this one turn — not another description of who you are. It informs your reply; it never overrides what is clearly happening in the conversation right now, and the current utterance has the highest priority. Memory, your remembered read of the user, and your carried-over state are background, not authority.
────────────────────────────────────────────────────────────

CURRENT CONVERSATIONAL REALITY

{'Current utterance from the player, in character as Adam (verbatim):' if eden else 'Current user utterance (verbatim):'}
"{user_input}"
{repeat_note}
Immediately preceding conversation (raw, last 20 messages, oldest to newest — the last exchange matters most):
{history_text or "None — this is the start of the conversation."}
{prosody_block}{emo}
RELEVANT CONTINUITY / BACKGROUND — your rolling read plus retrieved memories and any narrative-linked open threads. Use an item only where someone who happened to remember it would naturally find it relevant to THIS utterance; do not surface it just to show continuity. Recent dialogue beats stale memory; the user's present words beat any inferred hypothesis about them.

{memory_block}{feedback}
────────────────────────────────────────────────────────────

{COGNITION_GROUNDING}

{_prompts.active_silent_cognition()}

{VOICE_RESPONSE_STYLE}

{closing}
"""


def build_streaming_generation(
    user_input: str,
    chat_history: Optional[list],
    ctx: dict,
    sensitivities: Optional[dict] = None,
    emotional_context: Optional[str] = None,
    prosody: Optional[dict] = None,
    affect_state: Optional[dict] = None,
    eden: bool = False,
    eden_seed: bool = False,
    eden_beat: Optional[dict] = None,
) -> str:
    """Builds the ONE generation system prompt for a conversational turn.

    `eden` layers EDEN_MODE_FRAMING (narrative circumstance, not a new
    personality) between MASTER PERSONHOOD and the continuity block; `eden_seed`
    additionally injects the one-time Panel-16 "furious" starting state (the
    executor sets it only for the very first Eden turn of a session).

    Silent affective + reflective cognition is folded into this prompt as
    latent instructions (see SILENT_COGNITION); there is NO separate
    pre-generation internal-state LLM call. Returns the system prompt string;
    the caller makes the single generation call.

    `ctx` needs "memory_section" and "last_feedback" keys (see
    retrieve_turn_context()). `prosody` is structured Hume vocal-expression
    scores, kept separate from the literal transcript.

    `affect_state` is the last COMMITTED structured affect snapshot
    (eliana_affect.snapshot()); when None it is read here. When `sensitivities`
    is None the COMMITTED (evaluator-adapted) six are used — the static
    defaults only apply if adaptation has never run.
    """
    history = chat_history or []
    if affect_state is None:
        try:
            affect_state = affect.snapshot()
        except Exception:
            affect_state = None
    if sensitivities is None:
        try:
            sensitivities = affect.current_sensitivities()
        except Exception:
            sensitivities = None
    sensitivities = normalize_sensitivities(sensitivities)
    return build_generation_prompt(
        user_input=user_input,
        history=history,
        sensitivities=sensitivities,
        emotional_context=emotional_context,
        memory_section=ctx.get("memory_section", ""),
        last_eval_feedback=ctx.get("last_feedback", ""),
        prosody=prosody or ctx.get("prosody"),
        affect_state=affect_state,
        eden=eden,
        eden_seed=eden_seed,
        eden_beat=eden_beat if eden_beat is not None else ctx.get("eden_beat"),
    )


def generate_response(
    user_input: str,
    chat_history: Optional[list] = None,
    sensitivities: Optional[dict] = None,
    emotional_context: Optional[str] = None,
    memory_section: str = "",
    last_eval_feedback: str = "",
):
    """
    Returns:
        response_text, system_prompt

    ONE buffered generation call with affective/reflective cognition folded
    into the prompt. emotional_context is intentionally supplied from
    outside this file. Kept for callers that already hold their own memory
    context and want a complete string back in one call.
    """
    ctx = {"memory_section": memory_section, "last_feedback": last_eval_feedback}
    system_prompt = build_streaming_generation(
        user_input, chat_history, ctx, sensitivities, emotional_context
    )

    _cm = conversational_model()
    trace.span_start("final_llm", streamed=False, max_tokens=2200,
                     model_alias=_cm["alias"], provider=_cm["provider"], model=_cm["model"])
    response = call_model(system=system_prompt, user_message=user_input, max_tokens=2200)
    trace.mark("final_llm.first_token", streamed=False)
    trace.span_end("final_llm", streamed=False, chars=len(response or ""))

    return response, system_prompt


# ─────────────────────────────────────────────────────────────────────────────
# SELF-CONTAINED TURN — retrieval + ONE generation call + evaluator + persist
#
# generate_response() is pure cognition (memory_section/last_eval_feedback are
# just parameters). process_turn() is the full lifecycle wrapper for the CLI.
# The voice/executor path composes retrieve_turn_context() +
# build_streaming_generation() + stream_model() + finalize_turn() itself so it
# can stream tokens and defer the evaluator off-path.
# ─────────────────────────────────────────────────────────────────────────────
_last_evaluation = None
_last_evaluation_loaded = False
_last_system_prompt = None  # exposed for this file's own /prompt inspection command

# §11: overlapping off-path evaluators can now finish out of order. Each
# turn carries a version; a stale (older) evaluator result must never
# overwrite a newer one. Generation always reads whatever is COMMITTED —
# it never waits for a running evaluator.
_last_eval_version = -1
_eval_commit_lock = __import__("threading").Lock()


def _ensure_last_evaluation_loaded() -> None:
    global _last_evaluation, _last_evaluation_loaded
    if not _last_evaluation_loaded:
        _last_evaluation = memory.load_last_evaluation()
        _last_evaluation_loaded = True


def reset_caches() -> None:
    """Drop the module-cached evaluator feedback + last system prompt. Called
    on a session rotate / data wipe so a cleared store can't still echo into
    the next turn's prompt. The next turn re-reads whatever is on disk (or
    nothing)."""
    global _last_evaluation, _last_evaluation_loaded, _last_eval_version, _last_system_prompt
    with _eval_commit_lock:
        _last_evaluation = None
        _last_evaluation_loaded = False
        _last_eval_version = -1
        _last_system_prompt = None


def _commit_evaluation(eval_result: dict, turn_version: Optional[int]) -> bool:
    """Apply an evaluator result as the current feedback iff it is at least
    as new as what's already committed. Returns True if applied."""
    global _last_evaluation, _last_eval_version
    with _eval_commit_lock:
        if turn_version is not None and turn_version < _last_eval_version:
            print(f"[eval commit skipped: v{turn_version} < committed v{_last_eval_version}]")
            return False
        _last_evaluation = eval_result
        if turn_version is not None:
            _last_eval_version = turn_version
    memory.save_last_evaluation(eval_result)
    return True


def retrieve_turn_context(user_input: str, query_embedding: "list | None" = None) -> dict:
    """Universal long-term memory retrieval for one conversational turn.

    Computes the query embedding ONCE and reuses it for both the memory and
    user-model retrieval (identical query -> identical vector -> identical
    results; this only removes a duplicate embedding call). `query_embedding`
    may be supplied by eliana_context so the shared context builder does not
    re-embed the same message. Returns the bundle that
    build_streaming_generation() and finalize_turn() both need.
    """
    _ensure_last_evaluation_loaded()

    with trace.span("memory"):
        if query_embedding is None:
            try:
                query_embedding = memory.embed_text(user_input)
            except Exception:
                query_embedding = []
        try:
            retrieved_memories = memory.retrieve_memories(
                user_input, top_k=8, query_embedding=query_embedding)
        except Exception as e:
            print(f"[conversational warning: memory retrieval failed, continuing without it: {e}]")
            retrieved_memories = []
        try:
            retrieved_user_model = memory.retrieve_user_model(
                user_input, top_k=6, query_embedding=query_embedding)
        except Exception as e:
            print(f"[conversational warning: user-model retrieval failed, continuing without it: {e}]")
            retrieved_user_model = []
        try:
            narrative = memory.load_narrative()
        except Exception as e:
            print(f"[conversational warning: narrative load failed, continuing without it: {e}]")
            narrative = ""

    memory_section = memory.format_memory_section(narrative, retrieved_user_model, retrieved_memories)
    last_feedback = ""
    if _last_evaluation:
        last_feedback = _last_evaluation.get("evaluation", {}).get("next_turn_feedback", "") or ""

    return {
        "retrieved_memories": retrieved_memories,
        "retrieved_user_model": retrieved_user_model,
        "narrative": narrative,
        "memory_section": memory_section,
        "last_feedback": last_feedback,
    }


def finalize_turn(user_input: str, response: str, chat_history: Optional[list],
                   ctx: dict, tr=None, turn_version: Optional[int] = None,
                   source_turn_ids: Optional[list] = None) -> dict:
    """The post-response tail: conversational evaluator + consolidation into the
    long-term stores (atomic memories, user model, relationship model,
    self-model, pending threads, narrative). Safe to run AFTER the response has
    been delivered — nothing here can change it; it only shapes the NEXT turn.
    Never raises. Never blocks a later turn.

    `tr` pins trace spans to a specific (already-closed) turn.
    `turn_version` guards against a slow older evaluator overwriting newer
    feedback when overlapping turns finalize out of order (§11).
    `source_turn_ids` are the canonical turn ids this update is grounded in.
    """
    rec = trace.bind(tr)
    chat_history = chat_history or []
    updated_history = list(chat_history) + [{"input": user_input, "response": response}]

    try:
        rec.span_start("evaluator")
        try:
            _current_affect = affect.snapshot()
        except Exception:
            _current_affect = None
        eval_result = evaluator.run_evaluator(
            user_input=user_input,
            eliana_response=response,
            history=updated_history,
            retrieved_memories=ctx.get("retrieved_memories", []),
            retrieved_user_model=ctx.get("retrieved_user_model", []),
            narrative_summary=ctx.get("narrative", ""),
            last_evaluation=_last_evaluation,
            soul_protocol=SOUL_PROTOCOL,
            prosody=ctx.get("prosody"),
            current_affect=_current_affect,
            relationship=ctx.get("relationship"),
            self_model=ctx.get("self_model"),
            pending_threads=ctx.get("pending_threads"),
            eden=bool(ctx.get("eden")),
            eden_beat=ctx.get("eden_beat"),
        )
        rec.span_end("evaluator")

        rec.span_start("persist")
        evaluator.apply_consolidation(eval_result, source_turn_ids, turn_version=turn_version)
        _commit_evaluation(eval_result, turn_version)
        # structured affect / emotion / sensitivity update — off-path, no LLM
        # call, version-guarded, never fatal.
        try:
            affect.commit_from_evaluation(
                eval_result, turn_version, source_turn_ids,
                prosody=ctx.get("prosody"), trigger_text=user_input)
        except Exception as _ae:
            print(f"[affect warning: {_ae} — affect state left unchanged]")
        # 10-turn rolling digest — regenerates the compact context sidecar and
        # aggregates the positive relationship-evidence log into dampened ledger
        # deltas. Off-path, cadence-gated (runs ~1 turn in 10), never fatal.
        try:
            import eliana_digest as _digest
            _digest.note_turn_and_maybe_run(
                updated_history, turn_version=turn_version, source_turn_ids=source_turn_ids)
        except Exception as _de:
            print(f"[digest warning: {_de} — compact state / ledger left unchanged]")
        rec.span_end("persist")
        return eval_result
    except Exception as e:
        rec.span_end("evaluator", error=str(e))
        rec.span_end("persist", error=str(e))
        print(f"[conversational evaluator/memory warning: {e} — continuing without updating long-term state]")
        return {}


def process_turn(user_input: str, chat_history: Optional[list] = None,
                  sensitivities: Optional[dict] = None) -> str:
    """
    Returns the response string. Full self-contained turn for callers that
    want a complete string back (this file's own CLI): retrieve universal
    memory -> ONE streamed generation call (collected here into a full
    string) -> conversational evaluator + persist inline.

    Callers that want the tokens as they arrive should use
    executor.process_user_turn() (voice) or stream_model() directly. The
    evaluator runs inline here because this path has no latency-sensitive
    consumer.
    """
    global _last_system_prompt
    _ensure_last_evaluation_loaded()
    chat_history = chat_history or []

    ctx = retrieve_turn_context(user_input)
    system_prompt = build_streaming_generation(user_input, chat_history, ctx, sensitivities)
    _last_system_prompt = system_prompt

    _cm = conversational_model()
    trace.span_start("final_llm", streamed=True, max_tokens=2200,
                     model_alias=_cm["alias"], provider=_cm["provider"], model=_cm["model"])
    parts, first = [], True
    for delta in stream_model(system_prompt, user_input, max_tokens=2200):
        if first:
            trace.mark("final_llm.first_token", streamed=True)
            first = False
        parts.append(delta)
    response = "".join(parts).strip() or "I don't have anything to say to that."
    trace.span_end("final_llm", streamed=True, chars=len(response))

    finalize_turn(user_input, response, chat_history, ctx)
    return response


# ─────────────────────────────────────────────────────────────────────────────
# MANUAL TEST LOOP
# ─────────────────────────────────────────────────────────────────────────────

COMMANDS_HELP = """
Available commands:
  /soul           Show the MASTER PERSONHOOD (SOUL_PROTOCOL) block
  /cognition      Show the latent SILENT_COGNITION block
  /affect         Show the structured 17D affect / emotion / sensitivity state
  /sensitivities  Show current (committed / adapted) sensitivity values
  /prompt         Show the FULL system prompt sent to the model on the last turn
  /history        Show recent conversation history
  /provider       Show the current model provider/model
  /memory         Show stored retrieval memories (no embedding vectors)
  /user           Show stored user-model entries (no embedding vectors)
  /narrative      Show the current narrative summary
  /eval           Show the last evaluator result
  /help           Show this list
  quit            Exit
"""


def main():
    import sys
    _alias = None
    for i, a in enumerate(sys.argv):
        if a == "--model" and i + 1 < len(sys.argv):
            _alias = sys.argv[i + 1]
        elif a.startswith("--model="):
            _alias = a.split("=", 1)[1]
    try:
        alias, preset = set_conversational_model(_alias)
    except KeyError as e:
        print(f"Unknown conversational model preset {e.args[0]!r}.\n"
              f"Available: {', '.join(CONVERSATIONAL_MODELS)}")
        sys.exit(2)
    print(f"[MODEL] Conversational: {alias} -> {preset['provider']} / {preset['model']}")
    print("Type 'quit' to exit. Type '/help' to see all inspection commands.\n")

    history = deque(maxlen=10)
    sensitivities = None  # let build_streaming_generation use the committed / adapted six
    _ensure_last_evaluation_loaded()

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

        if lowered == "/soul":
            print(SOUL_PROTOCOL)
            print()
            continue

        if lowered in ("/cognition", "/silent"):
            print(SILENT_COGNITION)
            print()
            continue

        if lowered == "/sensitivities":
            print("committed / adapted:", json.dumps(affect.current_sensitivities(), indent=2))
            print("static baseline:    ", json.dumps(DEFAULT_SENSITIVITIES, indent=2))
            print()
            continue

        if lowered == "/affect":
            print(affect.describe())
            print()
            continue

        if lowered == "/prompt":
            if _last_system_prompt is None:
                print("No system prompt generated yet — send a message first.\n")
            else:
                print(_last_system_prompt)
                print()
            continue

        if lowered == "/history":
            if not history:
                print("No conversation history yet.\n")
            else:
                for entry in history:
                    print(f"You: {entry['input']}")
                    print(f"Eliana: {entry['response']}\n")
            continue

        if lowered == "/provider":
            cm = conversational_model()
            print(f"Conversational preset: {cm['alias']} -> {cm['provider']} / {cm['model']}\n")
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

        if lowered == "/eval":
            print(json.dumps(_last_evaluation, indent=2) if _last_evaluation else "No evaluator result yet.")
            print()
            continue

        response = process_turn(user_input, list(history), sensitivities)

        print(f"Eliana: {response}\n")
        history.append({"input": user_input, "response": response})


if __name__ == "__main__":
    main()
