"""
eliana_ui.py — the Eliana V-Model web interface (backend).

A read-only *view* layer over the SAME production Eliana engine the CLI and
Hume voice path use:

    browser  ──HTTP/SSE/WS──▶  eliana_ui (Starlette)  ──▶  executor.process_user_turn(...)
                                       │                         (the ONE production path)
                                       ├─ GET  /                 the SPA (ui/)
                                       ├─ GET  /api/state        full ElianaUIState snapshot
                                       ├─ GET  /api/turns        canonical transcript
                                       ├─ GET  /api/turn/{id}/inspect   STATE/CONTEXT/PROMPT/EVALUATOR/RUNTIME
                                       ├─ POST /api/chat          SSE token stream for one turn
                                       └─ WS   /ws                live phase / affect / evaluator pushes

Hard rules honoured here:
  * NO extra LLM call. The UI never calls a model. It reads `eliana_affect`,
    `eliana_memory`, `eliana_history`, `eliana_trace`, and the provider-boundary
    recorder. Prompts/evaluator payloads are the RECORDER's exact captures,
    never reconstructed.
  * The critical path is unchanged: `/api/chat` iterates
    `executor.process_user_turn` and forwards deltas as they arrive. WS phase
    events and the evaluator are strictly off to the side — generation never
    waits on them.
  * ONE session: text and voice turns share the single `executor.Session` +
    `executor.ElianaState` this module holds, so canonical history / affect /
    memory / relationship / self-model / pending threads / evaluator state are
    one continuous thing.
  * Resilience: a frontend disconnect, a WS failure, an evaluator failure, or
    this whole module failing to import never touches the CLI / voice paths.

Run:  python executor.py --ui        (or: python -m eliana_ui)
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parent
UI_DIR = REPO / "ui"

import executor
import eliana_affect
import eliana_memory as memory
import eliana_history
import eliana_conversational as ec
import eliana_trace as trace

# Provider-boundary recorder — the ONLY source of exact prompt / evaluator
# captures. Enabling it here is the whole point of an inspection UI; it is
# pass-through + secret-scrubbed and adds only list appends.
from _eliana_lab_recorder import RECORDER, install as _recorder_install, scrub

UI_HOST = "127.0.0.1"
UI_PORT = 8770

_DIMS = eliana_affect.DIMENSIONS
_RELATIONSHIP_DIMS = ["social_warmth", "social_closeness", "trust_safety",
                      "respect_regard", "conflict"]
_SENSITIVITIES = eliana_affect.SENSITIVITY_KEYS

# keep the recorder's buffers from growing without bound over a long session
_RECORDER_CAP = 6000


# ═════════════════════════════════════════════════════════════════════════
# WS hub — fan-out of small live events + full-state snapshots
# ═════════════════════════════════════════════════════════════════════════
class _Hub:
    def __init__(self):
        self._conns: set = set()

    def add(self, ws):
        self._conns.add(ws)

    def discard(self, ws):
        self._conns.discard(ws)

    @property
    def n(self) -> int:
        return len(self._conns)

    async def broadcast(self, kind: str, payload: dict | None = None):
        if not self._conns:
            return
        msg = json.dumps({"kind": kind, "t": time.time(), "payload": payload or {}})
        dead = []
        for ws in list(self._conns):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._conns.discard(ws)


HUB = _Hub()


# ═════════════════════════════════════════════════════════════════════════
# per-turn capture windows — associates a canonical turn with the recorder
# seq range + trace + modality, so the inspector shows the REAL request that
# produced that historical response. Bounded ring.
# ═════════════════════════════════════════════════════════════════════════
class _TurnWindow:
    __slots__ = ("turn_id", "request_id", "user_id", "assistant_id", "route",
                 "source", "seq_lo", "seq_hi", "user_text", "response",
                 "trace_summary", "ts", "status")

    def __init__(self, tc: "executor.TurnContext", seq_lo: int):
        self.turn_id = tc.trace.turn_id if tc.trace else tc.request_id
        self.request_id = tc.request_id
        self.user_id = None
        self.assistant_id = None
        self.route = None
        self.source = tc.source
        self.seq_lo = seq_lo
        self.seq_hi = seq_lo
        self.user_text = tc.raw_text
        self.response = ""
        self.trace_summary = None
        self.ts = time.time()
        self.status = "in_flight"

    def close(self, tc: "executor.TurnContext", seq_hi: int):
        self.seq_hi = seq_hi
        self.user_id = tc.canonical_user_id
        self.assistant_id = tc.canonical_assistant_id
        self.route = tc.route
        self.response = tc.response or self.response
        self.status = tc.status
        try:
            self.trace_summary = tc.trace.summary() if tc.trace else None
        except Exception:
            self.trace_summary = None


_WINDOWS: "list[_TurnWindow]" = []
_WINDOWS_MAX = 200
# request_id -> "text" | "voice"  (modality is a UI concern; canonical history
# is unchanged — we map it back by request_id)
_TURN_SOURCE: dict = {}


def _remember_window(w: _TurnWindow):
    _WINDOWS.append(w)
    if len(_WINDOWS) > _WINDOWS_MAX:
        del _WINDOWS[:-_WINDOWS_MAX]


def _reset_ui_transient() -> None:
    """Drop the UI's per-session working state (inspector windows, modality
    map, live-phase flags). Voice PREFERENCES (mic/tts/engine) survive — those
    are the user's, not the session's. Called on New Session / Clear Session /
    Clear All."""
    _WINDOWS.clear()
    _TURN_SOURCE.clear()
    _CLM_WINDOWS.clear()
    _LIVE.update({
        "phase": "idle", "source": None, "route": None, "streaming": False,
        "interrupted": False, "partial_transcript": "", "last_turn_id": None,
        "last_error": None,
    })


def _window_for(turn_id_or_reqid: str) -> Optional[_TurnWindow]:
    for w in reversed(_WINDOWS):
        if turn_id_or_reqid in (w.turn_id, w.request_id, w.assistant_id, w.user_id):
            return w
    return None


def _window_for_canonical(turn: "eliana_history.CanonicalTurn") -> Optional[_TurnWindow]:
    for w in reversed(_WINDOWS):
        if w.assistant_id and w.assistant_id == turn.id:
            return w
        if turn.request_ids and w.request_id in turn.request_ids:
            return w
    return None


# ═════════════════════════════════════════════════════════════════════════
# recorder matching helpers (small, local — no coupling to the eliana_lab harness)
# ═════════════════════════════════════════════════════════════════════════
_GEN_KIND = {"CONVERSATIONAL": "conversational_generation",
             "GREETING": "conversational_generation",
             "THINKING": "thinking_generation", "TASK": "task_generation"}


def _calls_in(lo, hi):
    return [c for c in RECORDER.calls if lo < c["seq"] <= hi]


def _events_in(lo, hi):
    return [e for e in RECORDER.events if lo < e["seq"] <= hi]


def _find_generation_call(route, lo, hi):
    want = _GEN_KIND.get(route)
    win = _calls_in(lo, hi)
    for c in win:
        if want and c.get("kind") == want:
            return c
    for c in win:
        if c.get("kind") in ("conversational_generation", "thinking_generation", "task_generation"):
            return c
    return None


def _find_evaluator_event(user_text):
    for e in reversed(RECORDER.events):
        if e["event"] in ("run_evaluator", "run_thinking_evaluator", "run_task_evaluator"):
            if str(e.get("user_input") or "").strip() == str(user_text).strip():
                return e
    return None


def _eval_provider_call(ev):
    lo, hi = ev.get("provider_call_seq_range") or [0, ev["seq"]]
    cands = [c for c in RECORDER.calls if lo < c["seq"] <= hi and c.get("kind") == "evaluator"]
    if cands:
        return cands[0]
    cands = [c for c in RECORDER.calls if c.get("kind") == "evaluator" and c["seq"] < ev["seq"]]
    return cands[-1] if cands else None


def _find_affect_commit(turn_ids):
    ids = {i for i in turn_ids if i}
    if not ids:
        return None
    for e in reversed(RECORDER.events):
        if e["event"] == "commit_from_evaluation" and (set(e.get("source_turn_ids") or []) & ids):
            return e
    return None


def _find_build_context(user_text, route):
    hit = None
    for e in RECORDER.events:
        if e["event"] != "build_context":
            continue
        if str(e.get("current_message") or "").strip() != str(user_text).strip():
            continue
        if e.get("mode") == route or (route in ("CONVERSATIONAL", "GREETING")
                                      and e.get("mode") in ("CONVERSATIONAL", "GREETING")):
            hit = e
        elif hit is None:
            hit = e
    return hit


def _find_commit_evaluation(next_turn_feedback):
    for e in reversed(RECORDER.events):
        if e["event"] == "_commit_evaluation" and e.get("next_turn_feedback") == next_turn_feedback:
            return e
    return None


def _trim_recorder():
    for buf in (RECORDER.calls, RECORDER.events):
        if len(buf) > _RECORDER_CAP:
            del buf[:len(buf) - _RECORDER_CAP]


# ═════════════════════════════════════════════════════════════════════════
# ElianaUIState — aggregated read-only view of real production state
# ═════════════════════════════════════════════════════════════════════════
_STATE_REF: "dict" = {"session": None}       # {"session": executor.Session, "eliana": executor.ElianaState}
_LIVE = {
    "phase": "idle",            # idle | listening | routing | generating | thinking | speaking
    "source": None,             # "text" | "voice"
    "route": None,              # CONVERSATIONAL | THINKING | TASK | TASK_FAST | GREETING
    "streaming": False,
    "interrupted": False,
    "partial_transcript": "",   # voice: interim STT text near the input (never canonical)
    "last_turn_id": None,
    "last_error": None,
    # voice-mode UI switches — the browser client is authoritative for these and
    # for the SPEAKING->listening/idle transition (only it knows when TTS audio
    # actually finished). Never gate generation.
    "voice_mic_on": False,
    "voice_tts_on": True,
    # which voice engine the browser currently has active:
    #   None                 — no mic session
    #   "hume_evi_browser"    — real Hume EVI (mic->Hume->mounted CLM->Terra->Hume voice)
    #   "browser_webspeech"   — browser SpeechRecognition for STT (used with the
    #                           ElevenLabs and Off providers)
    "voice_engine": None,
    # the user-chosen VOICE OUTPUT provider (persisted in the browser's
    # localStorage; the server just mirrors what the browser POSTs):
    #   "hume"       — Hume EVI owns input + output
    #   "elevenlabs" — browser STT in, ElevenLabs (Mia) out
    #   "off"        — no spoken output (text + optional browser STT still work)
    "voice_provider": "off",
    # §12 — the TurnContext of the voice /api/chat turn currently generating, so a
    # real browser barge-in (POST /api/voice/interrupt) can drop it before its
    # detachable pump commits a stale full assistant turn.
    "_active_voice_turn": None,
}

_STATUS_LABEL = {
    "idle": "READY", "listening": "LISTENING", "routing": "ROUTING",
    "generating": "RESPONDING", "thinking": "THINKING", "speaking": "SPEAKING",
}


def _emotions_view(emo: dict) -> dict:
    items = sorted((emo or {}).items(), key=lambda kv: kv[1], reverse=True)
    return {
        "primary": (items[0][0] if items else None),
        "primary_intensity": (round(items[0][1], 3) if items else 0.0),
        "secondary": [{"name": k, "intensity": round(v, 3)} for k, v in items[1:4]],
        "all": {k: round(v, 3) for k, v in items},
    }


def _entity_affect_view(ent: dict) -> dict:
    dims = ent.get("dimensions") or {}
    return {
        "dimensions": {k: round(float(dims.get(k, eliana_affect.DIM_BASELINE[k])), 3) for k in _DIMS},
        "emotions": _emotions_view(ent.get("emotions") or {}),
        "turn_version": ent.get("turn_version", -1),
        "updated_at": ent.get("updated_at"),
    }


def _avatar_state_from(affect: dict, phase: str) -> dict:
    """The renderer-agnostic avatar target. The frontend AvatarController is the
    ONLY consumer; it smooths + interpolates + drives whichever renderer is
    active. Traditional emotion -> expression category; 17D -> dynamics."""
    e = affect.get("eliana") or {}
    dims = e.get("dimensions") or {}
    emo = e.get("emotions") or {}
    top = sorted(emo.items(), key=lambda kv: kv[1], reverse=True)

    def d(k):
        return float(dims.get(k, eliana_affect.DIM_BASELINE[k]))

    expression = top[0][0] if top and top[0][1] >= 0.18 else "neutral"
    intensity = round(top[0][1], 3) if top else 0.0
    return {
        "phase": phase if phase in ("idle", "listening", "thinking", "speaking") else "idle",
        "expression": expression,
        "expression_intensity": intensity,
        "secondary_expressions": [{"name": k, "intensity": round(v, 3)}
                                  for k, v in top[1:3] if v >= 0.12],
        "dynamics": {
            # movement speed / animation energy
            "energy": round(d("arousal"), 3),
            # softness / openness of expression
            "warmth": round(d("social_warmth"), 3),
            # posture confidence
            "confidence": round((d("dominance") + d("self_assurance")) / 2, 3),
            # guarded tension
            "tension": round(max(d("conflict"), emo.get("irritation", 0.0), emo.get("anger", 0.0)), 3),
            # asymmetric motion / smile tendency
            "playfulness": round(d("playfulness"), 3),
            # softer / less assertive posture
            "vulnerability": round(d("vulnerability"), 3),
            # engagement pulls gaze toward the user
            "engagement": round(d("engagement"), 3),
            "valence": round(d("valence"), 3),
        },
        # updated purely client-side while Eliana speaks; a real viseme/analyser
        # feed replaces it without touching this contract.
        "audio_level": 0.0,
    }


def _evaluator_view(el_state: "executor.ElianaState") -> dict:
    pp = el_state.pending_post_turn
    if pp is not None and not pp.done():
        status = "running"
    else:
        status = "idle"
    last = None
    ev = ec._last_evaluation
    if ev:
        e = ev.get("evaluation", {}) or {}
        last = {
            "scores": {k: round(float(v), 3) for k, v in (e.get("scores") or {}).items()},
            "next_turn_feedback": e.get("next_turn_feedback") or "",
            "failure_diagnosis": e.get("failure_diagnosis"),
            "committed_turn_version": ec._last_eval_version,
        }
        if status == "idle":
            status = "completed"
    if _LIVE.get("last_error") == "evaluator":
        status = "failed"
    return {"status": status, "last": last}


def _context_counts() -> dict:
    # 2B.8: counts + light display content only — NEVER parse embeddings here
    # (this runs synchronously on the event loop; see eliana_memory's
    # `_read_jsonl_light` for why the full loaders were a major identified
    # cause of multi-second event-loop stalls on the ElevenLabs path).
    def _n(fn):
        try:
            return len(fn())
        except Exception:
            return 0
    threads = []
    try:
        threads = [{"topic": t.get("topic"), "status": t.get("status"),
                    "importance": round(float(t.get("importance", 0) or 0), 2)}
                   for t in memory.load_pending_threads_light()
                   if (t.get("status") or "active") in ("active", "waiting")][:8]
    except Exception:
        pass
    narrative = ""
    try:
        narrative = memory.load_narrative()
    except Exception:
        pass
    return {
        "memories": _n(memory.load_memories_light),
        "user_model": _n(memory.load_user_model_light),
        "relationship_entries": _n(memory.load_relationship_light),
        "self_model_entries": _n(memory.load_self_model_light),
        "open_threads": threads,
        "narrative": narrative,
    }


def _relationship_view(affect: dict) -> dict:
    """The MOMENTARY read — five of Eliana's affect dimensions (the "social"
    group). These decay back toward neutral within a few turns; they are how
    she FEELS toward this person right now, NOT what the relationship has
    earned. The earned score is _relationship_ledger_view()."""
    dims = (affect.get("eliana") or {}).get("dimensions") or {}
    entries = []
    try:
        for e in memory.load_relationship_light()[-8:]:
            entries.append({"text": e.get("text", ""), "kind": e.get("kind"),
                            "confidence": round(float(e.get("confidence", 0) or 0), 2),
                            "stability": e.get("stability")})
    except Exception:
        pass
    return {
        "label": "how she feels toward them right now (momentary — decays)",
        "dimensions": {k: round(float(dims.get(k, eliana_affect.DIM_BASELINE[k])), 3)
                       for k in _RELATIONSHIP_DIMS},
        "entries": entries,
    }


def _relationship_ledger_view() -> dict:
    """The EARNED score — the 10-dimension relationship ledger. Slow, does not
    decay, only moves on real sustained evidence (negatives per-turn, positives
    via the 10-turn digest). This is the story's `Relationship` number."""
    try:
        import eliana_relationship as _rel
        st = memory.load_relationship_dims_light() or {}
        dims = st.get("dimensions") or {}
        out = {
            "label": "what the relationship has earned over time (slow — no decay)",
            "headline": round(float(st.get("headline", _rel._BASELINE)), 3),
            "baseline": _rel._BASELINE,
            "turn_version": st.get("turn_version", -1),
            "dimensions": {k: round(float(dims.get(k, _rel.DIM_BASELINE[k])), 3)
                           for k in _rel.DIMENSIONS},
            "groups": [{"name": g, "keys": ks} for g, ks in _rel.DIM_GROUPS],
        }
        try:
            out["recent_changes"] = memory.load_relationship_dims_history(limit=6)
        except Exception:
            out["recent_changes"] = []
        return out
    except Exception as e:
        return {"label": "relationship ledger unavailable", "error": str(e),
                "headline": None, "dimensions": {}, "groups": []}


def _runtime_view() -> dict:
    latency = None
    tr = trace.active_or_last()
    if tr is not None:
        try:
            s = tr.summary()
            latency = {
                "route": s.get("route"),
                "source": s.get("source"),
                "first_sse_token_ms": (s.get("stages_ms") or {}).get("request_received->first_sse_token"),
                "final_llm_ttft_ms": (s.get("stages_ms") or {}).get("final_llm_ttft"),
                "pre_generation_total_ms": (s.get("stages_ms") or {}).get("pre_generation_total"),
                "total_response_generation_ms": (s.get("stages_ms") or {}).get("total_response_generation"),
                "generative_llm_calls_before_first_token": s.get("generative_llm_calls_before_first_token"),
                "classifier_llm_calls": s.get("classifier_llm_calls"),
                "evaluator_status": s.get("evaluator_status"),
                "evaluator_offpath": s.get("evaluator_offpath"),
            }
        except Exception:
            pass
    voice = {"selected_provider": _LIVE.get("voice_provider", "off"),
             "engine": _LIVE.get("voice_engine"),
             "mic_on": _LIVE.get("voice_mic_on"), "tts_on": _LIVE.get("voice_tts_on")}
    try:
        import eliana_voice
        voice["clm"] = eliana_voice.clm_stats()
        voice["current_facet"] = eliana_voice.get_current_voice()
    except Exception:
        pass
    try:
        import eliana_tts
        voice["elevenlabs"] = eliana_tts.status()
    except Exception:
        pass
    # The model the LAST conversational turn actually ran on (voice/text split +
    # Eden resolve per-turn — conversational_model() is only the voice default).
    active_model = getattr(executor, "_LAST_CONVERSATIONAL_MODEL", None) or ec.conversational_model()
    return {
        "latency": latency,
        "source_modality": _LIVE["source"],
        "interrupted": _LIVE["interrupted"],
        "voice": voice,
        "conversational_model": ec.conversational_model(),  # the VOICE / global default
        "active_model": active_model,                       # what the last turn used
        "text_model": ec.text_model(),                      # None when the split is off
        "evaluator_model": ec.evaluator_model(),
        "eden_model": ec.eden_model(),
        "ws_clients": HUB.n,
    }


def _hume_clm_diag() -> dict:
    """Whether Hume's servers are actually reaching our in-process CLM. If the
    browser Hume socket is connected and sending user_message but this counter
    never moves, the dashboard config's Custom-LM URL / public tunnel is the
    problem — not the browser pipeline. No secrets."""
    try:
        import eliana_voice
        s = eliana_voice.clm_stats()
        return {
            "clm_requests_seen": int(s.get("seq", 0) or 0),
            "clm_requests_active": int(s.get("active", 0) or 0),
            "last_clm_completed_at": s.get("last_completed"),
            "clm_mount": "/hume/chat/completions (this process, shared session)",
        }
    except Exception:
        return {"clm_requests_seen": None}


def _voice_backend_status() -> dict:
    """Ground truth about voice engines and the selected OUTPUT provider.

    `active` reflects what the browser client is CURRENTLY running
    (`_LIVE["voice_engine"]`): "hume_evi_browser" once a real Hume EVI session is
    open, "browser_webspeech" for the browser SpeechRecognition path, or null.
    `selected_provider` is the user's Hume|ElevenLabs|Off choice. The CLI Hume
    path (`python executor.py --voice`) is separate and untouched."""
    have_key = bool(os.getenv("HUME_API_KEY"))
    have_secret = bool(os.getenv("HUME_SECRET_KEY"))
    have_config = bool(os.getenv("HUME_CONFIG_ID"))
    engine = _LIVE.get("voice_engine")
    # the real Hume EVI browser path needs: an access token (api+secret keys),
    # an EVI config id, and the in-process CLM mount (always present when the
    # UI app built — see build_ui_app). Hume ALSO needs its config's CLM URL to
    # point at a public tunnel to /hume/chat/completions; that is an operator
    # step, so we report capability, not reachability.
    hume_available = have_key and have_secret and have_config
    try:
        import eliana_tts
        eleven = eliana_tts.status()
    except Exception as e:  # pragma: no cover
        eleven = {"provider": "elevenlabs", "configured": False,
                  "reason": f"eliana_tts unavailable: {type(e).__name__}: {e}"}
    selected = _LIVE.get("voice_provider", "off")
    return {
        "active": engine,
        "selected_provider": selected,
        "active_label": {
            "hume_evi_browser": "Hume EVI (browser) — real STT / VAD / prosody / wardrobe voice; "
                                "turns run through the in-process CLM on the shared Eliana session.",
            "browser_webspeech": "Browser SpeechRecognition for STT (used with the ElevenLabs and Off providers).",
        }.get(engine, "idle — no voice session"),
        "preferred": "hume" if hume_available else ("elevenlabs" if eleven.get("configured") else "off"),
        "providers": {
            "hume": {"available": hume_available},
            "elevenlabs": {"available": bool(eleven.get("configured"))},
            "off": {"available": True},
        },
        "hume": {
            "available": hume_available,
            "configured": have_key and have_secret,
            "have_api_key": have_key, "have_secret_key": have_secret,
            "have_config_id": have_config,
            "token_endpoint_available": have_key and have_secret,
            "browser_client_wired": True,
            "clm_mount": "/hume/chat/completions (in this process, shared Session + ElianaState)",
            "clm_diagnostics": _hume_clm_diag(),
            "reason": ("Hume EVI browser voice is wired: token via POST /api/voice/hume/token, "
                       "browser client ui/hume-voice.js, CLM mounted in-process. Hume's config "
                       "CLM URL must still point at a public tunnel to /hume/chat/completions."
                       if hume_available else
                       "HUME_API_KEY / HUME_SECRET_KEY / HUME_CONFIG_ID not all set."),
        },
        "elevenlabs": eleven,
        "cli_hume_voice_path": "unaffected — python executor.py --voice still uses the real "
                               "Hume EVI + CLM adapter (eliana_voice.py) with its own entrypoint.",
    }


def _prosody_view() -> Optional[dict]:
    """Voice evidence — only surface it when a recent turn actually carried
    prosody. Never presented as emotional ground truth."""
    w = _WINDOWS[-1] if _WINDOWS else None
    if w is None:
        return None
    bc = _find_build_context(w.user_text, w.route or "CONVERSATIONAL")
    pros = (bc or {}).get("prosody") if bc else None
    if not pros or not isinstance(pros, dict):
        return None
    top = sorted(pros.items(), key=lambda kv: kv[1], reverse=True)[:6]
    return {
        "turn_id": w.turn_id,
        "scores": {k: round(float(v), 3) for k, v in top},
        "note": "Vocal tone evidence only — weak, secondary, NOT Eliana's emotional ground truth.",
    }


def _conversation_view(el_state: "executor.ElianaState", limit: int = 60) -> list:
    out = []
    for t in el_state.history.recent(limit, exclude_pending_user=False):
        if t.role not in ("user", "assistant"):
            continue
        src = None
        for rid in (t.request_ids or []):
            if rid in _TURN_SOURCE:
                src = _TURN_SOURCE[rid]
                break
        out.append({
            "id": t.id,
            "role": t.role,
            "text": t.visible_text,
            "mode": t.mode,
            "status": t.status,
            "interrupted": (t.role == "assistant" and t.status == "interrupted"),
            "source": src,
            "ts": t.ts,
            "inspectable": (t.role == "assistant" and _window_for_canonical(t) is not None),
        })
    return out


def _mem_counts() -> dict:
    try:
        import eliana_memory
        return eliana_memory.store_counts()
    except Exception:
        return {}


def _capsule_preview() -> "dict | None":
    try:
        import eliana_memory
        cap = eliana_memory.latest_session_capsule()
        if not cap:
            return None
        return {k: cap.get(k) for k in
                ("session_id", "ended_at", "what_we_were_doing", "what_changed",
                 "where_it_ended", "likely_next")}
    except Exception:
        return None


def build_ui_state(*, include_conversation: bool = True) -> dict:
    st = _STATE_REF.get("eliana")
    if st is None:
        return {"error": "no session"}
    affect = eliana_affect.snapshot()
    sens_committed = affect.get("sensitivities") or dict(eliana_affect.DEFAULT_SENSITIVITIES)

    eden = dict(getattr(st, "eden", None) or {"active": False, "started_at": None})
    eden["exists"] = bool(eden.get("started_at"))
    # Eden beat / objective (item 4) — merge the live {turns_used,status} with
    # the ui_* copy from ui/eden_mode/beats.toml for the objective panel.
    _bs = eden.get("beat")
    if isinstance(_bs, dict) and _bs.get("id"):
        try:
            _bd = executor._eden_beat_def(_bs["id"]) or {}
        except Exception:
            _bd = {}
        eden["beat"] = {
            "id": _bs["id"],
            "title": _bd.get("title", ""),
            "player_objective": _bd.get("player_objective", ""),
            "turns_used": int(_bs.get("turns_used", 0) or 0),
            "turn_budget": int(_bd.get("turn_budget", 12) or 12),
            "status": _bs.get("status", "open"),
            "resolution": (_bd.get("ui_success") if _bs.get("status") == "met"
                           else _bd.get("ui_failure") if _bs.get("status") == "failed" else ""),
        }
    else:
        eden["beat"] = None

    ui = {
        "kind": "ElianaUIState",
        "generated_at": time.time(),
        "session": {
            "id": getattr(st, "session_id", None),
            "started_at": getattr(st, "session_started_at", None),
            "greeting_emitted": bool(getattr(st, "greeting_emitted", False)),
            "canonical_turns": len(st.history.turns),
            "task_lock": dict(st.task_state),
            "turn_version": st.turn_version,
            "store_counts": _mem_counts(),
            "previous_capsule": _capsule_preview(),
        },
        "interaction": {
            "phase": _LIVE["phase"],
            "status_label": _STATUS_LABEL.get(_LIVE["phase"], _LIVE["phase"].upper()),
            "source": _LIVE["source"],
            "current_route": _LIVE["route"],
            "streaming": _LIVE["streaming"],
            "interrupted": _LIVE["interrupted"],
            "partial_transcript": _LIVE["partial_transcript"],
            "last_turn_id": _LIVE["last_turn_id"],
            "voice_mic_on": _LIVE["voice_mic_on"],
            "voice_tts_on": _LIVE["voice_tts_on"],
            "voice_provider": _LIVE["voice_provider"],
            "voice_engine": _LIVE["voice_engine"],
        },
        "eden": eden,
        "cognition": {
            "mode": ("EDEN" if eden.get("active") else (_LIVE["route"] or "CONVERSATIONAL")),
            "sensitivities": {k: round(float(sens_committed.get(k, eliana_affect.DEFAULT_SENSITIVITIES[k])), 3)
                              for k in _SENSITIVITIES},
            "sensitivities_static_baseline": dict(eliana_affect.DEFAULT_SENSITIVITIES),
            "affect_turn_version": affect.get("turn_version", -1),
        },
        "affect": {"eliana": _entity_affect_view(affect.get("eliana") or {})},
        "user_detection": {
            "label": "Eliana's estimate",
            **_entity_affect_view(affect.get("user") or {}),
        },
        "relationship": _relationship_view(affect),
        "relationship_ledger": _relationship_ledger_view(),
        "context": _context_counts(),
        "evaluation": _evaluator_view(st),
        "voice_evidence": _prosody_view(),
        "avatar_state": _avatar_state_from(affect, _LIVE["phase"]),
        "runtime": _runtime_view(),
    }
    if include_conversation:
        ui["conversation"] = _conversation_view(st)
    return ui


# ═════════════════════════════════════════════════════════════════════════
# historical turn inspector — STATE / CONTEXT / PROMPT / EVALUATOR / RUNTIME
# All data is the recorder's exact capture; nothing is reconstructed.
# ═════════════════════════════════════════════════════════════════════════
def inspect_turn(turn_ref: str) -> dict:
    st = _STATE_REF.get("eliana")
    w = _window_for(turn_ref)
    canonical = None
    if st is not None:
        canonical = st.history.find(turn_ref)
        if canonical is not None and w is None:
            w = _window_for_canonical(canonical)
    if w is None:
        return {"error": f"no capture window for turn {turn_ref!r}"}

    route = w.route or "CONVERSATIONAL"
    bc = _find_build_context(w.user_text, route)
    gcall = _find_generation_call(route, w.seq_lo, w.seq_hi + 400)
    ev = _find_evaluator_event(w.user_text)
    pcall = _eval_provider_call(ev) if ev else None
    affc = _find_affect_commit([w.user_id, w.assistant_id])
    parsed = (ev or {}).get("parsed_result") if ev else None
    ntf = ((parsed or {}).get("evaluation", {}) or {}).get("next_turn_feedback")
    commit_ev = _find_commit_evaluation(ntf) if ntf is not None else None

    # ── STATE (at generation time) ──
    gen_affect = (bc or {}).get("affect_snapshot")
    gen_sens = (bc or {}).get("sensitivities")
    state_tab = {
        "generation_time": True,
        "mode": w.route,
        "user_affect_at_generation": (gen_affect or {}).get("user"),
        "eliana_affect_at_generation": (gen_affect or {}).get("eliana"),
        "sensitivities_at_generation": gen_sens,
        "relationship_at_generation": {
            k: ((gen_affect or {}).get("eliana", {}) or {}).get("dimensions", {}).get(k)
            for k in _RELATIONSHIP_DIMS
        } if gen_affect else None,
        "note": "This is the committed affect/sensitivity snapshot that fed the prompt "
                "for THIS turn — captured at build_context time, not reconstructed.",
    }

    # ── CONTEXT ──
    r = (bc or {}).get("retrieved") or {}
    context_tab = {
        "canonical_history_used": (bc or {}).get("history_pairs"),
        "canonical_turns_used": (bc or {}).get("history_turns"),
        "retrieved_memories": r.get("memories") or [],
        "user_model": r.get("user_model") or [],
        "relationship_memory": r.get("relationship") or [],
        "self_model": r.get("self_model") or [],
        "pending_threads": r.get("pending_threads") or [],
        "narrative": r.get("narrative") or "",
        "previous_evaluator_feedback": (bc or {}).get("evaluator_feedback")
        or r.get("last_feedback") or "",
        "conversation_state": (bc or {}).get("conversation_state"),
        "memory_section_text": (bc or {}).get("memory_section"),
        "prosody": (bc or {}).get("prosody"),
    }

    # ── PROMPT (exact captured provider request) ──
    if gcall is None:
        prompt_tab = {"note": "no generation LLM call captured for this turn "
                              "(deterministic fast path, greeting bootstrap, or a "
                              "renderer-only turn)"}
    else:
        rb = gcall.get("request_body") or {}
        sys_prompt = rb.get("system")
        messages = rb.get("messages")
        if sys_prompt is None and messages:
            sys_prompt = next((m.get("content") for m in messages
                               if isinstance(m, dict) and m.get("role") == "system"), None)
        prompt_tab = {
            "provider": gcall.get("provider"),
            "model": rb.get("model"),
            "sdk_method": gcall.get("sdk_method"),
            "kind": gcall.get("kind"),
            "system_prompt": sys_prompt,
            "messages": messages,
            "parameters": {k: v for k, v in rb.items()
                           if k not in ("system", "messages")},
            "raw_request_json": rb,
            "raw_return": gcall.get("raw_return"),
        }

    # ── EVALUATOR ──
    if ev is None:
        evaluator_tab = {"status": "not_run_or_pending",
                         "note": "the off-path evaluator has not completed for this "
                                 "turn yet, or this turn type runs none. Re-open the "
                                 "inspector once it finishes."}
    else:
        eprb = (pcall or {}).get("request_body")
        esys = (eprb or {}).get("system")
        emsgs = (eprb or {}).get("messages")
        evaluator_tab = {
            "status": "completed" if not ev.get("looks_empty") else "returned_empty",
            "wrapper": ev.get("event"),
            "completed_at": ev.get("t"),
            "provider": (pcall or {}).get("provider"),
            "model": (eprb or {}).get("model"),
            "exact_request": {"system": esys, "messages": emsgs,
                              "parameters": {k: v for k, v in (eprb or {}).items()
                                             if k not in ("system", "messages")}},
            "raw_return": (pcall or {}).get("raw_return"),
            "raw_return_text": (pcall or {}).get("response_text"),
            "parsed_result": parsed,
            "next_turn_feedback": ntf,
            "failure_diagnosis": ((parsed or {}).get("evaluation", {}) or {}).get("failure_diagnosis"),
            "proposed_affect_update": {
                "user_affect": (parsed or {}).get("user_affect"),
                "eliana_affect_update": (parsed or {}).get("eliana_affect_update"),
                "sensitivity_adjustments": (parsed or {}).get("sensitivity_adjustments"),
            } if parsed else None,
            "affect_commit": {
                "committed": (affc or {}).get("committed"),
                "proposed": (affc or {}).get("proposed"),
                "note": "committed.applied == false with reason 'stale' means a newer "
                        "turn's evaluator already updated the affect state and this "
                        "one was rejected by the turn_version guard.",
            } if affc else None,
            "evaluation_committed_as_last": (commit_ev or {}).get("applied") if commit_ev else None,
        }

    # ── RUNTIME ──
    runtime_tab = w.trace_summary or {"note": "no trace summary captured"}

    return {
        "turn_id": w.turn_id,
        "request_id": w.request_id,
        "canonical_user_id": w.user_id,
        "canonical_assistant_id": w.assistant_id,
        "route": w.route,
        "source": _TURN_SOURCE.get(w.request_id, w.source),
        "user_text": w.user_text,
        "response": (canonical.visible_text if canonical is not None else w.response),
        "status": w.status,
        "tabs": {
            "STATE": state_tab,
            "CONTEXT": context_tab,
            "PROMPT": prompt_tab,
            "EVALUATOR": evaluator_tab,
            "RUNTIME": runtime_tab,
        },
    }


# ═════════════════════════════════════════════════════════════════════════
# background poller — pushes affect / evaluator changes to the WS clients
# without any polling from the frontend and WITHOUT ever blocking a turn.
# ═════════════════════════════════════════════════════════════════════════
async def _state_poller():
    last_sig = None
    while True:
        try:
            await asyncio.sleep(0.7)
            _trim_recorder()
            if HUB.n == 0:
                continue
            affect = eliana_affect.snapshot()
            st = _STATE_REF.get("eliana")
            pp = st.pending_post_turn if st else None
            sig = (
                affect.get("turn_version"),
                json.dumps(affect.get("eliana", {}).get("emotions", {}), sort_keys=True),
                json.dumps(affect.get("user", {}).get("emotions", {}), sort_keys=True),
                json.dumps(affect.get("sensitivities", {}), sort_keys=True),
                ec._last_eval_version,
                bool(pp is not None and not pp.done()),
                _LIVE["phase"], _LIVE["route"], _LIVE["streaming"],
                _LIVE["voice_mic_on"], _LIVE["voice_tts_on"],
                _LIVE["voice_provider"], _LIVE["voice_engine"],
                (len(st.history.turns) if st else 0),
            )
            if sig != last_sig:
                last_sig = sig
                await HUB.broadcast("state", build_ui_state())
        except asyncio.CancelledError:
            raise
        except Exception as e:  # pragma: no cover - never let the poller die
            print(f"[UI] state poller error (continuing): {type(e).__name__}: {e}", flush=True)


# ═════════════════════════════════════════════════════════════════════════
# one turn through the PRODUCTION path, streamed as SSE, with WS phase events
# ═════════════════════════════════════════════════════════════════════════
def _set_phase(phase: str, **extra):
    """Update live phase and fan it out to WS clients. Fire-and-forget — never
    awaited on the token path, and safe to call from a generator's finally."""
    _LIVE["phase"] = phase
    for k, v in extra.items():
        _LIVE[k] = v
    payload = {"phase": phase, **{k: _LIVE.get(k) for k in
               ("source", "route", "streaming", "interrupted", "last_turn_id")}}
    with contextlib.suppress(RuntimeError):
        asyncio.get_running_loop().create_task(HUB.broadcast("phase", payload))


def _broadcast_soon(kind: str, payload):
    with contextlib.suppress(RuntimeError):
        asyncio.get_running_loop().create_task(HUB.broadcast(kind, payload))


async def run_chat_turn(text: str, source: str, *, bootstrap: bool = False):
    """Async generator of text deltas — THE production path. Yields exactly the
    deltas `executor.process_user_turn` produces; emits WS phase events around
    it; NEVER awaits the evaluator, the pump, or the WS on the token path.

    `bootstrap=True` runs the one-shot GREETING route (executor `_run_greeting`);
    the caller is responsible for the `state.greeting_emitted` latch."""
    st = _STATE_REF.get("eliana")
    sess = _STATE_REF.get("session")
    if st is None or sess is None:
        yield ""
        return

    text = (text or "").strip()
    if not text and not bootstrap:
        yield ""
        return

    # ── self-echo backstop for the browser Web Speech FALLBACK path ──
    # (The browser already strips echo before sendTurn; this is defense in depth
    # for a voice turn whose text still matches the reply Eliana just gave.)
    if source == "voice" and not bootstrap:
        try:
            import eliana_voice as _ev
            last_assistant = next(
                (t.text for t in reversed(getattr(st.history, "turns", []))
                 if getattr(t, "role", None) == "assistant"), "")
            if last_assistant:
                rem, was_echo = _ev.self_echo_from_texts(last_assistant, text)
                if was_echo:
                    print(f"[UI] self-echo suppressed on /api/chat voice turn: "
                          f"{text!r} -> {rem!r}", flush=True)
                    text = rem.strip()
                    if not text:
                        yield ""
                        return
        except Exception:
            pass

    # deterministic, local, no-network pre-classification — the SAME call the
    # executor makes — lets the avatar transition to THINKING before generation.
    try:
        pre_route = executor.detect_intent_escalation(text)
    except Exception:
        pre_route = None

    turn = executor.TurnContext(text, source=source, is_bootstrap=bootstrap)
    _TURN_SOURCE[turn.request_id] = "voice" if source == "voice" else "text"
    win = _TurnWindow(turn, RECORDER._seq)

    # §12 — a real browser barge-in on the ElevenLabs path POSTs /api/voice/interrupt
    # to DROP this generation so its detachable pump never commits a stale full
    # assistant turn to canonical history after the replacement reply.
    if source == "voice" and not bootstrap:
        _LIVE["_active_voice_turn"] = turn

    _LIVE["last_error"] = None
    _set_phase("thinking" if pre_route == "THINKING" else "generating",
               source=("voice" if source == "voice" else "text"),
               route=pre_route, streaming=False, interrupted=False, last_turn_id=None)

    agen = executor.process_user_turn(turn, sess, st)
    first = True
    try:
        async for delta in agen:
            if not delta:
                continue
            if first:
                first = False
                win.turn_id = turn.trace.turn_id if turn.trace else turn.request_id
                r = turn.route or "CONVERSATIONAL"
                _LIVE["last_turn_id"] = win.turn_id
                _set_phase("speaking" if source == "voice" else "generating",
                           route=r, streaming=True)
            win.response += delta
            yield delta
    except asyncio.CancelledError:
        win.status = "client_disconnect"
        raise
    except Exception as e:
        _LIVE["last_error"] = "generation"
        print(f"[UI] chat turn error: {type(e).__name__}: {e}", flush=True)
        raise
    finally:
        _LIVE["streaming"] = False
        # NB: _active_voice_turn is deliberately NOT cleared here — the detachable
        # pump is still running after this generator's finally, and a barge-in
        # beacon (/api/voice/interrupt) must still be able to reach the turn to
        # stop that pump from committing. _finalize_turn_view clears it once the
        # pump has settled.
        if source == "voice" and first is False:
            # response streamed; the browser client now owns the SPEAKING ->
            # listening/idle transition (only it knows when the TTS audio
            # actually finishes) and will POST /api/voice/state when speech ends.
            _set_phase("speaking", route=turn.route, streaming=False)
        else:
            _set_phase("idle", route=turn.route, streaming=False)
        # everything after the stream is deferred to a bg task so this
        # generator's finally never awaits (it may be running under aclose()).
        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().create_task(_finalize_turn_view(turn, win, st))
        with contextlib.suppress(Exception):
            await agen.aclose()


async def _finalize_turn_view(turn, win: "_TurnWindow", st: "executor.ElianaState"):
    """Off the token path: wait for the detachable pump to commit the turn,
    capture the recorder window, push a fresh snapshot, then watch the
    off-path evaluator and push again when it lands."""
    pump = getattr(turn, "pump", None)
    if pump is not None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(pump), timeout=45)
    # the pump has settled (committed or dropped) — a late barge-in beacon can no
    # longer usefully target this turn.
    if _LIVE.get("_active_voice_turn") is turn:
        _LIVE["_active_voice_turn"] = None
    win.close(turn, RECORDER._seq)
    _remember_window(win)
    turn.response = turn.response or win.response
    _LIVE["route"] = turn.route
    _LIVE["last_turn_id"] = win.turn_id
    with contextlib.suppress(Exception):
        await HUB.broadcast("state", build_ui_state())

    # a GREETING has no evaluator of its own — don't attach to a previous turn's
    pe = None if getattr(turn, "route", None) == "GREETING" else (turn.pending_eval or st.pending_post_turn)
    if pe is not None:
        try:
            await asyncio.wait_for(asyncio.shield(pe), timeout=240)
        except Exception:
            _LIVE["last_error"] = "evaluator"
        # re-close the window so the inspector picks up the now-complete
        # evaluator provider call / affect commit.
        win.close(turn, RECORDER._seq)
        with contextlib.suppress(Exception):
            await HUB.broadcast("evaluator", build_ui_state().get("evaluation"))
            await HUB.broadcast("state", build_ui_state())


# ═════════════════════════════════════════════════════════════════════════
# Hume EVI (browser) — the CLM adapter runs IN THIS PROCESS on the ONE shared
# Session + ElianaState (mounted at /hume; see build_ui_app). A Hume voice turn
# therefore takes the identical executor.process_user_turn path a typed turn
# takes — it just arrives as an HTTP CLM callback from Hume's servers instead
# of via /api/chat. This observer is the ONLY UI-side wiring: it mirrors what
# run_chat_turn does for a typed turn (phase events + inspector TurnWindow +
# deferred finalize) so a voice turn is a first-class citizen of the view.
# It NEVER touches cognition/memory/affect/evaluator.
# ═════════════════════════════════════════════════════════════════════════
_CLM_WINDOWS: "dict[str, _TurnWindow]" = {}


def _clm_turn_observer(event: str, turn, **kw):
    """Called (best-effort, from eliana_voice.clm_routes) around a Hume CLM
    turn. Same event loop as the UI app; safe to schedule tasks."""
    st = _STATE_REF.get("eliana")
    if st is None or turn is None:
        return
    rid = getattr(turn, "request_id", None)

    if event == "received":
        _TURN_SOURCE[rid] = "voice"
        _CLM_WINDOWS[rid] = _TurnWindow(turn, RECORDER._seq)
        try:
            pre = executor.detect_intent_escalation(turn.raw_text)
        except Exception:
            pre = None
        _LIVE["last_error"] = None
        _set_phase("thinking" if pre == "THINKING" else "generating",
                   source="voice", route=None, streaming=False,
                   interrupted=False, last_turn_id=None)

    elif event == "first_token":
        win = _CLM_WINDOWS.get(rid)
        if win is not None:
            win.turn_id = turn.trace.turn_id if turn.trace else turn.request_id
            _LIVE["last_turn_id"] = win.turn_id
        # Terra is streaming; the browser flips the phase to "speaking" when the
        # first real Hume audio frame arrives (it alone knows the audio timeline).
        _set_phase(_LIVE["phase"] if _LIVE["phase"] in ("thinking", "generating")
                   else "generating", source="voice", route=turn.route, streaming=True)

    elif event == "done":
        win = _CLM_WINDOWS.pop(rid, None)
        _LIVE["streaming"] = False
        # When a real Hume EVI browser session is driving, it owns the
        # speaking->listening/idle transition (it alone knows the audio
        # timeline). With no browser attached (a bare CLM callback / a test),
        # nothing else would clear the phase — settle it here.
        if (_LIVE.get("voice_engine") != "hume_evi_browser"
                and _LIVE["phase"] in ("generating", "thinking")):
            _set_phase("idle", source=None, route=turn.route, streaming=False)
        # A superseded partial or a (repeat-suppressed / one-shot) greeting has
        # no evaluator of its own and its canonical turns are gone/none — don't
        # run the finalize/evaluator watcher for it (it would only re-broadcast
        # stale state). Just refresh the snapshot once.
        skip_finalize = (win is None
                         or getattr(turn, "status", None) == "superseded"
                         or (getattr(turn, "route", None) == "GREETING"))
        if not skip_finalize:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(
                    _finalize_turn_view(turn, win, st))
        else:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(HUB.broadcast("state", build_ui_state()))


# ═════════════════════════════════════════════════════════════════════════
# Starlette app
# ═════════════════════════════════════════════════════════════════════════
def build_ui_app(session: "executor.Session", state: "executor.ElianaState"):
    from starlette.applications import Starlette
    from starlette.requests import Request
    from starlette.responses import (JSONResponse, FileResponse, PlainTextResponse,
                                     HTMLResponse)
    from starlette.routing import Route, WebSocketRoute, Mount
    from starlette.staticfiles import StaticFiles
    from starlette.websockets import WebSocket, WebSocketDisconnect
    from sse_starlette.sse import EventSourceResponse

    _STATE_REF["session"] = session
    _STATE_REF["eliana"] = state

    _NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate",
                 "Pragma": "no-cache", "Expires": "0"}

    async def index(request: Request):
        f = UI_DIR / "index.html"
        if not f.exists():
            return PlainTextResponse("ui/index.html not found", status_code=404)
        # Stamp every local asset ref with the file's mtime so a stale browser
        # cache can never mask an edit (some environments ignore no-store).
        html = f.read_text(encoding="utf-8")

        def _bust(m):
            rel = m.group(2).lstrip("/")
            p = REPO / rel
            v = int(p.stat().st_mtime) if p.exists() else 0
            return f'{m.group(1)}="{m.group(2)}?v={v}"'

        html = re.sub(r'(src|href)="(/ui/[^"?]+)"', _bust, html)
        return HTMLResponse(html, headers=_NO_CACHE)

    class _NoCacheStatic(StaticFiles):
        # the UI's HTML/CSS/JS iterate rapidly during design passes; a stale
        # cached avatar.js/styles.css silently masks real changes. This is a
        # local single-user view layer, so unconditionally defeat caching.
        def is_not_modified(self, *a, **k) -> bool:  # noqa: D401,ARG002
            return False

        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            for k, v in _NO_CACHE.items():
                resp.headers[k] = v
            return resp

    async def api_state(request: Request):
        return JSONResponse(build_ui_state())

    async def api_turns(request: Request):
        return JSONResponse({"conversation": _conversation_view(state, limit=200)})

    async def api_inspect(request: Request):
        return JSONResponse(inspect_turn(request.path_params["turn_id"]))

    async def api_personality_profile(request: Request):
        """Read-only, LLM-free, embedding-free grouped view over the live
        user_model / relationship / self_model / memories stores. Viewing it
        mutates nothing."""
        try:
            return JSONResponse(memory.personality_profile())
        except Exception as e:  # pragma: no cover
            return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)

    async def api_chat(request: Request):
        import time as _t
        _req_recv = _t.monotonic()   # 2B.7 — the true "request received" anchor
        try:
            body = await request.json()
        except Exception:
            body = {}
        text = (body or {}).get("text", "")
        source = (body or {}).get("source", "text")
        if source not in ("text", "voice"):
            source = "text"

        async def stream():
            _t0 = _t.monotonic()
            _stream_start_ms = round((_t0 - _req_recv) * 1000, 1)
            _first_delta_ms = None
            gen = run_chat_turn(text, source)
            try:
                async for delta in gen:
                    if delta:
                        if _first_delta_ms is None:
                            _first_delta_ms = round((_t.monotonic() - _req_recv) * 1000, 1)
                        yield {"data": json.dumps({"delta": delta})}
                done_payload = {"done": True, "turn_id": _LIVE["last_turn_id"],
                                "server_ms": {
                                    "req_recv_to_stream_start": _stream_start_ms,
                                    "req_recv_to_first_delta": _first_delta_ms,
                                    "req_recv_to_done": round((_t.monotonic() - _req_recv) * 1000, 1)}}
                with contextlib.suppress(Exception):
                    _tr = trace.active_or_last()
                    if _tr is not None:
                        _sm = (_tr.summary().get("stages_ms") or {})
                        done_payload["server_ms"].update({
                            "pre_generation_total": _sm.get("pre_generation_total"),
                            "final_llm_ttft": _sm.get("final_llm_ttft"),
                            "query_embedding": _sm.get("ctx_embed_duration"),
                            "ctx_pool_queue_wait": _sm.get("ctx_pool_queue_wait"),
                            "pa_pool_queue_wait": _sm.get("pa_pool_queue_wait"),
                            "event_loop_lag_max_pregen": _sm.get("event_loop_lag_max_pregen"),
                        })
                if source == "voice":
                    _sm2 = done_payload["server_ms"]
                    print(f"[UI TIMING] /api/chat voice turn  "
                          f"req_recv->stream_start={_stream_start_ms}ms  "
                          f"req_recv->first_delta={_first_delta_ms}ms  "
                          f"pre_gen={_sm2.get('pre_generation_total')}ms  "
                          f"ttft={_sm2.get('final_llm_ttft')}ms  "
                          f"ctx_pool_wait={_sm2.get('ctx_pool_queue_wait')}ms  "
                          f"loop_lag={_sm2.get('event_loop_lag_max_pregen')}ms  "
                          f"req_recv->done={_sm2['req_recv_to_done']}ms",
                          flush=True)
                yield {"data": json.dumps(done_payload)}
                yield {"data": "[DONE]"}
            except asyncio.CancelledError:
                raise
            finally:
                with contextlib.suppress(Exception):
                    await gen.aclose()

        return EventSourceResponse(stream(), sep="\n")

    async def api_partial(request: Request):
        """Voice: interim STT text shown near the input while the user speaks.
        Never enters canonical history."""
        try:
            body = await request.json()
        except Exception:
            body = {}
        _LIVE["partial_transcript"] = (body or {}).get("text", "") or ""
        listening = bool((body or {}).get("listening"))
        if listening and _LIVE["phase"] in ("idle", "listening"):
            _set_phase("listening", source="voice")
        elif not listening and _LIVE["phase"] == "listening":
            _set_phase("idle")
        return JSONResponse({"ok": True})

    async def api_voice_state(request: Request):
        """The browser client drives voice UI switches + the authoritative
        SPEAKING -> listening/idle transition (it alone knows when TTS audio
        finished). Never touches cognition / canonical history."""
        try:
            body = await request.json()
        except Exception:
            body = {}
        if "mic_on" in body:
            _LIVE["voice_mic_on"] = bool(body["mic_on"])
        if "tts_on" in body:
            _LIVE["voice_tts_on"] = bool(body["tts_on"])
        if "engine" in body:
            eng = body["engine"]
            _LIVE["voice_engine"] = eng if eng in (
                "hume_evi_browser", "browser_webspeech") else None
        if "provider" in body:
            prov = body["provider"]
            _LIVE["voice_provider"] = prov if prov in ("hume", "elevenlabs", "off") else "off"
            # pre-warm the ElevenLabs TLS connection the moment the provider is
            # chosen, so chunk 0 of the first reply doesn't pay the handshake.
            if _LIVE["voice_provider"] == "elevenlabs":
                with contextlib.suppress(Exception):
                    import eliana_tts
                    asyncio.get_running_loop().create_task(eliana_tts.prewarm())
        ph = body.get("phase")
        if ph in ("idle", "listening", "speaking") and not _LIVE["streaming"]:
            _set_phase(ph, source=("voice" if _LIVE["voice_mic_on"] or ph != "idle" else None))
        with contextlib.suppress(Exception):
            asyncio.get_running_loop().create_task(HUB.broadcast("state", build_ui_state()))
        return JSONResponse({"ok": True})

    async def api_voice_backend(request: Request):
        """Honestly report which voice engine is active and whether a real
        Hume EVI browser adapter is even possible right now. Never claims
        browser speechSynthesis IS Hume."""
        return JSONResponse(_voice_backend_status())

    async def api_voice_hume_token(request: Request):
        """Mint a short-lived Hume access token server-side (requires
        HUME_SECRET_KEY, so it must never happen client-side) and return the
        connection info ui/hume-voice.js needs: the EVI config id and the
        wardrobe voice_id to pin via session_settings so the browser hears the
        SAME Eliana voice the CLI does (`eliana_voice.get_current_voice()`)."""
        api_key = os.getenv("HUME_API_KEY")
        secret = os.getenv("HUME_SECRET_KEY")
        config_id = os.getenv("HUME_CONFIG_ID")
        if not (api_key and secret):
            return JSONResponse(
                {"error": "HUME_API_KEY / HUME_SECRET_KEY not configured — "
                          "cannot mint a Hume access token."}, status_code=501)
        try:
            import base64
            import httpx
            voice_name, voice_id = "eliana", None
            with contextlib.suppress(Exception):
                import eliana_voice
                voice_name = eliana_voice.get_current_voice()
                voice_id = eliana_voice.resolve_voice(voice_name)
            basic = base64.b64encode(f"{api_key}:{secret}".encode()).decode()
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(
                    "https://api.hume.ai/oauth2-cc/token",
                    headers={"Authorization": f"Basic {basic}",
                             "Content-Type": "application/x-www-form-urlencoded"},
                    data={"grant_type": "client_credentials"},
                )
            if r.status_code != 200:
                return JSONResponse({"error": f"Hume token request failed: {r.status_code}"},
                                    status_code=502)
            data = r.json()
            return JSONResponse({
                "access_token": data.get("access_token"),
                "expires_in": data.get("expires_in"),
                "config_id": config_id,
                "voice_id": voice_id,
                "voice_name": voice_name,
                "clm_path": "/hume/chat/completions",
                "note": "The mounted CLM (/hume) runs on the UI's ONE shared "
                        "Session + ElianaState. Hume's config CLM URL must point "
                        "at a public tunnel to it.",
            })
        except Exception as e:
            return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=502)

    async def api_voice_interruption(request: Request):
        """Browser relays a Hume `user_interruption` here so the mounted CLM's
        turn-taking sees it (ORDINARY_OVERLAP resume / 'Eliana stop'), exactly
        as the CLI EVI loop calls executor.note_hume_interruption()."""
        with contextlib.suppress(Exception):
            executor.note_hume_interruption(state)
        _set_phase("listening", source="voice", interrupted=True)
        return JSONResponse({"ok": True})

    async def api_voice_owner(request: Request):
        """The browser reports the authoritative input/output owner for a voice
        turn. Logged as one [VOICE OWNER] line so a turn's real ownership is
        unambiguous in the server log next to the trace. No secrets. Never
        touches cognition / state."""
        try:
            b = await request.json()
        except Exception:
            b = {}
        if isinstance(b, dict) and b.get("breakdown"):
            # ElevenLabs first-audio wall-clock table from window.__voiceTiming()
            # — surfaced to the server log so the user's real-hardware run is
            # captured even without the browser console open. No secrets.
            bd = b.get("breakdown") or {}
            print("[VOICE TIMING] eleven first-audio (ms):  "
                  + "  ".join(f"{k}={v}" for k, v in bd.items() if v is not None)
                  + f"  | gen_running_at_first_audio={b.get('gen_running_at_first_audio')}",
                  flush=True)
        elif isinstance(b, dict):
            print("[VOICE OWNER] "
                  f"provider={b.get('provider')} input={b.get('input_owner')} "
                  f"output={b.get('output_owner')} mic_wanted={b.get('mic_wanted')} "
                  f"hume_running={b.get('hume_running')} hume_state={b.get('hume_state')} "
                  f"browser_stt_running={b.get('browser_stt_running')} "
                  f"eleven_speaking={b.get('eleven_speaking')} turn_id={b.get('turn_id')}"
                  + (f"  note={b.get('note')}" if b.get('note') else ""), flush=True)
        return JSONResponse({"ok": True})

    async def api_voice_interrupt(request: Request):
        """§12 — the browser (ElevenLabs / browser-STT path) fired a real
        barge-in: it abandoned the in-flight /api/chat AND wants the abandoned
        generation DROPPED so its detachable pump does not later commit a full
        stale assistant turn to canonical history after the replacement reply.
        Marks the active voice turn `superseded` (the pump checks status between
        deltas and after completion -> it will not commit) and cancels its
        pump / pending evaluator. If the turn already committed, this is a no-op
        — the reply stands, matching a plain network drop."""
        turn = _LIVE.get("_active_voice_turn")
        dropped = False
        if turn is not None and not getattr(turn, "committed", False):
            turn.status = "superseded"
            for attr in ("pump", "pending_eval"):
                task = getattr(turn, attr, None)
                if task is not None and not task.done():
                    task.cancel()
            dropped = True
            try:
                reason = (await request.json()).get("reason", "barge-in")
            except Exception:
                reason = "barge-in"
            print(f"[UI] voice barge-in - dropped abandoned generation "
                  f"({turn.request_id}): {reason}", flush=True)
        return JSONResponse({"ok": True, "dropped": dropped})

    async def api_voice_tts(request: Request):
        """ElevenLabs TTS for the ElevenLabs provider. Takes Eliana's ALREADY-
        GENERATED reply text and streams Mia's audio straight back. The API key
        never leaves the server (it is only an xi-api-key request header inside
        eliana_tts). `turn_id` is echoed in a response header so the browser can
        drop a stale rendition. NO cognition, NO memory, NO model call here."""
        try:
            import eliana_tts
        except Exception as e:
            return JSONResponse({"error": f"eliana_tts unavailable: {e}"}, status_code=501)
        try:
            body = await request.json()
        except Exception:
            body = {}
        text = ((body or {}).get("text") or "").strip()
        turn_id = str((body or {}).get("turn_id") or "")
        if not text:
            return JSONResponse({"error": "no text"}, status_code=400)
        if not eliana_tts.configured():
            return JSONResponse(
                {"error": "ElevenLabs not configured (ELEVEN_LABS_API_KEY / "
                          "ELEVEN_LABS_VOICE_ID_1_MIA)"}, status_code=501)

        from starlette.responses import StreamingResponse

        import time as _t
        _t0 = _t.monotonic()
        # 2B.8 TASK 7 — local-vs-external attribution for THIS request:
        # loop_lag_at_entry proves whether the loop was ALREADY starved the
        # moment this handler started running (a local symptom independent of
        # ElevenLabs); dispatch_delay_ms is the gap between handler entry and
        # the coroutine that issues the actual HTTP call actually starting —
        # if the event loop is healthy this is ~0; if it's large, local
        # scheduling (not ElevenLabs) owns the delay.
        _loop_lag_at_entry = executor._LOOP_LAG.get("last", 0.0)
        _tag = f"turn={turn_id or '?'} model={eliana_tts.model_id()} fmt={eliana_tts.output_format()} chars={len(text)}"
        print(f"[TTS] request start   {_tag}  loop_lag_at_entry={_loop_lag_at_entry:.0f}ms", flush=True)

        async def _open(agen_tag: str):
            _dispatch_delay = (_t.monotonic() - _t0) * 1000
            if _dispatch_delay > 20:
                print(f"[TTS] local dispatch delay before HTTP call: {_dispatch_delay:.0f}ms  {_tag}", flush=True)
            g = eliana_tts.synthesize_stream(text, tag=agen_tag)
            return g, await g.__anext__()

        agen = first = None
        # ONE bounded recovery attempt: if the FIRST byte fails with an outbound
        # network error (a stale pooled connection — the live "ReadError after
        # 22 s" symptom) and the browser is still there and the turn is current,
        # refresh the ElevenLabs client (fresh pool) and try once more. Never
        # loops; never retries an API error, a client abort, or an empty stream.
        for _attempt in range(2):
            try:
                agen, first = await _open("try" + str(_attempt))
                break
            except eliana_tts.ElevenTTSError as e:
                print(f"[TTS] ElevenLabs API error  {_tag}  after={(_t.monotonic()-_t0)*1000:.0f}ms  {e}", flush=True)
                return JSONResponse({"error": str(e)}, status_code=502)
            except StopAsyncIteration:
                print(f"[TTS] ElevenLabs empty stream  {_tag}", flush=True)
                return JSONResponse({"error": "ElevenLabs returned no audio"}, status_code=502)
            except (asyncio.CancelledError, GeneratorExit):
                print(f"[TTS] request aborted by client (pre-first-byte)  {_tag}  "
                      f"after={(_t.monotonic()-_t0)*1000:.0f}ms", flush=True)
                raise
            except Exception as e:  # network / DNS / TLS / read
                cls = type(e).__name__
                aborted = False
                with contextlib.suppress(Exception):
                    aborted = await request.is_disconnected()
                if aborted:
                    print(f"[TTS] {cls} (client disconnected pre-first-byte)  {_tag}", flush=True)
                    return JSONResponse({"error": "client disconnected"}, status_code=499)
                if _attempt == 0:
                    with contextlib.suppress(Exception):
                        gen = await eliana_tts.refresh_client()
                        print(f"[TTS] {cls} (outbound) — refreshed client -> gen {gen}, retrying once  {_tag}", flush=True)
                    continue
                print(f"[TTS] {cls} (outbound, retry failed)  {_tag}  "
                      f"after={(_t.monotonic()-_t0)*1000:.0f}ms  repr={e!r}", flush=True)
                return JSONResponse(
                    {"error": f"ElevenLabs unreachable ({cls}). "
                              f"Check outbound network / the ElevenLabs service."},
                    status_code=502)

        _sent = len(first or b"")
        _first_ms = (_t.monotonic() - _t0) * 1000
        print(f"[TTS] first byte @ {_first_ms:.0f}ms  {_tag}", flush=True)

        async def stream():
            nonlocal _sent
            yield first
            try:
                async for chunk in agen:
                    _sent += len(chunk)
                    yield chunk
                print(f"[TTS] complete  {_tag}  bytes={_sent}  total={ (_t.monotonic()-_t0)*1000:.0f}ms", flush=True)
            except (asyncio.CancelledError, GeneratorExit):
                print(f"[TTS] stream aborted by client (mid-stream)  {_tag}  bytes={_sent}", flush=True)
                raise
            except Exception as e:  # pragma: no cover
                print(f"[TTS] stream ended early: {type(e).__name__}  {_tag}  bytes={_sent}  repr={e!r}", flush=True)

        return StreamingResponse(
            stream(), media_type=eliana_tts._content_type(),
            headers={"X-Eliana-Turn": turn_id, "X-Eliana-TTS": "elevenlabs",
                     "Cache-Control": "no-store"})

    async def api_voice_greeting(request: Request):
        """Produce EXACTLY ONE greeting for this session through the real
        production path (reusing the bootstrap route in executor), latching
        `state.greeting_emitted` so provider switches / reconnects / mic toggles
        can never generate another. The browser speaks the returned text with
        whichever provider is active. If already greeted -> {skipped:true}."""
        already = getattr(state, "greeting_emitted", False)
        if not already:
            # latch BEFORE dispatch (race-proof — same rule as the Hume CLM adapter)
            state.greeting_emitted = True

        async def stream():
            if already:
                yield {"data": json.dumps({"skipped": True,
                                           "reason": "already greeted this session"})}
                yield {"data": "[DONE]"}
                return
            acc = []
            try:
                async for delta in run_chat_turn("", "voice", bootstrap=True):
                    if delta:
                        acc.append(delta)
                        yield {"data": json.dumps({"delta": delta})}
            except Exception as e:  # pragma: no cover
                print(f"[UI] greeting turn error: {type(e).__name__}: {e}", flush=True)
            yield {"data": json.dumps({"done": True, "text": "".join(acc),
                                       "turn_id": _LIVE["last_turn_id"]})}
            yield {"data": "[DONE]"}

        return EventSourceResponse(stream(), sep="\n")

    # ═══════════════ Session / Data controls ═══════════════
    # All operate on the ONE in-process Session + ElianaState — the backend is
    # never restarted. Destructive actions require an exact confirm string in
    # the POST body (server-side enforcement, independent of the UI dialog).
    async def _json_body(request: Request) -> dict:
        try:
            return await request.json() or {}
        except Exception:
            return {}

    async def _broadcast_state() -> None:
        with contextlib.suppress(Exception):
            await HUB.broadcast("state", build_ui_state())

    async def api_eden_enter(request: Request):
        """Enter Eden mode on the shared session. No rotate / clear / consolidate
        — the canonical conversation is untouched; Eden turns just start routing
        through the Grok-backed in-character path (mode=EDEN)."""
        result = executor.enter_eden(state)
        _LIVE["route"] = "EDEN"
        await _broadcast_state()
        return JSONResponse({"ok": True, "eden": result})

    async def api_eden_exit(request: Request):
        """Leave Eden mode back to normal chat. Tears down nothing — the same
        in-progress Eden conversation resumes on the next enter."""
        result = executor.exit_eden(state)
        _LIVE["route"] = "CONVERSATIONAL"
        await _broadcast_state()
        return JSONResponse({"ok": True, "eden": result})

    # ═══════════════ DEV-ONLY — Eden iteration tools (CLAUDE_COMPACT §13.6) ══════
    # Temporary. Not flag-gated. Pairs with executor._dev_eden_* and ui/dev/.
    # Remove all three together before any real launch.
    async def api_dev_eden_wipe(request: Request):
        result = executor._dev_eden_wipe(state)
        _LIVE["route"] = "CONVERSATIONAL"
        await _broadcast_state()
        return JSONResponse(result)

    async def api_dev_eden_reset_beat(request: Request):
        result = executor._dev_eden_reset_beat(state)
        await _broadcast_state()
        return JSONResponse(result)
    # ═══════════════ end DEV-ONLY ═══════════════

    async def api_session_new(request: Request):
        """NEW SESSION — freeze + consolidate the completed session (ONE
        off-path call), save a capsule, clear transient state, start a clean
        session that gets exactly one fresh bootstrap greeting. Long-term
        memory preserved; consolidation failure is non-destructive."""
        result = await executor.rotate_session(state)
        _reset_ui_transient()
        _set_phase("idle", source=None, route=None, streaming=False, last_turn_id=None)
        await _broadcast_state()
        return JSONResponse({"ok": True, **result})

    async def api_session_clear(request: Request):
        """CLEAR CURRENT SESSION — discard the visible conversation + the
        current canonical session + transient buffers. NO consolidation, NO
        long-term erase. The discarded conversation does not resurrect."""
        result = executor.clear_session(state)
        _reset_ui_transient()
        _set_phase("idle", source=None, route=None, streaming=False, last_turn_id=None)
        await _broadcast_state()
        return JSONResponse({"ok": True, **result})

    async def api_data_clear_memories(request: Request):
        """CLEAR MEMORIES — delete persistent memories / user-model / narrative
        / relationship / self-model / pending-threads / affect. Keeps the
        current conversation + canonical history + config + keys."""
        body = await _json_body(request)
        if (body.get("confirm") or "").strip().upper() != "CLEAR MEMORIES":
            return JSONResponse({"error": "confirmation required: "
                                 'POST {"confirm": "CLEAR MEMORIES"}'}, status_code=400)
        result = executor.wipe_data("memories")
        await _broadcast_state()
        return JSONResponse({"ok": True, **result, "store_counts": _mem_counts()})

    async def api_data_clear_all(request: Request):
        """CLEAR ALL STORED ELIANA DATA — the strongest option. Deletes every
        durable conversational artifact: canonical history, memories, user
        model, relationship / self model, narrative, pending threads, session
        capsules, affect, thinking state. Also clears the live session. Needs a
        deliberate DOUBLE confirmation. Never touches prompts / config / keys /
        unrelated settings."""
        body = await _json_body(request)
        c1 = (body.get("confirm") or "").strip().upper()
        c2 = (body.get("confirm2") or "").strip().upper()
        if c1 != "DELETE EVERYTHING" or c2 != "I AM SURE":
            return JSONResponse({"error": "double confirmation required: "
                                 'POST {"confirm": "DELETE EVERYTHING", "confirm2": "I AM SURE"}'},
                                status_code=400)
        result = executor.wipe_data("all", state)
        _reset_ui_transient()
        _set_phase("idle", source=None, route=None, streaming=False, last_turn_id=None)
        await _broadcast_state()
        return JSONResponse({"ok": True, **result, "store_counts": _mem_counts(),
                             "new_session": state.session_id})

    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        HUB.add(ws)
        try:
            await ws.send_text(json.dumps({"kind": "state", "t": time.time(),
                                           "payload": build_ui_state()}))
            while True:
                # keepalive / optional client pings; we don't require any input
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            HUB.discard(ws)

    routes = [
        Route("/", index),
        Route("/api/state", api_state),
        Route("/api/turns", api_turns),
        Route("/api/turn/{turn_id}/inspect", api_inspect),
        Route("/api/chat", api_chat, methods=["POST"]),
        Route("/api/voice/partial", api_partial, methods=["POST"]),
        Route("/api/voice/state", api_voice_state, methods=["POST"]),
        Route("/api/voice/backend", api_voice_backend),
        Route("/api/voice/hume/token", api_voice_hume_token, methods=["POST"]),
        Route("/api/voice/interruption", api_voice_interruption, methods=["POST"]),
        Route("/api/voice/interrupt", api_voice_interrupt, methods=["POST"]),
        Route("/api/voice/owner", api_voice_owner, methods=["POST"]),
        Route("/api/voice/tts", api_voice_tts, methods=["POST"]),
        Route("/api/voice/greeting", api_voice_greeting, methods=["POST"]),
        Route("/api/personality-profile", api_personality_profile),
        Route("/api/session/new", api_session_new, methods=["POST"]),
        Route("/api/session/clear", api_session_clear, methods=["POST"]),
        Route("/api/eden/enter", api_eden_enter, methods=["POST"]),
        Route("/api/eden/exit", api_eden_exit, methods=["POST"]),
        Route("/api/dev/eden/wipe", api_dev_eden_wipe, methods=["POST"]),            # DEV-ONLY §13.6
        Route("/api/dev/eden/reset-beat", api_dev_eden_reset_beat, methods=["POST"]),  # DEV-ONLY §13.6
        Route("/api/data/clear-memories", api_data_clear_memories, methods=["POST"]),
        Route("/api/data/clear-all", api_data_clear_all, methods=["POST"]),
        WebSocketRoute("/ws", ws_endpoint),
    ]

    # ── Hume EVI Custom-Language-Model endpoint, MOUNTED IN THIS PROCESS ──
    # Hume's servers call POST /hume/chat/completions for each spoken turn; it
    # runs executor.process_user_turn on the SAME `session` + `state` this UI
    # holds (passed straight through — never a second Session/ElianaState).
    # Reuses eliana_voice's exact CLM parsing / turn-taking / SSE machinery;
    # `_clm_turn_observer` adds only the UI-side phase + inspector wiring.
    # A failure to import/build eliana_voice must not break the read-only UI.
    try:
        import eliana_voice
        routes.append(Mount("/hume", app=eliana_voice.build_clm_app(
            session, state, turn_observer=_clm_turn_observer)))
        print("[UI] Hume EVI CLM mounted at /hume/chat/completions "
              "(shared Session + ElianaState)")
    except Exception as e:  # pragma: no cover
        print(f"[UI] Hume CLM mount unavailable ({type(e).__name__}: {e}) — "
              f"browser voice will fall back to Web Speech.", flush=True)

    if UI_DIR.exists():
        routes.append(Mount("/ui", app=_NoCacheStatic(directory=str(UI_DIR)), name="ui"))

    @contextlib.asynccontextmanager
    async def _lifespan(_app):
        poller = asyncio.create_task(_state_poller())
        try:
            yield
        finally:
            poller.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await poller
            with contextlib.suppress(Exception):
                import eliana_tts
                await eliana_tts.aclose_client()

    return Starlette(routes=routes, lifespan=_lifespan)


async def start_ui_server(session: "executor.Session", state: "executor.ElianaState"):
    import uvicorn
    _enable_recorder()
    app = build_ui_app(session, state)
    cfg = uvicorn.Config(app, host=UI_HOST, port=UI_PORT, log_level="warning")
    server = uvicorn.Server(cfg)
    task = asyncio.create_task(server.serve())
    print(f"[UI] Eliana V-Model interface: http://{UI_HOST}:{UI_PORT}")
    print("[UI] provider-boundary recorder ENABLED (prompt/evaluator inspection). "
          "Secrets scrubbed; no extra model calls.")

    # Optional companion CLM server at the ROOT path (/chat/completions) on a
    # second port, sharing THIS process's ONE Session + ElianaState + the UI
    # observer. Use it when reusing an existing tunnel already pointed at that
    # port (the CLAUDE.md "point a tunnel at 8765" workflow) so the Hume EVI
    # config's CLM URL needs no edit. Off unless ELIANA_UI_HUME_CLM_PORT is set.
    clm_port = os.getenv("ELIANA_UI_HUME_CLM_PORT")
    if clm_port:
        try:
            import eliana_voice
            capp = eliana_voice.build_clm_app(session, state,
                                              turn_observer=_clm_turn_observer)
            ccfg = uvicorn.Config(capp, host="127.0.0.1", port=int(clm_port),
                                  log_level="warning")
            cserver = uvicorn.Server(ccfg)
            asyncio.create_task(cserver.serve())
            server._eliana_companion_clm = cserver  # stopped in run_ui_mode
            print(f"[UI] companion Hume CLM on http://127.0.0.1:{clm_port}"
                  f"/chat/completions (root path, SAME shared Session + ElianaState)")
        except Exception as e:  # pragma: no cover
            print(f"[UI] companion CLM unavailable ({type(e).__name__}: {e})", flush=True)
    return server, task


def _enable_recorder():
    try:
        _recorder_install()
        RECORDER.enabled = True
    except Exception as e:
        print(f"[UI] recorder unavailable ({type(e).__name__}: {e}) — inspector "
              f"prompt/evaluator tabs will be limited.", flush=True)


async def run_ui_mode(session: "executor.Session", state: "executor.ElianaState") -> None:
    server, task = await start_ui_server(session, state)
    try:
        await task
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        companion = getattr(server, "_eliana_companion_clm", None)
        if companion is not None:
            companion.should_exit = True
        server.should_exit = True
        with contextlib.suppress(Exception):
            await task
        print("[UI] server stopped.")


def main():
    from dotenv import load_dotenv
    load_dotenv()
    _alias = executor._parse_model_arg(__import__("sys").argv)
    try:
        a, p = ec.set_conversational_model(_alias)
        print(f"[MODEL] Conversational: {a} -> {p['provider']} / {p['model']}")
    except KeyError as e:
        print(f"Unknown conversational model preset {e.args[0]!r}. "
              f"Available: {', '.join(ec.CONVERSATIONAL_MODELS)}")
        raise SystemExit(2)
    session = executor.Session()
    state = executor.ElianaState()
    asyncio.run(run_ui_mode(session, state))


if __name__ == "__main__":
    main()
