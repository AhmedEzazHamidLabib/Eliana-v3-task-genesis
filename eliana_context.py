"""
eliana_context.py — the ONE shared context-assembly layer.

Every cognitive regime (Conversation / Thinking / Task) is built on the SAME
canonical continuity: the same canonical history, the same live conversation
state, the same long-term stores. Regimes differ only in how much of it they
receive (context budget) and which prompt they feed it to — never in "what
conversation occurred".

    build_context(mode, current_message, history, conversation_state, ...) -> ContextBundle

Retrieval / formatting of long-term memory is REUSED from
eliana_conversational.retrieve_turn_context (which wraps eliana_memory), not
re-implemented. This module only adds: the bounded canonical-history view, the
conversation-state block, and the relationship / self-model / pending-thread
blocks.

Dependency direction: executor -> eliana_context -> {eliana_history,
eliana_memory, (lazy) eliana_conversational}. eliana_memory stays a leaf.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Optional

import eliana_history
import eliana_memory as memory
import eliana_affect  # canonical structured affect / emotion / sensitivity snapshot
import eliana_relationship  # 10-dim earned-score ledger (slow, non-decaying)
import eliana_trace as _trace  # diagnostic latency spans only (no-op when no turn active)

# per-mode context budgets (number of canonical turns considered). Different
# budgets, SAME underlying record.
_BUDGETS = {
    "CONVERSATIONAL": 8,
    "EDEN": 8,          # Eden mode = freeform conversation, same budget/universe
    "THINKING": 14,
    "TASK": 6,
    "GREETING": 4,
}
_DEFAULT_BUDGET = 8


@dataclass
class ContextBundle:
    mode: str
    current_message: str
    history_pairs: list          # [{'input','response','mode'}], bounded per mode
    history_turns: list          # [CanonicalTurn], bounded per mode
    memory_section: str          # NARRATIVE / USER MODEL / MEMORIES / RELATIONSHIP / SELF / THREADS
    evaluator_feedback: str
    prosody: Optional[dict]
    conversation_state: "eliana_history.ConversationState"
    retrieved: dict = field(default_factory=dict)   # full retrieve_turn_context() output (for finalize)
    escalation_source: Optional[str] = None         # 'canonical_history' | 'explicit_subject' | 'fallback_objective' | None
    affect: Optional[dict] = None                   # last COMMITTED structured affect snapshot (eliana_affect.snapshot())
    sensitivities: Optional[dict] = None            # committed / evaluator-adapted six
    relationship_dims: Optional[dict] = None        # last COMMITTED 10-dim earned-score ledger (eliana_relationship.snapshot())

    # convenience
    def recent_turn_ids(self) -> list:
        return [t.id for t in self.history_turns]


_NO_MEMORY = os.getenv("ELIANA_CONTEXT_NO_MEMORY", "0") in ("1", "true", "True")

_EMPTY_RETRIEVED = {
    "retrieved_memories": [], "retrieved_user_model": [], "narrative": "",
    "memory_section": "", "last_feedback": "", "prosody": None,
    "relationship": [], "self_model": [], "pending_threads": [],
}


def _budget(mode: str) -> int:
    return _BUDGETS.get((mode or "").upper(), _DEFAULT_BUDGET)


def _retrieve(current_message: str, *, want_memory: bool = True) -> dict:
    """Long-term retrieval for ALL stores, sharing ONE query embedding so
    adding the relationship / self-model / pending-thread lookups costs no
    extra embedding call. Reuses eliana_conversational.retrieve_turn_context
    for narrative / user-model / atomic-memories. Never raises."""
    out = dict(_EMPTY_RETRIEVED)
    if not want_memory or _NO_MEMORY:
        return out
    # ONE query embedding, shared across every store. `emb == []` means embeddings
    # are unavailable — the retrievals then fall back to lexical match and MUST
    # NOT each re-embed (that turned one flaky embedding into ~8 s of retries).
    _trace.span_start("ctx.embed", chars=len(current_message or ""))
    try:
        emb = memory.embed_text(current_message or "")
    except Exception:
        emb = []
    _trace.span_end("ctx.embed", ok=bool(emb))
    try:
        import eliana_conversational as ec
        base = ec.retrieve_turn_context(current_message or "", query_embedding=emb)
        if isinstance(base, dict):
            for k in ("retrieved_memories", "retrieved_user_model", "narrative",
                      "memory_section", "last_feedback"):
                if k in base:
                    out[k] = base[k]
    except Exception as e:
        print(f"[CONTEXT] base retrieval failed, continuing: {e}", flush=True)
    _trace.span_start("ctx.stores")
    for key, fn in (("relationship", memory.retrieve_relationship),
                    ("self_model", memory.retrieve_self_model),
                    ("pending_threads", memory.retrieve_pending_threads)):
        try:
            # pass emb even when it is [] so the store does NOT re-embed; a [] just
            # routes it to lexical scoring.
            out[key] = fn(current_message or "", query_embedding=(emb or [])) or []
        except Exception:
            out[key] = []
    _trace.span_end("ctx.stores")
    return out


def build_context(
    mode: str,
    current_message: str,
    history: "eliana_history.ConversationHistory",
    conversation_state: "eliana_history.ConversationState | None" = None,
    *,
    prosody: Optional[dict] = None,
    evaluator_feedback: Optional[str] = None,
    retrieved: Optional[dict] = None,
    include_memory: bool = True,
) -> ContextBundle:
    """Assemble the context for one turn in one regime.

    `retrieved` may be supplied by the caller (e.g. when it already ran
    retrieval and wants to reuse it for the off-path finalize); otherwise it is
    fetched here. `include_memory=False` skips long-term retrieval entirely
    (used for the bootstrap greeting)."""
    mode_u = (mode or "CONVERSATIONAL").upper()
    n = _budget(mode_u)

    if retrieved is None:
        retrieved = _retrieve(current_message, want_memory=include_memory)
    retrieved = retrieved or {}

    turns = history.recent(n, exclude_pending_user=True)
    pairs = history.recent_pairs(n, exclude_pending_user=True)

    # The Eden-cutscene prologue (mode="EDEN_PROLOGUE", committed once at the
    # ?enter=eden handoff) primes EDEN context only — it must not surface in a
    # Tavern turn's raw window (wrong frame/register). Its substance still
    # reaches long-term memory via the evaluator (§15).
    if mode_u != "EDEN":
        turns = [t for t in turns if (t.mode or "") != "EDEN_PROLOGUE"]
        pairs = [p for p in pairs if (p.get("mode") or "") != "EDEN_PROLOGUE"]

    if conversation_state is None:
        conversation_state = history.snapshot_state(retrieved.get("pending_threads") or [])

    # feedback: explicit override > retrieved bundle > none
    fb = evaluator_feedback
    if fb is None:
        fb = retrieved.get("last_feedback", "") or ""

    memory_section = ""
    if include_memory:
        if mode_u in ("CONVERSATIONAL", "EDEN"):
            # MASTER REFACTOR (2026-09-09): conversational + Eden get the compact
            # 4-field rolling read + retrieved memories, NOT the full atomic dump.
            # THINKING / TASK / GREETING keep the original _compose_memory_section.
            memory_section = _compose_compact_context(retrieved, conversation_state, current_message)
        else:
            memory_section = _compose_memory_section(retrieved, conversation_state, current_message)

    # last COMMITTED structured affect + adapted sensitivities. Cheap (a cached
    # dict read), no LLM call — see eliana_affect's latency contract.
    try:
        affect_snapshot = eliana_affect.snapshot()
        sensitivities = eliana_affect.current_sensitivities()
    except Exception as e:
        print(f"[CONTEXT] affect snapshot unavailable, continuing: {e}", flush=True)
        affect_snapshot, sensitivities = None, None
    try:
        rel_dims_snapshot = eliana_relationship.snapshot()
    except Exception as e:
        print(f"[CONTEXT] relationship-ledger snapshot unavailable, continuing: {e}", flush=True)
        rel_dims_snapshot = None

    return ContextBundle(
        mode=mode_u,
        current_message=current_message or "",
        history_pairs=pairs,
        history_turns=turns,
        memory_section=memory_section,
        evaluator_feedback=fb,
        prosody=prosody or retrieved.get("prosody"),
        conversation_state=conversation_state,
        retrieved=retrieved,
        affect=affect_snapshot,
        sensitivities=sensitivities,
        relationship_dims=rel_dims_snapshot,
    )


def _compose_memory_section(retrieved: dict, state: "eliana_history.ConversationState",
                            current_message: str) -> str:
    """The compact BACKGROUND block. Reuses eliana_memory.format_memory_section
    for narrative / user-model / atomic-memories, then appends the
    relationship, self-model, and pending-thread blocks and a one-line
    conversation-state hint. Every block is optional and only shows when it has
    content."""
    base = retrieved.get("memory_section", "")
    if not base:
        # retrieved may be the raw pieces without a preformatted section
        try:
            base = memory.format_memory_section(
                retrieved.get("narrative", ""),
                retrieved.get("retrieved_user_model", []),
                retrieved.get("retrieved_memories", []),
            )
        except Exception:
            base = ""

    extra_blocks = []

    # PREVIOUS-SESSION CAPSULE — immediate continuity when a new session opens.
    # Fades once this session has its own substance (the live dialogue above is
    # always authoritative). Separate from durable long-term memory.
    if state is not None and getattr(state, "turn_count", 99) < 6:
        try:
            cap = memory.latest_session_capsule()
        except Exception:
            cap = None
        if cap:
            rendered = "\n".join(
                f"- {label}: {(cap.get(key) or '').strip()}"
                for label, key in (("What we were doing", "what_we_were_doing"),
                                   ("What materially changed", "what_changed"),
                                   ("Where things ended", "where_it_ended"),
                                   ("What likely matters next", "likely_next"))
                if (cap.get(key) or "").strip())
            if rendered:
                extra_blocks.append(
                    "PREVIOUS SESSION (a compact recap for continuity — the live "
                    "dialogue above is authoritative; do not force a callback):\n" + rendered)

    rel = retrieved.get("relationship") or []
    if rel:
        lines = "\n".join(f"- {e.get('text','')}" for e in rel if e.get("text"))
        if lines:
            extra_blocks.append(
                "RELATIONSHIP (Eliana <-> this user — how you two actually are; "
                "confidence-weighted, not certainties):\n" + lines)

    selfm = retrieved.get("self_model") or []
    if selfm:
        lines = "\n".join(f"- {e.get('text','')}" for e in selfm if e.get("text"))
        if lines:
            extra_blocks.append(
                "YOUR OWN STANDING POSITIONS (things you, Eliana, hold — preferences, "
                "judgments, boundaries, things you've changed your mind about; do not "
                "discard these just because the user pushes back):\n" + lines)

    open_threads = state.open_threads if state is not None else []
    if open_threads:
        lines = "\n".join(f"- {t.get('topic','')} [{t.get('status','active')}]"
                          for t in open_threads[:5] if t.get("topic"))
        if lines:
            extra_blocks.append("OPEN LOOPS / UNFINISHED THREADS (still live between you two):\n" + lines)

    if state is not None and (state.recent_entities or state.last_substantive_user):
        hint_bits = []
        if state.last_substantive_user is not None:
            hint_bits.append(f"last substantive thing the user raised: "
                             f"\"{state.last_substantive_user.text[:120]}\"")
        if state.recent_entities:
            hint_bits.append("recent named things: " + ", ".join(state.recent_entities[:6]))
        if hint_bits:
            extra_blocks.append("CONVERSATION-STATE HINT (weak — the dialogue above is authoritative "
                                "for what 'this'/'that' refers to):\n- " + "\n- ".join(hint_bits))

    parts = [p for p in ([base] + extra_blocks) if p]
    return "\n\n".join(parts)


def _one_line(s: str, limit: int = 320) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _compose_compact_context(retrieved: dict, state: "eliana_history.ConversationState",
                             current_message: str) -> str:
    """MASTER REFACTOR (2026-09-09) — the conversational/Eden BACKGROUND block.

    Four compact fields ([NARRATIVE] / [USER] / [RELATIONSHIP] / [WATCH FOR /
    STRATEGY]) + retrieved memories (semantic retrieval, unchanged) + the
    session capsule + narrative-linked open loops + the conversation-state hint.

    The self-model bullet dump and the 17-D affect block are NOT here (they move
    to ELIANA_SELF_CSP + SILENT_COGNITION). The four fields come from the
    compact_state.json sidecar when set; otherwise a 1-line derivation from the
    atomic stores so a populated session is not blank. Real cadence-based
    maintenance of the sidecar is separate follow-up work (CLAUDE_COMPACT §29.2).
    """
    try:
        cs = memory.load_compact_state() or {}
    except Exception:
        cs = {}

    narrative = (cs.get("narrative") or retrieved.get("narrative") or "").strip()

    user_line = _one_line(cs.get("user") or "")
    if not user_line:
        um = retrieved.get("retrieved_user_model") or []
        user_line = _one_line("; ".join(e.get("text", "") for e in um[:2] if e.get("text")))
    if not user_line:
        user_line = "Not much established yet — read them from what they actually say."

    rel_line = _one_line(cs.get("relationship") or "")
    if not rel_line:
        rl = retrieved.get("relationship") or []
        rel_line = _one_line(rl[0].get("text", "")) if rl else ""
    if not rel_line:
        rel_line = "Still forming."

    watch_line = _one_line(cs.get("watch_for") or "")
    if not watch_line:
        watch_line = "Nothing specific — respond to what's actually happening this turn."

    rolling = (
        "YOUR ROLLING READ — a compact running understanding of this conversation and this "
        "person, carried in from before. Background and a starting point, not a script; the "
        "live dialogue below always outranks it and the current message can revise any of it.\n\n"
        f"[NARRATIVE]\n{narrative or 'No persistent narrative yet — this is early.'}\n\n"
        f"[USER]\n{user_line}\n\n"
        f"[RELATIONSHIP]\n{rel_line}\n\n"
        f"[WATCH FOR / STRATEGY]\n{watch_line}"
    )

    blocks = [rolling]

    # HOW SHE STANDS WITH THEM — the slow, earned 10-dim ledger (distinct from
    # the momentary affect block: this does not decay). One sparse line.
    try:
        blocks.append(eliana_relationship.render_prompt_block())
    except Exception:
        pass

    mems = retrieved.get("retrieved_memories") or []
    mem_lines = "\n".join(f"- {m['text']}" for m in mems if m.get("text"))
    if mem_lines:
        blocks.append(
            "RELEVANT MEMORIES (retrieved for this turn — use one only where someone who "
            "happened to remember it would naturally find it relevant here):\n" + mem_lines)

    # PREVIOUS-SESSION CAPSULE — session-open continuity (kept from the full path).
    if state is not None and getattr(state, "turn_count", 99) < 6:
        try:
            cap = memory.latest_session_capsule()
        except Exception:
            cap = None
        if cap:
            rendered = "\n".join(
                f"- {label}: {(cap.get(key) or '').strip()}"
                for label, key in (("What we were doing", "what_we_were_doing"),
                                   ("What materially changed", "what_changed"),
                                   ("Where things ended", "where_it_ended"),
                                   ("What likely matters next", "likely_next"))
                if (cap.get(key) or "").strip())
            if rendered:
                blocks.append(
                    "PREVIOUS SESSION (a compact recap for continuity — the live dialogue "
                    "above is authoritative; do not force a callback):\n" + rendered)

    # OPEN LOOPS — only the threads the [NARRATIVE] field's own content touches
    # (Part 1: not injected unless the narrative actually requires it).
    open_threads = (state.open_threads if state is not None else []) or []
    if open_threads and narrative:
        nwords = set(re.findall(r"[a-z]{4,}", narrative.lower()))
        hit = [t for t in open_threads[:8]
               if t.get("topic") and (set(re.findall(r"[a-z]{4,}", t["topic"].lower())) & nwords)]
        if hit:
            blocks.append(
                "OPEN LOOPS the narrative above touches:\n" + "\n".join(
                    f"- {t.get('topic','')} [{t.get('status','active')}]" for t in hit[:5]))

    # CONVERSATION-STATE HINT — cheap 'this'/'that' resolution aid, kept.
    if state is not None and (state.recent_entities or state.last_substantive_user):
        hint_bits = []
        if state.last_substantive_user is not None:
            hint_bits.append(f"last substantive thing the user raised: "
                             f"\"{state.last_substantive_user.text[:120]}\"")
        if state.recent_entities:
            hint_bits.append("recent named things: " + ", ".join(state.recent_entities[:6]))
        if hint_bits:
            blocks.append("CONVERSATION-STATE HINT (weak — the dialogue above is authoritative "
                          "for what 'this'/'that' refers to):\n- " + "\n- ".join(hint_bits))

    return "\n\n".join(b for b in blocks if b)


# ─────────────────────────────────────────────────────────────────────────
# THINKING objective resolution — canonical history FIRST, heuristic fallback
# ONLY when history is unavailable / corrupted.
# ─────────────────────────────────────────────────────────────────────────
def resolve_thinking_objective(
    current_message: str,
    history: "eliana_history.ConversationHistory",
    conversation_state: "eliana_history.ConversationState | None",
    *,
    explicit_subject: Optional[str] = None,
    escalation_objective: Optional[str] = None,
) -> tuple[str, str]:
    """Returns (message_for_thinking, source).

    Priority:
      1. explicit_subject   — the request carries its own substantive problem
                              ("use thinking mode and analyze anaerobic digestion
                              in Chittagong") -> the current request wins.
      2. canonical_history  — a bare mode-control request ("can you use thinking
                              mode for this?") -> keep the request as the message
                              and let Thinking resolve "this" from the dialogue
                              it is being handed. We do NOT rewrite the utterance.
      3. fallback_objective — ONLY when canonical history has no substantive user
                              turn to hand Thinking (empty / corrupted): fall back
                              to the abandoned turn's text, then the conversation
                              state's active_objective.
    """
    if explicit_subject:
        return explicit_subject, "explicit_subject"

    recent_substantive = [t for t in history.recent(12, exclude_pending_user=True)
                          if t.role == "user" and t.substantive]
    if recent_substantive:
        # canonical history is intact — hand the request through unchanged;
        # Thinking resolves the referent from the dialogue in its context.
        return current_message, "canonical_history"

    fallback = escalation_objective
    if not fallback and conversation_state is not None:
        fallback = conversation_state.active_objective
    if fallback and eliana_history.is_substantive(fallback):
        return fallback, "fallback_objective"

    return current_message, "canonical_history"
