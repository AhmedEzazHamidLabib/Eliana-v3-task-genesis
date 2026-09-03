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


async def synthesize_stream(text: str, *, voice_settings: dict | None = None,
                            timeout: float = 30.0) -> AsyncIterator[bytes]:
    """Async generator of audio bytes for `text`, streamed from ElevenLabs.

    Raises ElevenTTSError before yielding anything on a config/API problem so a
    caller can return a clean HTTP error. Once bytes start flowing, a mid-stream
    drop just ends the iterator.
    """
    import httpx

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

    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, params=params, json=body,
                                 headers=headers) as resp:
            if resp.status_code != 200:
                # read the (small) error body for a useful message; never echo the key
                detail = ""
                try:
                    raw = await resp.aread()
                    detail = raw.decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                raise ElevenTTSError(
                    f"ElevenLabs TTS HTTP {resp.status_code}"
                    + (f": {detail}" if detail else ""))
            async for chunk in resp.aiter_bytes():
                if chunk:
                    yield chunk
