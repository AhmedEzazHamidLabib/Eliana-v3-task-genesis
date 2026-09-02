"""
Regression test — Hume Custom-LM /chat/completions transcript parsing.

Bug: Hume resends the whole conversation on every CLM call, including its
one-time synthetic "Speak your greeting to the user." message. The old
extractor scanned ALL messages for a bootstrap match, so that stale
instruction made every later turn route as GREETING and Eliana kept
greeting instead of hearing the user.

Fast + free: parses fixture payloads and checks deterministic routing.
No API calls, no server. Run:  python test_clm_parse.py
"""
import sys

import eliana_voice as v
import executor

SYS = "<EVI config system prompt — must never be logged or extracted>"
BOOT = "Speak your greeting to the user."

# ── payload fixtures in Hume's OpenAI-style CLM shape ──
P_STARTUP_USER = {"messages": [
    {"role": "system", "content": SYS},
    {"role": "user", "content": BOOT},
]}
P_STARTUP_SYS_ONLY = {"messages": [{"role": "system", "content": BOOT}]}

# the regression case: stale BOOT instruction still in history + a real turn
P_HELLO = {"messages": [
    {"role": "system", "content": SYS},
    {"role": "user", "content": BOOT},                              # STALE
    {"role": "assistant", "content": "Hey, I'm around. What's up?"},  # the greeting
    {"role": "user", "content": "Uh hello, how are you?"},           # the REAL turn
]}
P_MAFIA = {"messages": [
    {"role": "system", "content": SYS},
    {"role": "user", "content": BOOT},
    {"role": "assistant", "content": "Hey."},
    {"role": "user", "content": "Uh hello, how are you?"},
    {"role": "assistant", "content": "Doing alright."},
    {"role": "user", "content": "Um, can you open Mafia for me?"},
]}
P_STRUCTURED = {"messages": [
    {"role": "assistant", "content": "hi"},
    {"role": "user", "content": [{"type": "text", "text": "What's the weather like today?"}]},
]}
P_STRUCTURED_MULTI = {"messages": [
    {"role": "user", "content": [{"type": "text", "text": "Tell me"},
                                 {"type": "text", "text": "a joke about airports."}]},
]}
P_PROSODY_IN_TEXT = {"messages": [
    {"role": "assistant", "content": "hi"},
    {"role": "user", "content": "Hey there. {very slightly calm, slightly bored}"},
]}
P_PROSODY_STRUCTURED = {"messages": [
    {"role": "user", "content": "How are you?",
     "models": {"prosody": {"scores": {"Calmness": 0.14, "Boredom": 0.19}}}},
]}
P_TRICKY = {"messages": [  # real speech that merely contains a greeting-ish phrase
    {"role": "assistant", "content": "hi"},
    {"role": "user", "content": "can you say hello to the user's friend for me"},
]}
P_MALFORMED_CONTENT = {"messages": [
    {"role": "assistant", "content": "hi"},
    {"role": "user", "content": {"unexpected": "object"}},
]}
P_NO_USER = {"messages": [{"role": "system", "content": SYS},
                          {"role": "assistant", "content": "..."}]}
P_MESSAGES_NOT_LIST = {"messages": "nope"}

_fails = 0


def check(name, cond):
    global _fails
    if not cond:
        _fails += 1
    print(("PASS " if cond else "FAIL ") + name)


def route_for(payload):
    """The routing decision the CLM handler would make for this payload —
    without generating anything. Mirrors eliana_voice.chat_completions +
    executor._dispatch_user_turn (deterministic parts only)."""
    text, prosody, is_bootstrap = v._extract_user_turn(payload)  # may raise ClmParseError
    if is_bootstrap:
        return "GREETING", text
    esc = executor.detect_intent_escalation(text)
    if esc is None and executor.resolve_registered_action(text) is not None:
        esc = "TASK"
    if esc == "TASK":
        return ("TASK_FAST" if executor.resolve_registered_action(text) else "TASK"), text
    if esc == "THINKING":
        return "THINKING", text
    return "CONVERSATIONAL", text


# ── 1. genuine bootstrap -> GREETING ──
check("startup (BOOT as user role) -> GREETING", route_for(P_STARTUP_USER) == ("GREETING", ""))
check("startup (BOOT as system-only) -> GREETING", route_for(P_STARTUP_SYS_ONLY) == ("GREETING", ""))

# ── 2. normal spoken conversational turn preserved (THE regression) ──
r, t = route_for(P_HELLO)
check("regression: stale BOOT + 'Uh hello, how are you?' -> CONVERSATIONAL", r == "CONVERSATIONAL")
check("regression: transcript preserved exactly", t == "Uh hello, how are you?")

# ── 3. 'open Mafia' preserved and routed to task ──
r, t = route_for(P_MAFIA)
check("'Um, can you open Mafia for me?' -> TASK_FAST", r == "TASK_FAST")
check("mafia transcript preserved exactly", t == "Um, can you open Mafia for me?")

# ── 4. structured content-array message preserved ──
r, t = route_for(P_STRUCTURED)
check("structured [{'type':'text','text':..}] -> CONVERSATIONAL, transcript preserved",
      r == "CONVERSATIONAL" and t == "What's the weather like today?")
r, t = route_for(P_STRUCTURED_MULTI)
check("multi-part structured content joined", r == "CONVERSATIONAL" and t == "Tell me a joke about airports.")

# ── 5. malformed user content -> parse error, NOT bootstrap ──
for name, p in [("dict content", P_MALFORMED_CONTENT),
                ("no user message", P_NO_USER),
                ("messages not a list", P_MESSAGES_NOT_LIST)]:
    try:
        route_for(p)
        check(f"malformed ({name}) -> ClmParseError", False)
    except v.ClmParseError as e:
        check(f"malformed ({name}) -> ClmParseError, NOT bootstrap", True)

# ── extras ──
t, p, b = v._extract_user_turn(P_PROSODY_IN_TEXT)
check("prosody in text: transcript stripped clean", b is False and t == "Hey there.")
check("prosody in text: parsed to a dict", isinstance(p, dict) and len(p) >= 1)
t, p, b = v._extract_user_turn(P_PROSODY_STRUCTURED)
check("structured prosody scores merged", b is False and t == "How are you?" and "Calmness" in p)
r, t = route_for(P_TRICKY)
check("real speech containing 'say hello to the user's friend' -> CONVERSATIONAL", r == "CONVERSATIONAL")

print()
print("ALL PASS" if not _fails else f"{_fails} FAILURE(S)")
sys.exit(1 if _fails else 0)
