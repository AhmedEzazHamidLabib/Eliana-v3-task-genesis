"""
CHECKPOINT 2B — voice-provider backend + Personality Profile tests.

Real uvicorn on :8770. Generation, evaluator, session consolidation, and the
ElevenLabs HTTP call are all mocked, so this is fast, offline and deterministic
while the real eliana_ui / executor / eliana_memory / eliana_tts wiring runs.

Covers:
  * /api/voice/backend  — provider status shape (hume | elevenlabs | off), the
    Hume CLM diagnostic counter, no secret leakage
  * /api/voice/state    — the browser sets the selected provider
  * /api/voice/tts      — audio out (mocked), clean 502 on ElevenLabs error,
    400 on empty text, key never in the response
  * /api/voice/greeting — EXACTLY ONE greeting per session (server latch);
    provider switch / repeat call never makes another
  * /api/personality-profile — read-only, LLM-free, NO embeddings, retired /
    superseded rows filtered, viewing mutates nothing
  * Session & Data (2A) regression — New Session still consolidates once and
    resets the greeting latch; Wipe Current Session does not

Run:  python test_voice_providers.py
"""
import os, sys, json, time, asyncio, tempfile, pathlib, threading

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
os.environ.setdefault("ELIANA_EVALUATOR_MODEL", "grok-reasoning")
os.environ["ELEVEN_LABS_API_KEY"] = "sk-test-DO-NOT-LOG-2b"       # mock; the HTTP call is stubbed
os.environ["ELEVEN_LABS_VOICE_ID_1_MIA"] = "mia-voice-test-id"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-2b-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH", "SESSION_CAPSULES_PATH",
           "CANONICAL_HISTORY_PATH"):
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
import eliana_tts
import eliana_consolidation as CONS

BASE = f"http://{eliana_ui.UI_HOST}:{eliana_ui.UI_PORT}"
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra else ""))


# ── mocks ────────────────────────────────────────────────────────────────
def _fake_stream(system, user_message, max_tokens=2200):
    for piece in ["Hey. ", "I'm here ", "and listening."]:
        yield piece


def _fake_eval(**kw):
    return {"retrieval_memories": [], "user_model_updates": [], "relationship_updates": [],
            "self_model_updates": [], "pending_thread_updates": [],
            "narrative_summary": {"changed": False, "replacement": None},
            "user_affect": {"dimensions": {}, "emotions": {}},
            "eliana_affect_update": {"dimension_deltas": {}, "emotions": {}},
            "sensitivity_adjustments": {},
            "evaluation": {"scores": {"phi": 0.8}, "failure_diagnosis": None,
                           "next_turn_feedback": ""}}


_TTS = {"mode": "ok", "calls": 0, "last_text": None}


async def _fake_synth(text, *, voice_settings=None, timeout=30.0, tag=""):
    _TTS["calls"] += 1
    _TTS["last_text"] = text
    if _TTS["mode"] == "error":
        raise eliana_tts.ElevenTTSError("ElevenLabs TTS HTTP 401: bad key")
    if _TTS["mode"] == "empty":
        return
        yield b""  # pragma: no cover
    for chunk in (b"ID3\x04", b"\x00" * 64, b"\xff\xfbmock-mp3"):
        yield chunk


_CONS = {"calls": 0}


def _fake_run_consolidation(frozen_turns, *, session_id="", model=None):
    _CONS["calls"] += 1
    return {"operations": [{"op": "REINFORCE", "store": "memory",
                            "text": "seed", "evidence": "eliana_observation",
                            "confidence": 0.7, "importance": 0.5}],
            "capsule": {"what_we_were_doing": "2b test", "what_changed": "n/a",
                        "where_it_ended": "here", "likely_next": "more testing"},
            "session_id": session_id}


async def main():
    ec.set_conversational_model("grok-fast")
    ec.stream_model = _fake_stream
    EV.run_evaluator = _fake_eval
    eliana_tts.synthesize_stream = _fake_synth
    CONS.run_session_consolidation = _fake_run_consolidation

    session = executor.Session()
    state = executor.ElianaState()
    server, task = await eliana_ui.start_ui_server(session, state)
    await asyncio.sleep(1.2)

    async with httpx.AsyncClient(timeout=20) as client:
        # ═══ 1. /api/voice/backend — provider status shape ═══
        print("\n### /api/voice/backend")
        r = await client.get(f"{BASE}/api/voice/backend")
        b = r.json()
        check("200", r.status_code == 200)
        check("selected_provider present (default 'off')", b.get("selected_provider") == "off")
        check("providers block has hume / elevenlabs / off",
              set((b.get("providers") or {}).keys()) == {"hume", "elevenlabs", "off"})
        check("elevenlabs.configured true (mock keys set)", (b.get("elevenlabs") or {}).get("configured") is True)
        check("elevenlabs status has NO key value",
              "sk-test-DO-NOT-LOG-2b" not in json.dumps(b))
        check("hume.clm_diagnostics.clm_requests_seen present",
              "clm_requests_seen" in (b.get("hume", {}).get("clm_diagnostics") or {}))

        # ═══ 2. /api/voice/state — browser sets the provider ═══
        print("\n### /api/voice/state provider")
        await client.post(f"{BASE}/api/voice/state", json={"provider": "elevenlabs"})
        b = (await client.get(f"{BASE}/api/voice/backend")).json()
        check("provider -> elevenlabs", b.get("selected_provider") == "elevenlabs")
        await client.post(f"{BASE}/api/voice/state", json={"provider": "bogus"})
        b = (await client.get(f"{BASE}/api/voice/backend")).json()
        check("invalid provider -> 'off'", b.get("selected_provider") == "off")
        await client.post(f"{BASE}/api/voice/state", json={"provider": "elevenlabs"})

        # ═══ 3. /api/voice/tts ═══
        print("\n### /api/voice/tts")
        _TTS["mode"] = "ok"
        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "Speak this.", "turn_id": "g7"})
        check("ok -> 200", r.status_code == 200)
        check("  content-type audio/mpeg", r.headers.get("content-type", "").startswith("audio/mpeg"))
        check("  X-Eliana-Turn echoed", r.headers.get("x-eliana-turn") == "g7")
        check("  X-Eliana-TTS = elevenlabs", r.headers.get("x-eliana-tts") == "elevenlabs")
        check("  audio bytes returned", len(r.content) > 10)
        check("  API key never in body/headers",
              "sk-test-DO-NOT-LOG-2b" not in (r.text if r.headers.get("content-type", "").startswith("application/json") else "")
              and all("sk-test-DO-NOT-LOG-2b" not in v for v in r.headers.values()))
        check("  eliana_tts.synthesize_stream was called", _TTS["calls"] >= 1)

        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "", "turn_id": "x"})
        check("empty text -> 400", r.status_code == 400)

        _TTS["mode"] = "error"
        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "boom", "turn_id": "x"})
        check("ElevenLabs error -> 502 JSON (not 500)", r.status_code == 502 and "error" in r.json())
        _TTS["mode"] = "ok"

        # ═══ 4. /api/voice/greeting — exactly one per session ═══
        print("\n### /api/voice/greeting")
        state.greeting_emitted = False

        async def greet():
            out = {"text": "", "skipped": False}
            async with client.stream("POST", f"{BASE}/api/voice/greeting") as rr:
                async for line in rr.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    d = line[6:]
                    if d == "[DONE]":
                        break
                    o = json.loads(d)
                    if o.get("skipped"):
                        out["skipped"] = True
                    if o.get("delta"):
                        out["text"] += o["delta"]
                    if o.get("done") and o.get("text"):
                        out["text"] = o["text"]
            return out

        g1 = await greet()
        check("first greeting produced text", bool(g1["text"].strip()) and not g1["skipped"])
        check("  state.greeting_emitted latched", state.greeting_emitted is True)
        turns_after_g1 = len(state.history.turns)
        g2 = await greet()
        check("second greeting SKIPPED (latch)", g2["skipped"] is True)
        check("  no extra canonical turn from the skipped call",
              len(state.history.turns) == turns_after_g1)
        # provider switch must not re-open the greeting
        await client.post(f"{BASE}/api/voice/state", json={"provider": "hume"})
        await client.post(f"{BASE}/api/voice/state", json={"provider": "elevenlabs"})
        g3 = await greet()
        check("greeting still skipped after a provider switch", g3["skipped"] is True)

        # ═══ 5. /api/personality-profile ═══
        print("\n### /api/personality-profile")
        # seed a couple of stores + one RETIRED row
        _M.add_memory("The user is auditing the voice provider system.",
                      "audit voice providers", ["audit"], 0.8, 0.9)
        _M.apply_user_model_update({"action": "add", "text": "The user tests systems carefully.",
                                    "confidence": 0.85, "stability": "stable", "source_turn_ids": ["u1"]})
        _M._write_jsonl(_M.SELF_MODEL_PATH, _M.load_self_model() + [
            {"id": "self_retired_x", "text": "AN OBSOLETE SELF NOTE", "confidence": 0.9,
             "stability": "stable", "status": "retired", "embedding": [0.1, 0.2]}])

        r = await client.get(f"{BASE}/api/personality-profile")
        p = r.json()
        check("200", r.status_code == 200)
        check("read_only flag", p.get("read_only") is True)
        check("NO 'embedding' anywhere in the payload", "embedding" not in json.dumps(p))
        check("groups: user / relationship / eliana_self / relevant_memories",
              all(k in p for k in ("user", "relationship", "eliana_self", "relevant_memories")))
        check("retired self-model row is filtered out",
              all("OBSOLETE" not in (x.get("text") or "") for x in p.get("eliana_self", [])))
        check("rows carry strength / confidence metadata",
              all(("strength" in x and "confidence" in x) for x in p.get("user", []) if x))
        # viewing does not mutate
        c1 = (_M._safe_len(_M.load_user_model), _M._safe_len(_M.load_memories), _M._safe_len(_M.load_self_model))
        await client.get(f"{BASE}/api/personality-profile")
        c2 = (_M._safe_len(_M.load_user_model), _M._safe_len(_M.load_memories), _M._safe_len(_M.load_self_model))
        check("viewing the profile mutates NOTHING", c1 == c2, f"{c1} -> {c2}")

        # ═══ 6. Session & Data (2A) regression ═══
        print("\n### Session & Data regression")
        _CONS["calls"] = 0
        await client.post(f"{BASE}/api/chat", json={"text": "one real line", "source": "text"})
        await asyncio.sleep(0.3)
        r = await client.post(f"{BASE}/api/session/new")
        j = r.json()
        check("New Session ok", r.status_code == 200 and j.get("ok"))
        check("  consolidation ran exactly once", _CONS["calls"] == 1, f"calls={_CONS['calls']}")
        check("  greeting latch reset for the new session", state.greeting_emitted is False)
        g4 = await greet()
        check("  new session greets again (once)", bool(g4["text"].strip()) and not g4["skipped"])
        r = await client.post(f"{BASE}/api/session/clear")
        check("Wipe Current Session ok + no consolidation",
              r.status_code == 200 and _CONS["calls"] == 1)

    server.should_exit = True
    with __import__("contextlib").suppress(Exception):
        await asyncio.wait_for(task, timeout=5)
    print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAIL"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    asyncio.run(main())
