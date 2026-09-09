"""
CHECKPOINT 2B.2 §12 — a real browser barge-in on the ElevenLabs / browser-STT
path must DROP the abandoned generation so its detachable pump does NOT later
commit a full stale assistant turn to canonical history after the replacement
reply.

Real uvicorn UI server; `stream_model` mocked with a slow generator so the turn
can be interrupted mid-stream. `POST /api/voice/interrupt` (the beacon the
browser sends alongside aborting the fetch) marks the active voice turn
superseded.

Run:  python test_voice_barge_history.py
"""
import os, sys, json, time, asyncio, tempfile, pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
os.environ.setdefault("ELIANA_EVALUATOR_MODEL", "grok-reasoning")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-barge-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
import eliana_affect as _AF
_AF.reset_cache()

import httpx
import executor
import eliana_ui
import eliana_conversational as ec
import eliana_evaluator as EV

BASE = f"http://{eliana_ui.UI_HOST}:{eliana_ui.UI_PORT}"
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# a deliberately SLOW generator so turn 1 is still streaming when we barge in
_SLOW = {"reply": "This is the first reply and it keeps going for a while. "
                   "It has several sentences so the pump is still busy. "
                   "Here is even more text to make sure it is mid-stream."}


def _fake_stream(system, user_message, max_tokens=2200):
    if "second question" in user_message.lower():
        for p in ["Eighty", "-one."]:
            yield p
        return
    for word in _SLOW["reply"].split(" "):
        time.sleep(0.05)
        yield word + " "


def _fake_eval(**kw):
    return {
        "retrieval_memories": [], "user_model_updates": [], "relationship_updates": [],
        "self_model_updates": [], "pending_thread_updates": [],
        "narrative_summary": {"changed": False, "replacement": None},
        "user_affect": {"dimensions": {}, "emotions": {}},
        "eliana_affect_update": {"dimension_deltas": {}, "emotions": {}},
        "sensitivity_adjustments": {},
        "evaluation": {"scores": {"phi": 0.8}, "failure_diagnosis": None, "next_turn_feedback": "ok"},
    }


async def main():
    ec.set_conversational_model("grok-fast")
    ec.stream_model = _fake_stream
    EV.run_evaluator = _fake_eval

    session = executor.Session()
    state = executor.ElianaState()
    server, task = await eliana_ui.start_ui_server(session, state)
    await asyncio.sleep(1.2)

    async with httpx.AsyncClient() as client:
        turns_before = len(state.history.turns)

        # ── turn 1: a voice turn; abort it mid-stream (barge-in) ──
        got = []
        try:
            async with client.stream("POST", f"{BASE}/api/chat",
                                     json={"text": "first question about the weather", "source": "voice"},
                                     timeout=30) as r:
                async for line in r.aiter_lines():
                    if line.startswith("data: ") and line[6:] not in ("[DONE]",):
                        obj = json.loads(line[6:])
                        if obj.get("delta"):
                            got.append(obj["delta"])
                            if len(got) >= 3:
                                break   # client disconnect == barge-in abort
        except Exception:
            pass
        check("turn 1 started streaming then was cut off", 1 <= len(got) < 15, str(len(got)))

        # the beacon the browser fires alongside the abort
        ir = await client.post(f"{BASE}/api/voice/interrupt", json={"reason": "barge-in"})
        check("POST /api/voice/interrupt -> 200 + dropped", ir.status_code == 200 and ir.json().get("dropped") is True,
              ir.text)

        # ── turn 2: the replacement question ──
        r2 = []
        async with client.stream("POST", f"{BASE}/api/chat",
                                 json={"text": "actually my second question is what is nine times nine", "source": "voice"},
                                 timeout=30) as r:
            async for line in r.aiter_lines():
                if line.startswith("data: ") and line[6:] not in ("[DONE]",):
                    obj = json.loads(line[6:])
                    if obj.get("delta"):
                        r2.append(obj["delta"])
        reply2 = "".join(r2)
        check("turn 2 completed", "one" in reply2.lower(), reply2)

        # let every detachable pump settle
        await asyncio.sleep(2.0)

        added = state.history.turns[turns_before:]
        roles = [t.role for t in added]
        assistants = [t.text for t in added if t.role == "assistant"]
        check("canonical history has exactly ONE assistant turn after the barge-in",
              roles.count("assistant") == 1, f"roles={roles}")
        check("the surviving assistant turn is the REPLACEMENT reply, not the abandoned one",
              assistants and "one" in assistants[-1].lower()
              and "first reply" not in assistants[-1].lower(), str(assistants))
        check("the abandoned turn 1 reply is NOT anywhere in canonical history",
              all("first reply and it keeps going" not in t.text for t in state.history.turns),
              "stale full reply committed")

    server.should_exit = True
    await asyncio.sleep(0.3)
    task.cancel()
    print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAIL"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    asyncio.run(main())
