"""
test_eden_beats.py - the Eden beats authoring file (ui/eden_mode/beats.toml)
and its validator.

Covers:
  • the real beats.toml passes validate_beats.py (and --strict)
  • executor._load_eden_beats() yields the engine's canonical structure
    (plain dicts, fixed key set, turn_budget coerced to int)
  • the format migration did NOT change beat semantics - the canonical beat 1
    still carries the exact prompt/narrative text
  • the validator actually FAILS on the things it promises to catch
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FAILS = []


def check(name, cond):
    print(("  ok   " if cond else "  FAIL ") + name)
    if not cond:
        FAILS.append(name)


# -- 1. real file validates ------------------------------------------------
print("\n-- 1. beats.toml validates --")
r = subprocess.run([sys.executable, str(ROOT / "validate_beats.py")],
                   capture_output=True, text=True)
print(r.stdout.rstrip())
check("validate_beats.py exits 0 on the real file", r.returncode == 0)
r2 = subprocess.run([sys.executable, str(ROOT / "validate_beats.py"), "--strict"],
                    capture_output=True, text=True)
check("validate_beats.py --strict exits 0 (no warnings either)", r2.returncode == 0)


# -- 2. canonical structure ------------------------------------------------
print("\n-- 2. executor._load_eden_beats() canonical structure --")
import executor as ex

beats = ex._load_eden_beats()
check("returns a non-empty list", isinstance(beats, list) and len(beats) >= 1)
check("first beat id is beat1", beats[0]["id"] == "beat1")

CANON_KEYS = {
    "id", "title", "turn_budget", "player_objective", "player_hint",
    "adam_wants", "eliana_awareness", "disposition", "fulfilment",
    "on_success_note", "on_failure_note", "ui_success", "ui_failure",
}
check("every beat has exactly the canonical key set (no TOML leakage, no extras)",
      all(set(b) == CANON_KEYS for b in beats))
check("turn_budget is an int", all(isinstance(b["turn_budget"], int) for b in beats))
check("string fields are stripped",
      all(v == v.strip() for b in beats for k, v in b.items() if isinstance(v, str)))
check("_eden_beat_def / _first_eden_beat_id agree with the list",
      ex._first_eden_beat_id() == "beat1" and ex._eden_beat_def("beat1")["title"] == "Down to the Water")


# -- 3. migration preserved beat-1 semantics ------------------------------
print("\n-- 3. beat 1 prompt/narrative text unchanged by the format move --")
b1 = beats[0]
check("turn_budget still 12", b1["turn_budget"] == 12)
check("player_objective unchanged",
      b1["player_objective"] == "Get her to come down to the water with you.")
check("adam_wants is one flowing paragraph (no injected newlines)",
      "\n" not in b1["adam_wants"] and b1["adam_wants"].startswith("Adam wants you to come down the slope"))
check("eliana_awareness keeps the 'Compliance and choosing are not the same' line",
      "Compliance and choosing are not the same thing" in b1["eliana_awareness"]
      and "\n" not in b1["eliana_awareness"])
check("disposition keeps the trigger lists intact",
      "What would let you unclench" in b1["disposition"]
      and "repeating the same ask louder" in b1["disposition"]
      and "\n" not in b1["disposition"])
check("fulfilment keeps the 'the move is HERS' tell",
      "the tell is that the move is HERS" in b1["fulfilment"])
check("on_failure_note keeps 'walk back into the trees'",
      "walk back into the trees" in b1["on_failure_note"])
check("ui_success / ui_failure unchanged",
      b1["ui_success"] == "She came down to the water — her call."
      and b1["ui_failure"] == "She walked back into the trees.")

# render still works off the canonical dict
import eliana_prompts as p
_bb = p.render_eden_beat_block({**b1, "status": "open", "turns_used": 4, "failing": False})
check("render_eden_beat_block still produces the Adam-aim block from the canonical beat",
      "WHAT ADAM IS AFTER" in _bb and b1["adam_wants"][:40] in _bb and b1["eliana_awareness"][:40] in _bb)


# -- 4. the validator catches what it promises
print("\n-- 4. validator negative cases --")
import tempfile

BAD = """schema_version = 1
[[beats]]
id = "Beat One"
title = ""
turn_budget = 0
player_objective = "get her to walk the whole way down the long slope to the water with you right now please"
player_hint = ""
adam_wants = "a"
eliana_awarenes = "typo"
disposition = "c"
fulfilment = "d"
on_success_note = "e"
on_failure_note = "f"
ui_success = "g"
ui_failure = "h"
next = "beat_nope"
[[beats]]
id = "beat2"
title = "t"
turn_budget = "12"
player_objective = "ok"
player_hint = ""
adam_wants = "a"
eliana_awareness = "b"
disposition = "c"
fulfilment = "d"
on_success_note = "e"
on_failure_note = "f"
ui_success = "g"
ui_failure = "h"
"""

with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8") as fh:
    fh.write(BAD)
    bad_path = fh.name

rb = subprocess.run([sys.executable, str(ROOT / "validate_beats.py"), bad_path],
                    capture_output=True, text=True)
out = rb.stdout
Path(bad_path).unlink(missing_ok=True)
print(out.rstrip())
check("bad file exits non-zero", rb.returncode == 1)
check("catches missing required field (eliana_awareness)", "missing required field 'eliana_awareness'" in out)
check("catches empty required string (title)", "'title' is empty" in out)
check("catches out-of-range turn_budget (0)", "1..40" in out)
check("catches wrong-typed turn_budget ('12')", "must be an integer" in out)
check("catches bad id format ('Beat One')", "id must match" in out)
check("catches unknown/typo field", "unknown field 'eliana_awarenes'" in out)
check("catches dangling reference (next -> beat_nope)", "unknown beat id 'beat_nope'" in out)
check("nudges over-long player_objective", "reads at a glance" in out)


# -- 5. duplicate-id detection --------------------------------------------
print("\n-- 5. duplicate id --")
DUP = Path(ROOT / "ui" / "eden_mode" / "beats.toml").read_text(encoding="utf-8")
DUP += "\n[[beats]]\n" + "\n".join(
    f'{k} = "x"' for k in
    ["id", "title", "player_objective", "player_hint", "adam_wants", "eliana_awareness",
     "disposition", "fulfilment", "on_success_note", "on_failure_note", "ui_success", "ui_failure"]
).replace('id = "x"', 'id = "beat1"') + "\nturn_budget = 12\n"
with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8") as fh:
    fh.write(DUP)
    dup_path = fh.name
rd = subprocess.run([sys.executable, str(ROOT / "validate_beats.py"), dup_path],
                    capture_output=True, text=True)
Path(dup_path).unlink(missing_ok=True)
check("catches duplicate beat id", "duplicate beat id 'beat1'" in rd.stdout and rd.returncode == 1)


print()
if FAILS:
    print(f"FAILED ({len(FAILS)}): " + "; ".join(FAILS))
    sys.exit(1)
print("test_eden_beats.py -- all checks passed")
