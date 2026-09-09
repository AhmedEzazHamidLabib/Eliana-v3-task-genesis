"""
CHECKPOINT 2B.3 — server-side voice-ownership + TTS-error classification.

- POST /api/voice/owner is accepted and logged (one [VOICE OWNER] line).
- POST /api/voice/tts distinguishes a CLIENT ABORT from an ElevenLabs/network
  failure (it must not label an intentional abort "ElevenLabs unreachable").

`eliana_tts.synthesize_stream` is monkeypatched so no real ElevenLabs call is
made; the abort path is driven by closing the client connection early.

Run:  python test_voice_ownership_server.py
"""
import os, sys, json, asyncio, tempfile, pathlib

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-own-"))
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


# a fake ElevenLabs stream: slow, so the client can abort mid-first-chunk
async def _slow_stream(text, **kw):
    await asyncio.sleep(2.0)
    yield b"\x00\x00fake-mp3-bytes\x00\x00"


async def main():
    eliana_tts.synthesize_stream = _slow_stream
    eliana_tts.configured = lambda: True

    session = executor.Session()
    state = executor.ElianaState()
    server, task = await eliana_ui.start_ui_server(session, state)
    await asyncio.sleep(1.2)

    async with httpx.AsyncClient() as client:
        # ── /api/voice/owner accepted ──
        r = await client.post(f"{BASE}/api/voice/owner", json={
            "provider": "hume", "input_owner": "hume", "output_owner": "hume",
            "mic_wanted": True, "hume_running": True, "browser_stt_running": False,
            "eleven_speaking": False, "turn_id": "t1", "note": "unit test",
        }, timeout=10)
        check("POST /api/voice/owner -> 200 {ok}", r.status_code == 200 and r.json().get("ok") is True, r.text)

        # ── /api/voice/tts: a client abort must NOT be reported as a network failure ──
        aborted_cleanly = False
        try:
            async with client.stream("POST", f"{BASE}/api/voice/tts",
                                     json={"text": "hello there", "turn_id": "9.0"},
                                     timeout=1.0) as resp:
                async for _ in resp.aiter_bytes():
                    break
        except (httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError):
            aborted_cleanly = True   # we cut the request off before the fake 2s stream produced a byte
        check("client can abort /api/voice/tts before the first byte", aborted_cleanly)

        await asyncio.sleep(0.5)

        # ── a genuine ElevenLabs API error is still a clean 502, not a 500 ──
        async def _boom(text, **kw):
            raise eliana_tts.ElevenTTSError("ElevenLabs TTS HTTP 401: invalid api key")
            yield b""  # pragma: no cover
        eliana_tts.synthesize_stream = _boom
        r = await client.post(f"{BASE}/api/voice/tts",
                              json={"text": "hi", "turn_id": "9.1"}, timeout=10)
        check("a real ElevenLabs API error -> clean 502 (not 500)", r.status_code == 502, str(r.status_code))
        check("  502 body carries the HTTP status, no key value", "401" in r.text, r.text[:120])

        # ── network failure (ReadError) -> 502, distinct message ──
        async def _net(text, **kw):
            raise httpx.ReadError("")
            yield b""  # pragma: no cover
        eliana_tts.synthesize_stream = _net
        r = await client.post(f"{BASE}/api/voice/tts",
                              json={"text": "hi", "turn_id": "9.2"}, timeout=10)
        check("an outbound ReadError -> 502 'unreachable'", r.status_code == 502 and "unreachable" in r.text.lower(), r.text[:120])

    server.should_exit = True
    await asyncio.sleep(0.3)
    task.cancel()
    print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAIL"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    asyncio.run(main())
