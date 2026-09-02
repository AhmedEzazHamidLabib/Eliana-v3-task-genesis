"""
Explicit deterministic THINKING-mode routing + Conversation -> Thinking handoff.

Unit: phrase routing, subject extraction, classify_turn_relationship,
apply_thinking_escalation, resolve_thinking_objective — offline, instant.

Integration: real uvicorn CLM server + real httpx (mid-stream barge-in needs a
real socket). Provider + the Thinking pipeline are mocked; a slow conversational
stream lets the "use thinking mode for this" barge-in land mid-answer.

Covers requirement 14's THINKING CONTINUITY A-E + the turn-taking priority
ordering.  Run:  python test_thinking_escalation.py
"""
import os
os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
import sys
import asyncio
import json
import time

import executor
import eliana_voice as v
import eliana_conversational as ec
import eliana_thinking as et
import eliana_context as ecx

BASE = "http://127.0.0.1:8765"
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ══════════════════════════════════════════════════════════════════════
# UNIT — deterministic routing
# ══════════════════════════════════════════════════════════════════════
def unit_routing():
    print("\n=== D/E  explicit THINKING phrases route, ordinary 'think' does not ===")
    for t in ["use thinking mode", "can you use thinking mode instead",
              "can you use thinking mode for this?", "switch to thinking mode",
              "think deeply about this", "think this through carefully",
              "reason deeply about this", "do a deep analysis of this", "use deep reasoning",
              "use thinking mode and analyze anaerobic digestion in Chittagong"]:
        check(f"THINKING: {t!r}", executor.detect_intent_escalation(t) == "THINKING")
    for t in ["what do you think about this?", "I think that's wrong",
              "do you think he's lying?", "what do you think I should do?",
              "I was thinking about pizza", "he doesn't think before he speaks"]:
        check(f"not THINKING: {t!r}", executor.detect_intent_escalation(t) != "THINKING")

    print("\n=== C  request that carries its own subject ===")
    for t, want in [
        ("use thinking mode and analyze anaerobic digestion in Chittagong",
         "anaerobic digestion in Chittagong"),
        ("think deeply about whether waste-to-energy makes sense in Chittagong",
         "whether waste-to-energy makes sense in Chittagong"),
        ("can you use thinking mode for this?", None),
        ("think this through carefully", None),
    ]:
        got = executor.thinking_request_subject(t)
        check(f"subject({t[:45]!r})", got == want, repr(got))


def unit_resolve():
    print("\n=== resolve_thinking_objective — canonical history FIRST, fallback ONLY when empty ===")
    import eliana_history as h

    hi = h.ConversationHistory(load=False)
    hi._persist = False
    hi.commit_user("I have a project where I have to work on waste management in Chittagong. "
                   "What do you think I should do?")
    hi.commit_assistant("Depends on scale - tell me the volumes.", mode="CONVERSATIONAL")
    hi.commit_user("can you use thinking mode for this?")
    st = hi.snapshot_state([])

    msg, src = ecx.resolve_thinking_objective("can you use thinking mode for this?", hi, st)
    check("A  bare mode request -> message unchanged, source=canonical_history",
          msg == "can you use thinking mode for this?" and src == "canonical_history",
          f"{msg!r} / {src}")

    msg, src = ecx.resolve_thinking_objective(
        "use thinking mode and analyze anaerobic digestion in Chittagong", hi, st,
        explicit_subject="anaerobic digestion in Chittagong")
    check("C  explicit subject wins",
          msg == "anaerobic digestion in Chittagong" and src == "explicit_subject", f"{msg!r} / {src}")

    empty = h.ConversationHistory(load=False)
    empty._persist = False
    empty.commit_user("Um.")
    empty.commit_user("can you think deeply about that?")
    est = empty.snapshot_state([])
    msg, src = ecx.resolve_thinking_objective(
        "can you think deeply about that?", empty, est,
        escalation_objective="the flight-booking question")
    check("B  filler-only history -> fallback objective, NOT 'Um.'",
          msg == "the flight-booking question" and src == "fallback_objective", f"{msg!r} / {src}")
    check("B  'Um.' / 'In my.' are never substantive",
          not h.is_substantive("Um.") and not h.is_substantive("In my."))


def _conv_turn(state, text, status="in_flight", committed=False):
    t = executor.TurnContext(text, source="voice")
    t.route = "CONVERSATIONAL"
    t.status = status
    t.committed = committed
    t.response_buffer = ["partial answer so far. "]
    t.interrupted = (status == "interrupted")
    state.turn_ledger.append(t)
    state.active_turn = t
    return t


def unit_classify():
    print("\n=== turn-taking priority: revision / Eliana stop / THINKING escalation / overlap / normal ===")
    st = executor.ElianaState()
    _conv_turn(st, "what causes inflation", status="interrupted")
    esc = executor.TurnContext("can you use thinking mode for this?", source="voice")
    executor.register_incoming_turn(st, esc)
    check("live+interrupted conv turn + mode request -> thinking_escalation",
          executor.classify_turn_relationship(st, esc) == "thinking_escalation")

    st = executor.ElianaState()
    _conv_turn(st, "tell me about jupiter", status="interrupted")
    check("non-thinking barge-in -> overlap",
          executor.classify_turn_relationship(
              st, executor.TurnContext("wait what about saturn", source="voice")) == "overlap")

    st = executor.ElianaState()
    _conv_turn(st, "tell me about jupiter", status="interrupted")
    check("'Eliana stop' -> force_interrupt",
          executor.classify_turn_relationship(
              st, executor.TurnContext("Eliana stop", source="voice")) == "force_interrupt")

    st = executor.ElianaState()
    _conv_turn(st, "what causes inflation", status="committed", committed=True)
    fresh = executor.TurnContext("think deeply about that", source="voice")
    executor.register_incoming_turn(st, fresh)
    check("already-committed conv turn + thinking phrase -> normal (fresh THINKING turn)",
          executor.classify_turn_relationship(st, fresh) == "normal")

    st = executor.ElianaState()
    _conv_turn(st, "what causes inflation", status="interrupted")
    a = executor.TurnContext("use thinking", source="voice")
    executor.register_incoming_turn(st, a)
    b = executor.TurnContext("use thinking mode for this", source="voice")
    executor.register_incoming_turn(st, b)
    check("D  revision of an escalation -> not re-classified (revised_prev set -> normal)",
          a.status == "superseded" and b.revised_prev is a
          and executor.classify_turn_relationship(st, b) == "normal")

    st = executor.ElianaState()
    c = _conv_turn(st, "tell me about jupiter", status="interrupted")
    esc = executor.TurnContext("can you use thinking mode for this?", source="voice")
    executor.register_incoming_turn(st, esc)
    prev = executor.apply_thinking_escalation(st, esc)
    check("apply_thinking_escalation abandons the conv turn (superseded, not committed)",
          prev is c and c.status == "superseded" and c.committed is False)


# ══════════════════════════════════════════════════════════════════════
# INTEGRATION — real CLM server, mocked provider + Thinking pipeline
# ══════════════════════════════════════════════════════════════════════
ec._ensure_last_evaluation_loaded = lambda: None
ec.build_streaming_generation = lambda *a, **k: "SYS"
ec.finalize_turn = lambda *a, **k: None
executor._launch_uri = lambda uri: (True, "")
executor._is_process_running = lambda names: False

_CONV_TOKENS = ["Jupiter ", "is ", "the ", "biggest ", "planet. ", "It ", "is ",
                "mostly ", "hydrogen. ", "Storms ", "and ", "many ", "moons ", "orbit ", "it."]


def _slow_conv(system, user_message, max_tokens=2200):
    for t in _CONV_TOKENS:
        time.sleep(0.1)
        yield t


ec.stream_model = _slow_conv

# capture what Thinking is actually asked + the dialogue it receives
_THINK = []


def _mock_stream_thinking(gen_message, chat_history=None, tr=None, **kw):
    _THINK.append({"gen_message": gen_message,
                   "history_inputs": [p.get("input", "") for p in (chat_history or [])]})
    time.sleep(0.35)                    # slow enough for a revision to supersede
    et._state["last_constraint_map"] = {"answer": f"THOUGHT<<{gen_message}>>"}
    et._pending_finalize = lambda: None
    yield f"THOUGHT<<{gen_message}>>"


et.stream_thinking = _mock_stream_thinking
et.run_pending_finalize = lambda: None


def body(text):
    return {"messages": [{"role": "user", "content": text}], "stream": True}


async def turn(client, text, stop_after=None):
    chunks = []
    try:
        async with client.stream("POST", f"{BASE}/chat/completions",
                                 json=body(text), timeout=30) as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: "):
                    continue
                if line.strip() == "data: [DONE]":
                    break
                o = json.loads(line[6:])
                c = o["choices"][0]["delta"].get("content")
                if c:
                    chunks.append(c)
                if stop_after and len(chunks) >= stop_after:
                    return chunks, "".join(chunks)
    except Exception:
        pass
    return chunks, "".join(chunks)


async def _delayed(sec, coro):
    await asyncio.sleep(sec)
    return await coro


async def integration():
    session = executor.Session()
    state = executor.ElianaState()
    server, server_task = await v.start_clm_server(session, state)
    await asyncio.sleep(0.8)
    import httpx
    async with httpx.AsyncClient() as client:

        # ── A. substantive question, conversational answer starts, user
        #      barges in "can you use thinking mode for this?" ──
        print("\n=== A  Conversation -> Thinking handoff mid-response ===")
        _THINK.clear()
        Q = ("I have a project where I have to work on waste management in Chittagong. "
             "What do you think I should do?")
        await turn(client, Q, stop_after=6)
        executor.note_hume_interruption(state)
        c2, t2 = await turn(client, "can you use thinking mode for this?")
        await asyncio.sleep(1.6)

        check("A  Terra superseded (abandoned conv turn not committed)",
              not any(tt.role == "assistant" and tt.mode == "CONVERSATIONAL"
                      for tt in state.history.turns),
              str([(t.role, t.mode, t.status) for t in state.history.turns]))
        check("A  exactly ONE Thinking pass", len(_THINK) == 1, str(_THINK))
        check("A  current message NOT rewritten into a guessed old question",
              _THINK and _THINK[0]["gen_message"] == "can you use thinking mode for this?",
              _THINK[0]["gen_message"] if _THINK else None)
        check("A  Thinking received the canonical dialogue (the waste-management question)",
              _THINK and any("waste management in Chittagong" in h for h in _THINK[0]["history_inputs"]),
              str(_THINK[0]["history_inputs"]) if _THINK else None)
        check("A  no ordinary-overlap pushback",
              not any(p in t2 for p in executor._OVERLAP_PUSHBACKS), repr(t2[:60]))
        check("A  one THINKING assistant turn in canonical history",
              [t for t in state.history.turns if t.role == "assistant" and t.mode == "THINKING"],
              str([(t.role, t.mode) for t in state.history.turns]))
        check("A  the transition ACK is NOT persisted as dialogue",
              all("THOUGHT<<" in t.text or "thinking" not in t.text.lower()[:40]
                  for t in state.history.turns if t.role == "assistant" and t.mode == "THINKING"))

        # ── C. request carries the substantive problem -> used directly ──
        print("\n=== C  request carries its own subject ===")
        _THINK.clear()
        c, t = await turn(client, "use thinking mode and analyze anaerobic digestion in chittagong")
        await asyncio.sleep(1.2)
        check("C  Thinking ran on the request's own subject",
              _THINK and _THINK[0]["gen_message"] == "anaerobic digestion in chittagong",
              _THINK[0]["gen_message"] if _THINK else None)

        # ── B. filler between the question and the escalation ──
        print("\n=== B  filler ('Um.') does not replace the referent ===")
        _THINK.clear()
        await turn(client, "what's a fair budget for a small compost pilot", stop_after=4)
        executor.note_hume_interruption(state)
        # Hume premature-endpoints an "Um." then the real escalation
        await turn(client, "Um.")
        c, t = await turn(client, "can you think deeply about that?")
        await asyncio.sleep(1.4)
        check("B  Thinking did NOT run on 'Um.'",
              _THINK and _THINK[0]["gen_message"] not in ("Um.", "um", ""),
              _THINK[0]["gen_message"] if _THINK else None)
        check("B  'Um.' is not a permanent canonical user turn",
              not any(tt.role == "user" and tt.text.strip().lower() in ("um.", "um")
                      for tt in state.history.turns),
              str([t.text for t in state.history.turns if t.role == "user"][-4:]))
        check("B  Thinking saw the compost-budget question",
              _THINK and any("compost" in h.lower() for h in _THINK[0]["history_inputs"]),
              str(_THINK[0]["history_inputs"]) if _THINK else None)

        # ── D. Hume partial revisions of a Thinking request -> one result ──
        print("\n=== D  transcript revisions of a Thinking request -> one Thinking turn ===")
        _THINK.clear()
        await turn(client, "give me the rough economics of a biogas digester", stop_after=4)
        executor.note_hume_interruption(state)
        r1, r2 = await asyncio.gather(
            turn(client, "use thinking", stop_after=2),
            _delayed(0.25, turn(client, "use thinking mode for this one")),
        )
        await asyncio.sleep(1.6)
        check("D  exactly one Thinking pass despite the revision", len(_THINK) == 1, str(_THINK))

        # ── E. ordinary "what do you think?" stays conversational ──
        print("\n=== E  ordinary 'what do you think?' stays conversational ===")
        _THINK.clear()
        c, t = await turn(client, "what do you think about composting at that scale?")
        await asyncio.sleep(1.8)
        check("E  no Thinking pass fired", _THINK == [], str(_THINK))
        check("E  a CONVERSATIONAL assistant turn was committed",
              any(tt.role == "assistant" and tt.mode == "CONVERSATIONAL"
                  and "Jupiter" in tt.text for tt in state.history.turns))

    server.should_exit = True
    await server_task
    await session.close()


def main():
    unit_routing()
    unit_resolve()
    unit_classify()
    asyncio.run(integration())
    print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
    sys.exit(1 if fails else 0)


main()
