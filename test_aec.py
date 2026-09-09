"""
Offline tests for eliana_aec (acoustic echo cancellation).

Covers the parts that DON'T need a live speaker+mic: WAV parsing/resampling,
the WebRTC AEC3 canceller on synthetic echo + double-talk, the
`echo_likelihood` acoustic classifier, and the executor secondary-guard
wiring. The real acoustic loop still needs a live speaker+mic test.

Run:  python test_aec.py
"""
import io
import math
import struct
import time
import wave

import numpy as np

import eliana_aec as aec

# The WebRTC canceller wheel (aec-audio-processing) only ships for Windows.
# Everything that doesn't touch the APM itself still runs elsewhere; the
# canceller section and the "wheel present" preflight check are skipped.
try:
    import aec_audio_processing  # noqa: F401
    HAVE_WHEEL = True
except ImportError:
    HAVE_WHEEL = False

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def wav_bytes(pcm_i16: np.ndarray, sr: int, ch: int) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm_i16.astype("<i2").tobytes())
    return b.getvalue()


def rms(a, x, y):
    seg = np.asarray(a[x:y], float)
    return float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0


# ── 1. WAV meta parsing ────────────────────────────────────────────────
print("=== _wav_meta / _to_target_mono ===")
w48 = wav_bytes(np.zeros(480, np.int16), 48000, 1)
sr, ch, hdr = aec._wav_meta(w48)
check("wav_meta 48k mono", (sr, ch) == (48000, 1) and hdr == 44)
w24s = wav_bytes(np.zeros(480, np.int16), 24000, 2)
sr, ch, hdr = aec._wav_meta(w24s)
check("wav_meta 24k stereo", (sr, ch) == (24000, 2))
sr, ch, hdr = aec._wav_meta(b"not a wav at all")
check("wav_meta non-wav -> documented default", (sr, ch, hdr) == (48000, 1, 0))

# ── 2. resample paths ──────────────────────────────────────────────────
tone48 = (8000 * np.sin(2 * np.pi * 400 * np.arange(4800) / 48000)).astype(np.int16)
out = aec._to_target_mono(tone48.tobytes(), 48000, 1, {})
check("resample 48k->48k passthrough len", len(out) == 4800)
check("resample 48k->48k values preserved", np.allclose(out, tone48, atol=1))

tone24 = (8000 * np.sin(2 * np.pi * 400 * np.arange(2400) / 24000)).astype(np.int16)
carry = {}
out = aec._to_target_mono(tone24.tobytes(), 24000, 1, carry)
check("resample 24k->48k ~2x length", abs(len(out) - 4800) <= 4, f"got {len(out)}")

st = np.zeros(960, np.int16)
st[0::2] = 1000
st[1::2] = 3000
out = aec._to_target_mono(st.tobytes(), 48000, 2, {})
check("stereo->mono downmix (avg of 1000,3000 = 2000)", len(out) == 480 and abs(out[0] - 2000) < 5)

# chunked 24k->48k stays continuous (no clicks at chunk seams)
carry = {}
full = np.concatenate([
    aec._to_target_mono(tone24[:1200].tobytes(), 24000, 1, carry),
    aec._to_target_mono(tone24[1200:].tobytes(), 24000, 1, carry),
])
d = np.abs(np.diff(full))
check("chunked resample: no seam discontinuity", float(d.max()) < 1500, f"max jump {d.max():.0f}")

# ── 3. the canceller: synthetic echo + double-talk ─────────────────────
print("\n=== _EchoCanceller (WebRTC AEC3) ===")


def canceller_section():
    SR = aec.TARGET_SR
    FS = aec.FRAME_SAMPLES
    ec = aec._EchoCanceller(stream_delay_ms=40)
    check("canceller frame_bytes matches TARGET_SR", ec.frame_bytes == FS * 2, f"{ec.frame_bytes} vs {FS*2}")

    rng = np.random.default_rng(0)
    N = SR * 3
    far = (9000 * np.sin(2 * np.pi * 280 * np.arange(N) / SR)
           + 3500 * np.sin(2 * np.pi * 770 * np.arange(N) / SR)).astype(np.float64)
    delay = 140
    echo = np.zeros(N)
    echo[delay:] = 0.5 * far[:-delay]
    near = np.zeros(N)
    near[int(SR * 1.2):int(SR * 2.2)] = 3600 * rng.standard_normal(int(SR * 1.0))
    mic = np.clip(echo + near + 20 * rng.standard_normal(N), -32768, 32767)

    out = []
    for s in range(0, N - FS, FS):
        ec.render(far[s:s + FS].astype("<i2").tobytes())
        o, _v = ec.capture(mic[s:s + FS].astype("<i2").tobytes())
        out.extend(struct.unpack("<%dh" % FS, o))
    out = np.array(out, float)
    a, b = int(SR * 0.6), int(SR * 1.1)         # echo-only, post-converge
    erle = 20 * math.log10((rms(mic, a, b) + 1e-9) / (rms(out, a, b) + 1e-9))
    c, d = int(SR * 1.4), int(SR * 2.1)          # double-talk
    keep = rms(out, c, d) / (rms(mic, c, d) + 1e-9)
    print(f"   ERLE echo-only = {erle:.1f} dB   double-talk near-speech keep = {keep:.2f}")
    check("echo strongly attenuated (ERLE >= 10 dB)", erle >= 10.0, f"{erle:.1f} dB")
    check("near speech during double-talk survives (keep >= 0.25)", keep >= 0.25, f"{keep:.2f}")
    check("echo-only residual well below mic", rms(out, a, b) < 0.6 * rms(mic, a, b))


if HAVE_WHEEL:
    canceller_section()
else:
    print("   [SKIP] aec-audio-processing wheel not installed (Windows-only) — canceller checks need it")

# ── 4. echo_likelihood classifier ─────────────────────────────────────
print("\n=== echo_likelihood classifier ===")
aec._D.frames.clear()
aec._D.active = True
now = time.monotonic()
# case A: reference loud, residual tiny, no APM voice  -> LIKELY_ECHO
for i in range(40):
    aec._D.frames.append((now - 0.4 + i * 0.01, 3000.0, 90.0, 4000.0, False))
vA = aec.echo_likelihood()
check("A: loud ref + tiny residual + no voice -> LIKELY_ECHO",
      vA["label"] == "LIKELY_ECHO" and vA["echo_score"] >= aec.ECHO_DROP_THRESHOLD, str(vA))

# case B: reference loud BUT APM VAD fires (genuine barge-in over Eliana) -> NEAR_FIELD
aec._D.frames.clear()
for i in range(40):
    aec._D.frames.append((now - 0.4 + i * 0.01, 3000.0, 1400.0, 4000.0, i % 2 == 0))
vB = aec.echo_likelihood()
check("B: ref active but APM hears a voice -> NEAR_FIELD, score 0",
      vB["label"] == "NEAR_FIELD" and vB["echo_score"] == 0.0, str(vB))

# case C: no reference playing, mic has energy -> NEAR_FIELD (real speech, not echo)
aec._D.frames.clear()
for i in range(40):
    aec._D.frames.append((now - 0.4 + i * 0.01, 2500.0, 2300.0, 30.0, False))
vC = aec.echo_likelihood()
check("C: no reference + residual energy -> NEAR_FIELD", vC["label"] == "NEAR_FIELD", str(vC))

# case D: AEC not running -> None (guard is a no-op)
aec._D.active = False
check("D: AEC inactive -> echo_likelihood() is None", aec.echo_likelihood() is None)
aec._D.frames.clear()

# ── 5. preflight / fallback ───────────────────────────────────────────
print("\n=== preflight ===")
import os
os.environ["ELIANA_AEC"] = "0"
import importlib
importlib.reload(aec)
check("ELIANA_AEC=0 -> preflight rejects", aec.AecMicrophoneInterface._preflight() == "ELIANA_AEC=0")
os.environ["ELIANA_AEC"] = "1"
importlib.reload(aec)
if HAVE_WHEEL:
    check("ELIANA_AEC=1 + wheel present -> preflight passes", aec.AecMicrophoneInterface._preflight() == "")
else:
    check("ELIANA_AEC=1 without the wheel -> preflight names the missing package",
          aec.AecMicrophoneInterface._preflight().startswith("aec-audio-processing not importable"))

# ── 6. executor secondary-guard wiring ────────────────────────────────
print("\n=== executor.note_hume_interruption secondary guard ===")
import executor
st = executor.ElianaState()
turn = executor.TurnContext("tell me about jupiter", source="voice")
turn.route = "CONVERSATIONAL"
turn.response_buffer = ["Jupiter is big. "]
st.turn_ledger.append(turn)
st.active_turn = turn

# force a LIKELY_ECHO verdict
executor._aec_echo_verdict = lambda: {"label": "LIKELY_ECHO", "echo_score": 0.95,
                                      "ref_active": True, "apm_voice": False, "removed_db": 22.0}
executor.note_hume_interruption(st)
check("LIKELY_ECHO high score -> interruption DROPPED (prev.interrupted stays False)",
      turn.interrupted is False and turn.status == "in_flight")

# a NEAR_FIELD verdict must NOT drop
turn2 = executor.TurnContext("keep going", source="voice")
turn2.route = "CONVERSATIONAL"
st.turn_ledger.append(turn2)
st.active_turn = turn2
executor._aec_echo_verdict = lambda: {"label": "NEAR_FIELD", "echo_score": 0.0,
                                      "ref_active": True, "apm_voice": True, "removed_db": 3.0}
executor.note_hume_interruption(st)
check("NEAR_FIELD -> interruption HONORED (prev.interrupted True)", turn2.interrupted is True)

# verdict None (AEC off) -> normal behaviour unchanged
turn3 = executor.TurnContext("and more", source="voice")
turn3.route = "CONVERSATIONAL"
st.turn_ledger.append(turn3)
st.active_turn = turn3
executor._aec_echo_verdict = lambda: None
executor.note_hume_interruption(st)
check("verdict None -> interruption HONORED (unchanged flow)", turn3.interrupted is True)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
import sys
sys.exit(1 if fails else 0)
