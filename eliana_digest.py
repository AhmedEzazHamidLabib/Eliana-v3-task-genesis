"""
eliana_digest.py — the 10-turn rolling digest.

ONE off-path LLM call every ~10 conversational turns (STORY_ARCHITECTURE_REWORK,
2026-09-10; this is §29.2 "Memory cadence restructure" Track 2, finally built).
It does two jobs in one call, on the same window:

  1. REGENERATE the compact rolling context sidecar
     (eliana_memory/compact_state.json — the [NARRATIVE]/[USER]/[RELATIONSHIP]/
     [WATCH FOR] block the conversational generation prompt consumes). Until
     now this sidecar had no maintainer and fell back to 1-line derivations.

  2. AGGREGATE the per-turn positive relationship-evidence log
     (eliana_memory/relationship_evidence_pending.jsonl, written by the
     per-turn evaluator's responsibility 9) into genuine-sustained-pattern
     verdicts, and apply the DAMPENED positive deltas to the 10-dimension
     ledger (eliana_relationship). Negative window-patterns apply too,
     undamped. Then the pending log is archived.

Fully off-path: nothing here ever blocks a conversational turn. Version-
guarded through eliana_relationship. Failure is non-destructive — on any
error the compact sidecar and the ledger are left exactly as they were.

Dependency direction: executor / eliana_conversational -> eliana_digest ->
{eliana_memory, eliana_relationship, eliana_evaluator (model call only),
eliana_prompts}. Leaf-ish; no cognition beyond this one call.

Narrative-ownership note: between digests the per-turn evaluator still writes
`narrative_summary.txt` (responsibility 3) — bounded drift, the raw 20-message
window covers it. The digest is the authoritative regeneration on its cadence
and writes BOTH compact_state.narrative and narrative_summary.txt so every
consumer sees its version. Collapsing the per-turn narrative write is a
separate follow-up (MASTER_REFACTOR C-3).
"""
from __future__ import annotations

import json
import os
from typing import Optional

import eliana_memory as memory
import eliana_relationship as relationship
import eliana_prompts as _prompts

DIGEST_EVERY = int(os.getenv("ELIANA_DIGEST_EVERY", "10"))   # conversational turns per digest
_CADENCE_KEY = "conv_turns_since_digest"
_CADENCE_TOTAL = "conv_turns_total"


# ═════════════════════════════════════════════════════════════════════════
# prompt input assembly
# ═════════════════════════════════════════════════════════════════════════
def _window_text(history_pairs: list) -> str:
    out = []
    for p in (history_pairs or []):
        u = (p.get("input") or "").strip()
        e = (p.get("response") or "").strip()
        if u:
            out.append(f"USER: {u}")
        if e:
            out.append(f"ELIANA: {e}")
    return "\n".join(out)


def _pending_block(rows: list) -> str:
    if not rows:
        return "(none logged this window)"
    out = []
    for r in rows:
        out.append(f"  - [{r.get('dimension','?')}] strength≈{r.get('strength','?')} :: "
                   f"{(r.get('what_happened') or '').strip()[:400]}")
    return "\n".join(out)


def _build_digest_input(history_pairs: list, pending: list) -> str:
    try:
        narr = memory.load_narrative()
    except Exception:
        narr = ""
    try:
        cs = memory.load_compact_state() or {}
    except Exception:
        cs = {}
    try:
        rel_bullets = "\n".join(f"  - {e.get('text','')}" for e in memory.load_relationship()[:12]
                                if e.get("text")) or "  (none)"
    except Exception:
        rel_bullets = "  (none)"
    try:
        um_bullets = "\n".join(f"  - {e.get('text','')}" for e in memory.load_user_model()[:12]
                               if e.get("text")) or "  (none)"
    except Exception:
        um_bullets = "  (none)"

    return f"""RECENT WINDOW (verbatim, oldest to newest — the last ~10 exchanges):
{_window_text(history_pairs) or "(empty)"}

{'-' * 60}
CURRENT COMPACT STATE (what you are replacing):
  [NARRATIVE] {cs.get('narrative') or narr or '(none)'}
  [USER] {cs.get('user') or '(none)'}
  [RELATIONSHIP] {cs.get('relationship') or '(none)'}
  [WATCH FOR] {cs.get('watch_for') or '(none)'}

QUALITATIVE RELATIONSHIP MODEL (patterns/norms in words — context for [RELATIONSHIP]):
{rel_bullets}

USER MODEL (context for [USER]):
{um_bullets}

{'-' * 60}
{relationship.format_for_evaluator()}

POSITIVE RELATIONSHIP-EVIDENCE LOGGED SINCE THE LAST DIGEST (judge these in aggregate):
{_pending_block(pending)}

Emit the digest JSON now."""


# ═════════════════════════════════════════════════════════════════════════
# the call
# ═════════════════════════════════════════════════════════════════════════
def run_digest(history_pairs: list) -> dict:
    """ONE off-path LLM call. Returns the parsed dict (or {error:...}). Never
    writes anything. Never raises."""
    try:
        pending = memory.load_pending_relationship_evidence()
    except Exception:
        pending = []

    system = _prompts.digest_system(relationship.evaluator_dimension_reference())
    user_msg = _build_digest_input(history_pairs, pending)
    try:
        import eliana_evaluator as _ev
        raw = _ev._call_model(system, user_msg, max_tokens=1800)
        parsed = _ev._extract_json(raw)
    except Exception as e:  # noqa: BLE001 — digest must never raise
        print(f"[digest] call failed, state left untouched: {type(e).__name__}: {e}", flush=True)
        return {"error": f"{type(e).__name__}: {e}", "pending_count": len(pending)}

    if not isinstance(parsed, dict):
        return {"error": "non-dict result", "pending_count": len(pending)}
    parsed["pending_count"] = len(pending)
    return parsed


# ═════════════════════════════════════════════════════════════════════════
# apply (the only thing that mutates state)
# ═════════════════════════════════════════════════════════════════════════
def apply_digest(result: dict, *, turn_version: Optional[int] = None,
                 source_turn_ids: "list | None" = None) -> dict:
    """Persist the compact sidecar + narrative, apply the window relationship
    aggregation to the ledger, archive the pending evidence. Each step guarded;
    a failure in one never blocks the others. Never raises."""
    result = result or {}
    src = list(source_turn_ids or [])
    report = {"compact_saved": False, "relationship": None, "archived": 0, "errors": []}

    cs = result.get("compact_state")
    if isinstance(cs, dict):
        payload = {
            "narrative": (cs.get("narrative") or "").strip(),
            "user": (cs.get("user") or "").strip(),
            "relationship": (cs.get("relationship") or "").strip(),
            "watch_for": (cs.get("watch_for") or "").strip(),
        }
        try:
            memory.save_compact_state(payload)
            report["compact_saved"] = True
        except Exception as e:  # noqa: BLE001
            report["errors"].append(f"compact_state: {e}")
        if payload["narrative"]:
            try:
                memory.save_narrative(payload["narrative"])
            except Exception as e:  # noqa: BLE001
                report["errors"].append(f"narrative: {e}")

    agg = result.get("relationship_aggregation")
    if isinstance(agg, dict):
        try:
            report["relationship"] = relationship.commit_window_aggregation(
                {"aggregations": agg.get("aggregations") or [],
                 "negative_patterns": agg.get("negative_patterns") or []},
                turn_version=turn_version, source_turn_ids=src)
        except Exception as e:  # noqa: BLE001
            report["errors"].append(f"relationship aggregation: {e}")

    # archive whatever the per-turn evaluator logged, whether or not the model
    # produced a verdict for every entry — the window has now been judged.
    try:
        report["archived"] = memory.archive_pending_relationship_evidence(
            window_note=f"digest tv={turn_version}")
    except Exception as e:  # noqa: BLE001
        report["errors"].append(f"archive: {e}")

    print(f"[digest] applied: compact={report['compact_saved']} "
          f"relationship={(report['relationship'] or {}).get('applied')} "
          f"archived={report['archived']} errors={len(report['errors'])}", flush=True)
    return report


# ═════════════════════════════════════════════════════════════════════════
# cadence — restart-safe counter in eliana_memory/cadence.json
# ═════════════════════════════════════════════════════════════════════════
def note_turn_and_maybe_run(history_pairs: list, *, turn_version: Optional[int] = None,
                            source_turn_ids: "list | None" = None,
                            every: Optional[int] = None) -> "dict | None":
    """Call once per completed conversational turn (off-path, after the reply).
    Increments the restart-safe counter; when it reaches `every`, runs + applies
    the digest and resets the counter. Returns the apply-report on a digest
    turn, else None. Never raises."""
    every = every or DIGEST_EVERY
    # honour the same opt-out eliana_context uses — tests / eliana_lab that
    # disable long-term memory must not spin the digest counter or fire its call.
    if os.getenv("ELIANA_CONTEXT_NO_MEMORY", "0") in ("1", "true", "True") \
            or os.getenv("ELIANA_DISABLE_DIGEST", "0") in ("1", "true", "True"):
        return None
    try:
        cad = memory.load_cadence()
    except Exception:
        cad = {}
    n = int(cad.get(_CADENCE_KEY, 0) or 0) + 1
    cad[_CADENCE_KEY] = n
    cad[_CADENCE_TOTAL] = int(cad.get(_CADENCE_TOTAL, 0) or 0) + 1

    if n < every:
        try:
            memory.save_cadence(cad)
        except Exception:
            pass
        return None

    cad[_CADENCE_KEY] = 0
    try:
        memory.save_cadence(cad)
    except Exception:
        pass

    result = run_digest(history_pairs)
    if result.get("error"):
        # leave state as-is; the pending log is NOT archived, so the next
        # digest re-judges this window plus the next one.
        return {"ran": True, "error": result["error"]}
    report = apply_digest(result, turn_version=turn_version, source_turn_ids=source_turn_ids)
    report["ran"] = True
    return report


def reset_cadence() -> None:
    """Session rotate / wipe — the counter must not survive a fresh start."""
    try:
        cad = memory.load_cadence()
        cad[_CADENCE_KEY] = 0
        memory.save_cadence(cad)
    except Exception:
        pass
