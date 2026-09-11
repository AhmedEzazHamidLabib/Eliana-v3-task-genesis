"""
eliana_email_calibration.py — feedback / revision / satisfaction / persistent
style preferences, INCLUDING the global-vs-contextual interpretation layer
and the clarification-question mechanism (extended 2026-09-11 per the
user's explicit architectural correction).

Four deliberately SEPARATE things — never conflated:

  GMAIL STYLE PROFILE     empirical behavior extracted from real Sent mail
                          (eliana_style_profile.py). Feedback never touches
                          this file, ever, under any condition.
  FEEDBACK HISTORY        every piece of natural-language feedback the user
                          gives while reviewing a draft, WITH whatever
                          situational context is actually known (relationship,
                          trust tier, category, sensitivity flags) — never
                          invented when unknown. Append-only, never
                          overwritten, never summarized-away.
  INTERPRETATION CANDIDATES  every run of the global/contextual analysis,
                          promoted or not — a hypothesis, not a rule.
                          Append-only, auditable: what was noticed, what
                          was considered, what (if anything) was asked.
  PERSISTENT PREFERENCE   a rule that applies to FUTURE relevant emails.
                          Created ONLY by an explicit user "yes" to a
                          specific proposal this module raises. Comes in
                          two kinds:
                            "global"     — applies to every draft.
                            "contextual" — applies only when its
                                          `conditions` match the current
                                          recipient's contact policy.

SATISFACTION vs SEND AUTHORIZATION remain separate (unchanged from the
first pass): "this sounds right now" (`mark_satisfactory`) is not "send
it" (`eliana_email_send.record_approval`).

THE GLOBAL/CONTEXTUAL DISTINCTION (why this module looks the way it does):
"use more contractions, less mechanistic" is not one flat lesson. Some of
it may be a genuine, recipient-independent preference (avoid rhetorically
over-engineered prose); some of it may be explained entirely by the shared
situational properties of the examples it was said about (established
relationship, low stakes, no consequential ask). Collapsing these into a
single "write casually" rule would be wrong in both directions — it would
under-apply the genuinely global part and over-apply the specifically
contextual part to situations where it doesn't belong (a cold email, a
consequential ask, even to the same person). `analyze_feedback_
interpretation()` is the one place this decomposition happens, and it
NEVER itself decides to save anything.
"""

from __future__ import annotations

import uuid
from typing import Optional

import eliana_email_llm as llm
import eliana_email_memory as store
import eliana_email_state as state
import eliana_contact_policy as contacts
import eliana_prompts as _prompts


# ─────────────────────────────────────────────────────────────────────────
# feedback — append-only, always logged, never overwritten. Now carries
# whatever situational context is actually known (never invented) so a
# later interpretation pass can reason about WHY a correction was made.
# ─────────────────────────────────────────────────────────────────────────
def _known_context(thread_record: Optional[dict]) -> dict:
    """Shared by feedback logging AND approved-evidence recording — the
    same honest-context contract in one place: only what's actually known
    from contact policy / the thread record, never a guess, null-noise
    keys dropped rather than written."""
    if not thread_record:
        return {}
    profile = contacts.get_contact(thread_record.get("contact", ""))
    context = {
        "relationship": profile.get("relationship"),
        "trust_tier": profile.get("trust_tier"),
        "can_redirect_outcome": profile.get("can_redirect_outcome"),
        "sensitivity_flags": profile.get("sensitivity_flags") or None,
        "family": thread_record.get("family"),
        "risk_tier": thread_record.get("risk_tier"),
    }
    return {k: v for k, v in context.items() if v is not None}


def log_feedback(thread_id: str, raw_text: str, *, category: Optional[str] = None,
                 applied: Optional[bool] = None, draft_version: Optional[int] = None) -> dict:
    """Every feedback event, always. Context fields are populated from the
    thread's own contact policy where available — `None`/absent, never a
    guess, for anything not actually known. `draft_version` defaults to the
    thread's CURRENT version at logging time (the version this feedback is
    responding to)."""
    record = state.get_thread(thread_id)
    if draft_version is None:
        draft_version = int(record.get("draft_version", 1)) if record else None
    context = _known_context(record)

    row = {
        "event_id": f"fb_{uuid.uuid4().hex[:10]}",
        "thread_id": thread_id,
        "draft_version": draft_version,
        "category": category or (record.get("summary") if record else None),
        "raw_text": raw_text,
        "applied": applied,
        "context": context,
        "logged_at": store._now_iso(),
    }
    store.append_feedback_event(row)
    print(f"[calibration] feedback logged for {thread_id} v{draft_version}: {raw_text[:80]!r}")
    return row


def load_feedback(thread_id: Optional[str] = None) -> list:
    rows = store.load_feedback_events()
    if thread_id:
        rows = [r for r in rows if r.get("thread_id") == thread_id]
    return rows


def load_approved_evidence(thread_id: Optional[str] = None) -> list:
    rows = store.load_approved_evidence()
    if thread_id:
        rows = [r for r in rows if r.get("thread_id") == thread_id]
    return rows


# ─────────────────────────────────────────────────────────────────────────
# satisfaction — separate state from send approval. Tied to a SPECIFIC
# draft version so a later revision automatically un-satisfies.
# ─────────────────────────────────────────────────────────────────────────
def mark_satisfactory(thread_id: str) -> dict:
    """Marks satisfaction AND records this exact final version as POSITIVE
    calibration evidence (user's explicit instruction, 2026-09-11): an
    approved draft tells you "given this relationship/purpose/stakes/
    revision-history, this final result was acceptable" — genuinely
    different information from a correction. Absence of feedback is NOT
    approval; only this explicit call counts. Reuses the existing feedback-
    event context contract (_known_context) rather than a parallel schema.
    Recording positive evidence is a SEPARATE fact from a persistent
    preference — this function never creates one, only
    eliana_email_calibration.save_preference() does, and only after an
    explicit yes."""
    record = state.get_thread(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")
    version = int(record.get("draft_version", 1))
    sat = store.load_draft_satisfaction()
    sat[thread_id] = {"version": version, "satisfactory_at": store._now_iso()}
    store.save_draft_satisfaction(sat)
    print(f"[calibration] {thread_id} v{version} marked satisfactory")

    risk_rows = [r for r in store.load_risk_log()
                if r.get("kind") == "classification" and r.get("thread_id") == thread_id]
    store.append_approved_evidence({
        "evidence_id": f"ap_{uuid.uuid4().hex[:10]}",
        "thread_id": thread_id,
        "draft_version": version,
        "final_draft": record.get("draft"),
        "category": risk_rows[-1]["category"] if risk_rows else None,
        "context": _known_context(record),
        "revision_path_event_ids": [f["event_id"] for f in load_feedback(thread_id)],
        "recorded_at": store._now_iso(),
    })
    return sat[thread_id]


def is_satisfactory(thread_id: str) -> bool:
    record = state.get_thread(thread_id)
    if not record:
        return False
    sat = store.load_draft_satisfaction().get(thread_id)
    if not sat:
        return False
    return int(sat.get("version", -1)) == int(record.get("draft_version", 1))


def clear_satisfaction(thread_id: str) -> None:
    sat = store.load_draft_satisfaction()
    if thread_id in sat:
        del sat[thread_id]
        store.save_draft_satisfaction(sat)


# ─────────────────────────────────────────────────────────────────────────
# persistent preferences — ONLY ever written by save_preference(), and
# save_preference() is ONLY ever called after an explicit user "yes."
# Two kinds: "global" (applies everywhere) and "contextual" (applies only
# when `conditions` match the current recipient's contact policy).
# ─────────────────────────────────────────────────────────────────────────
# Condition schema (intentionally minimal — matched against what
# eliana_contact_policy actually knows PRE-draft; a contextual preference
# cannot condition on emergent per-draft signals like risk tier or "has an
# ask", because those aren't known until the draft that would use the
# preference is already being generated. Documented limitation, not a
# silent gap.):
#   {"relationship": ["colleague", "friend", ...]}   — contact's relationship must be one of these
#   {"trust_tier": ["established"]}                  — contact's trust_tier must be one of these
#   {"no_sensitivity_flags": true}                   — contact must have zero sensitivity_flags
def _conditions_match(conditions: Optional[dict], contact_profile: dict) -> bool:
    if not conditions:
        return True  # a preference with no conditions is, structurally, global
    if "relationship" in conditions and contact_profile.get("relationship") not in conditions["relationship"]:
        return False
    if "trust_tier" in conditions and contact_profile.get("trust_tier") not in conditions["trust_tier"]:
        return False
    if conditions.get("no_sensitivity_flags") and contact_profile.get("sensitivity_flags"):
        return False
    return True


def get_preferences() -> list:
    return list(store.load_style_preferences().values())


def get_active_preferences(contact_profile: Optional[dict] = None) -> list:
    """Global preferences always included. Contextual preferences included
    ONLY if their conditions match `contact_profile` — the mechanism that
    makes 'use more contractions with people you already know' NOT silently
    apply to a cold email to a stranger."""
    prefs = get_preferences()
    if contact_profile is None:
        return [p for p in prefs if p.get("kind") == "global"]
    out = []
    for p in prefs:
        if p.get("kind") == "global":
            out.append(p)
        elif p.get("kind") == "contextual" and _conditions_match(p.get("conditions"), contact_profile):
            out.append(p)
    return out


def save_preference(text: str, *, kind: str, source_feedback_event_ids: list,
                    conditions: Optional[dict] = None, scope: str = "") -> dict:
    """The ONLY write path for a persistent preference. Callers MUST have
    already gotten an explicit yes from the user for THIS specific
    proposal. `kind` must be "global" or "contextual"; "contextual"
    requires `conditions` (see the schema note above) so it's actually
    gated, not global-by-accident."""
    if kind not in ("global", "contextual"):
        raise ValueError(f"kind must be 'global' or 'contextual', got {kind!r}")
    if kind == "contextual" and not conditions:
        raise ValueError("a contextual preference requires conditions — otherwise it's global")
    prefs = store.load_style_preferences()
    pref_id = f"pref_{uuid.uuid4().hex[:10]}"
    prefs[pref_id] = {
        "pref_id": pref_id, "kind": kind, "scope": scope, "text": text,
        "conditions": conditions if kind == "contextual" else None,
        "confirmed_by_user": True, "source_feedback_event_ids": list(source_feedback_event_ids),
        "created_at": store._now_iso(),
    }
    store.save_style_preferences(prefs)
    print(f"[calibration] persistent {kind} preference saved: {text!r}" +
         (f"  (conditions: {conditions})" if conditions else ""))
    return prefs[pref_id]


def render_preferences_for_prompt(contact_profile: Optional[dict] = None) -> str:
    prefs = get_active_preferences(contact_profile)
    if not prefs:
        return ""
    lines = ["[PERSISTENT STYLE PREFERENCES — confirmed by the user, active for this draft]"]
    lines += [f"- ({p['kind']}{': ' + p['scope'] if p.get('scope') else ''}) {p['text']}" for p in prefs]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────
# recurring-feedback interpretation — global vs contextual decomposition +
# the clarification-question decision, bundled into one call. NEVER saves
# anything. Every run is logged (promoted or not) for auditability.
# ─────────────────────────────────────────────────────────────────────────
def analyze_feedback_interpretation(min_occurrences: int = 2, window: int = 20) -> Optional[dict]:
    """Returns the full analysis dict (recurring/global_candidate/
    contextual_candidate/ambiguous/should_ask_clarification/
    clarification_question), or None if there isn't even enough evidence
    to consider. Logs the result to interpretation_candidates.jsonl
    regardless of what it finds — a "nothing recurs" run is itself part of
    the auditable history.

    Uses BOTH corrective feedback AND approved-evidence (positive)
    records — user's explicit instruction: repeated non-mechanistic
    APPROVALS across different contexts strengthen a global candidate the
    same way repeated corrections would; approvals clustering around
    shared conditions strengthen a contextual candidate. `window` bounds
    EACH source independently so this stays a periodic/on-demand analysis
    call, not something that grows per-draft-generation cost — see
    `_style_context()` in eliana_email_draft.py, which never sees this
    history at all (learn richly here; render sparsely there)."""
    events = load_feedback()[-window:]
    approvals = store.load_approved_evidence()[-window:]
    if len(events) + len(approvals) < min_occurrences:
        return None
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_STYLE_EXTRACTION", "ELIANA_EMAIL_STYLE_MODEL")
        fb_block = "\n\n".join(
            f"[{e['event_id']}] thread={e['thread_id']} category={e.get('category')} "
            f"context={e.get('context') or '(none known)'}\nCORRECTIVE feedback: {e['raw_text']}"
            for e in events) or "(none)"
        ap_block = "\n\n".join(
            f"[{a['evidence_id']}] thread={a['thread_id']} category={a.get('category')} "
            f"context={a.get('context') or '(none known)'}\nAPPROVED (positive — the user accepted this "
            f"final version, after {len(a.get('revision_path_event_ids') or [])} round(s) of feedback): "
            f"subject={a['final_draft'].get('subject','')!r} body={a['final_draft'].get('body','')[:300]!r}"
            for a in approvals) or "(none)"
        user_msg = f"CORRECTIVE FEEDBACK EVENTS:\n{fb_block}\n\nAPPROVED (POSITIVE) EVIDENCE:\n{ap_block}"
        raw = llm.call_model(_prompts.RECURRING_FEEDBACK_INTERPRETATION_SYSTEM, user_msg,
                             model=model, max_tokens=1200)
        result = llm.extract_json(raw)
    except Exception as e:
        print(f"[calibration] interpretation analysis call failed: {e}")
        return None

    result.setdefault("recurring", False)
    result.setdefault("global_candidate", None)
    result.setdefault("contextual_candidate", None)
    result.setdefault("ambiguous", False)
    result.setdefault("should_ask_clarification", False)
    result.setdefault("clarification_question", None)
    result.setdefault("event_ids", [e["event_id"] for e in events] + [a["evidence_id"] for a in approvals])

    store.append_interpretation_candidate({
        "candidate_id": f"cand_{uuid.uuid4().hex[:10]}",
        "analyzed_at": store._now_iso(),
        **result,
        "status": "proposed",  # promotion (if any) is a SEPARATE, later, explicit action
    })
    return result


def render_promotion_question(analysis: dict) -> str:
    """Pure formatting, no LLM call — the SUBSTANCE (candidates, conditions,
    ambiguity reasoning) already came out of analyze_feedback_interpretation
    (a real model call); this just turns it into the question a human reads.
    Supports refinement, not a binary yes/no: the user can approve one
    candidate, both, neither, narrow/broaden the conditions, or ask to keep
    gathering evidence — this function states what was found and what the
    options are, it doesn't force a shape onto the reply."""
    g, c = analysis.get("global_candidate"), analysis.get("contextual_candidate")
    lines = []
    if g and c:
        lines.append(f"Part of this looks global: {g['text']}")
        lines.append(f"Part of it looks specific to the situation: {c['text']} "
                     f"(would apply when: {c.get('conditions_description', 'unspecified')})")
        lines.append("Want me to save the global part, the contextual part, both, or keep gathering evidence?")
    elif g:
        lines.append(f"This looks like a global preference: {g['text']}")
        lines.append("Want me to save it, or keep gathering evidence first?")
    elif c:
        lines.append(f"This looks specific to the situation, not universal: {c['text']} "
                     f"(would apply when: {c.get('conditions_description', 'unspecified')})")
        lines.append("Want me to save it with those conditions, adjust the conditions, or keep gathering evidence?")
    else:
        lines.append("I noticed a recurrence but couldn't confidently separate a global preference from "
                     "a contextual one yet — more examples would help before proposing anything to save.")
    if analysis.get("ambiguous") and analysis.get("ambiguity_reason"):
        lines.append(f"(Uncertainty: {analysis['ambiguity_reason']})")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────
# clarification — asked only when ambiguity is material; logged either way.
# ─────────────────────────────────────────────────────────────────────────
def log_clarification(question_text: str, *, candidates: dict, context: Optional[dict] = None) -> dict:
    row = {
        "clarification_id": f"clar_{uuid.uuid4().hex[:10]}",
        "question": question_text,
        "candidates_considered": candidates,
        "context": context or {},
        "answer": None,
        "asked_at": store._now_iso(),
        "answered_at": None,
    }
    store.append_clarification(row)
    print(f"[calibration] clarification asked: {question_text[:100]!r}")
    return row


def log_clarification_answer(clarification_id: str, answer_text: str) -> dict:
    """Appends a NEW row referencing the original clarification (append-
    only contract, same pattern as risk-outcome rows) rather than mutating
    it in place. The answer is ALSO calibration evidence — it does not
    itself create a persistent preference; that still requires its own
    separate, explicit save_preference() call."""
    row = {
        "clarification_id": clarification_id,
        "answer": answer_text,
        "answered_at": store._now_iso(),
        "kind": "answer",
    }
    store.append_clarification(row)
    print(f"[calibration] clarification {clarification_id} answered: {answer_text[:100]!r}")
    return row


def load_clarifications(clarification_id: Optional[str] = None) -> list:
    rows = store.load_clarifications()
    if clarification_id:
        rows = [r for r in rows if r.get("clarification_id") == clarification_id]
    return rows


# ─────────────────────────────────────────────────────────────────────────
# Tier-0 calibration evidence — unchanged from the first pass, feeds
# eliana_email_risk's graduation decision. Category-specific on purpose.
# ─────────────────────────────────────────────────────────────────────────
def calibration_summary(category: str) -> dict:
    events = [e for e in load_feedback() if e.get("category") == category]
    threads_with_feedback = {e["thread_id"] for e in events}
    return {
        "category": category,
        "feedback_events": len(events),
        "distinct_threads_needing_feedback": len(threads_with_feedback),
        "recent_feedback_texts": [e["raw_text"] for e in events[-5:]],
    }
