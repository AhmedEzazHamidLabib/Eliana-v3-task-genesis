"""
eliana_email_risk.py — risk-tier combination + the Tier-0 shadow/activation
mechanism (JARVIS_EMAIL_HITL_DESIGN.md 2.5, 2.5.1).

Pure-Python combination logic — deliberately NOT a second LLM call. The
draft call (eliana_email_draft.py, via eliana_prompts.EMAIL_DRAFT_SYSTEM)
already produces `topic_tier` + `topic_category` as part of composing the
email (same economy precedent as eliana_digest.py bundling two jobs into
one call rather than adding a redundant one). This module combines that
signal with the deterministic contact-policy signal and the negative-
constraint check, then applies the Tier-0 dormancy gate.

    final_tier      = max(topic_tier, contact_policy_tier, negative_constraint_forced_tier)
    gate_tier_applied = 1 if (final_tier == 0 and category not activated) else final_tier
    shadow          = (final_tier == 0 and gate_tier_applied == 1)

SAFE FALLBACK ON ANY FAILURE: Tier 2 — the mirror image of
eliana_evaluator.EMPTY_EVALUATION's safe-no-op (there, doing nothing is
safe; here, assuming the LEAST autonomy is safe).
"""

from __future__ import annotations

import os
from typing import Optional

import eliana_email_memory as store
import eliana_contact_policy as contacts

SAFE_FALLBACK_TIER = 2

TIER0_GRADUATION_N = int(os.getenv("ELIANA_EMAIL_TIER0_GRADUATION_N", "25"))  # tunable, not final


def contact_policy_tier(contact_profile: dict) -> int:
    """Deterministic floor from the contact's own policy — no LLM judgment
    needed, this is exactly the kind of hard rule a permission system should
    enforce mechanically."""
    if contact_profile.get("trust_tier") == "first_contact":
        return 2
    if contact_profile.get("sensitivity_flags"):
        return 2
    if contact_profile.get("trust_tier") == "new":
        return max(1, 0)  # never below 1 for a not-yet-established contact
    return 0


def combine_tier(topic_tier: Optional[int], contact_profile: dict,
                 negative_constraint_forced: bool) -> int:
    if topic_tier is None:
        # the draft call failed to classify — safe fallback, not a guess.
        topic_tier = SAFE_FALLBACK_TIER
    ct = contact_policy_tier(contact_profile)
    nt = 2 if negative_constraint_forced else 0
    return max(int(topic_tier), ct, nt)


def is_category_activated(category: str) -> bool:
    return bool(store.load_tier0_activation().get(category, False))


def activate_category(category: str, *, note: str = "") -> None:
    """Manual action only — a human reviews the track record and decides.
    Never called automatically by this module."""
    activation = store.load_tier0_activation()
    activation[category] = True
    store.save_tier0_activation(activation)
    print(f"[email_risk] category {category!r} ACTIVATED for Tier-0 treatment" +
          (f" ({note})" if note else ""))


def deactivate_category(category: str) -> None:
    activation = store.load_tier0_activation()
    activation[category] = False
    store.save_tier0_activation(activation)
    print(f"[email_risk] category {category!r} deactivated — back to Tier-1 treatment")


def assign_gate(thread_id: str, topic_category: str, topic_tier: Optional[int],
                contact_profile: dict, *, negative_constraint_forced: bool = False,
                topic_tier_reason: str = "") -> dict:
    """The one entrypoint eliana_email_draft.py calls after composing a
    draft. Logs the classification to the audit trail (email_risk_log.jsonl)
    unconditionally — even a shadow classification that never surfaces
    lighter treatment is logged, because the log IS the track record."""
    category = (topic_category or "uncategorized").strip().lower()
    final_tier = combine_tier(topic_tier, contact_profile, negative_constraint_forced)

    shadow = False
    gate_tier = final_tier
    if final_tier == 0 and not is_category_activated(category):
        gate_tier = 1
        shadow = True

    row = {
        "thread_id": thread_id,
        "category": category,
        "topic_tier": topic_tier,
        "topic_tier_reason": topic_tier_reason,
        "contact_policy_tier": contact_policy_tier(contact_profile),
        "negative_constraint_forced": negative_constraint_forced,
        "final_tier": final_tier,
        "gate_tier_applied": gate_tier,
        "shadow": shadow,
        "outcome": None,           # filled in later by record_review_outcome
        "kind": "classification",
        "logged_at": store._now_iso(),
    }
    store.append_risk_log(row)
    print(f"[email_risk] {thread_id}: category={category} final_tier={final_tier} "
          f"gate_applied={gate_tier}" + (" (SHADOW — Tier 0 not yet activated)" if shadow else ""))
    return {"final_tier": final_tier, "gate_tier_applied": gate_tier, "shadow": shadow, "category": category}


def record_review_outcome(thread_id: str, outcome: str) -> None:
    """outcome ∈ {approved_unmodified, edited, rejected}. Appended as a new
    row (the classification log is append-only) referencing the same
    thread_id — graduation_streak() joins on this."""
    if outcome not in ("approved_unmodified", "edited", "rejected"):
        raise ValueError(f"unknown outcome {outcome!r}")
    # find the classification row for this thread to carry its category/shadow forward
    classification = None
    for row in reversed(store.load_risk_log()):
        if row.get("kind") == "classification" and row.get("thread_id") == thread_id:
            classification = row
            break
    if classification is None:
        print(f"[email_risk] warning: no classification row found for thread {thread_id}, "
              f"outcome not attributable to a category")
        return
    store.append_risk_log({
        "thread_id": thread_id,
        "category": classification["category"],
        "shadow": classification["shadow"],
        "outcome": outcome,
        "kind": "outcome",
        "logged_at": store._now_iso(),
    })


def _streak_thread_ids(category: str) -> list:
    """The thread_ids behind the current trailing streak of consecutive
    approved_unmodified shadow outcomes, most recent last. Shared by
    graduation_streak() (just the count) and graduation_ready() (needs the
    actual thread_ids to cross-check against calibration feedback)."""
    category = (category or "").strip().lower()
    rows = [r for r in store.load_risk_log()
           if r.get("kind") == "outcome" and r.get("category") == category and r.get("shadow")]
    streak_ids = []
    for row in reversed(rows):
        if row["outcome"] == "approved_unmodified":
            streak_ids.append(row["thread_id"])
        else:
            break
    return list(reversed(streak_ids))


def graduation_streak(category: str) -> int:
    """Trailing run of consecutive approved_unmodified outcomes for shadow-
    classified emails in this category, most recent first, chronological
    order preserved. Resets to 0 on the first edited/rejected encountered
    walking backward from the most recent. Unresolved rows (no outcome yet)
    are skipped, not counted either way."""
    return len(_streak_thread_ids(category))


def graduation_ready(category: str) -> bool:
    """BOTH conditions required (user's explicit instruction — Tier 0
    graduation needs the existing streak bar AND real evidence that
    drafting/judgment have stabilized, not just a raw count):
      1. graduation_streak(category) >= TIER0_GRADUATION_N
      2. NONE of the threads behind that streak ever needed calibration
         feedback — a category where corrections kept recurring, even if
         each individual email was eventually approved, is not "stable
         judgment," it's "needed correction every time." That is real
         calibration evidence this function refuses to let a raw streak
         count paper over.
    Category-specific by construction — this only ever reads ONE category's
    own streak/thread_ids/feedback, never a cross-category aggregate."""
    streak_ids = _streak_thread_ids(category)
    if len(streak_ids) < TIER0_GRADUATION_N:
        return False
    import eliana_email_calibration as calibration
    for tid in streak_ids:
        if calibration.load_feedback(thread_id=tid):
            return False
    return True


def graduation_evidence(category: str) -> dict:
    """The report a human (or Eliana, presenting to the user) reviews
    before EVER calling activate_category() — 'do not allow auto mode
    merely because the user says turn it on' means the evidence must
    actually be shown, not assumed. Never itself activates anything."""
    import eliana_email_calibration as calibration
    streak_ids = _streak_thread_ids(category)
    cal = calibration.calibration_summary(category)
    threads_in_streak_with_feedback = [tid for tid in streak_ids if calibration.load_feedback(thread_id=tid)]
    return {
        "category": category,
        "streak": len(streak_ids),
        "required_streak": TIER0_GRADUATION_N,
        "streak_meets_bar": len(streak_ids) >= TIER0_GRADUATION_N,
        "threads_in_streak_needing_feedback": threads_in_streak_with_feedback,
        "calibration_stable": len(threads_in_streak_with_feedback) == 0,
        "total_feedback_events_this_category": cal["feedback_events"],
        "ready": graduation_ready(category),
        "currently_active": is_category_activated(category),
    }


def describe_category(category: str) -> str:
    streak = graduation_streak(category)
    active = is_category_activated(category)
    return (f"{category}: {'ACTIVE (Tier 0 live)' if active else 'dormant (treated as Tier 1)'} "
           f"— streak {streak}/{TIER0_GRADUATION_N}"
           + (f"  [ready to activate]" if (not active and graduation_ready(category)) else ""))
