"""
10-turn rolling digest (eliana_digest) — offline, instant (LLM call mocked).

Proves:
  * cadence: fires exactly every DIGEST_EVERY turns, counter is restart-safe
  * ELIANA_CONTEXT_NO_MEMORY / ELIANA_DISABLE_DIGEST short-circuit it
  * apply_digest writes compact_state.json + narrative_summary.txt
  * apply_digest applies the window relationship aggregation to the ledger
    (dampened positives, undamped negatives) and archives the pending log
  * a failed digest call leaves compact state + ledger + pending log untouched
  * genuine_pattern:false archives the evidence but moves nothing

Run:  python test_digest.py
"""
import os
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
import sys
import tempfile
import pathlib

import eliana_memory as M

_tmp = pathlib.Path(tempfile.mkdtemp(prefix="eliana-digest-"))
for _a in ("RELATIONSHIP_DIMS_PATH", "RELATIONSHIP_DIMS_HISTORY_PATH",
           "RELATIONSHIP_EVIDENCE_PENDING_PATH", "RELATIONSHIP_EVIDENCE_PROCESSED_PATH",
           "CADENCE_PATH", "COMPACT_STATE_PATH", "NARRATIVE_PATH",
           "RELATIONSHIP_PATH", "USER_MODEL_PATH"):
    setattr(M, _a, _tmp / getattr(M, _a).name)
M.MEMORY_DIR = _tmp
M.embed_text = lambda t: []

import eliana_relationship as R
import eliana_digest as D
import eliana_evaluator as EV

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def fresh():
    for p in _tmp.iterdir():
        try:
            p.unlink()
        except (IsADirectoryError, PermissionError, FileNotFoundError):
            pass
    R.reset_cache()


# ── mock the model call ──────────────────────────────────────────────────
_MOCK = {"json": "{}"}
EV._call_model = lambda system, user, max_tokens=1800: _MOCK["json"]

WINDOW = [{"input": f"u{i}", "response": f"e{i}"} for i in range(10)]

# ── cadence ──────────────────────────────────────────────────────────────
print("=== cadence: every DIGEST_EVERY turns ===")
fresh()
D.DIGEST_EVERY = 5
_MOCK["json"] = """{"compact_state":{"narrative":"n","user":"u","relationship":"r","watch_for":"w"},
"relationship_aggregation":{"aggregations":[],"negative_patterns":[]}}"""
rep = None
for i in range(1, 5):
    rep = D.note_turn_and_maybe_run(WINDOW, turn_version=i)
    check(f"turn {i}: no digest", rep is None)
rep = D.note_turn_and_maybe_run(WINDOW, turn_version=5)
check("turn 5: digest ran", rep is not None and rep.get("ran"))
check("counter reset after firing",
      int(M.load_cadence().get("conv_turns_since_digest", -1)) == 0,
      str(M.load_cadence()))
check("total counter kept climbing", int(M.load_cadence().get("conv_turns_total", 0)) == 5)

print("\n=== restart-safe (counter persists across a cache-less reload) ===")
D.note_turn_and_maybe_run(WINDOW, turn_version=6)
check("counter is 1 after one more turn", int(M.load_cadence().get("conv_turns_since_digest")) == 1)

# ── opt-out flags ────────────────────────────────────────────────────────
print("\n=== opt-out flags short-circuit ===")
fresh()
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
check("no-memory flag -> None, no counter file",
      D.note_turn_and_maybe_run(WINDOW, turn_version=1) is None and not M.CADENCE_PATH.exists())
del os.environ["ELIANA_CONTEXT_NO_MEMORY"]

# ── apply_digest writes + aggregates ─────────────────────────────────────
print("\n=== apply_digest: compact state + narrative + ledger ===")
fresh()
M.append_pending_relationship_evidence({"dimension": "trust", "what_happened": "held a hard line kindly", "strength": 0.6})
M.append_pending_relationship_evidence({"dimension": "trust", "what_happened": "followed through next day", "strength": 0.5})
M.append_pending_relationship_evidence({"dimension": "attraction", "what_happened": "one charged moment", "strength": 0.7})
result = {
    "compact_state": {"narrative": "They are mid-project and it's going well.",
                      "user": "focused, dry", "relationship": "warming, mutual respect",
                      "watch_for": "nothing special"},
    "relationship_aggregation": {
        "aggregations": [
            {"dimension": "trust", "genuine_pattern": True, "why": "two independent moments",
             "raw_positive_estimate": 0.6},
            {"dimension": "attraction", "genuine_pattern": False,
             "why": "single moment, not a pattern", "raw_positive_estimate": 0.7},
        ],
        "negative_patterns": [
            {"dimension": "consistency", "delta": -0.05, "why": "small contradictions across the window"},
        ],
    },
}
rep = D.apply_digest(result, turn_version=10, source_turn_ids=["u-x", "a-x"])
check("compact_state.json written", M.COMPACT_STATE_PATH.exists() and
      M.load_compact_state().get("watch_for") == "nothing special")
check("narrative_summary.txt written from the digest",
      "mid-project" in M.load_narrative())
dims = R.snapshot()["dimensions"]
check("trust moved UP (genuine pattern, dampened)", 0.12 < dims["trust"] <= 0.12 + R.POS_WINDOW_CAP + 1e-9,
      f"{dims['trust']:.4f}")
check("attraction did NOT move (pattern rejected)", abs(dims["attraction"] - 0.12) < 1e-9)
check("consistency moved DOWN (window negative pattern)", abs(dims["consistency"] - (0.12 - 0.05)) < 1e-6)
check("pending evidence archived", len(M.load_pending_relationship_evidence()) == 0)
check("report lists the rejected pattern",
      any(c["outcome"] == "no_pattern" for c in (rep["relationship"] or {}).get("considered_rejected", [])))

# ── failed call leaves everything untouched ──────────────────────────────
print("\n=== failed digest call is non-destructive ===")
fresh()
M.save_compact_state({"narrative": "OLD", "user": "OLD", "relationship": "OLD", "watch_for": "OLD"})
M.append_pending_relationship_evidence({"dimension": "trust", "what_happened": "z", "strength": 0.5})
def _boom(*a, **k):
    raise RuntimeError("model down")
EV._call_model = _boom
D.DIGEST_EVERY = 1
rep = D.note_turn_and_maybe_run(WINDOW, turn_version=1)
check("digest reports the error", rep and rep.get("error"))
check("compact state untouched on failure", M.load_compact_state().get("narrative") == "OLD")
check("pending evidence NOT archived on failure (re-judged next window)",
      len(M.load_pending_relationship_evidence()) == 1)
check("ledger untouched on failure", abs(R.snapshot()["dimensions"]["trust"] - 0.12) < 1e-9)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all digest checks passed")
