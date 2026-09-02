"""
Explicit-user-override interruption policy (2026-08-30).

Real uvicorn CLM server + real httpx (ASGITransport can't stream lazily, so
a mid-stream barge-in can't be simulated without a real socket — same reason
t_lifecycle.py uses a live server). All provider/eval calls are mocked; a
slow fake stream lets the barge-in land mid-response.

Covers all nine scenarios from the feature spec.
"""
import os
os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
import sys, asyncio, json, time

import executor
import eliana_voice as v
import eliana_conversational as ec

BASE = "http://127.0.0.1:8765"

# ── mock everything that would hit the network ──
ec._ensure_last_evaluation_loaded = lambda: None
ec.retrieve_turn_context = lambda *a, **k: {}
ec.build_streaming_generation = lambda *a, **k: "SYS-PROMPT"
ec.finalize_turn = lambda *a, **k: None
executor._launch_uri = lambda uri: (True, "")
executor._is_process_running = lambda names: False

_TOKENS = ["Jupiter ", "is ", "the ", "largest ", "planet ", "in ", "the ",
          "solar ", "system. ", "It ", "has ", "a ", "giant ", "red ", "spot."]
FULL = "".join(_TOKENS).strip()

def _slow_stream(system, user_message, max_tokens=2200):
    if "moon" in user_message.lower():
        for t in ["The ", "moon ", "is ", "lovely."]:
            time.sleep(0.03); yield t
        return
    for t in _TOKENS:
        time.sleep(0.09); yield t   # slow enough the barge-in reliably lands mid-stream
ec.stream_model = _slow_stream

fails = 0
def check(name, cond, extra=""):
    global fails
    if not cond: fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))

def body(text): return {"messages": [{"role": "user", "content": text}], "stream": True}

async def turn(client, text, stop_after=None):
    """POST a turn. stop_after: read N content chunks then disconnect
    (simulating Hume aborting the SSE on barge-in)."""
    chunks = []
    try:
        async with client.stream("POST", f"{BASE}/chat/completions",
                                 json=body(text), timeout=30) as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: "): continue
                if line.strip() == "data: [DONE]": break
                o = json.loads(line[6:]); c = o["choices"][0]["delta"].get("content")
                if c: chunks.append(c)
                if stop_after and len(chunks) >= stop_after:
                    return chunks, "".join(chunks)
    except Exception:
        pass
    return chunks, "".join(chunks)

async def _delayed(sec, coro):
    await asyncio.sleep(sec); return await coro


# ══════════════════════════════════════════════════════════════════════
# 4 + 5 + 6  —  split_force_interrupt (case / punctuation / partial)
# ══════════════════════════════════════════════════════════════════════
def unit_tests():
    print("\n=== split_force_interrupt ===")
    FI = executor.split_force_interrupt
    for s in ["Eliana stop", "ELIANA STOP", "eliana, stop!", "Eliana... stop",
              "Eliana stop.", "wait, Eliana stop because I remembered something",
              "Actually Eliana stop for a second.", "Eliana stop, open Spotify.",
              "so anyway Eliana stop I changed my mind"]:
        check(f"5  match: {s!r}", FI(s)[0])
    for s in ["Eliana, can you stop the music", "eliana what's up", "stop Eliana",
              "Eliana", "Eliana sto", "Eliana what's the weather", "please stop that",
              "tell me when to stop"]:
        check(f"6  no early fire: {s!r}", not FI(s)[0])
    check("remainder: 'Eliana stop' -> ''", FI("Eliana stop")[1] == "")
    check("remainder: 'Eliana stop, I need you to open Spotify.'",
          FI("Eliana stop, I need you to open Spotify.")[1] == "I need you to open Spotify.")
    check("remainder: 'Wait, Eliana stop because I just remembered something.'",
          FI("Wait, Eliana stop because I just remembered something.")[1]
          == "I just remembered something.")


async def main():
    global fails
    unit_tests()

    session = executor.Session(); state = executor.ElianaState()
    server, server_task = await v.start_clm_server(session, state)
    await asyncio.sleep(0.8)
    import httpx
    async with httpx.AsyncClient() as client:

        # ══════════════════════════════════════════════════════════════
        # 1 + 2 + 7  ORDINARY_OVERLAP: pushback, floor retained, resume
        # ══════════════════════════════════════════════════════════════
        print("\n=== ORDINARY_OVERLAP ===")
        c1, t1 = await turn(client, "tell me about jupiter", stop_after=11)
        executor.note_hume_interruption(state)               # Hume user_interruption
        c2, t2 = await turn(client, "wait what about saturn")
        await asyncio.sleep(1.5)                             # pump finishes turn 1

        pushback = c2[0] if c2 else ""
        resumed = "".join(c2[1:]).strip()
        check("2  first chunk is a playful pushback",
              pushback in executor._OVERLAP_PUSHBACKS, pushback)
        check("7  resumes from the interrupted sentence, not from scratch",
              resumed.startswith("It has") and not resumed.startswith("Jupiter"), resumed[:50])
        check("7  the un-spoken tail ('giant red spot') is in the resume",
              "giant red spot" in resumed)
        check("1  ORIGINAL response continued to completion in history (not regenerated)",
              state.conversational_history[-1] == {"input": "tell me about jupiter", "response": FULL},
              str(state.conversational_history[-1]))
        check("1  overlap turn 'wait what about saturn' created NO turn of its own",
              all(h["input"] != "wait what about saturn" for h in state.conversational_history))

        # ══════════════════════════════════════════════════════════════
        # 3 + 8  FORCE_INTERRUPT — bare 'Eliana stop'
        # ══════════════════════════════════════════════════════════════
        print("\n=== FORCE_INTERRUPT (bare) ===")
        pre_turns = len(state.history.turns)
        c1, _ = await turn(client, "tell me about jupiter", stop_after=4)
        executor.note_hume_interruption(state)
        prev = state.active_turn
        c2, t2 = await turn(client, "Eliana stop")
        await asyncio.sleep(1.2)
        new_turns = state.history.turns[pre_turns:]
        asst = [t for t in new_turns if t.role == "assistant"]
        check("3  bare 'Eliana stop' -> short canned acknowledgement",
              t2.strip().lower().startswith("okay") and "listening" in t2.lower(), repr(t2))
        check("3  active provider stream cancelled (status force_interrupted)",
              prev.status == "force_interrupted", prev.status)
        check("8  interrupted turn NOT naturally committed (prev.committed is False)",
              prev.committed is False)
        check("8  canonical assistant turn for it is marked interrupted",
              asst and asst[0].status == "interrupted", str([(t.role, t.status) for t in new_turns]))
        check("8  unspoken remainder ('giant red spot') NOT persisted",
              all("giant red spot" not in (t.text + (t.delivered_text or "")) for t in asst),
              str([t.text for t in asst]))

        # ══════════════════════════════════════════════════════════════
        # 4 + 9  FORCE_INTERRUPT embedded + remainder processed normally
        # ══════════════════════════════════════════════════════════════
        print("\n=== FORCE_INTERRUPT (embedded) + remainder ===")
        c1, _ = await turn(client, "tell me about jupiter", stop_after=5)
        executor.note_hume_interruption(state)
        prev = state.active_turn
        c2, t2 = await turn(client, "Eliana stop, tell me about the moon instead.")
        await asyncio.sleep(1.0)
        check("4  embedded 'Eliana stop' cancels the active turn",
              prev.status == "force_interrupted", prev.status)
        check("9  remainder processed as the new authoritative turn",
              state.conversational_history[-1]["input"] == "tell me about the moon instead."
              and "lovely" in state.conversational_history[-1]["response"].lower(),
              str(state.conversational_history[-1]))
        check("9  the reply the user hears is the remainder's answer",
              "moon" in t2.lower() and "lovely" in t2.lower(), repr(t2))

        # ══════════════════════════════════════════════════════════════
        # 6  transcript revision with partial 'Eliana...' does NOT fire
        # ══════════════════════════════════════════════════════════════
        print("\n=== TRANSCRIPT_REVISION with partial 'Eliana...' ===")
        r1, r2 = await asyncio.gather(
            turn(client, "Eliana", stop_after=2),
            _delayed(0.3, turn(client, "Eliana what's the weather")),
        )
        await asyncio.sleep(1.2)
        ledger = list(state.turn_ledger)
        partial = next((t for t in ledger if t.raw_text == "Eliana"), None)
        revised = next((t for t in ledger if t.raw_text == "Eliana what's the weather"), None)
        check("6  partial 'Eliana' superseded as a REVISION, not force-interrupted",
              partial is not None and partial.status == "superseded", partial and partial.status)
        check("6  revised turn ran as an ordinary conversational turn",
              revised is not None and revised.route == "CONVERSATIONAL"
              and any(h["input"] == "Eliana what's the weather"
                      for h in state.conversational_history))
        check("6  neither turn in this exchange was force-interrupted",
              partial.status != "force_interrupted" and revised.status != "force_interrupted")

        # ══════════════════════════════════════════════════════════════
        #  two concurrent INDEPENDENT turns must NOT be seen as overlap
        # ══════════════════════════════════════════════════════════════
        print("\n=== concurrent independent turns (no user_interruption) ===")
        pre = len(state.conversational_history)
        a, b = await asyncio.gather(
            turn(client, "tell me about jupiter"),
            _delayed(0.15, turn(client, "tell me about the moon instead")),
        )
        await asyncio.sleep(0.6)
        check("concurrent: neither reply is a pushback",
              not any(p in a[1] for p in executor._OVERLAP_PUSHBACKS)
              and not any(p in b[1] for p in executor._OVERLAP_PUSHBACKS))
        check("concurrent: both turns landed in history independently",
              any(h["input"] == "tell me about jupiter"
                  for h in state.conversational_history[pre:])
              and any(h["input"] == "tell me about the moon instead"
                      for h in state.conversational_history[pre:]))

    server.should_exit = True
    await server_task
    await session.close()
    print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
    sys.exit(1 if fails else 0)


asyncio.run(main())
