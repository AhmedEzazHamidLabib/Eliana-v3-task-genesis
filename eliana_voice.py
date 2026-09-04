"""
eliana_voice.py

Hume EVI voice interface for Eliana-JARVIS.

Hume owns real-time audio transport, transcription, turn detection, and
expressive speech synthesis. It does NOT own personality, memory,
evaluation, task logic, or the mode classifier — every user turn (typed
or spoken) reaches the exact same executor.process_user_turn() pipeline.
Voice profiles below are vocal facets of one Eliana, not separate
identities, memories, or SOUL_PROTOCOLs.

Two pieces run together in one process (`python executor.py --voice`):
  1. A local CLM (Custom Language Model) HTTP server — Hume calls this
     over the internet (via a dev tunnel) for each turn. We adapt Hume's
     OpenAI-style request into ONE call to process_user_turn() and stream
     the result back as an OpenAI-compatible SSE response.
  2. The EVI microphone client — holds the live websocket to Hume,
     streams mic audio in, plays synthesized speech out, and is the only
     thing that can push a live mid-chat voice_id change (needed for
     /voice while a session is active).

Import direction: executor.py imports this module lazily, inside
main()/main_voice()/the "/voice" branch — never at module load time — so
this file can import `executor` at its own top level with no cycle.
"""

import asyncio
import base64
import json
import os
import re
import time
import traceback
import uuid
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

import executor  # noqa: E402  (see import-direction note above)
import eliana_trace as trace  # noqa: E402  (diagnostic latency instrumentation only)
import eliana_history as _history  # noqa: E402  (leaf; centralized bootstrap stripping, 2B.8)


# ─────────────────────────────────────────────────────────────────────────
# §5 — SEPARATE SPEECH CONTENT FROM PROSODY
#
# Hume (via the EVI config) can append a vocal-affect description to the
# message content, e.g.  "...It's so random. {very slightly bored, calm}"
# or "...random. {Concentration: 0.19 Boredom: 0.15}". That is NOT literal
# user speech. Strip it out; keep prosody as structured, SECONDARY evidence.
# ─────────────────────────────────────────────────────────────────────────
_EMOTION_WORDS = (
    r"calm|bored|focus|focused|concentrat\w*|interest\w*|excit\w*|anxious|anxiety|tired|"
    r"amus\w*|confus\w*|content\w*|determin\w*|distress\w*|surprise\w*|joy|anger|angry|"
    r"sad\w*|fear\w*|afraid|disgust\w*|nervous|awkward|doubt\w*|realization|contempt|"
    r"pride|proud|relief|relieved|satisfaction|satisfied|desire|love|admiration|"
    r"disappoint\w*|annoy\w*|irritat\w*|curious|curiosity|enthusias\w*|neutral"
)
_PROSODY_TAIL_RE = re.compile(
    rf"\s*[\{{\[]\s*[^{{}}\[\]]*?(?:{_EMOTION_WORDS})[^{{}}\[\]]*[\}}\]][\s.!?]*$",
    re.IGNORECASE | re.DOTALL,
)
_INTENSITY_MAP = {
    "extremely": 0.9, "very": 0.8, "quite": 0.62, "somewhat": 0.4,
    "slightly": 0.28, "a little": 0.22, "very slightly": 0.15,
}
# CENTRALIZED (2B.8) in eliana_history.strip_bootstrap — the single source of
# truth for "is this Hume's synthetic greeting-bootstrap control string, alone
# or glued as a prefix onto real speech (with any/no separating punctuation)".
# ui/hume-voice.js `stripBootstrap`/`BOOTSTRAP_PREFIX_RE` mirrors this exact
# pattern (a browser file can't import this module — kept in sync by hand).
_strip_bootstrap = _history.strip_bootstrap


_ECHO_MIN_TOKENS = 2


def _echo_norm(s: str) -> list[str]:
    """Tokenize for echo comparison: lowercase, apostrophes dropped ("it's" ->
    "its", which is how most STT renders it), punctuation flattened."""
    s = (s or "").lower()
    s = re.sub(r"[‘’ʼ']", "", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return [w for w in s.split() if w]


def _tok_eq(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) <= 3 or len(b) <= 3 or abs(len(a) - len(b)) > 1:
        return False
    # edit distance <= 1
    i = j = edits = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if len(a) > len(b):
            i += 1
        elif len(b) > len(a):
            j += 1
        else:
            i += 1
            j += 1
    return edits + (len(a) - i) + (len(b) - j) <= 1


def _echo_lead_len(a_tok: list[str], u_tok: list[str]) -> int:
    """How many LEADING tokens of `u_tok` echo a contiguous run of `a_tok`."""
    best = 0
    for start in range(len(a_tok)):
        k = 0
        while (start + k < len(a_tok) and k < len(u_tok)
               and _tok_eq(a_tok[start + k], u_tok[k])):
            k += 1
        best = max(best, k)
    return best


def self_echo_from_texts(assistant_text: str, user_text: str) -> tuple[str, bool]:
    """Core echo test on a text pair. Returns (remainder, was_echo):
      - ("",  True)  pure echo — suppress the turn entirely
      - (rem, True)  echo + a real user continuation — keep only `rem`
      - (user_text, False)  genuine user speech (incl. a real barge-in)
    Conservative: the user must echo a contiguous run that STARTS the utterance
    and covers the whole utterance, or >= the first ~4 words of what Eliana said.
    """
    a_tok = _echo_norm(assistant_text)
    u_tok = _echo_norm(user_text)
    if not a_tok or not u_tok:
        return user_text, False
    lead = _echo_lead_len(a_tok, u_tok)
    full_echo = lead == len(u_tok) and lead >= 1 and (
        lead >= _ECHO_MIN_TOKENS or lead == len(a_tok))
    echo_then_more = lead >= _ECHO_MIN_TOKENS and lead >= min(len(a_tok), 4)
    if not full_echo and not echo_then_more:
        return user_text, False
    if lead >= len(u_tok):
        return "", True
    # drop the first `lead` REAL words (skip words that normalise to nothing —
    # a lone dash / punctuation — so the raw slice stays aligned with u_tok)
    words = user_text.split()
    kept = 0
    remainder = ""
    for i, w in enumerate(words):
        if _echo_norm(w):
            kept += 1
            if kept == lead:
                remainder = " ".join(words[i + 1:])
                break
    return remainder.lstrip(" ,.;:!?-–").strip(), True


def _strip_self_echo(messages: list, transcript: str) -> tuple[str, bool]:
    """Hume runs server-side VAD/STT on the raw mic and, on speakers, transcribes
    Eliana's own TTS output as a USER message — then calls THIS CLM with it as the
    newest user turn. Detect that: the newest user message echoes the assistant
    message IMMEDIATELY before it (positional, not timestamp — Hume resends the
    whole history each call, so an echo of a much older line the user deliberately
    repeats later has other turns in between and is NOT flagged)."""
    if not transcript.strip() or not isinstance(messages, list):
        return transcript, False
    last_user_idx = last_asst_idx = -1
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            continue
        if m.get("role") == "user":
            last_user_idx = i
        elif m.get("role") == "assistant":
            last_asst_idx = i
    # the assistant turn must sit just before this user turn (allow one gap for a
    # tool / system message Hume may interleave)
    if last_asst_idx < 0 or not (0 <= last_user_idx - last_asst_idx <= 2):
        return transcript, False
    return self_echo_from_texts(_message_text(messages[last_asst_idx]), transcript)


def _parse_prosody_string(block: str) -> dict:
    """Rough structured prosody from the stripped '{...}' description.
    Numeric 'Name: 0.19' pairs are used verbatim; word descriptions like
    'very slightly bored' map to a low score. Deliberately coarse — this is
    weak evidence and must behave like weak evidence."""
    out: dict = {}
    inner = block.strip("{}[] \n")
    for name, val in re.findall(r"([A-Za-z][A-Za-z ]+?)\s*[:=]\s*([0-9]*\.?[0-9]+)", inner):
        out[name.strip().title()] = round(float(val), 3)
    if out:
        return out
    for phrase in re.split(r"[,;]| and ", inner):
        phrase = phrase.strip().lower()
        if not phrase:
            continue
        score = 0.3
        for k, v in sorted(_INTENSITY_MAP.items(), key=lambda kv: -len(kv[0])):
            if phrase.startswith(k):
                score = v
                phrase = phrase[len(k):].strip()
                break
        m = re.search(rf"({_EMOTION_WORDS})", phrase)
        if m:
            out[m.group(1).title()] = score
    return out


def _split_transcript_and_prosody(content: str) -> tuple[str, dict]:
    """Returns (clean_transcript, prosody_dict). Strips trailing prosody
    blocks (possibly more than one) from the literal transcript."""
    prosody: dict = {}
    text = content or ""
    for _ in range(3):
        m = _PROSODY_TAIL_RE.search(text)
        if not m:
            break
        prosody.update(_parse_prosody_string(m.group(0)))
        text = text[:m.start()].rstrip()
    return text.strip(), prosody


# ─────────────────────────────────────────────────────────────────────────
# CLM HTTP REQUEST-LIFECYCLE INSTRUMENTATION (diagnostic — Hume/ngrok 502)
#
# Every POST /chat/completions is tagged with a short request id and each
# lifecycle stage is logged to stdout as `[CLM <rid>] ...`, so a live voice
# session shows exactly where a failing request died relative to the
# `[VOICE] error (E0724) ... 502` lines Hume prints. Also tracks how many
# CLM requests overlap and whether the previous turn's off-path
# evaluator/persistence is still running when a new request lands.
# ─────────────────────────────────────────────────────────────────────────
_clm = {
    "seq": 0,            # monotonically increasing request counter
    "active": 0,         # requests currently inside the handler
    "last_completed": None,
    "server_started_at": None,
}


def _clog(rid: str, msg: str) -> None:
    print(f"[CLM {rid}] {msg}", flush=True)


def clm_stats() -> dict:
    return dict(_clm)


# ── TEMPORARY diagnostic: log the real Hume CLM payload shape ─────────────
# Remove (or set HUME_CLM_DEBUG=0) once the live incoming shape is confirmed.
# SAFE: prints structural metadata + a short repr of USER text only — never
# system prompts, assistant turns, API keys, or memory.
_CLM_SHAPE_DEBUG = os.getenv("HUME_CLM_DEBUG", "1") not in ("0", "false", "False", "")


def _payload_shape_meta(payload) -> str:
    if not isinstance(payload, dict):
        return f"payload_type={type(payload).__name__}"
    msgs = payload.get("messages")
    roles = ([m.get("role") for m in msgs if isinstance(m, dict)]
             if isinstance(msgs, list) else None)
    return (f"keys={sorted(payload.keys())} "
            f"n_messages={len(msgs) if isinstance(msgs, list) else 'N/A'} "
            f"roles={roles}")


def _log_payload_shape(rid: str, payload) -> None:
    if not _CLM_SHAPE_DEBUG:
        return
    if not isinstance(payload, dict):
        _clog(rid, f"[CLM SHAPE] payload is {type(payload).__name__}, not dict")
        return
    _clog(rid, f"[CLM SHAPE] top-level keys: {sorted(payload.keys())}")
    msgs = payload.get("messages")
    if not isinstance(msgs, list):
        _clog(rid, f"[CLM SHAPE] 'messages' is {type(msgs).__name__}, not a list")
        return
    _clog(rid, f"[CLM SHAPE] message count: {len(msgs)}")
    for i, m in enumerate(msgs):
        if not isinstance(m, dict):
            _clog(rid, f"[CLM SHAPE]   [{i}] non-dict: {type(m).__name__}")
            continue
        role = m.get("role")
        c = m.get("content")
        ctype = f"list[{len(c)}]" if isinstance(c, list) else type(c).__name__
        line = f"[CLM SHAPE]   [{i}] role={role!r} content={ctype}"
        if role == "user":
            txt = _message_text(m)
            line += f"  user_text_tail(<=300)={txt[-300:]!r}"
            if isinstance(m.get("models"), dict):
                line += f"  models_keys={sorted(m['models'].keys())}"
        _clog(rid, line)


# ─────────────────────────────────────────────────────────────────────────
# WARDROBE — vocal facets of Eliana, not separate people/personas/agents.
# Switching voice never touches SOUL_PROTOCOL, memory, or cognitive state.
# ─────────────────────────────────────────────────────────────────────────
VOICE_PROFILES = {
    "eliana": "d6fd5cc2-53e6-4e80-ba83-93972682386a",
    "shekinah": "f898a92e-685f-43fa-985b-a46920f0650b",
    "prairie": "aeaaf1f8-fe31-49ae-893d-c744e5207bc2",
    "vogue": "5bbc32c1-a1f6-44e8-bedb-9870f23619e2",
    "zeitgeist": "ebba4902-69de-4e01-9846-d8feba5a1a3f",
    "chokhmah": "a7ecc00a-6fc0-4546-8126-e12cfd8de3bf",
    "hawwa": "71de875d-bc14-4ed5-87da-8584ba4ea247",
    "noir": "faf64860-5d8c-44b2-9fc3-88717d307ce8",
    "kiwi": "35fc083c-a935-40cb-8cfe-805e76009041",
    "asiyah": "5bb7de05-c8fe-426a-8fcc-ba4fc4ce9f9c",
}
DEFAULT_VOICE = "eliana"

_current_voice_name = DEFAULT_VOICE
_active_socket = None  # set while an EVI session is live; enables mid-chat /voice


def resolve_voice(name: str) -> Optional[str]:
    """Case-insensitive wardrobe lookup. None if the name isn't in the wardrobe."""
    return VOICE_PROFILES.get((name or "").strip().lower())


def get_current_voice() -> str:
    return _current_voice_name


def format_wardrobe() -> str:
    lines = [f"Current voice: {_current_voice_name}", "", "Available voices:"]
    for name in VOICE_PROFILES:
        lines.append(f"  {name}" + ("  (current)" if name == _current_voice_name else ""))
    return "\n".join(lines)


def is_voice_command(text: str) -> bool:
    t = text.strip().lower()
    return t == "/voice" or t.startswith("/voice ")


async def set_voice(name: str) -> str:
    """
    Switches presentation-only current_voice state. If an EVI socket is
    live, also pushes the real mid-chat session_settings update — per
    Hume's own documentation this does not affect chat context or
    conversation history, and it touches nothing in Eliana's cognitive
    state (memory/task/evaluator/executor) either way.
    """
    global _current_voice_name

    voice_id = resolve_voice(name)
    if voice_id is None:
        return f"'{name}' isn't in the wardrobe — invalid names fail cleanly, no silent fallback.\n\n{format_wardrobe()}"

    _current_voice_name = name.strip().lower()

    if _active_socket is not None:
        from hume.empathic_voice.types import SessionSettings
        try:
            await _active_socket.send_session_settings(SessionSettings(voice_id=voice_id))
        except Exception as e:
            return f"Voice set to {_current_voice_name} locally, but the live Hume session couldn't be updated: {e}"

    return f"Voice set to {_current_voice_name}."


async def handle_voice_command(text: str) -> str:
    """Intercepted BEFORE the classifier — zero classifier/generation/
    evaluator calls, never enters Eliana's conversational memory."""
    stripped = text.strip()
    if stripped.lower() == "/voice":
        return format_wardrobe()
    return await set_voice(stripped[len("/voice "):].strip())


# ─────────────────────────────────────────────────────────────────────────
# CLM ADAPTER — Hume calls this; we adapt into process_user_turn()
# ─────────────────────────────────────────────────────────────────────────
CLM_HOST = os.getenv("HUME_CLM_HOST", "127.0.0.1")
CLM_PORT = int(os.getenv("HUME_CLM_PORT", "8765"))
CLM_SHARED_SECRET = os.getenv("HUME_CLM_SHARED_SECRET")  # optional; see CLAUDE.md


class ClmParseError(Exception):
    """The CLM payload is structurally present but no genuine user utterance
    could be extracted, and it is NOT the synthetic bootstrap request. Fail
    loud — never silently fall back to greeting."""


def _message_text(m: dict) -> str:
    """Plain text of one OpenAI-style message. `content` may be a string OR a
    structured list of content parts ({"type":"text","text":...}, or a bare
    string, or {"text":...}). Returns "" when there is no text."""
    if not isinstance(m, dict):
        return ""
    c = m.get("content", "")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for p in c:
            if isinstance(p, str):
                out.append(p)
            elif isinstance(p, dict):
                t = p.get("text")
                if t is None and p.get("type") in (None, "text", "input_text", "output_text"):
                    t = p.get("content")
                if isinstance(t, str):
                    out.append(t)
        return " ".join(x for x in out if x)
    return ""


def _extract_user_turn(payload: dict) -> tuple[str, dict, bool]:
    """
    Parse a Hume Custom-LM POST /chat/completions payload into
    (clean_transcript, prosody_dict, is_bootstrap).

    - Walk messages newest -> oldest; the transcript is the NEWEST genuine
      `role == "user"` message. Its `content` may be a plain string OR a
      structured text-content array.
    - `is_bootstrap` is True whenever that newest user utterance OPENS WITH
      Hume's synthetic greeting-trigger directive — a SESSION-semantic event,
      not tied to whether real speech happens to be glued onto it (2B.8: a
      caller must decide the greeting purely from this flag, never from
      whether `transcript` is empty). `transcript` is always just the real
      remainder (possibly "" for a pure bootstrap) — the caller (see
      `chat_completions`) decides what to do with a non-empty remainder
      attached to a bootstrap trigger. This is decided ONLY from the newest
      message — never scan the resent history — so a stale instruction
      further back can't make a later real turn bootstrap (the original
      regression).
    - If there are user messages but none yields any text (and it is not the
      bootstrap request) -> raise ClmParseError. Do NOT treat as bootstrap.
    - The literal transcript (prosody description stripped, §5) is what
      routing / embeddings / history / quoted speech use. Prosody is
      secondary structured evidence.
    """
    messages = payload.get("messages")
    if not isinstance(messages, list):
        raise ClmParseError(f"'messages' is {type(messages).__name__}, not a list")

    user_msgs = [m for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    newest_user = user_msgs[-1] if user_msgs else None
    newest_any = next((m for m in reversed(messages) if isinstance(m, dict)), None)

    # ── bootstrap: decided ONLY from the NEWEST message ─────────────────────
    # The current turn is a bootstrap iff the newest user message (or the newest
    # message, when none is from the user) IS Hume's synthetic greeting
    # instruction, or BEGINS with it. We look only at the newest message — never
    # scan the resent history — so a stale instruction further back can't make a
    # later real turn bootstrap (the original regression).
    #
    # `has_assistant` is deliberately NOT a condition here: on every RECONNECT
    # Hume re-injects the greeting instruction as a fresh newest user message
    # while ALSO resending the prior assistant greeting. That reconnect IS a
    # bootstrap request — the CLM adapter then SUPPRESSES it (greet once per
    # backend session, see `state.greeting_emitted`); it must never be mistaken
    # for real user speech (that was the "greeting repeats / shows as You" bug).
    cand = newest_user if newest_user is not None else newest_any
    cand_remainder, cand_is_bootstrap = _strip_bootstrap(
        _message_text(cand) if cand is not None else "")
    if cand_is_bootstrap and not cand_remainder:
        return "", {}, True                      # pure greeting instruction

    if newest_user is None:
        # No user turn, and not the greeting instruction. Odd/empty request —
        # fail loud rather than greeting.
        roles = [m.get("role") for m in messages if isinstance(m, dict)]
        raise ClmParseError(f"no user message and not a bootstrap request (roles={roles})")

    # real speech. If Hume glued the greeting instruction onto the front, keep
    # ONLY the real remainder — the instruction is never part of the transcript.
    raw = cand_remainder if cand_is_bootstrap else _message_text(newest_user)
    if not raw.strip():
        ctype = type(newest_user.get("content")).__name__
        raise ClmParseError(f"newest user message has no extractable text (content={ctype})")

    transcript, prosody = _split_transcript_and_prosody(raw)
    if not transcript.strip():
        transcript = raw.strip()  # whole utterance was an affect block — recover

    # ── self-echo: Hume transcribed Eliana's own speaker output as user speech ──
    # Done LAST, on the otherwise-clean utterance. A pure echo -> "" (the caller
    # suppresses the turn); an echo followed by real user words -> only those.
    echo_remainder, was_echo = _strip_self_echo(messages, transcript)
    if was_echo:
        if _CLM_SHAPE_DEBUG:
            print(f"[CLM SELF-ECHO] Hume heard Eliana's own output as user speech: "
                  f"{transcript!r} -> {echo_remainder!r}", flush=True)
        transcript = echo_remainder

    scores = ((newest_user.get("models") or {}).get("prosody") or {}).get("scores")
    if isinstance(scores, dict) and scores:
        try:
            prosody = {**{str(k).title(): round(float(v), 3) for k, v in scores.items()}, **prosody}
        except (TypeError, ValueError):
            pass

    # STAGE 3→5 diagnostic — the transcript Hume delivered in the CLM POST vs.
    # what our extraction hands to routing / canonical history / generation.
    # `raw` is Hume's text verbatim; our only transform is stripping a trailing
    # {prosody} block. If a spoken word (e.g. profanity) is missing from `raw`,
    # it was lost upstream in Hume ASR, not here. Behind HUME_CLM_DEBUG.
    if _CLM_SHAPE_DEBUG:
        if transcript != raw.strip():
            print(f"[CLM TRANSCRIPT] hume_raw={raw!r}  ->  extracted={transcript!r}  "
                  f"(our transform: trailing prosody block stripped)", flush=True)
        else:
            print(f"[CLM TRANSCRIPT] hume_raw==extracted={transcript!r}  (verbatim, no transform)",
                  flush=True)

    # `cand_is_bootstrap` (2B.8): True whenever the newest message OPENED WITH
    # the greeting-trigger directive, whether or not real speech follows it.
    # The caller decides greeting-vs-ordinary-turn from THIS flag, never from
    # whether `transcript` happens to be empty.
    return transcript, prosody, cand_is_bootstrap


def _sse_chunk(content: str = "", finish_reason: Optional[str] = None,
               first: bool = False) -> dict:
    """One OpenAI-compatible chat.completion.chunk. Per the OpenAI streaming
    convention the first delta carries role, later deltas carry only
    content, and the final chunk carries an empty delta + finish_reason."""
    if finish_reason:
        delta = {}
    elif first:
        delta = {"role": "assistant", "content": content}
    else:
        delta = {"content": content}
    return {
        "id": "elianajarvis-clm",
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


async def _empty_stream():
    """A minimal, valid OpenAI-style SSE completion — used when a request is
    superseded at arrival (its partial utterance was replaced). Hume has
    already moved on to the fuller turn; this just closes the HTTP request
    cleanly so uvicorn never logs an incomplete response."""
    yield {"data": json.dumps(_sse_chunk("", first=True))}
    yield {"data": json.dumps(_sse_chunk(finish_reason="stop"))}
    yield {"data": "[DONE]"}


async def _canned_stream(text: str):
    """A fixed short line as a valid SSE completion — no cognition, no memory.
    Used for the FORCE_INTERRUPT case where the user said only 'Eliana stop'
    with nothing after it."""
    yield {"data": json.dumps(_sse_chunk(text, first=True))}
    yield {"data": json.dumps(_sse_chunk(finish_reason="stop"))}
    yield {"data": "[DONE]"}


async def _overlap_sse_stream(rid: str, ack_turn, prev, state):
    """ORDINARY_OVERLAP SSE: playful pushback, then the RESUMED original
    response streamed straight from prev.response_buffer. Emits nothing to
    history / memory / the evaluator for `ack_turn`."""
    _done = {"chunks": 0}
    end_reason = "returned normally"
    try:
        first = True
        async for piece in executor.stream_overlap_response(ack_turn, prev, state):
            if not piece:
                continue
            _done["chunks"] += 1
            yield {"data": json.dumps(_sse_chunk(piece, first=first))}
            first = False
        if first:
            yield {"data": json.dumps(_sse_chunk("", first=True))}
        yield {"data": json.dumps(_sse_chunk(finish_reason="stop"))}
        yield {"data": "[DONE]"}
        _clog(rid, f"[DONE] emitted (overlap resume)  chunks={_done['chunks']}")
    except asyncio.CancelledError:
        end_reason = "CANCELLED"
        raise
    except GeneratorExit:
        end_reason = "GENERATOR_EXIT"
        raise
    except BaseException as e:
        end_reason = f"EXCEPTION {type(e).__name__}: {e}"
        _clog(rid, f"overlap SSE raised {type(e).__name__}: {e}")
        traceback.print_exc()
        raise
    finally:
        # _clm["active"] was already decremented before this EventSourceResponse
        # was returned from chat_completions.
        _clog(rid, f"overlap SSE closing — {end_reason}")


async def _warm_up(state: "executor.ElianaState") -> None:
    """§6: pay the cold-start cost (OpenAI client construction + first
    embedding round-trip + memory file reads) in the background at startup
    so the FIRST real turn isn't ~3s slower than the rest. Never blocks
    microphone readiness — fire and forget."""
    try:
        await asyncio.to_thread(eliana_conversational_warm)
        print("[VOICE] warm-up complete (embedding client + memory retrieval primed)")
    except Exception as e:
        print(f"[VOICE] warm-up skipped: {type(e).__name__}: {e}")


def eliana_conversational_warm() -> None:
    import eliana_conversational as ec
    ec._ensure_last_evaluation_loaded()
    ec.retrieve_turn_context("hello")  # primes embed client + retrieval path


def clm_routes(session: "executor.Session", state: "executor.ElianaState",
               *, turn_observer=None):
    """The CLM route objects (POST /chat/completions + GET /health), built
    against a GIVEN session + state. Factored out so a host process (the
    V-Model web UI) can mount them on ITS OWN single Session + ElianaState
    instead of standing up a second CLM server with a second Eliana.
    `build_clm_app` wraps these in a standalone Starlette app for the CLI
    voice path — behaviour there is byte-for-byte unchanged.

    turn_observer (optional): a callable `f(event, turn, **kw)` invoked
    best-effort (never raises into the request) at these points —
      "received"  — TurnContext built + registered, before turn-taking
      "route"     — after classify_turn_relationship (kw: relationship=…)
      "first_token" — first spoken delta reached the SSE
      "done"      — SSE closing (kw: outcome=…, chars=…)
    The CLI path passes nothing; only the UI uses it (phase events +
    inspector capture)."""
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    from sse_starlette.sse import EventSourceResponse

    def _notify(event: str, turn, **kw):
        if turn_observer is None:
            return
        try:
            turn_observer(event, turn, **kw)
        except Exception as e:  # observer failures never touch the voice turn
            print(f"[CLM] turn_observer({event!r}) failed, continuing: "
                  f"{type(e).__name__}: {e}", flush=True)

    async def health(request: Request):
        # Curl the ngrok URL's /health during a 502 to see whether the
        # local server itself is still alive and its event loop responsive.
        pp = state.pending_post_turn
        return JSONResponse({
            "ok": True,
            "t": time.time(),
            "clm": clm_stats(),
            "turn_lock_held": state.turn_lock.locked(),
            "off_path_running": bool(pp is not None and not pp.done()),
        })

    async def chat_completions(request: Request):
        _clm["seq"] += 1
        _clm["active"] += 1
        rid = f"r{_clm['seq']:03d}-{uuid.uuid4().hex[:4]}"
        t_recv = time.monotonic()
        pp = state.pending_post_turn
        _clog(rid, f"request accepted  client={request.client}  "
                   f"active_clm_requests={_clm['active']}  "
                   f"turn_lock_held={state.turn_lock.locked()}  "
                   f"off_path_running={bool(pp is not None and not pp.done())}")

        turn = trc = None
        try:
            if CLM_SHARED_SECRET:
                auth = request.headers.get("authorization", "")
                if auth != f"Bearer {CLM_SHARED_SECRET}":
                    _clog(rid, "REJECTED 401 unauthorized")
                    return JSONResponse({"error": "unauthorized"}, status_code=401)

            try:
                payload = await request.json()
            except Exception as e:
                _clog(rid, f"BODY JSON PARSE FAILED {type(e).__name__}: {e}")
                traceback.print_exc()
                return JSONResponse({"error": f"bad request: {e}"}, status_code=400)

            _log_payload_shape(rid, payload)  # TEMPORARY — see _log_payload_shape

            try:
                user_text, prosody, is_bootstrap = _extract_user_turn(payload)
            except ClmParseError as e:
                # Extraction failed on a NON-bootstrap request. Fail loud —
                # never silently greet.
                _clog(rid, f"[CLM PARSE ERROR] {e}  |  {_payload_shape_meta(payload)}")
                traceback.print_exc()
                return JSONResponse(
                    {"error": f"clm parse error: {e}"}, status_code=422)

            # ── self-echo: the newest "user" message was Eliana's own TTS output
            # that Hume re-transcribed. `_extract_user_turn` returned "" (pure
            # echo). Suppress the turn completely — no TurnContext, no observer,
            # no cognition, no canonical commit — exactly like a repeat bootstrap.
            if not is_bootstrap and not user_text.strip():
                _clog(rid, "SELF-ECHO suppressed — Hume transcribed Eliana's own "
                           "speaker output as user speech (no cognition, no commit)")
                trace.mark("clm.self_echo_suppressed")
                trace.end_turn(outcome="self_echo_suppressed")
                # `turn` is still None here — the outer `finally` does the
                # _clm["active"]-- / last_completed bookkeeping (don't double it).
                return EventSourceResponse(_empty_stream(), sep="\n")

            # ── greet EXACTLY ONCE per SESSION (2B.8: session-semantic, not
            # websocket-connection-semantic) ──
            # `is_bootstrap` fires whenever the newest message OPENS WITH Hume's
            # synthetic greeting-trigger directive — on first connect, every
            # reconnect (page refresh, mic toggle, network reconnect), AND
            # (2B.8 fix) even when Hume glues real speech onto that same
            # request. The greeting itself must still fire EXACTLY ONCE per
            # session regardless of which of those shapes triggered it:
            #   - not yet greeted this session -> fire the ONE opening greeting.
            #     Any real speech glued onto THIS specific request is not used
            #     as the greeting seed (the greeting has its own fixed seed) and
            #     is not committed to canonical history here — if the user kept
            #     talking, Hume resends the growing transcript on its next call
            #     and that speech is captured then; a bare single word lost to
            #     this rare race is preferred over losing the greeting entirely
            #     (the actual regression this fixes).
            #   - already greeted, NOTHING attached -> pure repeat/reconnect
            #     bootstrap: suppress entirely (empty completion, no cognition,
            #     no canonical commit) exactly as before.
            #   - already greeted, real speech attached (a reconnect landing
            #     mid-utterance) -> never re-greet, never suppress the genuine
            #     speech: treat this AS AN ORDINARY TURN using just the
            #     remainder (`is_bootstrap` demoted to False below).
            # The latch is on the shared ElianaState (covers `--ui` in-process +
            # companion CLM + `--voice`), and is set BEFORE dispatch so a
            # reconnect landing while the very first greeting still streams is
            # also suppressed.
            if is_bootstrap:
                already = (state.greeting_emitted
                           or any(t.role == "assistant" for t in state.history.turns))
                if not already:
                    state.greeting_emitted = True   # latch now — race-proof
                    if user_text.strip():
                        _clog(rid, f"bootstrap-trigger carried glued real speech "
                                   f"(dropped from THIS turn, greeting takes "
                                   f"priority this session): {user_text!r}")
                    user_text = ""   # the greeting uses its own fixed seed
                elif not user_text.strip():
                    _clog(rid, "repeat BOOTSTRAP — greeting already emitted this "
                               "session; suppressed (no cognition, no canonical commit)")
                    trace.mark("clm.bootstrap_suppressed")
                    trace.end_turn(outcome="bootstrap_suppressed")
                    # `turn` is still None here, so the outer `finally` does the
                    # _clm["active"]-- / last_completed bookkeeping (don't double it).
                    return EventSourceResponse(_empty_stream(), sep="\n")
                else:
                    # already greeted + real speech glued onto a repeat
                    # bootstrap trigger -> ordinary turn, never re-greet.
                    _clog(rid, f"repeat BOOTSTRAP with real speech attached — "
                               f"treated as an ordinary turn: {user_text!r}")
                    is_bootstrap = False

            # ── build the REQUEST-LOCAL semantic turn and register it ──
            turn = executor.TurnContext(user_text, request_id=rid, prosody=prosody,
                                        is_bootstrap=is_bootstrap, source="voice")
            turn.task = asyncio.current_task()
            trc = trace.begin("voice", user_text)
            turn.trace = trc
            trace.mark("clm.request_received", request_id=rid, bootstrap=is_bootstrap)
            executor.register_incoming_turn(state, turn)
            _notify("received", turn)

            if prosody:
                print(f"[VOICE] prosody(evidence): { {k: round(v,2) for k,v in list(prosody.items())[:4]} }")
            print(f"[VOICE {rid}] user{' [BOOTSTRAP]' if is_bootstrap else ''}: {user_text!r}")

            if turn.status == "superseded":
                _clog(rid, "SUPERSEDED at arrival by a fuller utterance (TRANSCRIPT_REVISION) — empty completion")
                trace.mark("turn.superseded")
                trace.end_turn(outcome="superseded")
                _notify("done", turn, outcome="superseded", chars=0)
                _clm["active"] -= 1
                _clm["last_completed"] = time.time()
                return EventSourceResponse(_empty_stream(), sep="\n")

            # ── turn-taking: FORCE_INTERRUPT / THINKING_ESCALATION / OVERLAP ──
            rel = executor.classify_turn_relationship(state, turn)
            _notify("route", turn, relationship=rel)
            if rel == "thinking_escalation":
                # explicit "use thinking mode" spoken while Eliana was still
                # answering: abandon that answer (NO overlap pushback/resume),
                # then fall through to event_stream — _dispatch_user_turn routes
                # THINKING and _run_thinking reruns the recovered objective once.
                cancelled = executor.apply_thinking_escalation(state, turn)
                trace.mark("thinking_escalation.detected", cancelled=bool(cancelled))
                _clog(rid, "THINKING_ESCALATION — active conversational answer "
                           "abandoned; objective rerouted to THINKING"
                           + ("" if cancelled is not None else " (no active turn)"))
                print("[THINKING_ESCALATION] explicit thinking-mode request "
                      "mid-response", flush=True)
            elif rel == "force_interrupt":
                cancelled = executor.apply_force_interrupt(state, turn)
                _matched, remainder = executor.split_force_interrupt(turn.raw_text)
                print('[FORCE_INTERRUPT] phrase detected: "Eliana stop"', flush=True)
                if cancelled is not None:
                    print("[FORCE_INTERRUPT] provider stream cancelled", flush=True)
                trace.mark("force_interrupt.detected", cancelled=bool(cancelled),
                           had_remainder=bool(remainder))
                if not remainder:
                    print("[FORCE_INTERRUPT] user turn started (no trailing instruction)", flush=True)
                    trace.end_turn(outcome="force_interrupt_no_remainder")
                    _notify("done", turn, outcome="force_interrupt_no_remainder", chars=0)
                    _clm["active"] -= 1
                    _clm["last_completed"] = time.time()
                    return EventSourceResponse(
                        _canned_stream("Okay — I'm listening."), sep="\n")
                # the remainder becomes the new authoritative turn
                turn.raw_text = remainder
                turn.norm_text = executor._normalize_turn_text(remainder)
                turn.revised_prev = None
                user_text = remainder
                print(f"[FORCE_INTERRUPT] user turn started: {remainder!r}", flush=True)
                trace.mark("force_interrupt.remainder", text=remainder[:80])
            elif rel == "overlap":
                prev = executor._prev_live_turn(state, exclude=turn)
                turn.status = "overlap_ack"
                trace.mark("route.forced", mode="OVERLAP_ACK")
                trace.mark("overlap.ack_turn", prev=(prev.request_id if prev else None))
                trace.end_turn(outcome="overlap_ack")
                _clm["active"] -= 1
                _clm["last_completed"] = time.time()
                _clog(rid, f"ORDINARY_OVERLAP — Eliana retains the floor, resuming "
                           f"{prev.request_id if prev else '?'}")
                _notify("done", turn, outcome="overlap_ack", chars=0)
                return EventSourceResponse(
                    _overlap_sse_stream(rid, turn, prev, state), sep="\n")
        finally:
            if turn is None:  # rejected / parse-failed above
                _clm["active"] -= 1
                _clm["last_completed"] = time.time()

        async def event_stream():
            _clog(rid, f"SSE generator opened; process_user_turn starting  route_seed={turn.raw_text[:60]!r}")
            _done = {"outcome": "incomplete", "chars": 0, "chunks": 0}
            end_reason = "returned normally"
            agen = None
            _gen_exit = False
            try:
                if not user_text.strip() and not is_bootstrap:
                    _done["outcome"] = "empty_user_text"
                    yield {"data": json.dumps(_sse_chunk("", first=True))}
                    yield {"data": json.dumps(_sse_chunk(finish_reason="stop"))}
                    yield {"data": "[DONE]"}
                    _clog(rid, "[DONE] emitted (empty user text)")
                    return

                if is_voice_command(user_text):
                    trace.mark("route.forced", mode="VOICE_COMMAND")
                    reply = await handle_voice_command(user_text)
                    trace.mark("sse.first_token", chars=len(reply))
                    _done.update(chars=len(reply), chunks=1)
                    _clog(rid, "first SSE event emitted (voice command)")
                    yield {"data": json.dumps(_sse_chunk(reply, first=True))}
                else:
                    # Stream Eliana's tokens straight through as OpenAI-style
                    # chat.completion.chunk deltas — one per upstream delta,
                    # emitted as the model produces it. No buffering.
                    collected = []
                    agen = executor.process_user_turn(turn, session, state)
                    async for delta in agen:
                        if not delta:
                            continue
                        is_first = _done["chunks"] == 0
                        if is_first:
                            trace.mark("sse.first_token", chars=len(delta))
                            _clog(rid, "first SSE content event emitted")
                            _notify("first_token", turn)
                        _done["chunks"] += 1
                        collected.append(delta)
                        yield {"data": json.dumps(_sse_chunk(delta, first=is_first))}
                    reply = "".join(collected)
                    if _done["chunks"] == 0:
                        # nothing spoken (e.g. /raw) — still a valid completion
                        trace.mark("sse.first_token", chars=0)
                        _done["chunks"] = 1
                        yield {"data": json.dumps(_sse_chunk("", first=True))}
                    _done["chars"] = len(reply)
                    print(f"[VOICE] Eliana: {reply}")

                _done["outcome"] = "ok"
                yield {"data": json.dumps(_sse_chunk(finish_reason="stop"))}
                trace.mark("sse.done", content_chunks=_done["chunks"])
                yield {"data": "[DONE]"}
                _clog(rid, f"[DONE] emitted  chunks={_done['chunks']}  chars={_done['chars']}")
            except asyncio.CancelledError:
                end_reason = "CANCELLED (client disconnect / server shutdown)"
                _done["outcome"] = "cancelled"
                raise
            except GeneratorExit:
                end_reason = "GENERATOR_EXIT (consumer stopped iterating early)"
                _done["outcome"] = "generator_exit"
                _gen_exit = True
                raise
            except BaseException as e:
                end_reason = f"EXCEPTION {type(e).__name__}: {e}"
                _done["outcome"] = "exception"
                _clog(rid, f"SSE generator raised {type(e).__name__}: {e}")
                traceback.print_exc()
                raise
            finally:
                # Force prompt cleanup of the inner pipeline generator so
                # ElianaState.turn_lock is released deterministically rather
                # than whenever GC gets around to aclose() — a held lock
                # would stall the NEXT Hume request (-> ngrok 502).
                # Skip the await when WE are being closed via GeneratorExit
                # (can't await across it); the runtime finalizes the inner
                # generator anyway, and turn_lock's __aexit__ is synchronous.
                if agen is not None and not _gen_exit:
                    try:
                        await agen.aclose()
                    except Exception as e:
                        _clog(rid, f"inner generator aclose() raised {type(e).__name__}: {e}")
                _clog(rid, f"SSE generator closing — {end_reason}  "
                           f"turn_lock_held={state.turn_lock.locked()}")
                try:
                    trace.end_turn(pending_task=state.pending_post_turn,
                                   outcome=_done["outcome"], reply_chars=_done["chars"])
                except Exception as e:
                    _clog(rid, f"trace.end_turn raised {type(e).__name__}: {e}")
                    traceback.print_exc()
                _clm["active"] -= 1
                _clm["last_completed"] = time.time()
                _notify("done", turn, outcome=_done["outcome"], chars=_done["chars"])
                _clog(rid, f"request completed  outcome={_done['outcome']}  "
                           f"elapsed={(time.monotonic() - t_recv):.2f}s  "
                           f"turn_lock_held={state.turn_lock.locked()}  "
                           f"active_clm_requests={_clm['active']}")

        # sse-starlette defaults to "\r\n" between SSE fields/events; Hume's
        # CLM parser needs plain "\n\n" boundaries. Force "\n" (transport
        # detail only — one JSON object per event, one trailing [DONE]).
        return EventSourceResponse(event_stream(), sep="\n")

    return [
        Route("/chat/completions", chat_completions, methods=["POST"]),
        Route("/health", health, methods=["GET"]),
    ]


def build_clm_app(session: "executor.Session", state: "executor.ElianaState",
                  *, turn_observer=None):
    """Standalone Starlette CLM app for the CLI voice path
    (`python executor.py --voice` / `--clm-server`). Thin wrapper over
    clm_routes(); unchanged behaviour."""
    from starlette.applications import Starlette
    return Starlette(routes=clm_routes(session, state, turn_observer=turn_observer))


# ─────────────────────────────────────────────────────────────────────────
# EVI MICROPHONE CLIENT
# ─────────────────────────────────────────────────────────────────────────
async def start_clm_server(session: "executor.Session", state: "executor.ElianaState"):
    """
    Starts the local CLM HTTP server on its own — the same
    build_clm_app() used everywhere, just factored out of run_voice_mode()
    so it can also be kept alive standalone (see run_clm_server_only()
    below) without a Hume connection or HUME_CONFIG_ID. Returns
    (server, server_task); the caller owns the server's lifetime
    (set server.should_exit = True, then await server_task to stop it).
    """
    import uvicorn

    app = build_clm_app(session, state)
    uv_config = uvicorn.Config(app, host=CLM_HOST, port=CLM_PORT, log_level="warning")
    server = uvicorn.Server(uv_config)
    server_task = asyncio.create_task(server.serve())
    _clm["server_started_at"] = time.time()
    asyncio.create_task(_warm_up(state))  # §6 — background, never blocks mic
    print(f"[VOICE] local CLM endpoint listening on http://{CLM_HOST}:{CLM_PORT}/chat/completions")
    print(f"[VOICE] liveness check: GET http://{CLM_HOST}:{CLM_PORT}/health")
    print("[VOICE] this must be reachable at a PUBLIC https:// URL for Hume to call it — see CLAUDE.md")
    return server, server_task


async def run_clm_server_only(session: "executor.Session", state: "executor.ElianaState") -> None:
    """
    Bootstrap mode: keeps ONLY the CLM HTTP endpoint alive — no Hume
    connection, no HUME_CONFIG_ID required. Exists to break the chicken-
    and-egg problem of creating your first Hume EVI config: the dashboard
    needs a live, publicly-reachable CLM URL to test/save against, but
    that URL's config_id doesn't exist until after the config is created.
    Bring this up, point a tunnel at port 8765, finish the dashboard setup,
    put the resulting HUME_CONFIG_ID in .env, then use the real
    `python executor.py --voice` for actual voice sessions.
    """
    server, server_task = await start_clm_server(session, state)
    print("[VOICE] CLM server running standalone (no Hume connection yet) — Ctrl+C to stop.")
    try:
        await server_task
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        server.should_exit = True
        print("[VOICE] CLM server stopped.")


async def run_voice_mode(session: "executor.Session", state: "executor.ElianaState") -> None:
    """
    Starts the local CLM server and the EVI microphone client together in
    this one process. Requires HUME_API_KEY and HUME_CONFIG_ID (a Hume
    EVI config already pointed at this machine's public CLM URL — see
    CLAUDE.md's Hume section for the one-time dashboard setup this can't
    do on your behalf; use `python executor.py --clm-server` to bring the
    CLM endpoint up for that setup before HUME_CONFIG_ID exists).
    """
    global _active_socket

    api_key = os.getenv("HUME_API_KEY")
    config_id = os.getenv("HUME_CONFIG_ID")

    if not api_key:
        print("[VOICE] Missing HUME_API_KEY in .env — cannot start voice mode.")
        return
    if not config_id:
        print("[VOICE] Missing HUME_CONFIG_ID in .env. Voice mode needs a one-time Hume")
        print("[VOICE] EVI config pointed at this machine's public CLM URL — see CLAUDE.md.")
        print("[VOICE] Run 'python executor.py --clm-server' to bring the CLM endpoint up")
        print("[VOICE] first and finish that one-time setup.")
        return

    from hume import Stream
    from hume.client import AsyncHumeClient
    from hume.empathic_voice.types import SessionSettings

    server, server_task = await start_clm_server(session, state)

    client = AsyncHumeClient(api_key=api_key)
    byte_stream = Stream.new()

    # Acoustic echo cancellation (self-interruption) — see eliana_aec docstring.
    # If the module itself can't import (e.g. numpy missing), fall straight
    # back to the stock Hume mic path so voice mode still runs.
    try:
        import eliana_aec

        def _mic_start(sock):
            return eliana_aec.AecMicrophoneInterface.start(
                sock, byte_stream=byte_stream, allow_user_interrupt=True)
    except Exception as _e:
        print(f"[AEC] module unavailable ({type(_e).__name__}: {_e}) - raw mic path.", flush=True)
        from hume import MicrophoneInterface as _MI

        def _mic_start(sock):
            return _MI.start(sock, byte_stream=byte_stream, allow_user_interrupt=True)

    audio_seen_for = {"turn_id": None}

    async def handle_messages(socket):
        # §10: correlate Hume's assistant/audio events back to the CLM turn
        # so request->first-Hume-audio is a REAL measurement, not just SSE.
        async for message in socket:
            if message.type == "user_message":
                print(f"[VOICE] Hume user_message (final transcript): {message.message.content!r}")
                trace.mark_external("hume.user_message_final")
            elif message.type == "user_interruption":
                # The user talked over Eliana. Hume has stopped its own TTS and
                # aborted the in-flight CLM SSE; flag the active turn so the
                # follow-up CLM request is recognised as ORDINARY_OVERLAP (and
                # Eliana can resume the ORIGINAL response) unless it carries
                # the explicit "Eliana stop" force phrase.
                trace.mark_external("hume.user_interruption")
                # Interrupt bookkeeping (incl. the AEC secondary guard) must
                # never be able to drop the EVI websocket loop — diagnostics
                # are best-effort. Log and keep processing voice.
                try:
                    executor.note_hume_interruption(state)
                except Exception as _e:
                    print(f"[VOICE] note_hume_interruption failed, continuing: "
                          f"{type(_e).__name__}: {_e}", flush=True)
                    traceback.print_exc()
            elif message.type == "assistant_message":
                print(f"[VOICE] Hume assistant_message: {message.message.content!r}")
                trace.mark_external("hume.assistant_message")
            elif message.type == "audio_output":
                _t = trace.latest_awaiting_audio()
                if _t is not None and audio_seen_for["turn_id"] != _t.turn_id:
                    audio_seen_for["turn_id"] = _t.turn_id
                    _t.mark("hume.audio_first")
                    print(f"[VOICE] Hume first audio for turn {_t.turn_id} "
                          f"at {_t.first_t('hume.audio_first') and round(_t.first_t('hume.audio_first')*1000)} ms")
                await byte_stream.put(base64.b64decode(message.data.encode("utf-8")))
            elif message.type == "error":
                print(f"[VOICE] error ({message.code}): {message.message}")

    try:
        async with client.empathic_voice.chat.connect(config_id=config_id) as socket:
            _active_socket = socket
            print("[VOICE] connected")

            await socket.send_session_settings(SessionSettings(
                voice_id=resolve_voice(get_current_voice()),
                language_model_api_key=CLM_SHARED_SECRET,
            ))
            print(f"[VOICE] facet={get_current_voice()}")

            # allow_user_interrupt=True: the mic keeps streaming while Eliana
            # speaks, so barge-in speech ("Eliana stop", or an ordinary
            # overlap) actually reaches Hume and comes back to us as a CLM
            # request. The explicit-user-override turn-taking policy
            # (executor.classify_turn_relationship) then decides whether
            # Eliana keeps the floor and resumes, or yields. See CLAUDE.md
            # "Turn-taking / interruption policy".
            #
            # _mic_start runs WebRTC AEC3 between the mic and Hume (fed the
            # audio_output reference via byte_stream) so Eliana's own speaker
            # echo is removed BEFORE Hume transcribes it - genuine barge-in
            # and "Eliana stop" still pass through. Falls back to the raw hume
            # mic path if AEC is unavailable. See CLAUDE.md "Acoustic Echo
            # Cancellation (self-interruption)".
            await asyncio.gather(
                handle_messages(socket),
                _mic_start(socket),
            )
    finally:
        _active_socket = None
        server.should_exit = True
        await server_task
        print("[VOICE] disconnected")
