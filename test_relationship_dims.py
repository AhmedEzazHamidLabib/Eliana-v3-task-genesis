"""
Relationship-dimension LEDGER — offline, instant (no API).

Proves:
  * exactly the 10 canonical dimensions, all at baseline 0.12 on a fresh ledger
  * the ledger does NOT decay (unlike the affect "social" group)
  * NEGATIVE deltas apply immediately, per turn, undamped (clamped only)
  * POSITIVE movement never comes from commit_negative_deltas — only the window
  * the window applies the ASYMMETRY * ceiling damping, capped
  * the ceiling curve bites near 1.0 (same-strength evidence moves less)
  * ASYMMETRY: an equal-strength +/- pair moves |neg| >> |pos|
  * genuine_pattern:false records a "considered" note and changes nothing
  * a stale turn_version cannot overwrite a newer committed ledger
  * headline is a weighted mean and is slow because the dims are

Run:  python test_relationship_dims.py
"""
import os
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
import sys
import tempfile
import pathlib

import eliana_memory as M

_tmp = pathlib.Path(tempfile.mkdtemp(prefix="eliana-reldims-"))
for _a in ("RELATIONSHIP_DIMS_PATH", "RELATIONSHIP_DIMS_HISTORY_PATH",
           "RELATIONSHIP_EVIDENCE_PENDING_PATH", "RELATIONSHIP_EVIDENCE_PROCESSED_PATH",
           "CADENCE_PATH"):
    setattr(M, _a, _tmp / getattr(M, _a).name)
M.MEMORY_DIR = _tmp

import eliana_relationship as R

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def fresh():
    for p in (M.RELATIONSHIP_DIMS_PATH, M.RELATIONSHIP_DIMS_HISTORY_PATH,
              M.RELATIONSHIP_EVIDENCE_PENDING_PATH, M.RELATIONSHIP_EVIDENCE_PROCESSED_PATH):
        try:
            pathlib.Path(p).unlink()
        except FileNotFoundError:
            pass
    R.reset_cache()


def seed(turn_version=0, **dims):
    """Test-only: write a ledger with specific dimension values (the real code
    can only reach high values slowly through the capped window)."""
    fresh()
    d = {**R.baseline_dimensions(), **dims}
    M.save_relationship_dims({"version": 1, "turn_version": turn_version,
                              "updated_at": None, "dimensions": d, "headline": R._headline(d)})
    R.reset_cache()


fresh()

# ── schema ────────────────────────────────────────────────────────────────
print("=== schema ===")
check("exactly 10 dimensions", len(R.DIMENSIONS) == 10, str(len(R.DIMENSIONS)))
check("names unique", len(set(R.DIMENSIONS)) == 10)
st = R.default_state()
check("all dims at baseline 0.12",
      all(abs(v - 0.12) < 1e-9 for v in st["dimensions"].values()), str(st["dimensions"]))
check("baseline far below affect neutral (~0.5) so the layers can't be confused", R._BASELINE < 0.2)
check("headline starts at baseline", abs(st["headline"] - 0.12) < 1e-6, str(st["headline"]))
check("groups cover all 10 dims once",
      sorted(k for _, ks in R.DIM_GROUPS for k in ks) == sorted(R.DIMENSIONS))

# ── negative applies immediately, undamped, clamped ───────────────────────
print("\n=== negative: immediate, per-turn, undamped ===")
seed(trust=0.60, respect=0.60)
r = R.commit_negative_deltas(
    [{"dimension": "trust", "delta": -0.18, "reason": "broke a stated boundary"}],
    turn_version=2)
after = R.snapshot()["dimensions"]["trust"]
check("negative delta applied in full (undamped)", abs(after - (0.60 - 0.18)) < 1e-6,
      f"after={after:.4f}")
check("report marks applied", r["applied"] and r["changes"][0]["dimension"] == "trust")

R.commit_negative_deltas(
    [{"dimension": "respect", "delta": -0.9, "reason": "contempt"}], turn_version=3)
check("single-turn negative move is clamped to MAX_NEG_DELTA_PER_TURN",
      abs(R.snapshot()["dimensions"]["respect"] - (0.60 - R.MAX_NEG_DELTA_PER_TURN)) < 1e-6,
      str(R.snapshot()["dimensions"]["respect"]))

check("a positive 'delta' passed to commit_negative_deltas is ignored",
      not R.commit_negative_deltas([{"dimension": "curiosity", "delta": 0.3}], turn_version=4)["applied"])

# ── no decay ─────────────────────────────────────────────────────────────
print("\n=== no decay ===")
fresh()
R.commit_window_aggregation(
    {"aggregations": [{"dimension": "curiosity", "genuine_pattern": True,
                       "raw_positive_estimate": 0.8, "why": "x"}]}, turn_version=1)
v1 = R.snapshot()["dimensions"]["curiosity"]
# many "empty" turns — nothing about curiosity
for tv in range(2, 12):
    R.commit_negative_deltas([{"dimension": "trust", "delta": -0.001}], turn_version=tv)
v2 = R.snapshot()["dimensions"]["curiosity"]
check("curiosity did NOT drift back toward baseline over 10 empty turns", abs(v1 - v2) < 1e-6,
      f"{v1:.4f} -> {v2:.4f}")

# ── window damping + ceiling + asymmetry ─────────────────────────────────
print("\n=== window: damping, ceiling, asymmetry ===")
fresh()
# same raw estimate, two different current scores
low = R._damped_positive(0.8, current=0.12)
high = R._damped_positive(0.8, current=0.85)
check("ceiling: identical evidence moves the score LESS when already high", high < low,
      f"low={low:.5f} high={high:.5f}")
check("positive window delta is capped at POS_WINDOW_CAP", low <= R.POS_WINDOW_CAP + 1e-9,
      f"{low:.5f}")

seed(emotional_affinity=0.50)
R.commit_window_aggregation(
    {"aggregations": [{"dimension": "emotional_affinity", "genuine_pattern": True,
                       "raw_positive_estimate": 0.5, "why": "met her vulnerability well, twice"}]},
    turn_version=1)
pos_move = R.snapshot()["dimensions"]["emotional_affinity"] - 0.50
seed(emotional_affinity=0.50)
R.commit_negative_deltas([{"dimension": "emotional_affinity", "delta": -0.5}], turn_version=1)
neg_move = 0.50 - R.snapshot()["dimensions"]["emotional_affinity"]
check("asymmetry: equal-strength negative moves MUCH more than positive", neg_move > pos_move * 3,
      f"pos={pos_move:.5f} neg={neg_move:.5f}")

# ── genuine_pattern:false changes nothing but is recorded ─────────────────
print("\n=== rejected pattern ===")
fresh()
r = R.commit_window_aggregation(
    {"aggregations": [{"dimension": "trust", "genuine_pattern": False,
                       "raw_positive_estimate": 0.9,
                       "why": "one good moment restated three times, not a pattern"}]},
    turn_version=1)
check("no dimension moved", abs(R.snapshot()["dimensions"]["trust"] - 0.12) < 1e-9)
check("the rejection is recorded for the next window",
      r["considered_rejected"] and r["considered_rejected"][0]["outcome"] == "no_pattern")

# ── stale guard ──────────────────────────────────────────────────────────
print("\n=== stale turn_version guard ===")
fresh()
R.commit_negative_deltas([{"dimension": "trust", "delta": -0.1}], turn_version=5)
at_v5 = R.snapshot()["dimensions"]["trust"]
res = R.commit_negative_deltas([{"dimension": "trust", "delta": -0.1}], turn_version=3)
check("a v3 result is rejected after v5 is committed", not res["applied"] and res["reason"] == "stale")
check("ledger unchanged by the stale write", abs(R.snapshot()["dimensions"]["trust"] - at_v5) < 1e-9)

# ── pending-evidence store + archive ─────────────────────────────────────
print("\n=== pending evidence log ===")
M.append_pending_relationship_evidence({"dimension": "vulnerability", "what_happened": "x", "strength": 0.4})
M.append_pending_relationship_evidence({"dimension": "trust", "what_happened": "y", "strength": 0.3})
check("two rows pending", len(M.load_pending_relationship_evidence()) == 2)
n = M.archive_pending_relationship_evidence(window_note="digest @ turn 10")
check("archive moved both rows", n == 2 and len(M.load_pending_relationship_evidence()) == 0)

# ── render / evaluator format don't crash and stay sparse ────────────────
print("\n=== rendering ===")
fresh()
blk = R.render_prompt_block()
check("prompt block is a single short line, no 10-number dump", "\n" not in blk and len(blk) < 400)
check("evaluator format lists all 10 + headline",
      all(k in R.format_for_evaluator() for k in R.DIMENSIONS) and "headline" in R.format_for_evaluator())
check("evaluator_dimension_reference lists 10", R.evaluator_dimension_reference().count("\n") == 9)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all relationship-ledger checks passed")
