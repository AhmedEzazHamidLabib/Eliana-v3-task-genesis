"""
eliana_memory.py

Persistent long-term cognition for conversational Eliana:
    - retrieval memories   (atomic, semantically retrieved facts)
    - user model           (evolving hypotheses about how the user operates)
    - narrative summary    (one concise running story of context)
    - last evaluator result

Local files only. No database, no vector store, no framework. This file
has zero dependency on eliana_conversational.py or eliana_evaluator.py —
it's a leaf module; both of those import it, never the other way.

Failure behavior: embedding/persistence problems never raise past this
module's public functions — they fall back (lexical matching, empty
results, skipped writes) and print a short warning instead.
"""

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import eliana_trace as trace  # diagnostic latency instrumentation only (no-op when no turn active)
import eliana_prompts as _prompts  # provider-assignment + prompt source of truth (leaf module)

# Off-path finalizers from overlapping turns can now run concurrently (the
# §11 evaluator barrier is gone). Serialize every store WRITE so two
# background threads can't corrupt a file mid-rewrite. Reads are unlocked.
_WRITE_LOCK = threading.RLock()

MEMORY_DIR = Path(__file__).resolve().parent / "eliana_memory"
MEMORIES_PATH = MEMORY_DIR / "memories.jsonl"
USER_MODEL_PATH = MEMORY_DIR / "user_model.jsonl"
NARRATIVE_PATH = MEMORY_DIR / "narrative_summary.txt"
LAST_EVAL_PATH = MEMORY_DIR / "last_evaluation.json"
THINKING_STATE_PATH = MEMORY_DIR / "thinking_state.json"
# new stores (2026-08-31). Same local-JSONL model, same failure philosophy.
RELATIONSHIP_PATH = MEMORY_DIR / "relationship.jsonl"      # Eliana <-> this user
SELF_MODEL_PATH = MEMORY_DIR / "self_model.jsonl"          # what Eliana holds about herself
PENDING_THREADS_PATH = MEMORY_DIR / "pending_threads.jsonl"  # open loops
# structured affect / emotion layer (2026-09-01) — canonical state lives here so
# the standard store-isolation (repointing these attrs) covers it. Logic +
# schema are in eliana_affect.py; this module only persists what it is handed.
AFFECT_STATE_PATH = MEMORY_DIR / "affect_state.json"       # USER + ELIANA 17D + emotions + sensitivities
AFFECT_HISTORY_PATH = MEMORY_DIR / "affect_history.jsonl"  # per-committed-turn snapshots (for the V-model)
# relationship-dimension LEDGER (2026-09-10) — the slow, non-decaying record of
# what the relationship has EARNED over time. Distinct from the affect "social"
# group (momentary feeling). Logic + schema live in eliana_relationship.py;
# this module only persists what it is handed. See STORY_ARCHITECTURE_REWORK.
RELATIONSHIP_DIMS_PATH = MEMORY_DIR / "relationship_dims.json"          # 10 dims + headline
RELATIONSHIP_DIMS_HISTORY_PATH = MEMORY_DIR / "relationship_dims_history.jsonl"  # one row per applied change
RELATIONSHIP_EVIDENCE_PENDING_PATH = MEMORY_DIR / "relationship_evidence_pending.jsonl"   # positive evidence, logged not yet judged
RELATIONSHIP_EVIDENCE_PROCESSED_PATH = MEMORY_DIR / "relationship_evidence_processed.jsonl"  # after a digest window judged it
CADENCE_PATH = MEMORY_DIR / "cadence.json"                 # restart-safe turn counters (digest every N, etc.)

EMBEDDING_MODEL = _prompts.EMBEDDING_MODEL   # source of truth: eliana_prompts.py

# Cosine-similarity thresholds — the only "clustering" this uses.
MEMORY_DUPLICATE_THRESHOLD = 0.92   # near-identical -> confirm existing (don't re-add)
USER_MODEL_MATCH_THRESHOLD = 0.85   # same-topic -> update in place instead of appending
STORE_MATCH_THRESHOLD = 0.84        # relationship / self-model in-place match

# A hypothesis at/above this confidence AND observation count is "well
# established" — one lone contradictory observation may lower its confidence but
# must NOT casually overwrite its text.
STABLE_OBS_COUNT = 3
STABLE_CONFIDENCE = 0.7


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _merge_ids(existing, new) -> list:
    out = list(existing or [])
    for i in (new or []):
        if i and i not in out:
            out.append(i)
    return out[-24:]  # keep provenance bounded


def _ensure_dir() -> None:
    MEMORY_DIR.mkdir(exist_ok=True)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def clamp01(value) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.5


# ─────────────────────────────────────────────────────────────────────────
# JSONL helpers
# ─────────────────────────────────────────────────────────────────────────
def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    for attempt in range(4):
        entries = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue  # skip a corrupt line rather than lose the whole file
            return entries
        except OSError as e:
            # a concurrent atomic replace can momentarily deny the open on
            # Windows (sharing violation) — retry briefly before giving up
            win = getattr(e, "winerror", None)
            if attempt < 3 and (e.errno in _RENAME_RETRY_ERRNOS or win in (5, 32)):
                time.sleep(0.02 * (attempt + 1))
                continue
            print(f"[memory warning: could not read {path.name}: {e}]")
            return entries
    return []


# 2B.8 — every atomic-memory / user-model / relationship / self-model /
# pending-thread row carries a full retrieval embedding (~1500 floats, ~20-30
# KB of JSON text per row). Retrieval genuinely needs it; a UI display/count
# NEVER does, but `_read_jsonl` parses (tokenizes) the whole float array
# regardless. Measured on a real store: this was costing 100+ ms PER FILE, and
# `eliana_ui.build_ui_state()` calls the full loaders for several such files on
# the ASYNCIO EVENT LOOP (not a worker thread) from `/api/voice/state`, a 0.7 s
# poller, and twice per turn — the identified dominant cause of the multi-
# second "worker done, loop doesn't resume" ElevenLabs-path stalls (the
# ElevenLabs browser player fires far more `/api/voice/state` POSTs per turn
# than Hume does, via mic-session state-change callbacks).
#
# Fix: strip the `"embedding": [...]` field OUT OF THE RAW TEXT with a cheap
# regex BEFORE json.loads() — a linear scan, not a float-array parse — instead
# of parsing it and immediately discarding it (`strip_embeddings()` used to do
# exactly that: pay the full parse cost, then throw the result away). Handles
# the field in any position (first/middle/last key) without leaving a
# dangling comma. Measured 13x faster on a real 64-row store (21ms -> 1.6ms).
_EMBEDDING_FIELD_RE = re.compile(
    r'"embedding"\s*:\s*\[[^\]]*\]\s*,|,\s*"embedding"\s*:\s*\[[^\]]*\]|"embedding"\s*:\s*\[[^\]]*\]'
)


def _read_jsonl_light(path: Path) -> list[dict]:
    """Like `_read_jsonl`, but strips any `embedding` field before parsing —
    for UI display / counting only. NEVER use this where retrieval similarity
    is needed."""
    if not path.exists():
        return []
    entries = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                if '"embedding"' in line:
                    line = _EMBEDDING_FIELD_RE.sub("", line, count=1)
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError as e:
        print(f"[memory warning: could not read {path.name}: {e}]")
    return entries


# ── atomic write helpers (2026-09-04, CHECKPOINT 2B.6) ──────────────────────
# Root cause of the live `[WinError 5] Access is denied: relationship.jsonl.tmp
# -> relationship.jsonl`: (1) every write to a store used the SAME `.tmp` path,
# so two consecutive off-path finalizers writing the same store could stamp on
# each other's temp file; (2) on Windows `os.replace(tmp, dest)` fails with
# EACCES while ANOTHER handle to `dest` is open — and reads are deliberately
# unlocked (`_read_jsonl` opens `dest` with no FILE_SHARE_DELETE), so an off-path
# retrieval reading `relationship.jsonl` at the moment a finalizer replaces it
# raced. Fix: a UNIQUE temp path per write (never collides) + a short bounded
# retry on the transient rename-denied window (the competing read handle closes
# within milliseconds). Still fully atomic; still serialized by _WRITE_LOCK.
_RENAME_RETRY_ERRNOS = {13, 5, 32}  # EACCES / WinError 5 (denied) / WinError 32 (sharing)


def _unique_tmp(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")


def _atomic_replace(tmp: Path, dest: Path, *, attempts: int = 8, base_delay: float = 0.02) -> None:
    """os.replace with a bounded retry over the transient Windows
    rename-denied / sharing-violation window (a concurrent unlocked reader
    holding `dest` open). Raises the last error if it never clears."""
    last = None
    for i in range(attempts):
        try:
            os.replace(tmp, dest)
            return
        except OSError as e:
            last = e
            win = getattr(e, "winerror", None)
            if e.errno not in _RENAME_RETRY_ERRNOS and win not in (5, 32):
                raise
            time.sleep(base_delay * (i + 1))
    raise last


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    with _WRITE_LOCK:
        tmp = _unique_tmp(path)
        try:
            _ensure_dir()
            with open(tmp, "w", encoding="utf-8") as f:
                for entry in entries:
                    f.write(json.dumps(entry) + "\n")
            _atomic_replace(tmp, path)  # atomic — a concurrent reader never sees a half-file
        except OSError as e:
            print(f"[memory warning: could not write {path.name}: {e}]")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


# ─────────────────────────────────────────────────────────────────────────
# Embeddings + scoring
# ─────────────────────────────────────────────────────────────────────────
# ONE cached OpenAI client for embeddings. Constructing `OpenAI(...)` per call
# re-does DNS + TLS + pool setup every time; combined with the SDK's default
# retry policy (2 retries, exponential backoff) that turned a single flaky
# embedding into ~8 s of "unexplained" pre-generation latency. Explicit short
# timeout + one retry keeps a transient failure to ~a few seconds max, and the
# `embed` span records how long it actually took + whether it fell back.
_EMBED_CLIENT = None
_EMBED_CLIENT_KEY = None


def _embed_client():
    global _EMBED_CLIENT, _EMBED_CLIENT_KEY
    key = os.getenv("OPENAI_API_KEY") or ""
    if _EMBED_CLIENT is None or _EMBED_CLIENT_KEY != key:
        from openai import OpenAI
        _EMBED_CLIENT = OpenAI(api_key=key, timeout=8.0, max_retries=1)
        _EMBED_CLIENT_KEY = key
    return _EMBED_CLIENT


def embed_text(text: str) -> list[float]:
    """Returns an embedding vector, or [] if embeddings are unavailable.
    Callers must treat [] as 'fall back to lexical matching', not an error."""
    if not text or not text.strip():
        return []
    trace.span_start("embed", chars=len(text))
    try:
        resp = _embed_client().embeddings.create(model=EMBEDDING_MODEL, input=text)
        trace.span_end("embed", ok=True)
        return resp.data[0].embedding
    except Exception as e:
        trace.span_end("embed", ok=False, err=f"{type(e).__name__}: {str(e)[:120]}")
        print(f"[memory warning: embedding unavailable, falling back to lexical match: "
              f"{type(e).__name__}: {e}]", flush=True)
        return []


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _lexical_overlap(query: str, text: str, tags: Optional[list] = None) -> float:
    """Crude fallback relevance signal — word overlap between the query and
    an entry's text/tags. Used whenever an embedding isn't available."""
    query_words = set(query.lower().split())
    if not query_words:
        return 0.0
    entry_words = set(text.lower().split()) | set(" ".join(tags or []).lower().split())
    overlap = len(query_words & entry_words)
    return min(1.0, overlap / max(3, len(query_words)))


def _score_entry(query: str, query_embedding: list[float], entry: dict,
                  text_field: str, tag_field: str, weight_field: str) -> float:
    entry_embedding = entry.get("embedding") or []
    entry_text = entry.get(text_field, "")
    tags = entry.get(tag_field, [])

    if query_embedding and entry_embedding:
        semantic = cosine_similarity(query_embedding, entry_embedding)
    else:
        semantic = _lexical_overlap(query, entry_text, tags)

    lexical = _lexical_overlap(query, entry_text, tags)
    weight = clamp01(entry.get(weight_field, 0.5))

    return 0.75 * semantic + 0.15 * weight + 0.10 * lexical


# ─────────────────────────────────────────────────────────────────────────
# Retrieval memories
# ─────────────────────────────────────────────────────────────────────────
def load_memories() -> list[dict]:
    _ensure_dir()
    return _read_jsonl(MEMORIES_PATH)


def load_memories_light() -> list[dict]:
    """UI display / counting only — embeddings never parsed (2B.8)."""
    _ensure_dir()
    return _read_jsonl_light(MEMORIES_PATH)


def add_memory(text: str, retrieval_text: str, tags: list, importance: float,
               confidence: float, source_turn_ids: list | None = None) -> None:
    """Adds a new atomic memory. If a near-duplicate already exists, CONFIRM it
    instead of adding again: bump its observation count, refresh last_confirmed,
    merge provenance, and nudge its confidence up a little. Provenance fields
    (created_at / last_confirmed / source_turn_ids / observation_count /
    contradiction_count) are new and optional — older entries load without them.

    The embed call is done first (outside the lock), then the read-modify-write
    is serialized."""
    text = (text or "").strip()
    if not text:
        return

    embedding = embed_text(retrieval_text or text)
    now = _now_iso()
    with _WRITE_LOCK:
        memories = load_memories()
        if embedding:
            for m in memories:
                if cosine_similarity(embedding, m.get("embedding") or []) >= MEMORY_DUPLICATE_THRESHOLD:
                    m["observation_count"] = int(m.get("observation_count", 1)) + 1
                    m["last_confirmed"] = now
                    m["source_turn_ids"] = _merge_ids(m.get("source_turn_ids"), source_turn_ids)
                    m["confidence"] = clamp01(m.get("confidence", confidence) + 0.03)
                    _write_jsonl(MEMORIES_PATH, memories)
                    return
        memories.append({
            "id": _new_id("mem"),
            "text": text,
            "retrieval_text": retrieval_text or text,
            "tags": tags or [],
            "importance": clamp01(importance),
            "confidence": clamp01(confidence),
            "created_at": now,
            "last_confirmed": now,
            "source_turn_ids": list(source_turn_ids or []),
            "observation_count": 1,
            "contradiction_count": 0,
            "embedding": embedding,
        })
        _write_jsonl(MEMORIES_PATH, memories)


def _find_memory_idx(memories: list[dict], mem_id: str):
    return next((i for i, m in enumerate(memories) if m.get("id") == mem_id), None)


def retire_memory(mem_id: str) -> bool:
    """Remove one atomic memory by id — used by session consolidation for
    SUPERSEDE (old fact replaced) / DELETE_IF_OBSOLETE. Never raises."""
    if not mem_id:
        return False
    with _WRITE_LOCK:
        memories = load_memories()
        idx = _find_memory_idx(memories, mem_id)
        if idx is None:
            return False
        memories.pop(idx)
        _write_jsonl(MEMORIES_PATH, memories)
        return True


def weaken_memory(mem_id: str, delta: float = 0.15) -> bool:
    """Lower one atomic memory's confidence (session consolidation WEAKEN)."""
    if not mem_id:
        return False
    with _WRITE_LOCK:
        memories = load_memories()
        idx = _find_memory_idx(memories, mem_id)
        if idx is None:
            return False
        m = memories[idx]
        m["confidence"] = clamp01(clamp01(m.get("confidence", 0.5)) - abs(delta))
        m["contradiction_count"] = int(m.get("contradiction_count", 0)) + 1
        m["last_confirmed"] = _now_iso()
        memories[idx] = m
        _write_jsonl(MEMORIES_PATH, memories)
        return True


def retrieve_memories(query: str, top_k: int = 8, query_embedding: list[float] | None = None) -> list[dict]:
    memories = load_memories()
    if not memories or not query.strip():
        return []
    # query_embedding may be supplied by the caller to avoid recomputing the
    # SAME embedding for retrieve_memories + retrieve_user_model (identical
    # query -> identical vector -> identical results; pure latency dedup).
    if query_embedding is None:
        query_embedding = embed_text(query)
    scored = [(_score_entry(query, query_embedding, m, "text", "tags", "importance"), m) for m in memories]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [m for score, m in scored[:top_k] if score > 0]


# ─────────────────────────────────────────────────────────────────────────
# User model
# ─────────────────────────────────────────────────────────────────────────
def load_user_model() -> list[dict]:
    _ensure_dir()
    return _read_jsonl(USER_MODEL_PATH)


def load_user_model_light() -> list[dict]:
    """UI display / counting only — embeddings never parsed (2B.8)."""
    _ensure_dir()
    return _read_jsonl_light(USER_MODEL_PATH)


def apply_user_model_update(update: dict) -> None:
    """
    update: {"action": "add|strengthen|revise|remove", "text", "domains",
             "confidence", "stability", "source_turn_ids", "contradicts": bool}

    Finds the nearest existing entry (cosine similarity). If close enough,
    updates it IN PLACE.

    A well-established hypothesis (stability="stable" AND observation_count >=
    STABLE_OBS_COUNT AND confidence >= STABLE_CONFIDENCE) is NOT casually
    overwritten by a single observation:
      - a lone contradiction lowers its confidence a little and bumps
        contradiction_count; the text is replaced only on an explicit
        action="revise" carrying its OWN high confidence (>= STABLE_CONFIDENCE).
      - consistent repeat evidence (add/strengthen matching an existing entry)
        raises confidence + observation_count and promotes tentative -> stable
        past STABLE_OBS_COUNT.
    """
    action = (update.get("action") or "add").lower()
    text = (update.get("text") or "").strip()
    if action == "remove" and not text:
        return

    embedding = embed_text(text) if text else []  # slow part, outside the lock
    _WRITE_LOCK.acquire()
    try:
        _apply_hypothesis_update_locked(
            USER_MODEL_PATH, load_user_model, "user", "domains",
            action, text, embedding, update, USER_MODEL_MATCH_THRESHOLD)
    finally:
        _WRITE_LOCK.release()


def _apply_hypothesis_update_locked(path, loader, id_prefix, tag_field,
                                    action, text, embedding, update, match_threshold):
    """Shared confidence/stability-aware update logic for the user model, the
    relationship model, and the self-model — all three are confidence-weighted
    hypothesis stores with the same 'don't let one observation overwrite a
    well-established belief' rule."""
    entries = loader()
    now = _now_iso()
    best_idx, best_sim = None, 0.0
    if embedding:
        for i, e in enumerate(entries):
            sim = cosine_similarity(embedding, e.get("embedding") or [])
            if sim > best_sim:
                best_sim, best_idx = sim, i
    matched = best_idx is not None and best_sim >= match_threshold

    if action == "remove":
        if matched:
            entries.pop(best_idx)
            _write_jsonl(path, entries)
        return
    if action == "weaken":
        # session-consolidation WEAKEN — a belief the completed session made
        # LESS certain (but not disproven). Lower confidence, register the
        # pushback, keep the text. Never creates a new entry.
        if matched:
            entry = entries[best_idx]
            entry["confidence"] = clamp01(clamp01(entry.get("confidence", 0.5)) - 0.15)
            entry["contradiction_count"] = int(entry.get("contradiction_count", 0)) + 1
            entry["last_observed"] = now
            entry["source_turn_ids"] = _merge_ids(entry.get("source_turn_ids"),
                                                  update.get("source_turn_ids") or [])
            if entry["confidence"] < 0.2 and entry.get("stability") == "stable":
                entry["stability"] = "tentative"
            entries[best_idx] = entry
            _write_jsonl(path, entries)
        return
    if not text:
        return

    src = update.get("source_turn_ids") or []
    incoming_conf = update.get("confidence")

    if matched:
        entry = entries[best_idx]
        obs = int(entry.get("observation_count", 1))
        cur_conf = clamp01(entry.get("confidence", 0.5))
        stable = (entry.get("stability") == "stable" and obs >= STABLE_OBS_COUNT
                  and cur_conf >= STABLE_CONFIDENCE)
        contradicts = bool(update.get("contradicts")) or action == "revise"

        if stable and contradicts and not (
                action == "revise" and incoming_conf is not None
                and clamp01(incoming_conf) >= STABLE_CONFIDENCE):
            # protect the established belief: register the contradiction, nudge
            # confidence down, keep the text.
            entry["contradiction_count"] = int(entry.get("contradiction_count", 0)) + 1
            entry["confidence"] = clamp01(cur_conf - 0.08)
            entry["last_observed"] = now
            entry["source_turn_ids"] = _merge_ids(entry.get("source_turn_ids"), src)
            if entry["contradiction_count"] >= 3:
                entry["stability"] = "tentative"   # enough pushback to reopen it
        else:
            if action == "revise":
                entry["text"] = text
                entry["embedding"] = embedding or entry.get("embedding", [])
            entry["observation_count"] = obs + 1
            if incoming_conf is not None:
                entry["confidence"] = clamp01(0.5 * cur_conf + 0.5 * clamp01(incoming_conf) + 0.05)
            else:
                entry["confidence"] = clamp01(cur_conf + 0.05)
            entry["last_observed"] = now
            entry["source_turn_ids"] = _merge_ids(entry.get("source_turn_ids"), src)
            entry[tag_field] = update.get("domains") or update.get(tag_field) or entry.get(tag_field, [])
            new_stability = update.get("stability")
            if new_stability:
                entry["stability"] = new_stability
            elif entry.get("observation_count", 1) >= STABLE_OBS_COUNT and entry.get("confidence", 0) >= STABLE_CONFIDENCE:
                entry["stability"] = "stable"
        entries[best_idx] = entry
    else:
        entries.append({
            "id": _new_id(id_prefix),
            "text": text,
            tag_field: update.get("domains") or update.get(tag_field) or [],
            "kind": update.get("kind"),
            "confidence": clamp01(incoming_conf if incoming_conf is not None else 0.5),
            "stability": update.get("stability") or "tentative",
            "created_at": now,
            "last_observed": now,
            "observation_count": 1,
            "contradiction_count": 0,
            "source_turn_ids": list(src),
            "embedding": embedding,
        })

    _write_jsonl(path, entries)


def retrieve_user_model(query: str, top_k: int = 6, query_embedding: list[float] | None = None) -> list[dict]:
    entries = load_user_model()
    if not entries or not query.strip():
        return []
    if query_embedding is None:
        query_embedding = embed_text(query)
    scored = [(_score_entry(query, query_embedding, e, "text", "domains", "confidence"), e) for e in entries]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [e for score, e in scored[:top_k] if score > 0]


# ─────────────────────────────────────────────────────────────────────────
# Relationship model  (Eliana <-> this user) and Eliana self-model.
#
# Both are confidence-weighted hypothesis stores with the SAME schema and the
# SAME "one observation doesn't overwrite an established belief" update rule as
# the user model (_apply_hypothesis_update_locked). They differ only in what
# they describe:
#   USER MODEL         — what Eliana believes about the USER
#   RELATIONSHIP MODEL — what Eliana believes about the RELATIONSHIP
#                        (norms, running jokes, unresolved disagreements,
#                         shared events, trust/familiarity)
#   SELF MODEL         — persistent things Eliana holds about HERSELF
#                        (preferences, judgments, commitments, boundaries,
#                         recurring reactions, things she's changed her mind on)
# ─────────────────────────────────────────────────────────────────────────
def load_relationship() -> list[dict]:
    _ensure_dir()
    return _read_jsonl(RELATIONSHIP_PATH)


def load_relationship_light() -> list[dict]:
    """UI display / counting only — embeddings never parsed (2B.8)."""
    _ensure_dir()
    return _read_jsonl_light(RELATIONSHIP_PATH)


def load_self_model() -> list[dict]:
    _ensure_dir()
    return _read_jsonl(SELF_MODEL_PATH)


def load_self_model_light() -> list[dict]:
    """UI display / counting only — embeddings never parsed (2B.8)."""
    _ensure_dir()
    return _read_jsonl_light(SELF_MODEL_PATH)


def apply_relationship_update(update: dict) -> None:
    """update: same shape as a user-model update, plus optional "kind"
    (norm|joke|disagreement|event|trust|pattern). Not certainty — a lone
    observation cannot rewrite an established relationship fact."""
    action = (update.get("action") or "add").lower()
    text = (update.get("text") or "").strip()
    if action == "remove" and not text:
        return
    embedding = embed_text(text) if text else []
    _WRITE_LOCK.acquire()
    try:
        _apply_hypothesis_update_locked(
            RELATIONSHIP_PATH, load_relationship, "rel", "domains",
            action, text, embedding, update, STORE_MATCH_THRESHOLD)
    finally:
        _WRITE_LOCK.release()


def apply_self_model_update(update: dict) -> None:
    """update: same shape, plus optional "kind"
    (preference|judgment|commitment|boundary|reaction|changed_mind).

    IMPORTANT: user disagreement or an evaluator score ALONE must never rewrite
    Eliana's self-model — callers should only emit these updates when there is
    actual evidence from Eliana's OWN expressed behavior/judgment this turn. The
    stability protection here is the last line of defense, not the policy."""
    action = (update.get("action") or "add").lower()
    text = (update.get("text") or "").strip()
    if action == "remove" and not text:
        return
    embedding = embed_text(text) if text else []
    _WRITE_LOCK.acquire()
    try:
        _apply_hypothesis_update_locked(
            SELF_MODEL_PATH, load_self_model, "self", "domains",
            action, text, embedding, update, STORE_MATCH_THRESHOLD)
    finally:
        _WRITE_LOCK.release()


def _retrieve_store(loader, query: str, top_k: int, tag_field: str,
                    query_embedding=None) -> list[dict]:
    entries = loader()
    if not entries:
        return []
    q = (query or "").strip()
    if not q:
        # no query context: surface the most-established entries
        return sorted(entries, key=lambda e: (e.get("confidence", 0) or 0)
                      + 0.05 * (e.get("observation_count", 0) or 0), reverse=True)[:top_k]
    if query_embedding is None:
        query_embedding = embed_text(q)
    scored = [(_score_entry(q, query_embedding, e, "text", tag_field, "confidence"), e) for e in entries]
    scored.sort(key=lambda x: x[0], reverse=True)
    return [e for score, e in scored[:top_k] if score > 0]


def retrieve_relationship(query: str, top_k: int = 5, query_embedding=None) -> list[dict]:
    return _retrieve_store(load_relationship, query, top_k, "domains", query_embedding)


def retrieve_self_model(query: str, top_k: int = 5, query_embedding=None) -> list[dict]:
    return _retrieve_store(load_self_model, query, top_k, "domains", query_embedding)


# ─────────────────────────────────────────────────────────────────────────
# Pending threads / open loops.  active | waiting | resolved | abandoned
# ─────────────────────────────────────────────────────────────────────────
_THREAD_STATES = {"active", "waiting", "resolved", "abandoned"}


def load_pending_threads() -> list[dict]:
    _ensure_dir()
    return _read_jsonl(PENDING_THREADS_PATH)


def load_pending_threads_light() -> list[dict]:
    """UI display / counting only — embeddings never parsed (2B.8)."""
    _ensure_dir()
    return _read_jsonl_light(PENDING_THREADS_PATH)


def apply_pending_thread_update(update: dict) -> None:
    """update: {"action": "add|update|resolve|abandon", "id"?, "topic",
                "status"?, "importance"?, "confidence"?, "source_turn_ids"?}"""
    action = (update.get("action") or "add").lower()
    topic = (update.get("topic") or "").strip()
    tid = update.get("id")
    now = _now_iso()

    embedding = embed_text(topic) if topic else []
    with _WRITE_LOCK:
        threads = load_pending_threads()
        idx = None
        if tid:
            idx = next((i for i, t in enumerate(threads) if t.get("id") == tid), None)
        if idx is None and embedding:
            best_sim = 0.0
            for i, t in enumerate(threads):
                sim = cosine_similarity(embedding, t.get("embedding") or [])
                if sim > best_sim:
                    best_sim, idx = sim, i
            if best_sim < STORE_MATCH_THRESHOLD:
                idx = None

        if action in ("resolve", "abandon"):
            if idx is not None:
                threads[idx]["status"] = "resolved" if action == "resolve" else "abandoned"
                threads[idx]["updated_at"] = now
                threads[idx]["source_turn_ids"] = _merge_ids(
                    threads[idx].get("source_turn_ids"), update.get("source_turn_ids"))
                _write_jsonl(PENDING_THREADS_PATH, threads)
            return

        if not topic and idx is None:
            return

        new_status = update.get("status")
        if new_status not in _THREAD_STATES:
            new_status = None

        if idx is not None:
            t = threads[idx]
            if topic:
                t["topic"] = topic
                t["embedding"] = embedding or t.get("embedding", [])
            if new_status:
                t["status"] = new_status
            if update.get("importance") is not None:
                t["importance"] = clamp01(update["importance"])
            if update.get("confidence") is not None:
                t["confidence"] = clamp01(update["confidence"])
            t["updated_at"] = now
            t["source_turn_ids"] = _merge_ids(t.get("source_turn_ids"), update.get("source_turn_ids"))
            threads[idx] = t
        else:
            threads.append({
                "id": _new_id("thread"),
                "topic": topic,
                "status": new_status or "active",
                "importance": clamp01(update.get("importance", 0.5)),
                "confidence": clamp01(update.get("confidence", 0.6)),
                "created_at": now,
                "updated_at": now,
                "source_turn_ids": list(update.get("source_turn_ids") or []),
                "embedding": embedding,
            })
        _write_jsonl(PENDING_THREADS_PATH, threads)


def retrieve_pending_threads(query: str = "", top_k: int = 5, query_embedding=None,
                             include_closed: bool = False) -> list[dict]:
    threads = load_pending_threads()
    if not include_closed:
        threads = [t for t in threads if (t.get("status") or "active") in ("active", "waiting")]
    if not threads:
        return []
    q = (query or "").strip()
    if not q:
        return sorted(threads, key=lambda t: (t.get("importance", 0) or 0), reverse=True)[:top_k]
    if query_embedding is None:
        query_embedding = embed_text(q)
    scored = [(_score_entry(q, query_embedding, t, "topic", "domains", "importance"), t) for t in threads]
    scored.sort(key=lambda x: x[0], reverse=True)
    # always keep at least the most important active thread in scope
    picked = [t for s, t in scored[:top_k] if s > 0]
    if not picked:
        picked = sorted(threads, key=lambda t: (t.get("importance", 0) or 0), reverse=True)[:1]
    return picked


# ─────────────────────────────────────────────────────────────────────────
# Narrative summary
# ─────────────────────────────────────────────────────────────────────────
def load_narrative() -> str:
    _ensure_dir()
    if NARRATIVE_PATH.exists():
        try:
            return NARRATIVE_PATH.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def save_narrative(text: str) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            NARRATIVE_PATH.write_text((text or "").strip() + "\n", encoding="utf-8")
        except OSError as e:
            print(f"[memory warning: could not save narrative summary: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# Compact rolling context state  (MASTER REFACTOR, 2026-09-09 — stopgap)
#
# The compact [USER] / [RELATIONSHIP] / [WATCH FOR] fields the conversational
# generation prompt consumes. This is a SIDECAR, not a maintained store yet —
# the real maintainer (regenerate on a cadence) is separate follow-up work
# (CLAUDE_COMPACT §29.2). For now it is: written by nobody automatically,
# readable/settable by hand or by tests to validate the assembly. When absent
# or partial, eliana_context falls back to a 1-line derivation from the atomic
# stores. `narrative` here, when set, overrides load_narrative() for the
# [NARRATIVE] field (also test-only).
#
# Shape: {"user": str|None, "relationship": str|None, "watch_for": str|None,
#         "narrative": str|None}
# ─────────────────────────────────────────────────────────────────────────
COMPACT_STATE_PATH = MEMORY_DIR / "compact_state.json"


def load_compact_state() -> dict:
    _ensure_dir()
    if COMPACT_STATE_PATH.exists():
        try:
            data = json.loads(COMPACT_STATE_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_compact_state(state: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            COMPACT_STATE_PATH.write_text(
                json.dumps(state or {}, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            print(f"[memory warning: could not save compact state: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# Relationship-dimension LEDGER + pending positive-evidence log + cadence
# counters. Persistence only — all logic is in eliana_relationship.py /
# eliana_digest.py. Same failure philosophy as every other store: warn, never
# raise, never block a turn.
# ─────────────────────────────────────────────────────────────────────────
def load_relationship_dims() -> Optional[dict]:
    _ensure_dir()
    if RELATIONSHIP_DIMS_PATH.exists():
        try:
            return json.loads(RELATIONSHIP_DIMS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
    return None


# UI display / counting — the ledger JSON is tiny and has no embeddings, so
# this is just an alias for symmetry with the other *_light accessors.
load_relationship_dims_light = load_relationship_dims


def save_relationship_dims(state: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        tmp = _unique_tmp(RELATIONSHIP_DIMS_PATH)
        try:
            tmp.write_text(json.dumps(state or {}, indent=2, ensure_ascii=False), encoding="utf-8")
            _atomic_replace(tmp, RELATIONSHIP_DIMS_PATH)
        except OSError as e:
            print(f"[memory warning: could not save relationship ledger: {e}]")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def append_relationship_dims_history(row: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            with open(RELATIONSHIP_DIMS_HISTORY_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        except OSError as e:
            print(f"[memory warning: could not append relationship-ledger history: {e}]")


def load_relationship_dims_history(limit: int = 0) -> list[dict]:
    rows = _read_jsonl(RELATIONSHIP_DIMS_HISTORY_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


def append_pending_relationship_evidence(entry: dict) -> None:
    """One positive-relationship-evidence row logged by the per-turn evaluator
    (responsibility 9). Judged later, in aggregate, by the digest window —
    NEVER credited to the score at log time."""
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            with open(RELATIONSHIP_EVIDENCE_PENDING_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps({**(entry or {}), "logged_at": _now_iso()}) + "\n")
        except OSError as e:
            print(f"[memory warning: could not append pending relationship evidence: {e}]")


def load_pending_relationship_evidence() -> list[dict]:
    return _read_jsonl(RELATIONSHIP_EVIDENCE_PENDING_PATH)


def archive_pending_relationship_evidence(window_note: str = "") -> int:
    """Move every currently-pending evidence row into the processed log
    (stamped with the window that consumed it) and clear the pending file.
    Called by the digest after it has judged the window. Returns the count
    archived. Never raises."""
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            rows = _read_jsonl(RELATIONSHIP_EVIDENCE_PENDING_PATH)
        except Exception:
            rows = []
        if not rows:
            return 0
        try:
            stamp = _now_iso()
            with open(RELATIONSHIP_EVIDENCE_PROCESSED_PATH, "a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps({**r, "processed_at": stamp,
                                        "window_note": (window_note or "")[:240]}) + "\n")
            RELATIONSHIP_EVIDENCE_PENDING_PATH.unlink()
        except OSError as e:
            print(f"[memory warning: could not archive pending relationship evidence: {e}]")
            return 0
        return len(rows)


def load_cadence() -> dict:
    _ensure_dir()
    if CADENCE_PATH.exists():
        try:
            data = json.loads(CADENCE_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_cadence(state: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        tmp = _unique_tmp(CADENCE_PATH)
        try:
            tmp.write_text(json.dumps(state or {}, indent=2), encoding="utf-8")
            _atomic_replace(tmp, CADENCE_PATH)
        except OSError as e:
            print(f"[memory warning: could not save cadence counters: {e}]")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def remove_memories_by_tag(tag: str) -> int:
    """Drop every atomic memory carrying `tag`. Returns the count removed.
    Used by the Eden dev-wipe tool to undo the prologue commit; not a routine
    operation. Never raises."""
    try:
        rows = _read_jsonl(MEMORIES_PATH)
    except Exception:
        return 0
    kept = [r for r in rows if tag not in (r.get("tags") or [])]
    removed = len(rows) - len(kept)
    if removed:
        _write_jsonl(MEMORIES_PATH, kept)
        try:
            _invalidate_store_counts_cache()
        except Exception:
            pass
    return removed


# ─────────────────────────────────────────────────────────────────────────
# Last evaluator result
# ─────────────────────────────────────────────────────────────────────────
def load_last_evaluation() -> Optional[dict]:
    _ensure_dir()
    if LAST_EVAL_PATH.exists():
        try:
            return json.loads(LAST_EVAL_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
    return None


def save_last_evaluation(evaluation: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            LAST_EVAL_PATH.write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"[memory warning: could not save last evaluation: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# Thinking-mode working state — NOT long-term memory. Tiny, mode-specific
# (current phi + the single most recent Thinking evaluation). Ownership of
# what phi *means* and its default/clamp range stays in eliana_thinking.py;
# this module just persists whatever dict it's handed.
# ─────────────────────────────────────────────────────────────────────────
def load_thinking_state() -> dict:
    _ensure_dir()
    if THINKING_STATE_PATH.exists():
        try:
            return json.loads(THINKING_STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_thinking_state(state: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            THINKING_STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"[memory warning: could not save thinking state: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# Context assembly — compact block handed to generation + internal state
# ─────────────────────────────────────────────────────────────────────────
def format_memory_section(narrative: str, user_model_entries: list[dict], memories: list[dict]) -> str:
    """Builds the compact NARRATIVE/USER MODEL/MEMORIES block described in
    the architecture doc. Never dumps the full stores — only what was
    already retrieved as relevant for this turn."""
    user_model_text = "\n".join(f"- {e['text']}" for e in user_model_entries) or "None yet."
    memories_text = "\n".join(f"- {m['text']}" for m in memories) or "None retrieved."

    return f"""NARRATIVE CONTEXT:
{narrative or "None yet — no persistent narrative established."}

RELEVANT USER MODEL:
{user_model_text}

RELEVANT MEMORIES:
{memories_text}"""


def strip_embeddings(entries: list[dict]) -> list[dict]:
    """For CLI inspection — same entries, without the giant vectors."""
    return [{k: v for k, v in e.items() if k != "embedding"} for e in entries]


# ─────────────────────────────────────────────────────────────────────────
# Personality Profile — a READ-ONLY, LLM-free view over the existing stores.
#
# The historical "personality fragments" concept is already implemented across
# user_model / relationship / self_model / memories: each row is a compact,
# provenance-bearing, confidence-aware observation. This function groups the
# ACTIVE ones for inspection. It creates NOTHING, mutates NOTHING, makes no
# model call, and never returns an embedding vector.
#
# Retirement in this codebase is a HARD DELETE (retire_memory / action="remove"
# pop the row), so there are normally no superseded rows to hide — but a row
# defensively marked retired/superseded is still filtered out here.
# ─────────────────────────────────────────────────────────────────────────
_PROFILE_FIELDS = ("id", "text", "kind", "domains", "tags", "confidence",
                   "stability", "importance", "observation_count",
                   "contradiction_count", "created_at", "last_confirmed",
                   "last_observed", "status")


def _is_retired(e: dict) -> bool:
    if e.get("retired") is True or e.get("superseded") is True:
        return True
    return str(e.get("status") or "").lower() in ("retired", "superseded", "obsolete")


def _profile_row(e: dict) -> dict:
    row = {k: e.get(k) for k in _PROFILE_FIELDS if k in e}
    obs = int(e.get("observation_count", 1) or 1)
    conf = float(e.get("confidence", 0.0) or 0.0)
    stab = str(e.get("stability") or "").lower()
    # "established" vs "hypothesis" — a plain-language strength label the UI shows
    # so inferred/tentative rows are visibly distinct from stronger observations.
    row["strength"] = (
        "established" if (stab == "stable" and obs >= STABLE_OBS_COUNT and conf >= STABLE_CONFIDENCE)
        else "supported" if (conf >= STABLE_CONFIDENCE or obs >= 2)
        else "hypothesis"
    )
    row["source_turn_count"] = len(e.get("source_turn_ids") or [])
    return row


def _profile_group(loader, *, min_conf: float, limit: int, order_key=None) -> list[dict]:
    try:
        entries = [e for e in loader() if isinstance(e, dict) and not _is_retired(e)]
    except Exception:
        return []
    entries = [e for e in entries if float(e.get("confidence", 0.0) or 0.0) >= min_conf
               and (e.get("text") or "").strip()]
    key = order_key or (lambda e: (float(e.get("confidence", 0) or 0)
                                   + 0.06 * int(e.get("observation_count", 1) or 1)))
    entries.sort(key=key, reverse=True)
    return [_profile_row(e) for e in entries[:limit]]


def personality_profile(*, min_conf: float = 0.35, limit_per_group: int = 24) -> dict:
    """Grouped, active, embedding-free view of what Eliana currently holds about
    the user, the relationship, and herself — plus the most-established atomic
    memories. Read-only; no LLM call; no persistence touched."""
    threads = []
    try:
        for t in load_pending_threads():
            if str(t.get("status") or "active").lower() in ("active", "waiting") and (t.get("topic") or "").strip():
                threads.append({
                    "id": t.get("id"), "topic": t.get("topic"),
                    "status": t.get("status") or "active",
                    "importance": round(float(t.get("importance", 0) or 0), 2),
                    "source_turn_count": len(t.get("source_turn_ids") or []),
                })
        threads.sort(key=lambda t: t["importance"], reverse=True)
    except Exception:
        threads = []
    narrative = ""
    try:
        narrative = load_narrative()
    except Exception:
        pass
    return {
        "generated_at": _now_iso(),
        "read_only": True,
        "note": ("Grouped from the live user_model / relationship / self_model / "
                 "memories stores. 'hypothesis' = inferred or tentative; "
                 "'supported' / 'established' = stronger, repeated or explicit. "
                 "Retrieval vectors are never included."),
        "user": _profile_group(load_user_model, min_conf=min_conf, limit=limit_per_group),
        "relationship": _profile_group(load_relationship, min_conf=min_conf, limit=limit_per_group),
        "eliana_self": _profile_group(load_self_model, min_conf=min_conf, limit=limit_per_group),
        "relevant_memories": _profile_group(
            load_memories, min_conf=STABLE_CONFIDENCE, limit=16,
            order_key=lambda e: (float(e.get("importance", 0) or 0)
                                 + float(e.get("confidence", 0) or 0))),
        "open_threads": threads[:12],
        "narrative": narrative,
        "counts": {
            "user_model": _safe_len(load_user_model),
            "relationship": _safe_len(load_relationship),
            "self_model": _safe_len(load_self_model),
            "memories": _safe_len(load_memories),
            "pending_threads": _safe_len(load_pending_threads),
        },
        "thresholds": {"min_confidence": min_conf,
                       "established_needs": {"stability": "stable",
                                             "observation_count": STABLE_OBS_COUNT,
                                             "confidence": STABLE_CONFIDENCE}},
    }


def _safe_len(loader) -> int:
    try:
        return len(loader())
    except Exception:
        return 0


# ─────────────────────────────────────────────────────────────────────────
# Structured affect / emotion state — canonical machine representation of
# USER_17D_STATE / ELIANA_17D_STATE / USER_EMOTIONS / ELIANA_EMOTIONS + the
# six cognitive sensitivities. This module only reads/writes the blob; all
# schema, decay, clamping and update logic is in eliana_affect.py.
# ─────────────────────────────────────────────────────────────────────────
def load_affect_state() -> Optional[dict]:
    _ensure_dir()
    if AFFECT_STATE_PATH.exists():
        try:
            return json.loads(AFFECT_STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
    return None


def save_affect_state(state: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        tmp = _unique_tmp(AFFECT_STATE_PATH)
        try:
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            _atomic_replace(tmp, AFFECT_STATE_PATH)  # atomic
        except OSError as e:
            print(f"[memory warning: could not save affect state: {e}]")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def append_affect_snapshot(snapshot: dict) -> None:
    """One line per committed turn — the historical record a future V-model /
    avatar reads to show the affect state that went with each turn."""
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            with open(AFFECT_HISTORY_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(snapshot) + "\n")
        except OSError as e:
            print(f"[memory warning: could not append affect history: {e}]")


def load_affect_history(limit: int = 0) -> list[dict]:
    entries = _read_jsonl(AFFECT_HISTORY_PATH)
    return entries[-limit:] if (limit and limit > 0) else entries


# ─────────────────────────────────────────────────────────────────────────
# Previous-session capsules — a compact, REPLACEABLE 5-10 line recap written
# when a session closes (New Session). Separate from durable long-term memory:
# this is immediate continuity ("what we were doing / where things ended").
# Only the last few are kept.
# ─────────────────────────────────────────────────────────────────────────
SESSION_CAPSULES_PATH = MEMORY_DIR / "session_capsules.jsonl"
CANONICAL_HISTORY_PATH = MEMORY_DIR / "canonical_history.jsonl"  # path only (owned by eliana_history)
_MAX_CAPSULES = 8


def append_session_capsule(capsule: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            rows = _read_jsonl(SESSION_CAPSULES_PATH)
            rows.append({**(capsule or {}), "written_at": _now_iso()})
            _write_jsonl(SESSION_CAPSULES_PATH, rows[-_MAX_CAPSULES:])
        except OSError as e:
            print(f"[memory warning: could not append session capsule: {e}]")


def load_session_capsules(limit: int = 0) -> list[dict]:
    rows = _read_jsonl(SESSION_CAPSULES_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


def latest_session_capsule() -> Optional[dict]:
    rows = _read_jsonl(SESSION_CAPSULES_PATH)
    return rows[-1] if rows else None


# ─────────────────────────────────────────────────────────────────────────
# Centralized destructive reset. ONE place that knows every durable
# conversational store Eliana keeps. NEVER touches anything outside
# MEMORY_DIR (no .env, no config, no prompts, no .claude/).
# ─────────────────────────────────────────────────────────────────────────
# The curated long-term-memory / affect stores — what "Clear Memories" removes.
_MEMORY_SCOPE_PATHS = (
    MEMORIES_PATH, USER_MODEL_PATH, NARRATIVE_PATH, RELATIONSHIP_PATH,
    SELF_MODEL_PATH, PENDING_THREADS_PATH, AFFECT_STATE_PATH, AFFECT_HISTORY_PATH,
    RELATIONSHIP_DIMS_PATH, RELATIONSHIP_DIMS_HISTORY_PATH,
    RELATIONSHIP_EVIDENCE_PENDING_PATH, RELATIONSHIP_EVIDENCE_PROCESSED_PATH,
)
# Everything durable + conversational — what "Clear All Stored Eliana Data"
# removes. Adds the canonical history, session capsules, and the small
# derived working-state files.
_ALL_SCOPE_PATHS = _MEMORY_SCOPE_PATHS + (
    CANONICAL_HISTORY_PATH, SESSION_CAPSULES_PATH, THINKING_STATE_PATH, LAST_EVAL_PATH,
    MEMORY_DIR / "eden_mode.json",   # Eden-mode session flag (executor sidecar)
    COMPACT_STATE_PATH,              # compact rolling context sidecar (master refactor)
    CADENCE_PATH,                    # digest / rotation turn counters
)

_WIPE_SCOPES = {"memories": _MEMORY_SCOPE_PATHS, "all": _ALL_SCOPE_PATHS}


def wipe(scope: str) -> dict:
    """Delete the durable stores for `scope` ("memories" | "all"). Files that
    don't exist are reported as `missing`, not errors. Returns
    {scope, removed:[names], missing:[names], errors:[{name,error}]}.

    This is the ONLY code that erases persistent Eliana data. It refuses any
    path that is not directly inside MEMORY_DIR."""
    paths = _WIPE_SCOPES.get(scope)
    if paths is None:
        return {"scope": scope, "removed": [], "missing": [], "errors": [
            {"name": scope, "error": f"unknown wipe scope {scope!r}"}]}
    removed, missing, errors = [], [], []
    mem_dir = MEMORY_DIR.resolve()
    with _WRITE_LOCK:
        for p in paths:
            try:
                if p.resolve().parent != mem_dir:
                    errors.append({"name": p.name, "error": "refused: outside MEMORY_DIR"})
                    continue
                if p.exists():
                    p.unlink()
                    removed.append(p.name)
                else:
                    missing.append(p.name)
                # tidy stray temp files from an interrupted atomic write
                # (legacy shared name + the current unique-per-write pattern)
                legacy = p.with_suffix(p.suffix + ".tmp")
                if legacy.exists():
                    legacy.unlink()
                for stray in p.parent.glob(f".{p.name}.*.tmp"):
                    try:
                        stray.unlink()
                    except OSError:
                        pass
            except OSError as e:
                errors.append({"name": p.name, "error": str(e)})
    print(f"[memory] wipe({scope}): removed={removed} missing={len(missing)} errors={len(errors)}",
          flush=True)
    _STORE_COUNTS_CACHE["value"] = None   # a wipe must be reflected immediately, not after the TTL
    return {"scope": scope, "removed": removed, "missing": missing, "errors": errors}


def _count_jsonl_lines(path: Path) -> int:
    """Count non-blank lines WITHOUT json.loads()-ing them. 2B.8: atomic
    memories / user-model / relationship / self-model / pending-thread rows
    each carry a full embedding vector (~1500 floats, ~20-30 KB of JSON per
    row) — `len(_read_jsonl(path))` was parsing megabytes of float arrays on
    the EVENT LOOP just to report a row COUNT for the UI. Measured on a real
    store: `store_counts()` (full parse) ~120 ms locally, scaling to seconds on
    a longer-lived real session with more rows — the dominant identified cause
    of the ElevenLabs-path event-loop stalls (`build_ui_state()` calls this via
    `/api/voice/state`, the 0.7 s poller, and twice per turn — all synchronous,
    all on the loop). A line count needs none of that content."""
    if not path.exists():
        return 0
    n = 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    n += 1
    except OSError:
        return 0
    return n


_STORE_COUNTS_CACHE = {"t": 0.0, "value": None}
_STORE_COUNTS_TTL_S = 0.5   # store rows change at turn granularity, not sub-second


def store_counts() -> dict:
    """Row/char counts for each durable store — for the UI Session/Data panel
    and post-wipe verification. Never raises. Deliberately does NOT parse row
    content (see `_count_jsonl_lines`) — a count needs no embeddings.

    2B.8: cached for `_STORE_COUNTS_TTL_S` — `build_ui_state()` (which calls
    this) is invoked synchronously on the event loop from several places
    (a 0.7 s poller, twice per turn, and every `/api/voice/state` POST — which
    the ElevenLabs browser player fires on nearly every mic/phase transition,
    far more often than the store can actually change), so a burst of calls
    within one turn no longer re-reads the same files repeatedly."""
    import time as _t
    now = _t.monotonic()
    if _STORE_COUNTS_CACHE["value"] is not None and (now - _STORE_COUNTS_CACHE["t"]) < _STORE_COUNTS_TTL_S:
        return _STORE_COUNTS_CACHE["value"]
    out = {}
    for p, key in ((MEMORIES_PATH, "memories"), (USER_MODEL_PATH, "user_model"),
                   (RELATIONSHIP_PATH, "relationship"), (SELF_MODEL_PATH, "self_model"),
                   (PENDING_THREADS_PATH, "pending_threads"),
                   (AFFECT_HISTORY_PATH, "affect_history"),
                   (RELATIONSHIP_DIMS_HISTORY_PATH, "relationship_dims_history"),
                   (RELATIONSHIP_EVIDENCE_PENDING_PATH, "relationship_evidence_pending"),
                   (SESSION_CAPSULES_PATH, "session_capsules"),
                   (CANONICAL_HISTORY_PATH, "canonical_history")):
        try:
            out[key] = _count_jsonl_lines(p)
        except Exception:
            out[key] = 0
    try:
        out["narrative_chars"] = len(load_narrative())
    except Exception:
        out["narrative_chars"] = 0
    _STORE_COUNTS_CACHE["t"] = now
    _STORE_COUNTS_CACHE["value"] = out
    return out


def _invalidate_store_counts_cache() -> None:
    """Called by wipe() so a destructive reset is reflected immediately
    instead of waiting out the cache TTL."""
    _STORE_COUNTS_CACHE["value"] = None
