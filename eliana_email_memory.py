"""
eliana_email_memory.py — persistent store for the general JARVIS email
subsystem (JARVIS_EMAIL_HITL_DESIGN.md).

Deliberately a SEPARATE store from `eliana_memory.py` / `eliana_memory/`,
not folded into Eliana's own conversational-cognition directory:
  - `eliana_memory.py`'s own docstring scopes it to "conversational Eliana"
    (retrieval memories, user model, relationship, affect...) — email
    contact policy / drafts / risk logs are a different domain.
  - Clearing Eliana's companion memory (`wipe("memories"/"all")`) must never
    silently also erase a user's built-up email contact policy or style
    profile, and vice versa — two independent "forget" actions, not one.
  - Credential isolation (JARVIS_EMAIL_HITL_DESIGN.md 2.7) extends naturally
    to ALL of this subsystem's data living in its own gitignored directory.

The ONE exception, per the approved design (2.6, decision 4): the
re-extraction volume counter reuses `eliana_memory.load_cadence()`/
`save_cadence()` directly (the SAME file, a new key) — that specific reuse
was explicit in the approved doc text, unlike everything else here.

Same low-level conventions as `eliana_memory.py` (duplicated on purpose —
this project's stated philosophy: "some duplication is acceptable; no
provider abstraction module" — eliana_evaluator.py's docstring says the
same about call_model/extract_json). Leaf module: no project imports.

Failure behavior: identical to eliana_memory.py — persistence problems
never raise past a public function; they warn and return a safe default.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_WRITE_LOCK = threading.RLock()

DATA_DIR = Path(__file__).resolve().parent / "jarvis_email"

EMAIL_THREADS_PATH = DATA_DIR / "email_threads.json"                 # dict: thread_id -> record
CONTACT_POLICY_PATH = DATA_DIR / "contact_policy.json"                # dict: contact email -> profile
STYLE_PROFILE_PATH = DATA_DIR / "style_profile.json"                  # current version, single object
STYLE_PROFILE_HISTORY_PATH = DATA_DIR / "style_profile_history.jsonl"  # one row per version, append-only
TIER0_ACTIVATION_PATH = DATA_DIR / "email_tier0_activation.json"      # dict: category -> bool
RISK_LOG_PATH = DATA_DIR / "email_risk_log.jsonl"                     # append-only audit trail
EMAIL_APPROVALS_PATH = DATA_DIR / "email_approvals.json"              # dict: thread_id -> {content_hash, approved_at}
GMAIL_CREDENTIALS_PATH = DATA_DIR / "gmail_credentials.json"           # OAuth client secret (gitignored)
GMAIL_TOKEN_PATH = DATA_DIR / "gmail_token.json"                       # cached OAuth token (gitignored)

# calibration subsystem (feedback / revision / satisfaction / persistent
# preferences) — see eliana_email_calibration.py
FEEDBACK_EVENTS_PATH = DATA_DIR / "feedback_events.jsonl"             # append-only, never overwritten
DRAFT_SATISFACTION_PATH = DATA_DIR / "draft_satisfaction.json"         # dict: thread_id -> {version, satisfactory_at}
STYLE_PREFERENCES_PATH = DATA_DIR / "style_preferences.json"           # dict: pref_id -> {text, kind, conditions, confirmed_by_user, ...}
INTERPRETATION_CANDIDATES_PATH = DATA_DIR / "interpretation_candidates.jsonl"  # append-only — every analysis run, promoted or not
CLARIFICATIONS_PATH = DATA_DIR / "clarifications.jsonl"                # append-only — question asked, answer appended as a new row
APPROVED_EVIDENCE_PATH = DATA_DIR / "approved_evidence.jsonl"          # append-only — positive evidence: explicit satisfaction/approval only


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_dir() -> None:
    DATA_DIR.mkdir(exist_ok=True)


def _unique_tmp(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp")


def _atomic_replace(tmp: Path, dest: Path, *, attempts: int = 8, base_delay: float = 0.02) -> None:
    """Same bounded-retry atomic replace as eliana_memory.py — a concurrent
    unlocked reader holding `dest` open transiently denies os.replace on
    Windows; retry clears it without ever losing atomicity."""
    import time
    last = None
    for i in range(attempts):
        try:
            os.replace(tmp, dest)
            return
        except OSError as e:
            last = e
            if getattr(e, "winerror", None) in (5, 32) or e.errno in (13, 5, 32):
                time.sleep(base_delay * (2 ** i))
                continue
            break
    if last:
        raise last


def _read_json(path: Path, default):
    _ensure_dir()
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path: Path, data) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        tmp = _unique_tmp(path)
        try:
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            _atomic_replace(tmp, path)
        except OSError as e:
            print(f"[email_memory warning: could not save {path.name}: {e}]")
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def _read_jsonl(path: Path) -> list:
    _ensure_dir()
    if not path.exists():
        return []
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
                    continue
    except OSError as e:
        print(f"[email_memory warning: could not read {path.name}: {e}]")
    return entries


def _append_jsonl(path: Path, row: dict) -> None:
    _ensure_dir()
    with _WRITE_LOCK:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"[email_memory warning: could not append {path.name}: {e}]")


# ─────────────────────────────────────────────────────────────────────────
# email threads (eliana_email_state.py's persistence)
# ─────────────────────────────────────────────────────────────────────────
def load_threads() -> dict:
    return _read_json(EMAIL_THREADS_PATH, {})


def save_threads(threads: dict) -> None:
    _write_json(EMAIL_THREADS_PATH, threads)


# ─────────────────────────────────────────────────────────────────────────
# contact policy (eliana_contact_policy.py's persistence)
# ─────────────────────────────────────────────────────────────────────────
def load_contact_policy() -> dict:
    return _read_json(CONTACT_POLICY_PATH, {})


def save_contact_policy(data: dict) -> None:
    _write_json(CONTACT_POLICY_PATH, data)


# ─────────────────────────────────────────────────────────────────────────
# style profile (eliana_style_profile.py's persistence)
# ─────────────────────────────────────────────────────────────────────────
def load_style_profile() -> Optional[dict]:
    return _read_json(STYLE_PROFILE_PATH, None)


def save_style_profile(profile: dict) -> None:
    _write_json(STYLE_PROFILE_PATH, profile)


def append_style_profile_history(row: dict) -> None:
    _append_jsonl(STYLE_PROFILE_HISTORY_PATH, row)


def load_style_profile_history(limit: int = 0) -> list:
    rows = _read_jsonl(STYLE_PROFILE_HISTORY_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


# ─────────────────────────────────────────────────────────────────────────
# Tier-0 activation + risk audit log (eliana_email_risk.py's persistence)
# ─────────────────────────────────────────────────────────────────────────
def load_tier0_activation() -> dict:
    return _read_json(TIER0_ACTIVATION_PATH, {})


def save_tier0_activation(data: dict) -> None:
    _write_json(TIER0_ACTIVATION_PATH, data)


def append_risk_log(row: dict) -> None:
    _append_jsonl(RISK_LOG_PATH, row)


def load_risk_log(limit: int = 0) -> list:
    rows = _read_jsonl(RISK_LOG_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


# ─────────────────────────────────────────────────────────────────────────
# email send approvals — the content-hash binding between a human's
# permission decision (executor.py's can_use_tool) and the actual send
# (eliana_email_send.py). Single-use: consumed (deleted) the moment a send
# succeeds, so one approval can never authorize a second transmission.
# ─────────────────────────────────────────────────────────────────────────
def load_approvals() -> dict:
    return _read_json(EMAIL_APPROVALS_PATH, {})


def save_approvals(data: dict) -> None:
    _write_json(EMAIL_APPROVALS_PATH, data)


# ─────────────────────────────────────────────────────────────────────────
# calibration: feedback (append-only) / satisfaction / persistent
# preferences — see eliana_email_calibration.py for the logic. Three
# genuinely separate stores on purpose (user's explicit instruction):
# feedback history is never overwritten; satisfaction is per-thread-version
# working state; preferences are only ever written by an explicit user
# confirmation, never inferred silently.
# ─────────────────────────────────────────────────────────────────────────
def append_feedback_event(row: dict) -> None:
    _append_jsonl(FEEDBACK_EVENTS_PATH, row)


def load_feedback_events(limit: int = 0) -> list:
    rows = _read_jsonl(FEEDBACK_EVENTS_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


def load_draft_satisfaction() -> dict:
    return _read_json(DRAFT_SATISFACTION_PATH, {})


def save_draft_satisfaction(data: dict) -> None:
    _write_json(DRAFT_SATISFACTION_PATH, data)


def load_style_preferences() -> dict:
    return _read_json(STYLE_PREFERENCES_PATH, {})


def save_style_preferences(data: dict) -> None:
    _write_json(STYLE_PREFERENCES_PATH, data)


def append_interpretation_candidate(row: dict) -> None:
    _append_jsonl(INTERPRETATION_CANDIDATES_PATH, row)


def load_interpretation_candidates(limit: int = 0) -> list:
    rows = _read_jsonl(INTERPRETATION_CANDIDATES_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


def append_clarification(row: dict) -> None:
    _append_jsonl(CLARIFICATIONS_PATH, row)


def load_clarifications(limit: int = 0) -> list:
    rows = _read_jsonl(CLARIFICATIONS_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


def append_approved_evidence(row: dict) -> None:
    _append_jsonl(APPROVED_EVIDENCE_PATH, row)


def load_approved_evidence(limit: int = 0) -> list:
    rows = _read_jsonl(APPROVED_EVIDENCE_PATH)
    return rows[-limit:] if (limit and limit > 0) else rows


# ─────────────────────────────────────────────────────────────────────────
# destructive reset — mirrors eliana_memory.wipe(), scoped to THIS store
# only. Independent of Eliana's own memory wipe on purpose (module docstring).
# ─────────────────────────────────────────────────────────────────────────
_WIPE_PATHS = (
    EMAIL_THREADS_PATH, CONTACT_POLICY_PATH, STYLE_PROFILE_PATH,
    STYLE_PROFILE_HISTORY_PATH, TIER0_ACTIVATION_PATH, RISK_LOG_PATH,
    EMAIL_APPROVALS_PATH, FEEDBACK_EVENTS_PATH, DRAFT_SATISFACTION_PATH,
    STYLE_PREFERENCES_PATH, INTERPRETATION_CANDIDATES_PATH, CLARIFICATIONS_PATH,
    APPROVED_EVIDENCE_PATH,
)
# Gmail credentials are NOT included — wiping drafting/risk data should never
# silently force re-auth; credential removal is a separate, deliberate action.


def wipe() -> dict:
    removed, missing, errors = [], [], []
    data_dir = DATA_DIR.resolve()
    with _WRITE_LOCK:
        for p in _WIPE_PATHS:
            try:
                if p.resolve().parent != data_dir:
                    errors.append({"name": p.name, "error": "refused: outside DATA_DIR"})
                    continue
                if p.exists():
                    p.unlink()
                    removed.append(p.name)
                else:
                    missing.append(p.name)
            except OSError as e:
                errors.append({"name": p.name, "error": str(e)})
    print(f"[email_memory] wipe: removed={removed} missing={len(missing)} errors={len(errors)}", flush=True)
    return {"removed": removed, "missing": missing, "errors": errors}
