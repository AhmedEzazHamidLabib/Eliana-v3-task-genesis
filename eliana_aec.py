"""
eliana_aec.py — acoustic echo cancellation for the live-voice path.

WHY THIS FILE EXISTS
--------------------
With `allow_user_interrupt=True` (required by the turn-taking policy — see
CLAUDE.md "Turn-taking"), the laptop microphone keeps streaming to Hume while
Eliana's TTS plays through the laptop speakers. On speakers (not headphones)
the mic re-captures Eliana's own voice; Hume EVI's server-side VAD +
transcription then treat that echo as user speech and fire false
`user_interruption` / ORDINARY_OVERLAP / (rarely) FORCE_INTERRUPT events.

This is an AUDIO problem and is solved here as one: a real acoustic echo
canceller sits between the microphone and Hume, fed BOTH the raw mic signal
and the exact speaker/reference signal (the `audio_output` PCM we already
receive from Hume). Genuine near-field human speech — including speech that
overlaps Eliana's — is preserved; Eliana's own speaker output is suppressed
before it is ever transcribed.

    Hume audio_output ──> resample ──┐
                                     ▼  (render / reference)
    full-duplex sd.RawStream ─────> WebRTC APM (AEC3 + light NS) ──> clean mic ──> Hume
              (capture) ───────────▲
                                   │  (near / capture)

MECHANISM (not transcript matching — that is explicitly forbidden as the
primary mechanism):
  * `aec-audio-processing` — a prebuilt wheel wrapping libwebrtc's Audio
    Processing Module (AEC3). No build toolchain needed. It takes the render
    (reverse) stream and the capture stream at 10 ms granularity, estimates
    the speaker->mic delay/coupling adaptively, and subtracts the predicted
    echo. `set_stream_delay()` seeds the estimator with the measured device
    round-trip latency.
  * The full-duplex `sounddevice.RawStream` gives capture and render frames
    for the SAME 10 ms slot in one callback, so alignment is tight and needs
    no timestamp bookkeeping — only the fixed device latency hint.

SECONDARY GUARD (allowed, never primary): `echo_likelihood()` exposes a
purely-acoustic read of the last ~400 ms — was the reference active, did the
APM's own VAD hear a near-field voice AFTER cancellation, how much energy did
the AEC remove. `executor.note_hume_interruption()` consults it to drop a
residual self-echo interruption (e.g. during the AEC's first ~200 ms of
convergence) WITHOUT ever suppressing genuine speech: the decision is energy
+ VAD only, zero semantics.

FALLBACK: if the wheel or an audio device is unavailable, `start()` logs
loudly and hands off to the stock `hume.MicrophoneInterface.start` (raw
passthrough — current behaviour, echo NOT cancelled). Voice mode never
breaks because of AEC. `ELIANA_AEC=0` forces the passthrough path.

This module has NO cognition and touches none of: conversational prompts,
Terra/Thinking/Task, memory, evaluator, model routing, or the
explicit-user-override policy.
"""

from __future__ import annotations

import asyncio
import io
import os
import queue
import threading
import time
import traceback
import wave
from collections import deque
from typing import Optional

import numpy as np

# ── config ──────────────────────────────────────────────────────────────
_ENABLED = os.getenv("ELIANA_AEC", "1") not in ("0", "false", "False", "")
TARGET_SR = int(os.getenv("ELIANA_AEC_SR", "48000"))        # 16000 | 32000 | 48000
FRAME_MS = 10
FRAME_SAMPLES = TARGET_SR * FRAME_MS // 1000                # 480 @ 48k
FRAME_BYTES = FRAME_SAMPLES * 2
# NS level 0..3 (0=mild). Keep it light so near speech isn't chewed up.
_NS_LEVEL = int(os.getenv("ELIANA_AEC_NS_LEVEL", "1"))
# Extra fixed delay (ms) added to the measured device round-trip when
# seeding the AEC delay estimator. Tune on the live speaker+mic test.
_EXTRA_DELAY_MS = int(os.getenv("ELIANA_AEC_EXTRA_DELAY_MS", "20"))
# echo_likelihood(): drop a suspected self-echo interruption only when the
# score is at/above this AND the APM heard no near-field voice.
ECHO_DROP_THRESHOLD = float(os.getenv("ELIANA_AEC_ECHO_DROP", "0.85"))


# ── module diagnostics state (read by executor.note_hume_interruption) ──
class _Diag:
    __slots__ = ("frames", "active", "degraded", "reason", "stream_delay_ms",
                 "started_at", "last_render_at", "total_ref_energy_frames",
                 "noise_rms", "vad_ok")

    def __init__(self):
        # per-frame ring: (t, mic_rms, clean_rms, ref_rms, apm_voice)
        self.frames: "deque[tuple]" = deque(maxlen=400)   # ~4 s
        self.active = False          # AEC path currently running
        self.degraded = False        # APM ECHO CANCELLER threw -> passthrough
        self.reason = ""             # why not active (for logging)
        self.stream_delay_ms = 0
        self.started_at = 0.0
        self.last_render_at = 0.0
        self.total_ref_energy_frames = 0
        self.noise_rms = 150.0       # slow EMA of the quiet-frame residual floor
        self.vad_ok = False          # APM's native VAD usable this session


_D = _Diag()
_LOCK = threading.Lock()


def aec_status() -> dict:
    with _LOCK:
        return {
            "enabled": _ENABLED,
            "active": _D.active,
            "degraded": _D.degraded,
            "reason": _D.reason,
            "target_sr": TARGET_SR,
            "stream_delay_ms": _D.stream_delay_ms,
            "frames_seen": len(_D.frames),
        }


def reference_active(window_ms: int = 400) -> bool:
    """Was Eliana's audio playing (reference non-silent) within the window."""
    now = time.monotonic()
    with _LOCK:
        for t, _m, _c, ref, _v in reversed(_D.frames):
            if now - t > window_ms / 1000:
                break
            if ref > 120:            # ~ -48 dBFS
                return True
    return False


def echo_likelihood(window_ms: int = 450) -> Optional[dict]:
    """
    Purely-acoustic read of the recent mic window, for the SECONDARY
    self-echo guard. Returns None when the AEC path isn't running (the guard
    then does nothing and the normal interruption flow proceeds).

    The ONLY case that scores as LIKELY_ECHO (and can drop an interruption)
    is: Eliana's reference audio was playing, AND the post-AEC microphone is
    essentially SILENT (residual at/near the noise floor), AND the AEC
    actively removed energy. If anyone were talking over Eliana the residual
    would not be near-silent — AEC3 cannot cancel a voice that isn't in the
    reference. So this never suppresses genuine near-field speech; it only
    catches residual echo (typically the AEC's first ~200 ms of
    convergence). It never consults the transcript.

    label:
      LIKELY_ECHO  reference active + post-AEC mic near-silent + AEC worked
      NEAR_FIELD   a voice is present, or mic energy survived with little/no
                   reference playing
      UNCLEAR      reference active but not confidently silent -> honor it
    echo_score 0..1 — higher = more confident it was only Eliana's echo.
    """
    now = time.monotonic()
    with _LOCK:
        if not _D.active:
            return None
        win = [f for f in _D.frames if now - f[0] <= window_ms / 1000]
        floor = _D.noise_rms
    if len(win) < 5:
        return {"label": "UNCLEAR", "echo_score": 0.0, "ref_active": False,
                "apm_voice": False, "removed_db": 0.0, "n": len(win)}

    mic = np.array([f[1] for f in win], float)
    clean = np.array([f[2] for f in win], float)
    ref = np.array([f[3] for f in win], float)
    voice_frac = float(np.mean([1.0 if f[4] else 0.0 for f in win]))

    ref_active = bool(float(np.mean(ref > 120)) > 0.35)
    mic_e = float(np.mean(mic ** 2)) + 1.0
    clean_e = float(np.mean(clean ** 2)) + 1.0
    removed_db = float(10.0 * np.log10(mic_e / clean_e))
    resid = float(np.mean(clean))
    silent_thr = float(max(220.0, 2.5 * floor))

    out = {"echo_score": 0.0, "ref_active": ref_active,
           "apm_voice": bool(voice_frac > 0.05), "voice_frac": round(voice_frac, 2),
           "removed_db": round(removed_db, 1), "resid_rms": round(resid, 1),
           "silent_thr": round(silent_thr, 1), "n": len(win)}

    if voice_frac >= 0.30:
        out["label"] = "NEAR_FIELD"
    elif not ref_active:
        out["label"] = "NEAR_FIELD" if resid > silent_thr else "UNCLEAR"
    elif resid <= silent_thr and removed_db >= 6.0:
        # reference playing, mic silent after AEC, AEC did work -> echo only
        s = 0.55
        s += min(0.30, (silent_thr - resid) / max(silent_thr, 1.0) * 0.30)
        s += min(0.15, max(0.0, (removed_db - 6.0) / 25.0))
        out["label"] = "LIKELY_ECHO"
        out["echo_score"] = round(min(1.0, s), 2)
    else:
        # reference playing but residual survived -> probably a real voice
        out["label"] = "NEAR_FIELD" if resid > 2 * silent_thr else "UNCLEAR"

    return out


# ── WAV / resample helpers for the Hume audio_output reference ───────────
def _wav_meta(first_chunk: bytes) -> tuple[int, int, int]:
    """(sample_rate, channels, header_len) from a WAV chunk. header_len is 44
    for the canonical Hume header; we parse defensively anyway."""
    try:
        with wave.open(io.BytesIO(first_chunk), "rb") as wf:
            return wf.getframerate(), wf.getnchannels(), 44
    except Exception:
        # not a parseable WAV — assume Hume's documented default
        return 48000, 1, 0


def _to_target_mono(pcm: bytes, src_sr: int, src_ch: int,
                    carry: dict) -> np.ndarray:
    """int16 PCM bytes -> float32 mono @ TARGET_SR, with fractional-sample
    carry so successive chunks stay phase-continuous."""
    a = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if src_ch == 2:
        a = a.reshape(-1, 2).mean(axis=1)
    elif src_ch > 2:
        a = a.reshape(-1, src_ch).mean(axis=1)
    if src_sr == TARGET_SR:
        return a
    # linear resample (adequate for an AEC reference); keep a phase accumulator
    ratio = TARGET_SR / src_sr
    n_out = int(np.floor((len(a) - carry.get("pos", 0.0)) * ratio))
    if n_out <= 0:
        carry["pos"] = carry.get("pos", 0.0) - len(a) / ratio * 0  # keep
        carry["tail"] = a
        return np.zeros(0, np.float32)
    src_idx = carry.get("pos", 0.0) + np.arange(n_out) / ratio
    prev_tail = carry.get("tail", np.zeros(0, np.float32))
    buf = np.concatenate([prev_tail, a])
    off = len(prev_tail)
    xp = np.arange(len(buf), dtype=np.float64)
    out = np.interp(src_idx + off, xp, buf).astype(np.float32)
    last = src_idx[-1] + off
    carry["tail"] = buf[int(np.floor(last)):].copy()
    carry["pos"] = float(last - np.floor(last))
    return out


# ── the echo canceller ─────────────────────────────────────────────────
class _EchoCanceller:
    def __init__(self, stream_delay_ms: int):
        from aec_audio_processing import AudioProcessor  # noqa: E402
        self._ap = AudioProcessor(enable_aec=True, enable_ns=True,
                                  ns_level=_NS_LEVEL, enable_agc=False,
                                  enable_vad=True)
        self._ap.set_stream_format(TARGET_SR, 1)
        self._ap.set_reverse_stream_format(TARGET_SR, 1)
        self._ap.set_stream_delay(int(np.clip(stream_delay_ms, 0, 500)))
        self._lk = threading.Lock()
        self.frame_bytes = self._ap.get_frame_size() * 2
        # The bundled libwebrtc build's VAD-enable is flaky across instances;
        # probe it once and, if unusable, fall back to an energy VAD on the
        # cleaned frame. A VAD failure NEVER disables echo cancellation.
        self._vad_ok = False
        try:
            z = b"\x00" * self.frame_bytes
            self._ap.process_reverse_stream(z)
            self._ap.process_stream(z)
            _ = self._ap.has_voice()
            self._vad_ok = True
        except Exception as e:
            print(f"[AEC] APM VAD unavailable ({e}); using an energy VAD on the "
                  f"cleaned mic. Echo cancellation is unaffected.", flush=True)
        _D.vad_ok = self._vad_ok

    def render(self, far_frame: bytes) -> None:
        with self._lk:
            self._ap.process_reverse_stream(far_frame)

    def capture(self, near_frame: bytes) -> tuple[bytes, bool]:
        with self._lk:
            out = self._ap.process_stream(near_frame)
            if self._vad_ok:
                try:
                    voice = bool(self._ap.has_voice())
                except Exception:
                    self._vad_ok = False
                    _D.vad_ok = False
                    voice = _energy_vad(out)
            else:
                voice = _energy_vad(out)
        return out, voice


# ── the drop-in MicrophoneInterface replacement ────────────────────────
class AecMicrophoneInterface:
    """Same call shape as hume.MicrophoneInterface.start, plus AEC."""

    @classmethod
    async def start(cls, socket, *, byte_stream, allow_user_interrupt: bool = True,
                    device: Optional[int] = None) -> None:
        reason = cls._preflight()
        if reason:
            _D.reason = reason
            print(f"[AEC] not active: {reason}", flush=True)
            print("[AEC] -> falling back to raw microphone (echo NOT cancelled). "
                  "Use headphones, or fix the above.", flush=True)
            await cls._fallback(socket, byte_stream, allow_user_interrupt, device)
            return
        try:
            await cls._run(socket, byte_stream, device)
        except Exception as e:
            print(f"[AEC] pipeline error ({type(e).__name__}: {e}) - "
                  f"falling back to raw microphone.", flush=True)
            traceback.print_exc()
            _D.active = False
            _D.reason = f"pipeline error: {e}"
            await cls._fallback(socket, byte_stream, allow_user_interrupt, device)

    # ------------------------------------------------------------------
    @staticmethod
    def _preflight() -> str:
        if not _ENABLED:
            return "ELIANA_AEC=0"
        if TARGET_SR not in (16000, 32000, 48000):
            return f"ELIANA_AEC_SR={TARGET_SR} not in (16000,32000,48000)"
        try:
            import aec_audio_processing  # noqa: F401
        except Exception as e:
            return f"aec-audio-processing not importable ({e}); pip install aec-audio-processing"
        try:
            import sounddevice  # noqa: F401
        except Exception as e:
            return f"sounddevice not importable ({e})"
        return ""

    @staticmethod
    async def _fallback(socket, byte_stream, allow_user_interrupt, device):
        from hume import MicrophoneInterface
        await MicrophoneInterface.start(
            socket, byte_stream=byte_stream,
            allow_user_interrupt=allow_user_interrupt, device=device)

    # ------------------------------------------------------------------
    @classmethod
    async def _run(cls, socket, byte_stream, device) -> None:
        import sounddevice as sd
        from hume.empathic_voice.types import AudioConfiguration, SessionSettings

        loop = asyncio.get_running_loop()
        in_dev = device if device is not None else sd.default.device[0]
        out_dev = sd.default.device[1]

        # measure device round-trip latency for the AEC delay hint
        try:
            probe = sd.RawStream(samplerate=TARGET_SR, dtype="int16",
                                 channels=(1, 1), blocksize=FRAME_SAMPLES,
                                 device=(in_dev, out_dev))
            lat_in, lat_out = probe.latency
            probe.close()
        except Exception:
            lat_in = lat_out = 0.06
        stream_delay_ms = int(round((lat_in + lat_out) * 1000)) + _EXTRA_DELAY_MS
        _D.stream_delay_ms = stream_delay_ms

        aec = _EchoCanceller(stream_delay_ms)
        print(f"[AEC] active - WebRTC AEC3 @ {TARGET_SR} Hz, 10 ms frames, "
              f"delay hint {stream_delay_ms} ms  "
              f"(in='{sd.query_devices(in_dev)['name'].strip()}', "
              f"out='{sd.query_devices(out_dev)['name'].strip()}')", flush=True)

        await socket.send_session_settings(SessionSettings(
            audio=AudioConfiguration(sample_rate=TARGET_SR, channels=1,
                                     encoding="linear16")))

        # thread <-> asyncio plumbing
        render_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)  # far-end
        send_q: "asyncio.Queue[bytes]" = asyncio.Queue(maxsize=200)     # clean mic
        stop = threading.Event()
        cap_carry = bytearray()
        render_carry = np.zeros(0, np.float32)

        def _push_send(b: bytes):
            try:
                send_q.put_nowait(b)
            except asyncio.QueueFull:
                pass

        def callback(indata, outdata, frames, time_info, status):  # PortAudio thread
            nonlocal render_carry, cap_carry
            # 1) fill outdata (what will play) from the render queue
            need = frames
            while len(render_carry) < need:
                try:
                    render_carry = np.concatenate([render_carry, render_q.get_nowait()])
                except queue.Empty:
                    break
            if len(render_carry) >= need:
                play = render_carry[:need]
                render_carry = render_carry[need:]
            else:
                play = np.concatenate([render_carry,
                                       np.zeros(need - len(render_carry), np.float32)])
                render_carry = np.zeros(0, np.float32)
            play_i16 = np.clip(play, -32768, 32767).astype("<i2")
            outdata[:] = play_i16.tobytes()

            # 2) run APM on aligned 10 ms frames
            cap_carry.extend(bytes(indata))
            far_bytes = play_i16.tobytes()
            fb = aec.frame_bytes
            # render side: feed exactly this block (already frame-sized)
            try:
                if not _D.degraded:
                    aec.render(far_bytes if len(far_bytes) == fb
                               else (far_bytes + b"\x00" * fb)[:fb])
            except Exception as e:  # pragma: no cover
                _mark_degraded(f"render: {e}")

            while len(cap_carry) >= fb:
                near = bytes(cap_carry[:fb]); del cap_carry[:fb]
                if _D.degraded:
                    clean, voice = near, False
                else:
                    try:
                        clean, voice = aec.capture(near)
                    except Exception as e:  # pragma: no cover
                        _mark_degraded(f"capture: {e}")
                        clean, voice = near, False
                _record_frame(near, clean, far_bytes, voice)
                loop.call_soon_threadsafe(_push_send, clean)

        async def pump_reference():
            """Drain Hume audio_output WAV chunks -> mono @ TARGET_SR -> render_q."""
            first = True
            src_sr, src_ch, hdr = TARGET_SR, 1, 0
            rs_carry: dict = {}
            try:
                async for chunk in byte_stream:
                    if not chunk:
                        continue
                    if first:
                        src_sr, src_ch, hdr = _wav_meta(chunk)
                        pcm = chunk[hdr:]
                        first = False
                    else:
                        pcm = chunk[44:] if len(chunk) > 44 else chunk
                    if not pcm:
                        continue
                    mono = _to_target_mono(pcm, src_sr, src_ch, rs_carry)
                    if len(mono):
                        _D.last_render_at = time.monotonic()
                        # slice into frame-sized pieces for tidy queueing
                        for i in range(0, len(mono), FRAME_SAMPLES):
                            piece = mono[i:i + FRAME_SAMPLES]
                            try:
                                render_q.put_nowait(piece)
                            except queue.Full:
                                try:
                                    render_q.get_nowait()
                                    render_q.put_nowait(piece)
                                except queue.Empty:
                                    pass
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[AEC] reference pump stopped: {type(e).__name__}: {e}", flush=True)

        async def pump_send():
            """Drain cleaned mic frames -> Hume."""
            try:
                while True:
                    frame = await send_q.get()
                    await socket._send(frame)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[AEC] send pump stopped: {type(e).__name__}: {e}", flush=True)

        async def heartbeat():
            try:
                while True:
                    await asyncio.sleep(15)
                    v = echo_likelihood(1500) or {}
                    st = aec_status()
                    print(f"[AEC] heartbeat active={st['active']} degraded={st['degraded']} "
                          f"delay={st['stream_delay_ms']}ms frames={st['frames_seen']} "
                          f"recent_removed_db={v.get('removed_db')} ref_active={v.get('ref_active')}",
                          flush=True)
            except asyncio.CancelledError:
                raise

        stream = sd.RawStream(samplerate=TARGET_SR, dtype="int16",
                              channels=(1, 1), blocksize=FRAME_SAMPLES,
                              device=(in_dev, out_dev), callback=callback)
        _D.active = True
        _D.degraded = False
        _D.reason = ""
        _D.started_at = time.monotonic()
        tasks = [asyncio.create_task(pump_reference(), name="aec-ref"),
                 asyncio.create_task(pump_send(), name="aec-send"),
                 asyncio.create_task(heartbeat(), name="aec-hb")]
        try:
            with stream:
                print("[AEC] microphone connected (echo-cancelled). Say something!",
                      flush=True)
                await asyncio.gather(*tasks)
        finally:
            stop.set()
            for t in tasks:
                t.cancel()
            _D.active = False


# ── frame diagnostics ──────────────────────────────────────────────────
def _rms(b: bytes) -> float:
    if not b:
        return 0.0
    a = np.frombuffer(b, dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(a * a))) if len(a) else 0.0


def _energy_vad(clean_frame: bytes) -> bool:
    """Fallback near-field-voice flag when the APM's own VAD is unusable:
    the cleaned frame is well above the tracked residual noise floor. During
    pure (cancelled) echo the residual sits at the floor -> False; a real
    voice the AEC can't cancel lifts it -> True."""
    r = _rms(clean_frame)
    return r > max(280.0, 4.0 * _D.noise_rms)


def _record_frame(near: bytes, clean: bytes, far: bytes, voice: bool) -> None:
    m, c, r = _rms(near), _rms(clean), _rms(far)
    with _LOCK:
        _D.frames.append((time.monotonic(), m, c, r, voice))
        if r > 120:
            _D.total_ref_energy_frames += 1
        # track the residual noise floor from quiet, non-voice frames only
        if not voice and c < 3.0 * _D.noise_rms:
            _D.noise_rms += 0.02 * (c - _D.noise_rms)
            _D.noise_rms = float(np.clip(_D.noise_rms, 20.0, 4000.0))


def _mark_degraded(reason: str) -> None:
    if not _D.degraded:
        _D.degraded = True
        _D.reason = reason
        print(f"[AEC] APM error mid-session ({reason}) - passing mic through "
              f"UNPROCESSED for the rest of this session.", flush=True)
