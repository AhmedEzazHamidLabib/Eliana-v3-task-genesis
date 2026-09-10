#!/usr/bin/env python3
"""
validate_beats.py -- lint the Eden beat definitions.

Usage:
    python validate_beats.py                     # ui/eden_mode/beats.toml
    python validate_beats.py path/to/other.toml

Exit code 0 = valid (warnings allowed), 1 = invalid (missing/bad fields,
duplicate ids, bad references, unparseable TOML, missing file).
Run --strict to make warnings fail too (pre-commit / CI).

This checks the AUTHORING file (TOML). The engine (executor._load_eden_beats)
normalises the same file into its canonical structure at runtime; this script
and that function are the only two places that know the file is TOML.
"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent / "ui" / "eden_mode" / "beats.toml"

SCHEMA_VERSION = 1

# field -> (required, type, may_be_empty)
FIELDS: dict[str, tuple[bool, type, bool]] = {
    "id":               (True,  str, False),
    "title":            (True,  str, False),
    "turn_budget":      (True,  int, False),
    "player_objective": (True,  str, False),
    "player_hint":      (True,  str, True),   # key required, value may be ""
    "adam_wants":       (True,  str, False),
    "eliana_awareness": (True,  str, False),
    "disposition":      (True,  str, False),
    "fulfilment":       (True,  str, False),
    "on_success_note":  (True,  str, False),
    "on_failure_note":  (True,  str, False),
    "ui_success":       (True,  str, False),
    "ui_failure":       (True,  str, False),
}
# optional forward-looking keys that point at other beat ids (checked if present)
REFERENCE_FIELDS = ("requires", "unlocks", "next")
KNOWN_FIELDS = set(FIELDS) | set(REFERENCE_FIELDS)

ID_RE = re.compile(r"^[a-z0-9_]+$")
TURN_BUDGET_HARD = range(1, 41)
TURN_BUDGET_SOFT = range(8, 17)
OBJECTIVE_SOFT_WORDS = 14


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def ok(self, strict: bool) -> bool:
        return not self.errors and (not self.warnings or not strict)


def _closest(name: str, pool) -> str | None:
    import difflib
    m = difflib.get_close_matches(name, list(pool), n=1, cutoff=0.7)
    return m[0] if m else None


def validate(path: Path, strict: bool = False) -> Report:
    r = Report()
    try:
        with path.open("rb") as fh:
            doc = tomllib.load(fh)
    except FileNotFoundError:
        r.err(f"file not found: {path}")
        return r
    except tomllib.TOMLDecodeError as e:
        r.err(f"not valid TOML: {e}")
        return r

    # schema_version
    sv = doc.get("schema_version")
    if sv is None:
        r.err("missing top-level 'schema_version'")
    elif not isinstance(sv, int) or isinstance(sv, bool):
        r.err(f"'schema_version' must be an integer (got {sv!r})")
    elif sv != SCHEMA_VERSION:
        r.err(f"'schema_version' is {sv}; this validator understands {SCHEMA_VERSION}")

    beats = doc.get("beats")
    if beats is None:
        r.err("no [[beats]] defined")
        return r
    if not isinstance(beats, list) or not beats:
        r.err("'beats' must be a non-empty array of tables ([[beats]])")
        return r

    seen_ids: dict[str, int] = {}
    all_ids: set[str] = set()
    for i, b in enumerate(beats, 1):
        if not isinstance(b, dict):
            r.err(f"beat #{i}: not a table")
            continue
        bid = b.get("id")
        label = f"beat #{i}" if not isinstance(bid, str) or not bid else f"'{bid}'"

        # required present
        for f, (req, _typ, _empty) in FIELDS.items():
            if req and f not in b:
                r.err(f"{label}: missing required field '{f}'")

        # types + emptiness
        for f, (_req, typ, may_empty) in FIELDS.items():
            if f not in b:
                continue
            v = b[f]
            if typ is int:
                if not isinstance(v, int) or isinstance(v, bool):
                    r.err(f"{label}: '{f}' must be an integer (got {v!r})")
                elif f == "turn_budget" and v not in TURN_BUDGET_HARD:
                    r.err(f"{label}: 'turn_budget' must be in 1..40 (got {v})")
                elif f == "turn_budget" and v not in TURN_BUDGET_SOFT:
                    r.warn(f"{label}: 'turn_budget' is {v} -- 8..16 is the tested range")
            elif typ is str:
                if not isinstance(v, str):
                    r.err(f"{label}: '{f}' must be a string (got {type(v).__name__})")
                elif not may_empty and not v.strip():
                    r.err(f"{label}: '{f}' is empty")
                elif "\\n" in v:
                    r.warn(f"{label}: '{f}' contains a literal '\\n' -- did a JSON value get pasted in?")

        # id format
        if isinstance(bid, str) and bid and not ID_RE.match(bid):
            r.err(f"{label}: id must match [a-z0-9_]+ ")

        # duplicate ids
        if isinstance(bid, str) and bid:
            if bid in seen_ids:
                r.err(f"duplicate beat id '{bid}' (beats {seen_ids[bid]} and {i})")
            else:
                seen_ids[bid] = i
                all_ids.add(bid)

        # objective length nudge
        po = b.get("player_objective")
        if isinstance(po, str) and len(po.split()) > OBJECTIVE_SOFT_WORDS:
            r.warn(f"{label}: 'player_objective' is {len(po.split())} words -- "
                   f"aim for under {OBJECTIVE_SOFT_WORDS} so it reads at a glance")

        # unknown fields
        for f in b:
            if f not in KNOWN_FIELDS:
                hint = _closest(f, KNOWN_FIELDS)
                r.warn(f"{label}: unknown field '{f}'"
                       + (f" -- typo for '{hint}'?" if hint else ""))

    # references / transitions resolve to real ids
    for i, b in enumerate(beats, 1):
        if not isinstance(b, dict):
            continue
        bid = b.get("id")
        label = f"beat #{i}" if not isinstance(bid, str) or not bid else f"'{bid}'"
        for f in REFERENCE_FIELDS:
            if f not in b:
                continue
            targets = b[f] if isinstance(b[f], list) else [b[f]]
            for t in targets:
                if t == bid:
                    r.err(f"{label}: '{f}' points at itself")
                elif t not in all_ids:
                    r.err(f"{label}: '{f}' -> unknown beat id {t!r}")

    return r


def main(argv: list[str]) -> int:
    strict = "--strict" in argv
    args = [a for a in argv if not a.startswith("-")]
    path = Path(args[0]) if args else DEFAULT_PATH

    r = validate(path, strict=strict)

    try:
        with path.open("rb") as fh:
            n = len((tomllib.load(fh).get("beats") or []))
        head = f"{path.name} -- {n} beat{'s' if n != 1 else ''}"
    except Exception:
        head = f"{path.name}"
    print(head)

    for e in r.errors:
        print(f"  [ERROR] {e}")
    for w in r.warnings:
        print(f"  [warn]  {w}")

    if r.ok(strict):
        tail = "OK" + (f" -- {len(r.warnings)} warning(s)" if r.warnings else "")
        print(tail)
        return 0
    print(f"FAILED -- {len(r.errors)} error(s), {len(r.warnings)} warning(s)")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
