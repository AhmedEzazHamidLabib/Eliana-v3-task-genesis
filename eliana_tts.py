"""
eliana_tts.py — ElevenLabs direct text-to-speech for Eliana's voice.

NOT a conversational agent. NOT cognition. This module only turns a string of
Eliana's *already-generated* reply into audio bytes, using ElevenLabs' REST TTS
API over httpx (no ElevenLabs SDK dependency).

    Eliana reply text  ──▶  synthesize_stream()  ──▶  audio/mpeg bytes  ──▶  browser

Hard rules:
  * The API key is SERVER-SIDE ONLY. It is read from the environment here and
    used only as the `xi-api-key` request header. It is never returned to a
    caller, never logged, never placed in any response body/header.
  * `status()` reports presence/absence and config, never a secret value.
  * Model id and output format are environment-configurable, not hard-coded
    through the frontend.

Env (names only — never printed):
  ELEVEN_LABS_API_KEY            required
  ELEVEN_LABS_VOICE_ID_1_MIA     required — Eliana's ElevenLabs ("Mia") voice
  ELEVEN_LABS_MODEL              optional, default "eleven_turbo_v2_5"
                                (low-latency conversational; "eleven_flash_v2_5"
                                 is faster still, "eleven_multilingual_v2" higher
                                 quality / higher latency)
  ELEVEN_LABS_OUTPUT_FORMAT      optional, default "mp3_44100_128"
"""
from __future__ import annotations

import os
from typing import AsyncIterator

_API_BASE = "https://api.elevenlabs.io/v1"
# eleven_flash_v2_5 is the lowest-latency conversational model (~75 ms to first
# byte); eleven_turbo_v2_5 trades a little latency for quality; multilingual_v2
# is the highest quality / highest latency. Override with ELEVEN_LABS_MODEL.
_DEFAULT_MODEL = "eleven_flash_v2_5"
_DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"
_DEFAULT_LATENCY_OPT = "3"        # optimize_streaming_latency 0..4 (3 = balanced)
_MAX_TEXT_CHARS = 5000            # one conversational chunk/reply; guard runaway input


_CLIENT = None            # cached module-level httpx.AsyncClient (warm TLS + pool)
_CLIENT_KEY = None         # the api-key the cached client was built for
_CLIENT_GEN = 0            # bumped every time a fresh client is built (diagnostics)
_STALE_CLIENTS: list = []  # old clients awaiting close (closed lazily off the hot path)


def client_gen() -> int:
    return _CLIENT_GEN


def _build_client():
    import httpx
    return httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=6.0, read=20.0, write=10.0),
        # 2B.7: CAP concurrent connections. The browser player fans chunks out;
        # without a cap, 8-13 simultaneous requests hit the ElevenLabs account
        # concurrency limit and stall (ReadError after ~20 s). keepalive kept
        # small + a SHORT expiry so a connection can't sit half-dead for long.
        limits=httpx.Limits(max_connections=4, max_keepalive_connections=2,
                            keepalive_expiry=15.0),
        http2=False,   # HTTP/1.1 — a half-dead h2 connection is worse to detect
    )


def _client():
    """ONE cached httpx.AsyncClient for the process.

    A fresh `httpx.AsyncClient()` per call means a cold DNS + TLS handshake to
    api.elevenlabs.io on EVERY TTS chunk. Keeping one warm client removes that
    setup cost. 2B.7: the client is capped (max_connections=4), keepalive
    expires fast (15 s) so a stale pooled connection can't linger, and
    `refresh_client()` gives the retry path a guaranteed-fresh pool."""
    global _CLIENT, _CLIENT_KEY, _CLIENT_GEN
    key = _api_key()
    if _CLIENT is None or _CLIENT_KEY != key:
        if _CLIENT is not None:
            _STALE_CLIENTS.append(_CLIENT)
        _CLIENT = _build_client()
        _CLIENT_KEY = key
        _CLIENT_GEN += 1
    return _CLIENT


async def refresh_client() -> int:
    """Discard the cached client + its (possibly stale) pool and build a fresh
    one. Used by the ONE bounded TTS retry after an outbound network error.
    Returns the new client generation."""
    global _CLIENT, _CLIENT_KEY
    if _CLIENT is not None:
        _STALE_CLIENTS.append(_CLIENT)
        _CLIENT = None
        _CLIENT_KEY = None
    _client()                      # rebuild now so the retry reuses it
    await _drain_stale_clients()
    return _CLIENT_GEN


async def _drain_stale_clients() -> None:
    while _STALE_CLIENTS:
        c = _STALE_CLIENTS.pop()
        try:
            await c.aclose()
        except Exception:
            pass


async def aclose_client() -> None:
    """Close the cached client (UI lifespan shutdown / tests)."""
    global _CLIENT, _CLIENT_KEY
    if _CLIENT is not None:
        _STALE_CLIENTS.append(_CLIENT)
        _CLIENT = None
        _CLIENT_KEY = None
    await _drain_stale_clients()


async def prewarm() -> bool:
    """Open the TLS connection to ElevenLabs ahead of the first real TTS call so
    chunk 0 doesn't pay for it. Called when the ElevenLabs provider is selected.
    Best-effort: returns True if the connection is now warm."""
    if not configured():
        return False
    try:
        c = _client()
        # a cheap authenticated GET just to establish the connection + pool entry
        r = await c.get(f"{_API_BASE}/user/subscription",
                        headers={"xi-api-key": _api_key()}, timeout=8.0)
        return r.status_code < 500
    except Exception:
        return False


def _api_key() -> str:
    return (os.getenv("ELEVEN_LABS_API_KEY") or "").strip()


def _voice_id() -> str:
    return (os.getenv("ELEVEN_LABS_VOICE_ID_1_MIA") or "").strip()


def model_id() -> str:
    return (os.getenv("ELEVEN_LABS_MODEL") or _DEFAULT_MODEL).strip()


def output_format() -> str:
    return (os.getenv("ELEVEN_LABS_OUTPUT_FORMAT") or _DEFAULT_OUTPUT_FORMAT).strip()


def latency_opt() -> str:
    return (os.getenv("ELEVEN_LABS_LATENCY_OPT") or _DEFAULT_LATENCY_OPT).strip()


def configured() -> bool:
    return bool(_api_key() and _voice_id())


def status() -> dict:
    """Presence/config only — NEVER the key or voice-id values."""
    return {
        "provider": "elevenlabs",
        "configured": configured(),
        "have_api_key": bool(_api_key()),
        "have_voice_id": bool(_voice_id()),
        "model": model_id(),
        "output_format": output_format(),
        "latency_opt": latency_opt(),
        "content_type": _content_type(),
        "reason": (
            "ElevenLabs TTS is wired: browser STT -> /api/chat -> Eliana -> "
            "POST /api/voice/tts streams Mia's audio back. Key stays server-side."
            if configured() else
            "ELEVEN_LABS_API_KEY / ELEVEN_LABS_VOICE_ID_1_MIA not both set."
        ),
    }


def _content_type() -> str:
    fmt = output_format()
    if fmt.startswith("mp3"):
        return "audio/mpeg"
    if fmt.startswith("pcm"):
        return "audio/basic"      # raw PCM; the browser path uses mp3 by default
    if fmt.startswith("ulaw"):
        return "audio/basic"
    if fmt.startswith("opus"):
        return "audio/opus"
    return "application/octet-stream"


class ElevenTTSError(RuntimeError):
    """Raised for a configuration problem or an ElevenLabs API failure. The
    message is safe to surface to the UI (no secret)."""


_ACTIVE_TTS = 0          # requests currently streaming from ElevenLabs
_TTS_SEQ = 0             # monotonic per-request id (diagnostics)


def active_requests() -> int:
    return _ACTIVE_TTS


async def synthesize_stream(text: str, *, voice_settings: dict | None = None,
                            timeout: float = 30.0, tag: str = "") -> AsyncIterator[bytes]:
    """Async generator of audio bytes for `text`, streamed from ElevenLabs.

    Raises ElevenTTSError before yielding anything on a config/API problem so a
    caller can return a clean HTTP error. Once bytes start flowing, a mid-stream
    drop just ends the iterator.

    2B.7: logs the request lifecycle — created / headers / first byte / complete
    — with the cached-client generation + concurrent-request count, so a stale
    pooled connection or an account-concurrency stall is visible.
    """
    import httpx
    import time as _t
    global _ACTIVE_TTS, _TTS_SEQ
    _TTS_SEQ += 1
    _rid = _TTS_SEQ
    _q0 = _t.monotonic()

    text = (text or "").strip()
    if not text:
        raise ElevenTTSError("empty text")
    if len(text) > _MAX_TEXT_CHARS:
        text = text[:_MAX_TEXT_CHARS]
    key, vid = _api_key(), _voice_id()
    if not key or not vid:
        raise ElevenTTSError("ElevenLabs not configured "
                             "(ELEVEN_LABS_API_KEY / ELEVEN_LABS_VOICE_ID_1_MIA)")

    url = f"{_API_BASE}/text-to-speech/{vid}/stream"
    params = {"output_format": output_format()}
    lo = latency_opt()
    if lo and lo not in ("0", ""):
        params["optimize_streaming_latency"] = lo
    body = {
        "text": text,
        "model_id": model_id(),
        "voice_settings": voice_settings or {
            "stability": 0.45, "similarity_boost": 0.75,
            "style": 0.0, "use_speaker_boost": True,
        },
    }
    headers = {"xi-api-key": key, "accept": _content_type(),
               "content-type": "application/json"}

    client = _client()      # cached, warm TLS + connection pool (see _client())
    _ACTIVE_TTS += 1
    _pfx = f"[TTS req#{_rid} {tag}]" if tag else f"[TTS req#{_rid}]"
    print(f"{_pfx} created  client_gen={_CLIENT_GEN}  active={_ACTIVE_TTS}  chars={len(text)}", flush=True)
    _first_byte = True
    try:
        async with client.stream("POST", url, params=params, json=body,
                                 headers=headers, timeout=timeout) as resp:
            _hdr_ms = (_t.monotonic() - _q0) * 1000
            print(f"{_pfx} headers @ {_hdr_ms:.0f}ms  status={resp.status_code}", flush=True)
            if resp.status_code != 200:
                detail = ""
                try:
                    raw = await resp.aread()
                    detail = raw.decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                raise ElevenTTSError(
                    f"ElevenLabs TTS HTTP {resp.status_code}"
                    + (f": {detail}" if detail else ""))
            _n = 0
            async for chunk in resp.aiter_bytes():
                if chunk:
                    if _first_byte:
                        _first_byte = False
                        print(f"{_pfx} first byte @ {(_t.monotonic()-_q0)*1000:.0f}ms", flush=True)
                    _n += len(chunk)
                    yield chunk
            print(f"{_pfx} complete @ {(_t.monotonic()-_q0)*1000:.0f}ms  bytes={_n}", flush=True)
    finally:
        _ACTIVE_TTS = max(0, _ACTIVE_TTS - 1)
