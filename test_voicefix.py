"""
Regression tests — voicefix: bootstrap greeting + CLM turn boundary.

Covers (backend half of the checkpoint):
  1. bootstrap executes ONCE and never appears as a canonical USER turn
  2. duplicate / reconnect bootstrap is ignored (no cognition, no commit)
  3. bootstrap cannot concatenate with real speech
  7. a reconnect-bootstrap storm produces exactly one greeting (no dup dispatch)

Mic-ownership + endpointing (browser, cases 4/5/6/7) live in test_voicefix.js.

Offline: the ONLY LLM call (_run_greeting's stream_model) is monkeypatched;
everything else — parsing, the once-per-session latch, canonical commits — is
real.  Run:  python test_voicefix.py
"""
import asyncio
import json
import os
import sys

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
os.environ.setdefault("ELIANA_TRACE", "0")

import httpx

import eliana_voice as v
import eliana_conversational as ec
import executor

SYS = "<EVI config system prompt>"
BOOT = "Speak your greeting to the user."

_fails = 0


def check(name, cond, detail=""):
    global _fails
    if not cond:
        _fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{detail}]" if (detail and not cond) else ""))


# ═══════════════════════ 1. unit — _extract_user_turn / _strip_bootstrap ═══════════════════════
print("### _strip_bootstrap + _extract_user_turn")

r, m = v._strip_bootstrap("Speak your greeting to the user.")
check("_strip_bootstrap: pure instruction -> ('', True)", r == "" and m is True)
r, m = v._strip_bootstrap("Speak your greeting to the user. Do you think I'm testing you?")
check("_strip_bootstrap: prefixed real speech -> remainder, True",
      r == "Do you think I'm testing you?" and m is True, r)
r, m = v._strip_bootstrap("Do you think I'm testing you?")
check("_strip_bootstrap: ordinary speech -> (text, False)", r == "Do you think I'm testing you?" and m is False)
r, m = v._strip_bootstrap("can you say hello to the user's friend for me")
check("_strip_bootstrap: 'say hello to the user's friend' is NOT bootstrap", m is False)

# reconnect: Hume resends the prior assistant greeting AND re-injects the
# instruction as a fresh newest user message. The OLD code (needing
# `not has_assistant`) mis-read this as real speech -> "You: Speak your
# greeting..." bubble + fed to memory. It must now be a bootstrap.
P_RECONNECT = {"messages": [
    {"role": "system", "content": SYS},
    {"role": "user", "content": BOOT},
    {"role": "assistant", "content": "Hey — good to see you."},
    {"role": "user", "content": BOOT},                       # re-injected on reconnect
]}
t, _p, b = v._extract_user_turn(P_RECONNECT)
check("reconnect bootstrap (assistant already in history) -> is_bootstrap, empty transcript",
      b is True and t == "", f"got is_bootstrap={b} transcript={t!r}")

# concatenation: the instruction glued onto the first real utterance
P_CONCAT = {"messages": [
    {"role": "system", "content": SYS},
    {"role": "user", "content": "Speak your greeting to the user. Do you think I'm doing "
                                "the greeting test just to test your patience?"},
]}
t, _p, b = v._extract_user_turn(P_CONCAT)
# 2B.8: `is_bootstrap` now reflects "the newest message OPENED WITH the
# trigger phrase" regardless of remainder — chat_completions decides
# greet-vs-ordinary-turn from session state (state.greeting_emitted), not from
# whether a remainder is present (see test_bootstrap_greeting.py for the full
# session-level behavior). The remainder extraction itself must still be exact.
check("concatenated bootstrap+speech -> real remainder extracted exactly",
      t == "Do you think I'm doing the greeting test just to test your patience?", t)
check("  is_bootstrap=True (caller decides greet-vs-ordinary from session state)",
      b is True, f"is_bootstrap={b}")

# a genuinely-new real turn much later is unaffected
P_LATER = {"messages": [
    {"role": "user", "content": BOOT},
    {"role": "assistant", "content": "Hi."},
    {"role": "user", "content": "what's the weather"},
    {"role": "assistant", "content": "Grey."},
    {"role": "user", "content": "okay open mafia"},
]}
t, _p, b = v._extract_user_turn(P_LATER)
check("later real turn after a greeting -> unaffected", b is False and t == "okay open mafia")


# ═══════════════════════ 1b. unit — self-echo (Eliana's TTS re-transcribed) ═══════════════════════
print("\n### self-echo: _strip_self_echo / self_echo_from_texts")

r, e = v.self_echo_from_texts("It's accidental deadpan comedy.", "Its accidental deadpan comedy")
check("pure echo (STT dropped the apostrophe) -> ('', True)", r == "" and e is True, (r, e))
r, e = v.self_echo_from_texts("It's accidental deadpan comedy.",
                              "Its accidental deadpan comedy no thats not what I meant")
check("echo + real continuation -> only the novel remainder",
      r == "no thats not what I meant" and e is True, (r, e))
r, e = v.self_echo_from_texts("It's accidental deadpan comedy and I stand by it.",
                              "stop that is not what I asked")
check("genuine barge-in (different words) -> (text, False)", e is False, (r, e))
r, e = v.self_echo_from_texts("Keep going.", "keep going")
check("short exact echo -> ('', True)", r == "" and e is True, (r, e))
r, e = v.self_echo_from_texts("", "hello there")
check("no assistant text -> not echo", e is False)

# positional: an echo of the IMMEDIATELY-preceding assistant turn is caught;
# deliberately repeating a much older line (turns in between) is NOT.
P_ECHO = {"messages": [
    {"role": "user", "content": "tell me a fact"},
    {"role": "assistant", "content": "It's accidental deadpan comedy."},
    {"role": "user", "content": "Its accidental deadpan comedy"},          # <- echo
]}
t, _p, b = v._extract_user_turn(P_ECHO)
check("_extract_user_turn: echo of the last assistant turn -> '' (suppress)", t == "" and b is False, t)

P_LATE_REPEAT = {"messages": [
    {"role": "assistant", "content": "It's accidental deadpan comedy."},
    {"role": "user", "content": "haha why"},
    {"role": "assistant", "content": "No idea, it just happens."},
    {"role": "user", "content": "its accidental deadpan comedy"},          # deliberate later repeat
]}
t, _p, b = v._extract_user_turn(P_LATE_REPEAT)
check("_extract_user_turn: repeating an OLD line (turns in between) -> kept as real speech",
      t == "its accidental deadpan comedy", t)


# ═══════════════════════ 2. app — greet exactly once per backend session ═══════════════════════
print("\n### CLM app: greet once, suppress every reconnect")

_orig_stream = ec.stream_model
ec.stream_model = lambda *a, **k: iter(["Hey — ", "good to hear your voice."])

RECEIVED = []          # observer "received" events (should never carry bootstrap text)


def _obs(event, turn, **kw):
    if event == "received":
        RECEIVED.append(getattr(turn, "raw_text", None))


def _sse_content(text: str) -> str:
    """Concatenate the content deltas out of an OpenAI-style SSE body."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data in ("", "[DONE]"):
            continue
        try:
            obj = json.loads(data)
        except ValueError:
            continue
        for ch in obj.get("choices", []):
            d = (ch.get("delta") or {}).get("content")
            if d:
                out.append(d)
    return "".join(out)


async def _run():
    session = executor.Session()
    state = executor.ElianaState()
    app = v.build_clm_app(session, state, turn_observer=_obs)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://clm") as c:
        # ── connect #1: the real greeting ──
        r1 = await c.post("/chat/completions", json={"messages": [
            {"role": "system", "content": SYS}, {"role": "user", "content": BOOT}]})
        g1 = _sse_content(r1.text)
        check("connect #1: 200 + a non-empty greeting streamed", r1.status_code == 200 and bool(g1.strip()), g1)
        check("connect #1: state.greeting_emitted latched", state.greeting_emitted is True)

        users = [t for t in state.history.turns if t.role == "user"]
        assistants = [t for t in state.history.turns if t.role == "assistant"]
        check("connect #1: ZERO canonical USER turns (bootstrap is not user speech)", len(users) == 0,
              [t.text for t in users])
        check("connect #1: exactly ONE canonical assistant turn, mode GREETING",
              len(assistants) == 1 and assistants[0].mode == "GREETING")
        check("connect #1: no canonical turn text contains the instruction",
              not any("greeting to the user" in (t.text or "").lower() for t in state.history.turns))

        # ── connect #2..#5: reconnect storm — each re-injects BOOT ──
        reconnect_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": BOOT},
            {"role": "assistant", "content": g1},
            {"role": "user", "content": BOOT}]}
        empties = []
        for i in range(4):
            rr = await c.post("/chat/completions", json=reconnect_payload)
            empties.append(_sse_content(rr.text))
        check("reconnect x4: every one returns an EMPTY completion (no greeting regen)",
              all(e.strip() == "" for e in empties), empties)
        check("reconnect x4: still exactly ONE assistant turn total",
              len([t for t in state.history.turns if t.role == "assistant"]) == 1)
        check("reconnect x4: still ZERO user turns",
              len([t for t in state.history.turns if t.role == "user"]) == 0)

        # ── a REAL spoken turn after all that still works and is a real user turn ──
        #    (route only — no generation; assert it reached dispatch as real speech)
        RECEIVED.clear()
        real_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": BOOT},
            {"role": "assistant", "content": g1},
            {"role": "user", "content": "hey, can you hear me now?"}]}
        # let it run through; conversational generation is the mocked stream_model
        rr = await c.post("/chat/completions", json=real_payload)
        _ = _sse_content(rr.text)
        await asyncio.sleep(0.2)
        check("a real spoken turn after the storm reaches dispatch as real speech",
              RECEIVED == ["hey, can you hear me now?"], RECEIVED)
        check("  ...and is committed as a canonical USER turn",
              any(t.role == "user" and t.text == "hey, can you hear me now?"
                  for t in state.history.turns))
        check("observer never received bootstrap text as a turn",
              not any("greeting to the user" in (x or "").lower() for x in
                      [getattr(t, "raw_text", "") for t in []] + RECEIVED))

        # ── SELF-ECHO through the CLM: Eliana's own reply re-transcribed as the
        #    newest user message must be suppressed like a repeat bootstrap ──
        RECEIVED.clear()
        n_user_before = len([t for t in state.history.turns if t.role == "user"])
        n_asst_before = len([t for t in state.history.turns if t.role == "assistant"])
        last_reply = next((t.text for t in reversed(state.history.turns)
                           if t.role == "assistant"), "Hey — good to hear your voice.")
        echo_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": "hey, can you hear me now?"},
            {"role": "assistant", "content": last_reply},
            {"role": "user", "content": last_reply.replace("'", "")},   # STT of her own audio
        ]}
        er = await c.post("/chat/completions", json=echo_payload)
        echo_body = _sse_content(er.text)
        await asyncio.sleep(0.15)
        check("self-echo turn -> empty completion (no generation)",
              er.status_code == 200 and echo_body.strip() == "", echo_body)
        check("self-echo turn -> NO new canonical USER turn",
              len([t for t in state.history.turns if t.role == "user"]) == n_user_before)
        check("self-echo turn -> NO new canonical assistant turn",
              len([t for t in state.history.turns if t.role == "assistant"]) == n_asst_before)
        check("self-echo turn -> observer never saw it as 'received'", RECEIVED == [], RECEIVED)

        # ── echo + real continuation: only the novel words become the turn ──
        RECEIVED.clear()
        cont_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "assistant", "content": last_reply},
            {"role": "user", "content": last_reply.replace("'", "") + " wait no open mafia"},
        ]}
        cr = await c.post("/chat/completions", json=cont_payload)
        _ = _sse_content(cr.text)
        await asyncio.sleep(0.2)
        check("echo + continuation -> only the novel remainder reaches dispatch",
              RECEIVED == ["wait no open mafia"], RECEIVED)


try:
    asyncio.run(_run())
finally:
    ec.stream_model = _orig_stream

print()
print("ALL PASS" if not _fails else f"{_fails} FAILURE(S)")
sys.exit(1 if _fails else 0)
