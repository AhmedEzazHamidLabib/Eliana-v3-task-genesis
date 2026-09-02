"""
eliana_affect.py — the canonical structured affect / emotion layer.

ONE place to load / format / update / persist:

    USER_17D_STATE      Eliana's structured estimate of the USER's current
                        affect / social condition   (17 dimensions, 0..1)
    ELIANA_17D_STATE    Eliana's OWN persistent affective condition
                        (same 17 dimensions — SEPARATE values, never copied
                        from the user)
    USER_EMOTIONS        human-readable traditional-emotion projection of the
    ELIANA_EMOTIONS      user / Eliana state  ({name: intensity 0..1})
    the six cognitive sensitivities   (phi / empathy / social_signal / humor /
                        agi / response_quality)

NEW canonical schema (2026-09-01). No historical 17-dimension system existed
in this repo (see CLAUDE.md "Emotional State Architecture" — it was FUTURE
until now). The 17 dimensions defined below are the canonical machine
representation for BOTH entities. Traditional emotions are context-dependent
PROJECTIONS of that state (+ the current utterance + recent dialogue +
relationship + prosody), inferred each turn by the off-path evaluator —
never a fixed formula like `anger = arousal - valence`.

LATENCY CONTRACT
----------------
Nothing in this module makes an LLM call. The latency-critical conversational
path only READS the last committed snapshot (a cached small dict) and renders
it into the ONE generation prompt as continuity / evidence. All structured
inference + update happens inside the EXISTING off-path evaluator finalize
(`commit_from_evaluation`), after Eliana has already answered.

Persistence goes through eliana_memory (`load/save_affect_state`,
`append_affect_snapshot`) so the standard test / eliana_lab store-isolation
(repointing `eliana_memory.*_PATH`) covers it automatically. This module is a
thin leaf above eliana_memory; it imports nothing else from the project.
"""

from __future__ import annotations

import copy
import threading
from typing import Optional

import eliana_memory as memory

SCHEMA_VERSION = 1

# ─────────────────────────────────────────────────────────────────────────
# THE CANONICAL 17 DIMENSIONS
#
# All are scored 0.00 .. 1.00. Each has a BASELINE (the resting value the
# dimension decays back toward when nothing keeps it elevated) and a DECAY
# rate (fraction of the gap to baseline closed on a turn with no fresh
# evidence). Fast / transient states (arousal, cognitive load, momentary
# conflict, guilt, playfulness) decay quickly; slow relational states
# (warmth, closeness, trust, regard) barely move per turn — this is where
# "most dimensions should not change meaningfully on every turn" lives.
#   (key, baseline, decay_rate, short label used in the prompt)
# ─────────────────────────────────────────────────────────────────────────
_DIMENSIONS = [
    # core affect
    ("valence",             0.55, 0.14, "unpleasant<->pleasant feeling-tone"),
    ("arousal",             0.35, 0.30, "calm/deactivated<->activated/energised"),
    ("dominance",           0.50, 0.18, "controlled/small<->in-control/potent"),
    # cognitive / attentional
    ("engagement",          0.55, 0.16, "checked-out<->absorbed in the exchange"),
    ("cognitive_load",      0.30, 0.30, "mental effort / strain right now"),
    ("certainty",           0.55, 0.20, "confused/uncertain<->clear on what's going on"),
    # social / relational
    ("social_warmth",       0.50, 0.09, "cold/distant<->warm/affiliative toward the other"),
    ("social_closeness",    0.45, 0.06, "sense of connection / intimacy this moment"),
    ("trust_safety",        0.55, 0.06, "guarded/wary<->safe/trusting in the interaction"),
    ("respect_regard",      0.55, 0.07, "contempt/dismissal<->esteem/regard for the other"),
    ("conflict",            0.20, 0.28, "friction / being-at-odds in the exchange"),
    # self-conscious / evaluative
    ("self_assurance",      0.55, 0.16, "insecure/exposed<->secure/confident here"),
    ("pride_satisfaction",  0.50, 0.20, "dissatisfied<->pleased with how this is going"),
    ("guilt_regret",        0.15, 0.28, "clean<->carrying fault about something here"),
    # motivational / stance
    ("approach_withdrawal", 0.55, 0.16, "pull to withdraw/end<->pull to lean in/continue"),
    ("playfulness",         0.40, 0.24, "earnest/serious<->playful/teasing/light"),
    ("vulnerability",       0.30, 0.18, "armored<->emotionally open/exposed/tender"),
]

DIMENSIONS = [d[0] for d in _DIMENSIONS]                     # the canonical 17
DIM_BASELINE = {k: b for k, b, _, _ in _DIMENSIONS}
DIM_DECAY = {k: r for k, _, r, _ in _DIMENSIONS}
DIM_LABEL = {k: l for k, _, _, l in _DIMENSIONS}
assert len(DIMENSIONS) == 17, "the canonical schema must have exactly 17 dimensions"

_DIM_GROUPS = [
    ("core",   ["valence", "arousal", "dominance"]),
    ("mind",   ["engagement", "cognitive_load", "certainty"]),
    ("social", ["social_warmth", "social_closeness", "trust_safety", "respect_regard", "conflict"]),
    ("self",   ["self_assurance", "pride_satisfaction", "guilt_regret"]),
    ("stance", ["approach_withdrawal", "playfulness", "vulnerability"]),
]

# ─────────────────────────────────────────────────────────────────────────
# TRADITIONAL EMOTION VOCABULARY — the human-readable projection layer that a
# future V-model / avatar renders. Fixed, practical set. Stored per entity as
# {name: intensity 0..1}; only the salient ones are kept.
# ─────────────────────────────────────────────────────────────────────────
EMOTIONS = [
    "joy", "sadness", "anger", "fear", "disgust", "surprise", "amusement",
    "affection", "irritation", "curiosity", "anxiety", "embarrassment",
    "guilt", "pride", "boredom", "tenderness",
]
_EMOTION_SET = set(EMOTIONS)

# ─────────────────────────────────────────────────────────────────────────
# SIX COGNITIVE SENSITIVITIES — canonical defaults live HERE now
# (eliana_conversational re-exports DEFAULT_SENSITIVITIES from this module to
# avoid an import cycle). These are attention-gain parameters, NOT affect and
# NOT evaluator scores. phi + response_quality optimise toward 1.0; the other
# four are balance dimensions (~0.4-0.7, "more is not better").
# ─────────────────────────────────────────────────────────────────────────
DEFAULT_SENSITIVITIES = {
    "phi": 0.80,
    "empathy": 0.55,
    "social_signal": 0.60,
    "humor": 0.55,
    "agi": 0.60,
    "response_quality": 0.80,
}
SENSITIVITY_KEYS = list(DEFAULT_SENSITIVITIES)

# ─────────────────────────────────────────────────────────────────────────
# UPDATE BOUNDS — deliberately conservative. Nothing here lets one turn
# rewrite the whole affective state or chase an evaluator score.
# ─────────────────────────────────────────────────────────────────────────
MAX_ELIANA_DELTA = 0.15       # per-dimension signed delta the evaluator may request
MAX_ELIANA_STEP = 0.22        # hard cap on |new - prev| for an Eliana dimension / turn
USER_ESTIMATE_WEIGHT = 0.60   # blend: fresh evaluator estimate vs. decayed previous
USER_UNSEEN_DECAY_SCALE = 0.5 # a dimension the evaluator did NOT estimate decays gently
EMOTION_SMOOTH = 0.5          # EMA weight on a fresh emotion estimate (anti-flicker)
EMOTION_DECAY = 0.55          # multiplier applied to an emotion the evaluator did not mention
EMOTION_FLOOR = 0.05          # emotions below this are dropped
MAX_SENS_DELTA = 0.04         # per-turn signed sensitivity adjustment cap
SENS_RETURN_RATE = 0.10       # each turn, pull every sensitivity this far back toward its default
SENS_MIN, SENS_MAX = 0.15, 1.0


# ─────────────────────────────────────────────────────────────────────────
# helpers
# ─────────────────────────────────────────────────────────────────────────
def clamp(x, lo: float = 0.0, hi: float = 1.0) -> float:
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return lo


def _as_int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _decay_toward(v: float, base: float, rate: float) -> float:
    return v + rate * (base - v)


def baseline_dimensions() -> dict:
    return dict(DIM_BASELINE)


def default_entity_state() -> dict:
    return {"dimensions": baseline_dimensions(), "emotions": {},
            "turn_version": -1, "updated_at": None}


def default_state() -> dict:
    return {
        "version": SCHEMA_VERSION,
        "turn_version": -1,
        "updated_at": None,
        "user": default_entity_state(),
        "eliana": default_entity_state(),
        "sensitivities": dict(DEFAULT_SENSITIVITIES),
    }


def _coerce_entity(raw: Optional[dict]) -> dict:
    ent = default_entity_state()
    raw = raw or {}
    dims = raw.get("dimensions") or {}
    for k in DIMENSIONS:
        if k in dims:
            ent["dimensions"][k] = clamp(dims[k])
    emo = raw.get("emotions") or {}
    ent["emotions"] = {k: clamp(v) for k, v in emo.items()
                       if k in _EMOTION_SET and clamp(v) >= EMOTION_FLOOR}
    ent["turn_version"] = _as_int(raw.get("turn_version"), -1)
    ent["updated_at"] = raw.get("updated_at")
    return ent


def _coerce_state(raw: Optional[dict]) -> dict:
    if not raw:
        return default_state()
    st = default_state()
    st["version"] = raw.get("version", SCHEMA_VERSION)
    st["turn_version"] = _as_int(raw.get("turn_version"), -1)
    st["updated_at"] = raw.get("updated_at")
    st["user"] = _coerce_entity(raw.get("user"))
    st["eliana"] = _coerce_entity(raw.get("eliana"))
    sens = raw.get("sensitivities") or {}
    for k in SENSITIVITY_KEYS:
        if k in sens:
            st["sensitivities"][k] = clamp(sens[k], SENS_MIN, SENS_MAX)
    return st


# ─────────────────────────────────────────────────────────────────────────
# module-cached committed state + version guard (mirrors
# eliana_conversational._commit_evaluation's stale-write protection)
# ─────────────────────────────────────────────────────────────────────────
_LOCK = threading.RLock()
_STATE: Optional[dict] = None
_LOADED = False


def _ensure_loaded() -> None:
    global _STATE, _LOADED
    if _LOADED:
        return
    with _LOCK:
        if _LOADED:
            return
        try:
            raw = memory.load_affect_state()
        except Exception as e:  # pragma: no cover - defensive
            print(f"[affect warning: could not load affect state: {e}]")
            raw = None
        _STATE = _coerce_state(raw)
        _LOADED = True


def reset_cache() -> None:
    """Test / eliana_lab helper: forget the in-process committed state so the
    next access reloads from (the possibly-repointed) disk path."""
    global _STATE, _LOADED
    with _LOCK:
        _STATE, _LOADED = None, False


def snapshot() -> dict:
    """A deep copy of the last committed affect state — safe to hand to the
    prompt builder, the recorder, or a future UI."""
    _ensure_loaded()
    with _LOCK:
        return copy.deepcopy(_STATE)


# alias — some call sites read this as "the state"
load_state = snapshot


def committed_turn_version() -> int:
    _ensure_loaded()
    with _LOCK:
        return int(_STATE.get("turn_version", -1))


def current_sensitivities() -> dict:
    """The COMMITTED (adapted) six sensitivities — defaults until the evaluator
    has nudged them. This is what generation should use; `DEFAULT_SENSITIVITIES`
    remains the static baseline / clamp target."""
    _ensure_loaded()
    with _LOCK:
        return dict(_STATE["sensitivities"])


def normalize_sensitivities(values: Optional[dict] = None) -> dict:
    """Clamp a partial sensitivity dict onto the defaults. Kept here so the
    canonical bounds live in one module."""
    result = dict(DEFAULT_SENSITIVITIES)
    if values:
        for key in result:
            if key in values:
                result[key] = clamp(values[key], SENS_MIN, SENS_MAX)
    return result


# ─────────────────────────────────────────────────────────────────────────
# PROMPT RENDERING — compact, no giant JSON blob. Stored state is evidence /
# continuity, NOT an instruction.
# ─────────────────────────────────────────────────────────────────────────
def _dim_lines(dims: dict) -> str:
    out = []
    for _, keys in _DIM_GROUPS:
        out.append("  " + "   ".join(f"{k} {clamp(dims.get(k, DIM_BASELINE[k])):.2f}" for k in keys))
    return "\n".join(out)


def _emotion_phrase(emotions: dict) -> str:
    if not emotions:
        return ""

    def band(v):
        return ("strong" if v >= 0.66 else "clear" if v >= 0.42
                else "mild" if v >= 0.20 else None)

    items = sorted(emotions.items(), key=lambda kv: kv[1], reverse=True)
    parts = [f"{k} ({band(v)})" for k, v in items if band(v)][:4]
    return ", ".join(parts)


# short readable names for the dimensions when a departure is worth naming in
# the generation prompt (the full DIM_LABEL strings are too long for prose).
_DIM_SHORT = {
    "valence": "feeling-tone", "arousal": "activation", "dominance": "sense of standing",
    "engagement": "engagement", "cognitive_load": "mental load",
    "certainty": "clarity on what's going on",
    "social_warmth": "warmth toward them", "social_closeness": "closeness",
    "trust_safety": "trust in the exchange", "respect_regard": "regard for them",
    "conflict": "friction",
    "self_assurance": "self-assurance",
    "pride_satisfaction": "satisfaction with how this is going",
    "guilt_regret": "fault / regret",
    "approach_withdrawal": "pull to stay in it", "playfulness": "playfulness",
    "vulnerability": "openness",
}


def _departures(dims: dict, thresh: float = 0.13, limit: int = 5) -> str:
    """The dimensions that actually moved off baseline, as a short prose tail —
    NOT a dump of all 17. Empty string when nothing is notable."""
    out = []
    for k in DIMENSIONS:
        v = clamp(dims.get(k, DIM_BASELINE[k]))
        d = v - DIM_BASELINE[k]
        if abs(d) < thresh:
            continue
        mag = "sharply" if abs(d) >= 0.30 else "clearly" if abs(d) >= 0.20 else "a little"
        out.append((abs(d), f"{_DIM_SHORT.get(k, k)} {'up' if d > 0 else 'down'} {mag}"))
    out.sort(reverse=True)
    picked = [p for _, p in out[:limit]]
    return ("; " + ", ".join(picked)) if picked else ""


def render_prompt_block(affect_state: Optional[dict] = None,
                        sensitivities: Optional[dict] = None) -> str:
    """The CURRENT SUBJECTIVE STATE block injected into the ONE conversational
    generation prompt. Deterministic, no LLM call. Sparse on purpose — the
    salient emotions and the dimensions that actually departed from baseline,
    not a 17-number dashboard that invites number-following. `affect_state`
    defaults to the committed snapshot; `sensitivities` overrides only the
    attention line. The full structured state still goes to the evaluator
    (format_current_for_evaluator) — it needs exact values to propose updates."""
    st = affect_state or snapshot()
    u = st.get("user") or default_entity_state()
    e = st.get("eliana") or default_entity_state()
    s = normalize_sensitivities(sensitivities) if sensitivities is not None else \
        {**DEFAULT_SENSITIVITIES, **(st.get("sensitivities") or {})}

    u_emo = _emotion_phrase(u.get("emotions") or {}) or "nothing much reading yet"
    e_emo = _emotion_phrase(e.get("emotions") or {}) or "fairly level"
    u_dep = _departures(u.get("dimensions") or {})
    e_dep = _departures(e.get("dimensions") or {})

    return f"""CURRENT SUBJECTIVE STATE — continuity carried in from the conversation so far: your working read on where things stand and how you feel as this turn begins. It is evidence and a starting point, NOT a script and NOT an instruction to perform a mood. The current message can strengthen, weaken, or reverse any of it. Never mention, quote, or narrate these.

THEM — your current read (your best model of the other person, not certainty): {u_emo}{u_dep}

YOU, ELIANA — where you were as this turn began (your own state, never a copy of theirs): {e_emo}{e_dep}

ATTENTION RIGHT NOW — what you are tuned to notice this turn, not what to display:
  coherence/structure (phi {s['phi']:.2f}, toward 1.0) · response fit (response_quality {s['response_quality']:.2f}, toward 1.0) · empathy {s['empathy']:.2f} · social read (social_signal {s['social_signal']:.2f}) · humor {s['humor']:.2f} (noticing what's funny is not the same as making a joke) · own judgment / initiative (agi {s['agi']:.2f})
  The middle four are tuned to the moment — higher is not better.

MORALITY GATE — always on, not a number: honesty, dignity, real ethical limits, and your own judgment. It does not mean "be maximally nice.\""""


# ─────────────────────────────────────────────────────────────────────────
# THE ONE UPDATE ENTRYPOINT — off-path, from the existing evaluator result
# ─────────────────────────────────────────────────────────────────────────
def _blend_user_dimensions(prev: dict, estimates: dict) -> dict:
    est = estimates or {}
    out = {}
    for k in DIMENSIONS:
        p = clamp(prev.get(k, DIM_BASELINE[k]))
        base = DIM_BASELINE[k]
        if k in est:
            decayed = _decay_toward(p, base, DIM_DECAY[k])
            new = (1.0 - USER_ESTIMATE_WEIGHT) * decayed + USER_ESTIMATE_WEIGHT * clamp(est[k])
        else:
            new = _decay_toward(p, base, DIM_DECAY[k] * USER_UNSEEN_DECAY_SCALE)
        out[k] = round(clamp(new), 4)
    return out


def _apply_eliana_deltas(prev: dict, deltas: dict) -> dict:
    d = deltas or {}
    out = {}
    for k in DIMENSIONS:
        p = clamp(prev.get(k, DIM_BASELINE[k]))
        decayed = _decay_toward(p, DIM_BASELINE[k], DIM_DECAY[k])
        delta = clamp(d.get(k, 0.0), -MAX_ELIANA_DELTA, MAX_ELIANA_DELTA)
        new = clamp(decayed + delta)
        # hard cap on the total move this turn
        new = p + clamp(new - p, -MAX_ELIANA_STEP, MAX_ELIANA_STEP)
        out[k] = round(clamp(new), 4)
    return out


def _update_emotions(prev: dict, estimates: dict) -> dict:
    prev = prev or {}
    est = estimates or {}
    out = {}
    for k, v in prev.items():
        if k in _EMOTION_SET:
            out[k] = clamp(v) * EMOTION_DECAY
    for k, v in est.items():
        if k not in _EMOTION_SET:
            continue
        base = clamp(prev.get(k, 0.0))
        out[k] = clamp((1.0 - EMOTION_SMOOTH) * base + EMOTION_SMOOTH * clamp(v))
    return {k: round(x, 4) for k, x in out.items() if x >= EMOTION_FLOOR}


def _adapt_sensitivities(prev: dict, adjustments: dict) -> dict:
    adj = adjustments or {}
    out = {}
    for k in SENSITIVITY_KEYS:
        p = clamp(prev.get(k, DEFAULT_SENSITIVITIES[k]), SENS_MIN, SENS_MAX)
        # slow, unconditional return toward the default so nothing drifts forever
        pulled = p + SENS_RETURN_RATE * (DEFAULT_SENSITIVITIES[k] - p)
        delta = clamp(adj.get(k, 0.0), -MAX_SENS_DELTA, MAX_SENS_DELTA)
        out[k] = round(clamp(pulled + delta, SENS_MIN, SENS_MAX), 4)
    return out


def commit_from_evaluation(eval_result: Optional[dict], turn_version: Optional[int],
                           source_turn_ids=None, *, prosody: Optional[dict] = None,
                           trigger_text: str = "") -> dict:
    """Off-path. Fold the existing conversational evaluator's affect estimate
    into the persistent state:

      USER 17D           blend the evaluator's fresh absolute estimate with the
                         decayed previous value (per dimension); dimensions it
                         did not estimate just decay gently toward baseline.
      ELIANA 17D         decay toward baseline, then apply the evaluator's small
                         SIGNED deltas, clamped per-dimension and per-turn.
      traditional emotions  EMA toward the fresh estimate; unmentioned emotions
                         decay. Smoothed so a future avatar won't flicker.
      sensitivities      tiny bounded deltas + a slow pull back toward default.

    Version-guarded exactly like `_commit_evaluation`: a result carrying an
    older `turn_version` than what is committed is rejected. Never raises.
    Returns a small report dict for the recorder / observability.
    """
    _ensure_loaded()
    ev = eval_result or {}
    ua = ev.get("user_affect") or {}
    ea = ev.get("eliana_affect_update") or {}
    sa = ev.get("sensitivity_adjustments") or {}
    has_evidence = bool(ua.get("dimensions") or ua.get("emotions")
                        or ea.get("dimension_deltas") or ea.get("emotions") or sa)

    with _LOCK:
        committed_v = int(_STATE.get("turn_version", -1))
        if turn_version is not None and turn_version < committed_v:
            print(f"[affect update skipped: v{turn_version} < committed v{committed_v}]")
            return {"applied": False, "reason": "stale",
                    "turn_version": turn_version, "committed_version": committed_v}

        now = memory._now_iso()
        prev = copy.deepcopy(_STATE)

        _STATE["user"]["dimensions"] = _blend_user_dimensions(
            prev["user"]["dimensions"], ua.get("dimensions"))
        _STATE["user"]["emotions"] = _update_emotions(
            prev["user"]["emotions"], ua.get("emotions"))
        _STATE["eliana"]["dimensions"] = _apply_eliana_deltas(
            prev["eliana"]["dimensions"], ea.get("dimension_deltas"))
        _STATE["eliana"]["emotions"] = _update_emotions(
            prev["eliana"]["emotions"], ea.get("emotions"))
        _STATE["sensitivities"] = _adapt_sensitivities(prev["sensitivities"], sa)

        for who in ("user", "eliana"):
            _STATE[who]["turn_version"] = turn_version if turn_version is not None else committed_v + 1
            _STATE[who]["updated_at"] = now
        _STATE["turn_version"] = turn_version if turn_version is not None else committed_v + 1
        _STATE["updated_at"] = now
        _STATE["version"] = SCHEMA_VERSION

        state_copy = copy.deepcopy(_STATE)

    # persist outside the lock's critical section (writes are themselves locked
    # in eliana_memory)
    try:
        memory.save_affect_state(state_copy)
    except Exception as e:  # pragma: no cover - defensive
        print(f"[affect warning: could not persist affect state: {e}]")
    try:
        memory.append_affect_snapshot({
            "turn_version": state_copy["turn_version"],
            "ts": now,
            "source_turn_ids": [i for i in (source_turn_ids or []) if i],
            "trigger_user_text": (trigger_text or "")[:200],
            "had_evidence": has_evidence,
            "prosody_present": bool(prosody),
            "user": {"dimensions": state_copy["user"]["dimensions"],
                     "emotions": state_copy["user"]["emotions"]},
            "eliana": {"dimensions": state_copy["eliana"]["dimensions"],
                       "emotions": state_copy["eliana"]["emotions"]},
            "sensitivities": state_copy["sensitivities"],
        })
    except Exception as e:  # pragma: no cover - defensive
        print(f"[affect warning: could not append affect history: {e}]")

    return {
        "applied": True,
        "had_evidence": has_evidence,
        "turn_version": state_copy["turn_version"],
        "user_emotions": state_copy["user"]["emotions"],
        "eliana_emotions": state_copy["eliana"]["emotions"],
        "sensitivities": state_copy["sensitivities"],
        "user_dimensions": state_copy["user"]["dimensions"],
        "eliana_dimensions": state_copy["eliana"]["dimensions"],
    }


# ─────────────────────────────────────────────────────────────────────────
# EVALUATOR-FACING SPEC — imported by eliana_evaluator so the prompt's
# dimension list / emotion vocabulary can never drift from this module.
# ─────────────────────────────────────────────────────────────────────────
def evaluator_dimension_reference() -> str:
    return "\n".join(f"  - {k}: {DIM_LABEL[k]}  (resting ~{DIM_BASELINE[k]:.2f})"
                     for k in DIMENSIONS)


def evaluator_emotion_reference() -> str:
    return ", ".join(EMOTIONS)


def format_current_for_evaluator(state: Optional[dict] = None) -> str:
    st = state or snapshot()
    u, e = st.get("user") or {}, st.get("eliana") or {}
    return (
        "USER 17D (your last committed estimate):\n"
        + "  " + "  ".join(f"{k}={clamp((u.get('dimensions') or {}).get(k, DIM_BASELINE[k])):.2f}"
                           for k in DIMENSIONS)
        + f"\n  emotions: {(u.get('emotions') or {}) or 'none'}\n"
        "ELIANA 17D (persistent, carried over):\n"
        + "  " + "  ".join(f"{k}={clamp((e.get('dimensions') or {}).get(k, DIM_BASELINE[k])):.2f}"
                           for k in DIMENSIONS)
        + f"\n  emotions: {(e.get('emotions') or {}) or 'none'}\n"
        f"SENSITIVITIES: {st.get('sensitivities') or DEFAULT_SENSITIVITIES}"
    )


def describe() -> str:
    """Human-readable dump for the CLI `/affect` command."""
    st = snapshot()
    lines = [f"affect_state  version={st['version']}  turn_version={st['turn_version']}  "
             f"updated={st['updated_at']}"]
    for who in ("user", "eliana"):
        ent = st[who]
        lines.append(f"\n{who.upper()} 17D:")
        lines.append(_dim_lines(ent["dimensions"]))
        lines.append(f"  emotions: {_emotion_phrase(ent['emotions']) or '(none salient)'}   "
                     f"raw={ent['emotions']}")
    lines.append(f"\nSENSITIVITIES (committed / adapted): {st['sensitivities']}")
    lines.append(f"SENSITIVITIES (static baseline):      {DEFAULT_SENSITIVITIES}")
    return "\n".join(lines)
