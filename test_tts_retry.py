"""
CHECKPOINT 2B.7 TASK 3 — ElevenLabs TTS transport resilience.

- A pre-first-byte outbound ReadError -> ONE refresh_client() + retry ->
  exactly ONE chunk delivered (no duplicate audio, HTTP 200).
- A genuine ElevenLabs API error (ElevenTTSError) -> NO retry, clean 502.
- Two consecutive network failures -> 502 (retry is bounded, never loops).
- refresh_client() bumps the client generation and does not leak.

`eliana_tts.synthesize_stream` is monkeypatched; no real ElevenLabs call.

Run:  python test_tts_retry.py
"""
import os, sys, asyncio, tempfile, pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-ttsr-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"

import httpx
import executor
import eliana_ui
import eliana_tts

BASE = f"http://{eliana_ui.UI_HOST}:{eliana_ui.UI_PORT}"
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


_STATE = {"mode": "ok", "attempts": 0, "chunks_yielded": 0, "refreshed": 0}


async def _fake_synth(text, *, voice_settings=None, timeout=30.0, tag=""):
    _STATE["attempts"] += 1
    m = _STATE["mode"]
    if m == "read_error_once" and _STATE["attempts"] == 1:
        raise httpx.ReadError("simulated stale-connection ReadError")
    if m == "read_error_always":
        raise httpx.ReadError("simulated persistent outbound failure")
    if m == "api_error":
        raise eliana_tts.ElevenTTSError("ElevenLabs TTS HTTP 401: bad key")
    # success: yield exactly one chunk
    _STATE["chunks_yielded"] += 1
    yield b"\x00\x00fake-mp3\x00\x00"


async def main():
    eliana_tts.synthesize_stream = _fake_synth
    eliana_tts.configured = lambda: True
    _orig_refresh = eliana_tts.refresh_client

    async def _tracked_refresh():
        _STATE["refreshed"] += 1
        return await _orig_refresh()
    eliana_tts.refresh_client = _tracked_refresh

    session = executor.Session()
    state = executor.ElianaState()
    server, task = await eliana_ui.start_ui_server(session, state)
    await asyncio.sleep(1.2)

    async with httpx.AsyncClient(timeout=20) as client:
        # ── 1. ReadError once -> refresh + retry -> one chunk, 200 ──
        _STATE.update(mode="read_error_once", attempts=0, chunks_yielded=0, refreshed=0)
        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "hello there", "turn_id": "t1.0"})
        body = r.content
        check("1: ReadError-once -> HTTP 200 after retry", r.status_code == 200, r.status_code)
        check("1: refresh_client() called exactly once", _STATE["refreshed"] == 1, _STATE["refreshed"])
        check("1: synthesize_stream attempted twice", _STATE["attempts"] == 2, _STATE["attempts"])
        check("1: exactly ONE audio chunk delivered (no dup)",
              body == b"\x00\x00fake-mp3\x00\x00", len(body))

        # ── 2. genuine API error -> NO retry, 502 ──
        _STATE.update(mode="api_error", attempts=0, chunks_yielded=0, refreshed=0)
        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "hello", "turn_id": "t2.0"})
        check("2: API error -> 502", r.status_code == 502, r.status_code)
        check("2: API error -> NO refresh, NO retry", _STATE["refreshed"] == 0 and _STATE["attempts"] == 1,
              (_STATE["refreshed"], _STATE["attempts"]))

        # ── 3. persistent network error -> bounded (one retry) then 502 ──
        _STATE.update(mode="read_error_always", attempts=0, chunks_yielded=0, refreshed=0)
        r = await client.post(f"{BASE}/api/voice/tts", json={"text": "hello", "turn_id": "t3.0"})
        check("3: persistent ReadError -> 502", r.status_code == 502, r.status_code)
        check("3: retry is BOUNDED — exactly 2 attempts, 1 refresh",
              _STATE["attempts"] == 2 and _STATE["refreshed"] == 1,
              (_STATE["attempts"], _STATE["refreshed"]))
        check("3: 502 body carries no secret", b"api_key" not in r.content.lower() and b"xi-api" not in r.content.lower())

        # ── 4. client generation advanced by the refreshes, no leak ──
        g = eliana_tts.client_gen()
        check("4: client generation is a positive int", isinstance(g, int) and g >= 1, g)
        await eliana_tts.aclose_client()
        check("4: aclose_client() drains cleanly", eliana_tts._CLIENT is None)

    server.should_exit = True
    await task
    await session.close()
    print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)"))
    sys.exit(0 if fails == 0 else 1)


asyncio.run(main())
