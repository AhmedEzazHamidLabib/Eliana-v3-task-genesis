"""
eliana_relationship.py — the canonical RELATIONSHIP-DIMENSION ledger.

This is NOT the affect layer. `eliana_affect.py`'s five "social" dimensions
(social_warmth / social_closeness / trust_safety / respect_regard / conflict)
are momentary feeling — they decay back to a neutral resting value within a
few turns. THIS module is the opposite: a slow, accumulating record of what
the relationship has actually *earned* over real time, and it does NOT decay.

    10 dimensions (ELIANA_STORY_ARCHITECTURE.md §5), 0.00 .. 1.00, no decay:

      trust                  Adam is reliable and psychologically safe
      respect                he treats Eliana as an autonomous person
      curiosity              how much she wants to keep discovering him
      attraction             emergent romantic / physical pull
      intellectual_affinity  thinking together is rewarding
      emotional_affinity     emotional contact feels meaningful
      consistency            behaviour matches stated values over time
      vulnerability          he can expose himself without manipulation
      conflict_recovery      what happens after disagreement or injury
      shared_future_desire   she can imagine choosing a world with him

    relationship (headline)  derived weighted mean of the ten — the number
                             the UI shows large. Never scored directly.

WHY THE ASYMMETRY (see eliana_prompts.RELATIONSHIP_SEVERITY_RATIONALE):
real trust is not won by finding the right words once. So:

  - NEGATIVE movement applies immediately, per turn, undamped (clamped only).
    The per-turn evaluator proposes it (responsibility 9).
  - POSITIVE movement is never applied per turn. The per-turn evaluator only
    *logs* positive evidence (to a pending sidecar). The 10-turn digest call
    (eliana_digest.py) judges whether the logged evidence is a genuine
    sustained pattern and, only then, applies a delta dampened by
    ASYMMETRY_FACTOR and a near-1.0 ceiling curve.

LATENCY CONTRACT — identical to eliana_affect: nothing here makes an LLM
call. The hot path only READS the last committed snapshot. All inference is
upstream (the evaluator / the digest); this module just applies and persists
the numbers it is handed, version-guarded.

Leaf module: imports only eliana_memory. Persistence goes through
eliana_memory (relationship_dims.json + relationship_dims_history.jsonl) so
the standard store-isolation used by the tests / eliana_lab covers it.
"""

from __future__ import annotations

import copy
import threading
from typing import Optional

import eliana_memory as memory

SCHEMA_VERSION = 1

# ─────────────────────────────────────────────────────────────────────────
# THE TEN DIMENSIONS  (key, resting baseline, short evaluator label)
# Baseline 0.12 for all: "just met — nothing earned yet". Deliberately far
# below the affect baselines (~0.50, which mean "neutral feeling") so the two
# layers can never be confused. A dimension sits at its baseline until
# evidence moves it, and — unlike affect — it STAYS wherever evidence left it.
# ─────────────────────────────────────────────────────────────────────────
_BASELINE = 0.12

_DIMENSIONS = [
    ("trust",                 "Adam is reliable and psychologically safe"),
    ("respect",               "Adam treats Eliana as an autonomous person, not a tool"),
    ("curiosity",             "how strongly she wants to keep discovering him"),
    ("attraction",            "emergent romantic / physical pull, where it applies"),
    ("intellectual_affinity", "whether thinking together is genuinely rewarding"),
    ("emotional_affinity",    "whether emotional contact between them feels meaningful"),
    ("consistency",           "whether his behaviour matches his stated values over time"),
    ("vulnerability",         "whether he can expose himself without it being manipulation"),
    ("conflict_recovery",     "what actually happens after disagreement or injury"),
    ("shared_future_desire",  "whether she can imagine choosing a whole world with him"),
]

DIMENSIONS = [d[0] for d in _DIMENSIONS]
DIM_LABEL = {k: v for k, v in _DIMENSIONS}
DIM_BASELINE = {k: _BASELINE for k in DIMENSIONS}
assert len(DIMENSIONS) == 10, "the relationship schema must have exactly 10 dimensions"

# UI grouping (consumed by eliana_ui — kept here so the grouping can't drift
# from the dimension list). The headline `relationship` is shown above these.
DIM_GROUPS = [
    ("how she reads you",        ["trust", "respect", "consistency", "vulnerability"]),
    ("the pull toward you",      ["curiosity", "attraction", "intellectual_affinity", "emotional_affinity"]),
    ("over time / under strain", ["conflict_recovery", "shared_future_desire"]),
]

# Headline weights — Trust / Emotional Affinity / Consistency / Shared-Future
# Desire carry more of the top-line number; the rest are equal. The headline
# is a pure weighted mean (each dimension already carries its own ceiling, so
# the headline inherits the slowness without separate movement logic).
_HEADLINE_WEIGHTS = {
    "trust": 1.5, "emotional_affinity": 1.5, "consistency": 1.5, "shared_future_desire": 1.5,
    "respect": 1.0, "curiosity": 1.0, "attraction": 1.0,
    "intellectual_affinity": 1.0, "vulnerability": 1.0, "conflict_recovery": 1.0,
}

# ─────────────────────────────────────────────────────────────────────────
# THE DAMPENING MATH — starting points, to be re-tuned against real
# transcripts once live (per the design sign-off). NOT permanent defaults.
# ─────────────────────────────────────────────────────────────────────────
ASYMMETRY_FACTOR = 0.35      # positive window delta is ~1/3 as strong as equal-strength negative
CEILING_EXP = 1.5            # ceiling curve: (1 - current_score) ** CEILING_EXP
POS_WINDOW_CAP = 0.03        # hard cap on a single window's applied positive delta, per dimension
MAX_NEG_DELTA_PER_TURN = 0.25  # clamp on |one dimension's negative move| in a single turn
MAX_NEG_WINDOW = 0.20        # clamp on |one dimension's negative move| from a digest window pattern

# env overrides so tuning doesn't need a code edit
import os as _os
def _envf(name: str, default: float) -> float:
    try:
        return float(_os.getenv(name, ""))
    except (TypeError, ValueError):
        return default
ASYMMETRY_FACTOR = _envf("ELIANA_REL_ASYMMETRY", ASYMMETRY_FACTOR)
CEILING_EXP = _envf("ELIANA_REL_CEILING_EXP", CEILING_EXP)
POS_WINDOW_CAP = _envf("ELIANA_REL_POS_CAP", POS_WINDOW_CAP)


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


def baseline_dimensions() -> dict:
    return dict(DIM_BASELINE)


def _headline(dims: dict) -> float:
    tot = wsum = 0.0
    for k in DIMENSIONS:
        w = _HEADLINE_WEIGHTS[k]
        tot += w * clamp(dims.get(k, DIM_BASELINE[k]))
        wsum += w
    return round(tot / wsum, 4) if wsum else _BASELINE


def default_state() -> dict:
    dims = baseline_dimensions()
    return {
        "version": SCHEMA_VERSION,
        "turn_version": -1,
        "updated_at": None,
        "dimensions": dims,
        "headline": _headline(dims),
    }


def _coerce_state(raw: Optional[dict]) -> dict:
    st = default_state()
    if not raw:
        return st
    st["version"] = raw.get("version", SCHEMA_VERSION)
    st["turn_version"] = _as_int(raw.get("turn_version"), -1)
    st["updated_at"] = raw.get("updated_at")
    dims = raw.get("dimensions") or {}
    for k in DIMENSIONS:
        if k in dims:
            st["dimensions"][k] = clamp(dims[k])
    st["headline"] = _headline(st["dimensions"])
    return st


# ─────────────────────────────────────────────────────────────────────────
# module-cached committed state + version guard (mirrors eliana_affect)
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
            raw = memory.load_relationship_dims()
        except Exception as e:  # pragma: no cover - defensive
            print(f"[relationship warning: could not load ledger: {e}]")
            raw = None
        _STATE = _coerce_state(raw)
        _LOADED = True


def reset_cache() -> None:
    """Test / eliana_lab helper: forget the in-process committed state so the
    next access reloads from the (possibly-repointed) disk path."""
    global _STATE, _LOADED
    with _LOCK:
        _STATE, _LOADED = None, False


def snapshot() -> dict:
    _ensure_loaded()
    with _LOCK:
        return copy.deepcopy(_STATE)


load_state = snapshot


def committed_turn_version() -> int:
    _ensure_loaded()
    with _LOCK:
        return int(_STATE.get("turn_version", -1))


def headline() -> float:
    _ensure_loaded()
    with _LOCK:
        return float(_STATE.get("headline", _BASELINE))


# ─────────────────────────────────────────────────────────────────────────
# PROMPT RENDERING — sparse. Headline + only the dimensions that have moved
# off baseline. NOT a ten-number dashboard (that invites number-following).
# ─────────────────────────────────────────────────────────────────────────
_DIM_SHORT = {
    "trust": "trust", "respect": "respect", "curiosity": "curiosity about him",
    "attraction": "attraction", "intellectual_affinity": "thinking-together fit",
    "emotional_affinity": "emotional connection", "consistency": "consistency",
    "vulnerability": "his openness with her", "conflict_recovery": "how conflict repairs",
    "shared_future_desire": "wanting a shared future",
}


def _departures(dims: dict, thresh: float = 0.10, limit: int = 6) -> str:
    out = []
    for k in DIMENSIONS:
        v = clamp(dims.get(k, DIM_BASELINE[k]))
        d = v - DIM_BASELINE[k]
        if abs(d) < thresh:
            continue
        mag = ("markedly" if abs(d) >= 0.45 else "clearly" if abs(d) >= 0.25 else "somewhat")
        out.append((abs(d), f"{_DIM_SHORT.get(k, k)} {'up' if d > 0 else 'down'} {mag}"))
    out.sort(reverse=True)
    picked = [p for _, p in out[:limit]]
    return ", ".join(picked)


def _headline_band(h: float) -> str:
    return ("barely formed" if h < 0.20 else "early" if h < 0.35
            else "real but unproven" if h < 0.55 else "established" if h < 0.75
            else "deep" if h < 0.90 else "near the edge of Pair")


def render_prompt_block(state: Optional[dict] = None) -> str:
    """The compact [HOW SHE STANDS WITH THEM] line injected into the ONE
    conversational generation prompt. Deterministic, no LLM call. This is
    what has actually been *earned* over time — slow-moving, does not decay —
    as distinct from the momentary CURRENT SUBJECTIVE STATE block (affect).
    Never mention, quote, or narrate it."""
    st = state or snapshot()
    dims = st.get("dimensions") or {}
    h = float(st.get("headline", _BASELINE))
    dep = _departures(dims)
    tail = f"; {dep}" if dep else "; nothing has moved far off the start yet"
    return (
        "HOW SHE STANDS WITH THEM — what this relationship has actually earned over time, "
        "carried forward and slow to change (distinct from how she happens to feel this "
        "turn, above). Background, never a target to move: overall ~"
        f"{_headline_band(h)}{tail}."
    )


def format_for_evaluator(state: Optional[dict] = None) -> str:
    """Exact committed values for the per-turn evaluator + the digest. They
    need the numbers to propose signed deltas / judge patterns."""
    st = state or snapshot()
    dims = st.get("dimensions") or {}
    line = "  ".join(f"{k}={clamp(dims.get(k, DIM_BASELINE[k])):.2f}" for k in DIMENSIONS)
    return (f"RELATIONSHIP-DIMENSION LEDGER (committed; 0=nothing, 1=maxed; baseline {_BASELINE:.2f}):\n"
            f"  {line}\n"
            f"  headline relationship = {float(st.get('headline', _BASELINE)):.3f}")


# ─────────────────────────────────────────────────────────────────────────
# APPLY — negative (per-turn, immediate) and window (digest, dampened)
# ─────────────────────────────────────────────────────────────────────────
def _persist_locked(now: str, turn_version: Optional[int], committed_v: int) -> dict:
    for_v = turn_version if turn_version is not None else committed_v + 1
    _STATE["turn_version"] = for_v
    _STATE["updated_at"] = now
    _STATE["version"] = SCHEMA_VERSION
    _STATE["headline"] = _headline(_STATE["dimensions"])
    return copy.deepcopy(_STATE)


def _stale(turn_version: Optional[int]) -> "tuple[bool, int]":
    committed_v = int(_STATE.get("turn_version", -1))
    if turn_version is not None and turn_version < committed_v:
        return True, committed_v
    return False, committed_v


def commit_negative_deltas(deltas, turn_version: Optional[int] = None,
                           source_turn_ids=None, *, kind: str = "negative") -> dict:
    """Per-turn, immediate, undamped (clamped only). `deltas` is a list of
    {dimension, delta, reason}. Positive values are ignored here — positive
    movement only ever happens through the digest window. Version-guarded.
    Never raises. Returns a small report."""
    _ensure_loaded()
    rows = [d for d in (deltas or []) if isinstance(d, dict)]
    src = [i for i in (source_turn_ids or []) if i]
    cap = MAX_NEG_DELTA_PER_TURN if kind == "negative" else MAX_NEG_WINDOW

    with _LOCK:
        stale, committed_v = _stale(turn_version)
        if stale:
            print(f"[relationship: negative update skipped, v{turn_version} < committed v{committed_v}]")
            return {"applied": False, "reason": "stale"}

        now = memory._now_iso()
        prev = copy.deepcopy(_STATE["dimensions"])
        changes = []
        for r in rows:
            k = str(r.get("dimension", "")).strip().lower()
            if k not in DIM_BASELINE:
                continue
            raw = clamp(r.get("delta", 0.0), -1.0, 1.0)
            if raw >= 0:
                continue  # not a negative — ignore (positives go through the window)
            applied = max(raw, -cap)
            before = clamp(prev.get(k, DIM_BASELINE[k]))
            after = clamp(before + applied)
            _STATE["dimensions"][k] = round(after, 4)
            changes.append({"dimension": k, "raw": round(raw, 4), "applied": round(after - before, 4),
                            "before": round(before, 4), "after": round(after, 4),
                            "reason": (r.get("reason") or "")[:240]})

        if not changes:
            return {"applied": False, "reason": "no valid negative deltas"}

        h_before = _headline(prev)
        state_copy = _persist_locked(now, turn_version, committed_v)

    _write_state(state_copy)
    _append_history({
        "turn_version": state_copy["turn_version"], "ts": now, "kind": kind,
        "source_turn_ids": src, "changes": changes,
        "headline_before": round(h_before, 4), "headline_after": state_copy["headline"],
    })
    return {"applied": True, "kind": kind, "changes": changes,
            "headline": state_copy["headline"], "turn_version": state_copy["turn_version"]}


def _damped_positive(raw_estimate: float, current: float) -> float:
    """applied = raw * ASYMMETRY_FACTOR * (1 - current) ** CEILING_EXP, capped."""
    raw = clamp(raw_estimate)
    ceiling = max(0.0, 1.0 - clamp(current)) ** CEILING_EXP
    applied = raw * ASYMMETRY_FACTOR * ceiling
    return round(min(applied, POS_WINDOW_CAP), 5)


def commit_window_aggregation(result: dict, turn_version: Optional[int] = None,
                              source_turn_ids=None) -> dict:
    """Applied by the digest call (eliana_digest.py) once per ~10-turn window.

    `result` shape:
      {
        "aggregations": [
          {"dimension", "genuine_pattern": bool, "why": str,
           "raw_positive_estimate": 0..1}       # the digest's own honest read
        ],
        "negative_patterns": [                    # window-level, invisible per-turn
          {"dimension", "delta": <negative>, "why": str}
        ]
      }

    Positive entries are dampened (ASYMMETRY_FACTOR * ceiling, capped).
    `genuine_pattern:false` entries apply nothing but are recorded so the next
    window is not judged blind. Negative window patterns apply undamped
    (clamped to MAX_NEG_WINDOW). Version-guarded. Never raises."""
    _ensure_loaded()
    res = result or {}
    aggs = [a for a in (res.get("aggregations") or []) if isinstance(a, dict)]
    negs = [n for n in (res.get("negative_patterns") or []) if isinstance(n, dict)]
    src = [i for i in (source_turn_ids or []) if i]

    with _LOCK:
        stale, committed_v = _stale(turn_version)
        if stale:
            print(f"[relationship: window update skipped, v{turn_version} < committed v{committed_v}]")
            return {"applied": False, "reason": "stale"}

        now = memory._now_iso()
        prev = copy.deepcopy(_STATE["dimensions"])
        changes, considered = [], []

        for a in aggs:
            k = str(a.get("dimension", "")).strip().lower()
            if k not in DIM_BASELINE:
                continue
            before = clamp(prev.get(k, DIM_BASELINE[k]))
            if not a.get("genuine_pattern"):
                considered.append({"dimension": k, "outcome": "no_pattern",
                                   "why": (a.get("why") or "")[:240]})
                continue
            applied = _damped_positive(a.get("raw_positive_estimate", 0.0), before)
            if applied <= 0:
                considered.append({"dimension": k, "outcome": "pattern_but_zero_at_ceiling",
                                   "why": (a.get("why") or "")[:240]})
                continue
            after = clamp(before + applied)
            _STATE["dimensions"][k] = round(after, 4)
            changes.append({"dimension": k, "raw": round(clamp(a.get("raw_positive_estimate", 0.0)), 4),
                            "applied": round(after - before, 5), "before": round(before, 4),
                            "after": round(after, 4), "why": (a.get("why") or "")[:240],
                            "factors": {"asymmetry": ASYMMETRY_FACTOR, "ceiling_exp": CEILING_EXP,
                                        "ceiling": round((1.0 - before) ** CEILING_EXP, 4)}})

        for n in negs:
            k = str(n.get("dimension", "")).strip().lower()
            if k not in DIM_BASELINE:
                continue
            raw = clamp(n.get("delta", 0.0), -1.0, 1.0)
            if raw >= 0:
                continue
            applied = max(raw, -MAX_NEG_WINDOW)
            before = clamp(_STATE["dimensions"].get(k, DIM_BASELINE[k]))
            after = clamp(before + applied)
            _STATE["dimensions"][k] = round(after, 4)
            changes.append({"dimension": k, "raw": round(raw, 4), "applied": round(after - before, 5),
                            "before": round(before, 4), "after": round(after, 4),
                            "why": (n.get("why") or "")[:240], "kind": "window_negative"})

        h_before = _headline(prev)
        if not changes and not considered:
            return {"applied": False, "reason": "nothing in window"}
        state_copy = _persist_locked(now, turn_version, committed_v)

    _write_state(state_copy)
    _append_history({
        "turn_version": state_copy["turn_version"], "ts": now, "kind": "window",
        "source_turn_ids": src, "changes": changes, "considered_rejected": considered,
        "headline_before": round(h_before, 4), "headline_after": state_copy["headline"],
    })
    return {"applied": bool(changes), "changes": changes, "considered_rejected": considered,
            "headline": state_copy["headline"], "turn_version": state_copy["turn_version"]}


def commit_from_fragment(fragment: dict, turn_version: Optional[int] = None) -> dict:
    """STUB — Eden -> Tavern hand-off. When the Adam Psychological Fragment
    commit is built (STORY_MODE_ARCHITECTURE_DESIGN.md item 4), it seeds the
    ledger from the fragment's final Eden relationship state instead of
    everyone starting at baseline. Not implemented this pass; the entrypoint
    exists so the wiring site is known."""
    print("[relationship] commit_from_fragment is a stub — Eden hand-off not built yet")
    return {"applied": False, "reason": "not_implemented"}


# ─────────────────────────────────────────────────────────────────────────
# persistence wrappers (all failures non-fatal — same philosophy as affect)
# ─────────────────────────────────────────────────────────────────────────
def _write_state(state_copy: dict) -> None:
    try:
        memory.save_relationship_dims(state_copy)
    except Exception as e:  # pragma: no cover - defensive
        print(f"[relationship warning: could not persist ledger: {e}]")


def _append_history(row: dict) -> None:
    try:
        memory.append_relationship_dims_history(row)
    except Exception as e:  # pragma: no cover - defensive
        print(f"[relationship warning: could not append ledger history: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# evaluator-facing reference — imported by eliana_prompts so the 10-name
# list in the evaluator / digest prompts can never drift from this module.
# ─────────────────────────────────────────────────────────────────────────
def evaluator_dimension_reference() -> str:
    return "\n".join(f"  - {k}: {DIM_LABEL[k]}" for k in DIMENSIONS)


def describe() -> str:
    """Human-readable dump for a CLI `/relationship` command."""
    st = snapshot()
    lines = [f"relationship ledger  version={st['version']}  turn_version={st['turn_version']}  "
             f"updated={st['updated_at']}",
             f"  HEADLINE relationship = {st['headline']:.3f}  ({_headline_band(st['headline'])})"]
    for group, keys in DIM_GROUPS:
        lines.append(f"\n  {group}:")
        for k in keys:
            v = st["dimensions"].get(k, DIM_BASELINE[k])
            lines.append(f"    {k:22} {v:.3f}")
    lines.append(f"\n  tuning: asymmetry={ASYMMETRY_FACTOR}  ceiling_exp={CEILING_EXP}  "
                 f"pos_cap={POS_WINDOW_CAP}")
    return "\n".join(lines)
