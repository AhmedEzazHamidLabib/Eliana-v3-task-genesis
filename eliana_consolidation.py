"""
eliana_consolidation.py — smart POST-SESSION memory consolidation.

Runs ONCE, off-path, when `New Session` closes a completed session.

    The transcript is EVIDENCE. Persistent memory is CURATED STATE.

One LLM call reads:
  - the completed canonical session (dialogue),
  - a bounded sample of existing memories / user-model / relationship / self-model
    / pending threads / narrative,
and returns STRUCTURED OPERATIONS ONLY (the model never writes files) plus a
compact previous-session capsule. `apply_operations()` maps the ops onto the
`eliana_memory` primitives, enforcing:
  - weak_inference / model speculation can NEVER become durable fact,
  - conservative treatment of inferred motive / psychology / relationship reads,
  - prefer UPDATE / SUPERSEDE over accumulating duplicates.

Failure is non-destructive: on any error, no ops are applied, existing memory is
untouched, and the new session still starts (the caller handles that).

Dependency direction: executor -> eliana_consolidation -> {eliana_memory,
eliana_evaluator (model call only), eliana_history (types only)}. Leaf-ish; no
cognition beyond this one call.
"""
from __future__ import annotations

import json
import re
import time
from typing import Optional

import eliana_memory as memory

# ── evidential types ──────────────────────────────────────────────────────
_EVIDENCE = {
    "explicit_user_statement", "joint_decision", "eliana_observation",
    "strong_inference", "weak_inference", "system_observation",
}
# evidence strong enough to become a NEW durable fact
_DURABLE_EVIDENCE = {"explicit_user_statement", "joint_decision",
                     "eliana_observation", "strong_inference"}

_OPS = {"ADD", "UPDATE", "REINFORCE", "WEAKEN", "SUPERSEDE",
        "RESOLVE", "DELETE_IF_OBSOLETE", "NO_CHANGE"}
_STORES = {"memory", "user_model", "relationship", "self_model",
           "pending_thread", "narrative"}

# a candidate that reads like an unsupported psychological / motive inference —
# blocked from becoming durable unless the evidence is explicit.
_MOTIVE_RE = re.compile(
    r"\b(because (?:he|she|they|the user) (?:feel|felt|want|wanted|is|are|was|were)|"
    r"secretly|deep down|really means|actually wants|is insecure|is afraid to|"
    r"defense mechanism|coping|projecting|subconscious\w*|their motive|his motive|"
    r"her motive|the real reason (?:he|she|they))\b",
    re.IGNORECASE)


# ═════════════════════════════════════════════════════════════════════════
# 1. the consolidation call
# ═════════════════════════════════════════════════════════════════════════
_SYSTEM = """You are Eliana's post-session memory consolidator. A conversation session just ended.

CORE RULE: the transcript is EVIDENCE. Persistent memory is CURATED STATE.
You do NOT summarize-and-store. You decide the minimal set of changes to Eliana's
long-term memory that will genuinely improve future continuity, and you emit
those as STRUCTURED OPERATIONS. You never write anything yourself.

You are given the completed session and a sample of what Eliana already
remembers. For each candidate change, choose ONE operation:

  ADD                 a genuinely new durable item not already represented
  UPDATE              an existing item whose details changed (give target_id)
  REINFORCE           an existing item this session independently confirmed
  WEAKEN              an existing item this session made less certain (not disproven)
  SUPERSEDE           an existing item this session replaced / made obsolete (give target_id)
  RESOLVE             a pending/open thread that got closed this session (give target_id)
  DELETE_IF_OBSOLETE  an existing item that is now clearly wrong or dead (give target_id + reason)
  NO_CHANGE           note something considered but deliberately not stored

STRONGLY PREFER updating / superseding an existing item over ADDing a near-duplicate.

Every operation carries an evidential type:
  explicit_user_statement | joint_decision | eliana_observation |
  strong_inference | weak_inference | system_observation

weak_inference and system_observation MUST NOT be used to ADD a durable fact —
use NO_CHANGE for those. Be especially conservative about inferred motives,
personality, psychology, and relationship interpretations: only record those
from explicit statements or a genuinely strong, well-supported reading.

WORTH STORING (if well supported and likely to matter later):
  durable facts / stable preferences; changed plans; important ongoing project
  state; unresolved threads; commitments and decisions; meaningful relationship
  developments; well-supported recurring behavioural patterns; meaningful Eliana
  self-memory (a genuine opinion, preference, boundary, promise, lesson, regret,
  or change of mind of HERS that should persist).

NEVER STORE:
  greetings / filler; bootstrap or control text; prosody labels; partial STT;
  duplicate fragments; debugging noise; a test phrase unless the RESULT matters;
  unsupported inferred motives; model speculation; anything only repeated because
  of a UI bug.

Also write a PREVIOUS-SESSION CAPSULE — a compact, replaceable recap (this is
immediate continuity, NOT durable memory):
  - what we were doing
  - what materially changed
  - where things ended
  - what likely matters next

Return ONLY this JSON, no prose:
{
  "operations": [
    {
      "op": "ADD|UPDATE|REINFORCE|WEAKEN|SUPERSEDE|RESOLVE|DELETE_IF_OBSOLETE|NO_CHANGE",
      "store": "memory|user_model|relationship|self_model|pending_thread|narrative",
      "target_id": "<existing id, or null>",
      "text": "<the item text / new value>",
      "retrieval_text": "<optional: what to embed for retrieval, for store=memory>",
      "domains": ["<optional tags/domains>"],
      "evidence": "<evidential type>",
      "confidence": 0.0-1.0,
      "importance": 0.0-1.0,
      "reason": "<one line: why this operation>"
    }
  ],
  "capsule": {
    "what_we_were_doing": "...",
    "what_changed": "...",
    "where_it_ended": "...",
    "likely_next": "..."
  },
  "notes": "<optional one line>"
}

If the session has nothing worth persisting, return operations: [] and still
write the capsule. Be conservative — a small, correct set of operations beats a
large speculative one."""


def _dialogue(turns) -> str:
    out = []
    for t in turns or []:
        role = getattr(t, "role", "user")
        text = (getattr(t, "visible_text", None) or getattr(t, "text", "") or "").strip()
        mode = getattr(t, "mode", None)
        if not text:
            continue
        tag = "USER" if role == "user" else ("ELIANA" + (f"/{mode}" if mode and mode != "CONVERSATIONAL" else ""))
        out.append(f"{tag}: {text}")
    return "\n".join(out)


def _existing_block() -> str:
    def _fmt(rows, keyfields):
        lines = []
        for r in rows or []:
            bits = [f"id={r.get('id')}"]
            for k in keyfields:
                v = r.get(k)
                if v not in (None, "", [], {}):
                    bits.append(f"{k}={v}")
            lines.append("  - " + " · ".join(str(b) for b in bits))
        return "\n".join(lines) or "  (none)"

    try:
        mems = sorted(memory.load_memories(),
                      key=lambda m: (m.get("importance", 0), m.get("last_confirmed", "")),
                      reverse=True)[:40]
    except Exception:
        mems = []
    try:
        um = memory.load_user_model()[:40]
    except Exception:
        um = []
    try:
        rel = memory.load_relationship()[:25]
    except Exception:
        rel = []
    try:
        selfm = memory.load_self_model()[:25]
    except Exception:
        selfm = []
    try:
        threads = [t for t in memory.load_pending_threads()
                   if (t.get("status") or "active") in ("active", "waiting")][:25]
    except Exception:
        threads = []
    try:
        narr = memory.load_narrative()
    except Exception:
        narr = ""

    return (
        "EXISTING MEMORIES (atomic; most important first):\n"
        + _fmt(mems, ("text", "confidence", "importance", "observation_count"))
        + "\n\nEXISTING USER MODEL (hypotheses about the user):\n"
        + _fmt(um, ("text", "confidence", "stability", "observation_count"))
        + "\n\nEXISTING RELATIONSHIP MODEL (Eliana <-> this user):\n"
        + _fmt(rel, ("text", "confidence", "stability"))
        + "\n\nEXISTING ELIANA SELF-MODEL:\n"
        + _fmt(selfm, ("text", "confidence", "stability"))
        + "\n\nOPEN / PENDING THREADS:\n"
        + _fmt(threads, ("topic", "status", "importance"))
        + "\n\nCURRENT NARRATIVE SUMMARY:\n  " + (narr or "(none)")
    )


def run_session_consolidation(frozen_turns, *, session_id: str = "",
                              model: "dict | None" = None) -> dict:
    """ONE off-path LLM call. Returns a dict with `operations` + `capsule`
    (+ `error` on failure). NEVER writes anything. NEVER raises."""
    substantive = [t for t in (frozen_turns or [])
                   if getattr(t, "substantive", False) or getattr(t, "role", "") == "assistant"]
    dialogue = _dialogue(frozen_turns)
    if not dialogue.strip() or len(substantive) < 1:
        return {"operations": [], "capsule": None, "skipped_reason": "empty or trivial session",
                "session_id": session_id}

    user_msg = (
        f"COMPLETED SESSION (id={session_id}):\n{dialogue}\n\n"
        f"{'-' * 60}\n{_existing_block()}\n\n"
        "Emit the consolidation JSON now."
    )
    try:
        import eliana_evaluator as _ev
        raw = _ev._call_model(_SYSTEM, user_msg, max_tokens=2600)
        parsed = _ev._extract_json(raw)
    except Exception as e:  # noqa: BLE001 — consolidation must never raise
        print(f"[consolidate] session call failed, memory left untouched: "
              f"{type(e).__name__}: {e}", flush=True)
        return {"operations": [], "capsule": None, "error": f"{type(e).__name__}: {e}",
                "session_id": session_id}

    ops = parsed.get("operations")
    if not isinstance(ops, list):
        ops = []
    parsed["operations"] = ops
    parsed["session_id"] = session_id
    return parsed


# ═════════════════════════════════════════════════════════════════════════
# 2. apply the operations (the ONLY thing that mutates memory)
# ═════════════════════════════════════════════════════════════════════════
def _clamp(v, d=0.5):
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return d


def apply_operations(result: dict, *, session_id: str = "",
                     source_turn_ids: "list | None" = None) -> dict:
    """Map consolidation operations onto eliana_memory primitives. Each op is
    guarded; a bad op is skipped, never fatal. Returns
    {applied:[...], skipped:[{op,reason}], errors:[{op,error}], capsule_ok:bool}."""
    applied, skipped, errors = [], [], []
    src = list(source_turn_ids or [])

    for raw in (result or {}).get("operations", []) or []:
        if not isinstance(raw, dict):
            continue
        op = str(raw.get("op", "")).upper().strip()
        store = str(raw.get("store", "")).lower().strip()
        text = (raw.get("text") or "").strip()
        tid = raw.get("target_id") or None
        evidence = str(raw.get("evidence", "")).lower().strip()
        conf = _clamp(raw.get("confidence"), 0.5)
        imp = _clamp(raw.get("importance"), 0.5)
        domains = raw.get("domains") or []
        tag = f"{op}/{store}"

        if op not in _OPS:
            skipped.append({"op": tag, "reason": f"unknown op {op!r}"}); continue
        if op == "NO_CHANGE":
            skipped.append({"op": tag, "reason": raw.get("reason") or "no change"}); continue
        if store not in _STORES:
            skipped.append({"op": tag, "reason": f"unknown store {store!r}"}); continue
        if evidence and evidence not in _EVIDENCE:
            evidence = "weak_inference"   # unknown label -> treat as weak

        # ── the hard guards ──────────────────────────────────────────────
        creating = op in ("ADD",)
        if creating and store in ("memory", "user_model", "relationship", "self_model", "narrative"):
            if evidence not in _DURABLE_EVIDENCE:
                skipped.append({"op": tag, "reason": f"weak evidence ({evidence or 'unspecified'}) "
                                f"cannot become a durable fact"}); continue
            if _MOTIVE_RE.search(text) and evidence not in ("explicit_user_statement", "joint_decision"):
                skipped.append({"op": tag, "reason": "inferred motive/psychology without explicit "
                                "evidence — not recorded"}); continue
        if op in ("ADD", "UPDATE", "SUPERSEDE") and not text and store != "pending_thread":
            skipped.append({"op": tag, "reason": "no text"}); continue

        try:
            _dispatch(op, store, text, tid, conf, imp, domains, raw, src)
            applied.append({"op": tag, "text": text[:80], "evidence": evidence,
                            "target_id": tid, "reason": raw.get("reason")})
        except Exception as e:  # noqa: BLE001
            errors.append({"op": tag, "error": f"{type(e).__name__}: {e}"})

    # capsule
    capsule_ok = False
    cap = (result or {}).get("capsule")
    if isinstance(cap, dict) and any((cap.get(k) or "").strip() for k in
                                     ("what_we_were_doing", "what_changed", "where_it_ended", "likely_next")):
        try:
            memory.append_session_capsule({
                "session_id": session_id,
                "ended_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "what_we_were_doing": (cap.get("what_we_were_doing") or "").strip(),
                "what_changed": (cap.get("what_changed") or "").strip(),
                "where_it_ended": (cap.get("where_it_ended") or "").strip(),
                "likely_next": (cap.get("likely_next") or "").strip(),
            })
            capsule_ok = True
        except Exception as e:  # noqa: BLE001
            errors.append({"op": "capsule", "error": f"{type(e).__name__}: {e}"})

    summary = {"applied": applied, "skipped": skipped, "errors": errors,
               "capsule_ok": capsule_ok, "session_id": session_id,
               "op_count": len(applied)}
    print(f"[consolidate] session {session_id}: applied={len(applied)} "
          f"skipped={len(skipped)} errors={len(errors)} capsule={capsule_ok}", flush=True)
    return summary


def _dispatch(op, store, text, tid, conf, imp, domains, raw, src):
    if store == "narrative":
        if op in ("ADD", "UPDATE", "SUPERSEDE") and text:
            memory.save_narrative(text)
        return

    if store == "memory":
        if op in ("ADD", "REINFORCE"):
            memory.add_memory(text=text, retrieval_text=raw.get("retrieval_text") or text,
                              tags=domains, importance=imp, confidence=conf, source_turn_ids=src)
        elif op in ("UPDATE", "SUPERSEDE"):
            if tid:
                memory.retire_memory(tid)
            memory.add_memory(text=text, retrieval_text=raw.get("retrieval_text") or text,
                              tags=domains, importance=imp, confidence=conf, source_turn_ids=src)
        elif op == "WEAKEN":
            memory.weaken_memory(tid)
        elif op == "DELETE_IF_OBSOLETE":
            memory.retire_memory(tid)
        return

    if store in ("user_model", "relationship", "self_model"):
        fn = {"user_model": memory.apply_user_model_update,
              "relationship": memory.apply_relationship_update,
              "self_model": memory.apply_self_model_update}[store]
        action = {"ADD": "add", "REINFORCE": "strengthen", "UPDATE": "revise",
                  "SUPERSEDE": "revise", "WEAKEN": "weaken",
                  "DELETE_IF_OBSOLETE": "remove"}.get(op)
        if action is None:
            return
        u = {"action": action, "text": text, "domains": domains,
             "confidence": conf, "source_turn_ids": src}
        if op in ("UPDATE", "SUPERSEDE"):
            u["contradicts"] = True
        fn(u)
        return

    if store == "pending_thread":
        if op == "RESOLVE":
            memory.apply_pending_thread_update({"action": "resolve", "id": tid,
                                                "topic": text, "source_turn_ids": src})
        elif op == "DELETE_IF_OBSOLETE":
            memory.apply_pending_thread_update({"action": "abandon", "id": tid,
                                                "topic": text, "source_turn_ids": src})
        elif op in ("ADD", "UPDATE"):
            memory.apply_pending_thread_update({
                "action": "add" if op == "ADD" else "update", "id": tid,
                "topic": text, "importance": imp, "confidence": conf,
                "source_turn_ids": src})
        return


# ═════════════════════════════════════════════════════════════════════════
# 3. capsule rendering for the next session's context
# ═════════════════════════════════════════════════════════════════════════
def render_capsule(cap: "dict | None") -> str:
    if not isinstance(cap, dict):
        return ""
    rows = [
        ("What we were doing", cap.get("what_we_were_doing")),
        ("What materially changed", cap.get("what_changed")),
        ("Where things ended", cap.get("where_it_ended")),
        ("What likely matters next", cap.get("likely_next")),
    ]
    lines = [f"- {label}: {val.strip()}" for label, val in rows if (val or "").strip()]
    return "\n".join(lines)
