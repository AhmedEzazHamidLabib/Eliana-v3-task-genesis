"""
CHECKPOINT 2B.8 TASKS 2 + 3 — bootstrap control-string leakage + exactly-once
new-session Hume greeting.

Real live regression: Hume's synthetic bootstrap directive glued onto real
speech with NO separating space ("...the user.Hello.") or a comma
("...the user, Hello.") made the OLD regex fail entirely, letting the whole
control string leak into canonical history AND silently skipping the
once-per-session greeting (since the old contract treated "has a remainder"
as "not bootstrap at all").

PART 1 (no server): eliana_history.strip_bootstrap is the single centralized
utility — every separator/punctuation variant, bare bootstrap, and the
negative case (never strip real text that merely contains "greeting"/"user").

PART 2 (real CLM server, mocked stream_model): the actual session-level
greeting semantics — fresh session greets once (even when real speech is
glued onto the trigger), reconnect never re-greets, a repeat-bootstrap-with-
real-speech-attached is treated as an ordinary turn (never re-greets, never
drops the speech), and End Session & Start New greets exactly once more.

Run:  python test_bootstrap_greeting.py
"""
import asyncio
import os
import sys

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
os.environ.setdefault("ELIANA_TRACE", "0")

import httpx

# isolate every persistent store — New Session (rotate_session) resets the
# Eden sidecar and the greeting path commits canonical turns; none of that may
# land in the real eliana_memory/.
import tempfile, pathlib
import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-bootstrap-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_affect as _AF
_AF.reset_cache()

import eliana_history as H
import eliana_voice as v
import eliana_conversational as ec
import executor

SYS = "<EVI config system prompt>"
BOOT = "Speak your greeting to the user."

fails = 0


def check(name, cond, extra=""):
    global fails
    ok = bool(cond)
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f"   [{extra}]" if extra and not ok else ""))


# ══════════════════════ PART 1 — centralized strip_bootstrap ══════════════════════
print("### PART 1 — eliana_history.strip_bootstrap (centralized)\n")

CASES = [
    ("Speak your greeting to the user.", "", True),
    ("Speak your greeting to the user. Hello.", "Hello.", True),
    ("Speak your greeting to the user.Hello.", "Hello.", True),           # no space
    ("Speak your greeting to the user, Hello.", "Hello.", True),         # comma
    ("Speak your greeting to the user Hello.", "Hello.", True),          # no punctuation
    ("Speak your greeting to the user  Hello.", "Hello.", True),         # double space
    ("Speak your greeting to the user.\nHello.", "Hello.", True),        # newline
    ("speak your greeting to the user. hello there.", "hello there.", True),  # case
    ("Please speak your greeting to the user.", "", True),
    ("Please speak your greeting to the user. Hello there.", "Hello there.", True),
    ("Speak your greeting to the user. Hello. {very slightly amused, calm}",
     "Hello. {very slightly amused, calm}", True),                        # prosody untouched here
    ("Do you think I'm testing you?", "Do you think I'm testing you?", False),
    ("can you say hello to the user's friend for me",
     "can you say hello to the user's friend for me", False),             # NOT bootstrap
    ("the user greeting was actually pretty nice", "the user greeting was actually pretty nice", False),
    ("greet the user.", "", True),
    ("greet the user, Hi!", "Hi!", True),
]
for text, exp_remainder, exp_matched in CASES:
    got_remainder, got_matched = H.strip_bootstrap(text)
    check(f"strip_bootstrap({text!r}) -> ({exp_remainder!r}, {exp_matched})",
          got_remainder == exp_remainder and got_matched == exp_matched,
          f"got ({got_remainder!r}, {got_matched})")

check("is_bootstrap_only: pure -> True", H.is_bootstrap_only("Speak your greeting to the user.") is True)
check("is_bootstrap_only: glued -> False (real speech attached)",
      H.is_bootstrap_only("Speak your greeting to the user. Hello.") is False)
check("is_bootstrap_only: ordinary speech -> False",
      H.is_bootstrap_only("Hello there.") is False)

# The JS mirror (ui/hume-voice.js stripBootstrap) must agree — spot check via node
try:
    import subprocess
    node_check = subprocess.run(
        ["node", "-e",
         "const V=require('./ui/hume-voice.js');"
         "const r=V.stripBootstrap('Speak your greeting to the user.Hello.');"
         "process.stdout.write(r);"],
        cwd=os.path.dirname(__file__) or ".", capture_output=True, text=True, timeout=10)
    check("ui/hume-voice.js stripBootstrap agrees on the no-space case",
          node_check.stdout.strip() == "Hello.", node_check.stdout)
except Exception as e:
    print(f"  ~~ (node cross-check skipped: {e})")

# ── full _extract_user_turn (server-side) preserves the exact remainder ──
print("\n[eliana_voice._extract_user_turn — full CLM payload extraction]")
payload = {"messages": [{"role": "user",
                         "content": "Speak your greeting to the user.Hello. {very slightly amused, calm}"}]}
t, p, is_boot = v._extract_user_turn(payload)
check("glued (no-space) + prosody -> transcript exactly 'Hello.'", t == "Hello.", t)
check("  is_bootstrap=True (2B.8: caller decides greet vs. ordinary from session state)", is_boot is True)
check("  prosody dict extracted", isinstance(p, dict) and len(p) >= 1)

print(f"\n(Part 1: {fails} failure(s) so far)")


# ══════════════════════ PART 2 — real CLM server: session greeting semantics ══════════════════════
print("\n### PART 2 — greeting fires exactly once per SESSION\n")

_GREET_TOKENS = ["Hey ", "there. "]


def _fake_stream(system, user_message, max_tokens=2200, tr=None):
    for t in _GREET_TOKENS:
        yield t


ec.stream_model = _fake_stream

RECEIVED = []


def _obs(event, turn, **kw):
    if event == "received":
        RECEIVED.append(turn.raw_text)


def _sse_content(text: str) -> str:
    import json as _json
    out = []
    for line in text.splitlines():
        if not line.startswith("data: "):
            continue
        data = line[6:]
        if data == "[DONE]":
            continue
        try:
            obj = _json.loads(data)
        except Exception:
            continue
        for ch in obj.get("choices", []):
            d = (ch.get("delta") or {}).get("content")
            if d:
                out.append(d)
    return "".join(out)


async def main():
    session = executor.Session()
    state = executor.ElianaState()
    app = v.build_clm_app(session, state, turn_observer=_obs)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://clm") as c:
        # ── 1. brand-new session, bootstrap trigger GLUED to real speech
        #      ("Hello.") -> exactly ONE greeting fires; the glued remainder
        #      is not committed as canonical user speech (dropped from this
        #      one request — Hume would resend it if the user kept talking). ──
        r1 = await c.post("/chat/completions", json={"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": "Speak your greeting to the user.Hello."}]})
        g1 = _sse_content(r1.text)
        check("1: fresh session, glued bootstrap -> 200 + a real greeting streamed",
              r1.status_code == 200 and bool(g1.strip()), g1)
        check("1: state.greeting_emitted latched", state.greeting_emitted is True)
        users = [t for t in state.history.turns if t.role == "user"]
        assistants = [t for t in state.history.turns if t.role == "assistant"]
        check("1: ZERO canonical user turns (bootstrap control text never committed)",
              len(users) == 0, [t.text for t in users])
        check("1: exactly ONE canonical assistant turn, mode GREETING",
              len(assistants) == 1 and assistants[0].mode == "GREETING")
        check("1: no canonical turn contains the control phrase",
              not any("greeting to the user" in (t.text or "").lower() for t in state.history.turns))

        # ── 2. reconnect (refresh) — bare bootstrap re-injected -> ZERO new
        #      greetings, empty completion, no new turns ──
        reconnect_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": BOOT},
            {"role": "assistant", "content": g1},
            {"role": "user", "content": BOOT}]}
        for _ in range(3):
            rr = await c.post("/chat/completions", json=reconnect_payload)
            check("2: reconnect -> empty completion (no greeting replay)",
                  _sse_content(rr.text).strip() == "")
        check("2: still exactly ONE assistant turn total",
              len([t for t in state.history.turns if t.role == "assistant"]) == 1)
        check("2: still ZERO user turns",
              len([t for t in state.history.turns if t.role == "user"]) == 0)

        # ── 3. reconnect landing MID-UTTERANCE — bootstrap re-injected WITH
        #      real speech glued on -> NEVER re-greet, but the genuine speech
        #      IS processed as an ordinary turn (not dropped, not suppressed). ──
        RECEIVED.clear()
        mid_utterance_payload = {"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": BOOT},
            {"role": "assistant", "content": g1},
            {"role": "user", "content": "Speak your greeting to the user, what's the weather like?"}]}
        rr = await c.post("/chat/completions", json=mid_utterance_payload)
        _ = _sse_content(rr.text)
        await asyncio.sleep(0.2)
        check("3: reconnect-mid-utterance -> the REAL remainder reached dispatch",
              RECEIVED == ["what's the weather like?"], RECEIVED)
        check("3: still exactly ONE assistant GREETING turn (no re-greet)",
              len([t for t in state.history.turns
                   if t.role == "assistant" and t.mode == "GREETING"]) == 1)
        check("3: the remainder WAS committed as a canonical user turn",
              any(t.role == "user" and t.text == "what's the weather like?"
                  for t in state.history.turns))

        # ── 4. End Session & Start New -> exactly ONE new greeting ──
        await executor.rotate_session(state)
        check("4: greeting_emitted reset for the new session", state.greeting_emitted is False)
        r4 = await c.post("/chat/completions", json={"messages": [
            {"role": "system", "content": SYS}, {"role": "user", "content": BOOT}]})
        g4 = _sse_content(r4.text)
        check("4: new session -> a fresh greeting streamed", bool(g4.strip()), g4)
        check("4: greeting_emitted latched again for the new session", state.greeting_emitted is True)
        new_assistants = [t for t in state.history.turns if t.role == "assistant" and t.mode == "GREETING"]
        check("4: exactly ONE GREETING turn in the NEW (working) session view",
              len(new_assistants) == 1, len(new_assistants))

        # a second bootstrap right after must NOT re-greet again
        r5 = await c.post("/chat/completions", json={"messages": [
            {"role": "system", "content": SYS},
            {"role": "user", "content": BOOT},
            {"role": "assistant", "content": g4},
            {"role": "user", "content": BOOT}]})
        check("4b: immediate repeat bootstrap in the new session -> empty (no double greet)",
              _sse_content(r5.text).strip() == "")


asyncio.run(main())

print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)"))
sys.exit(0 if fails == 0 else 1)
