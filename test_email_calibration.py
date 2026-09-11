"""
eliana_email_calibration.py + its wiring into eliana_email_draft.py /
eliana_email_risk.py / eliana_email_send.py — offline, instant (LLM calls
mocked where used).

Proves every item on the user's explicit checklist (2026-09-11):
  * feedback is always logged
  * multiple feedback rounds remain in history
  * revisions create new draft versions
  * feedback affects the current draft
  * feedback does not leak into unrelated threads
  * feedback does not silently modify the Gmail style profile
  * repeated feedback does not silently create a persistent preference
  * persistent preference creation requires explicit confirmation
  * satisfaction is separate from send authorization (also covered end to
    end in test_email_send_permission_integration.py — repeated here at
    the calibration-module level)
  * revisions invalidate old content approvals
  * exact-content send gating remains intact
  * Tier 0 cannot bypass insufficient calibration
  * Tier 0 remains category-specific

Run:  python test_email_calibration.py
"""
import json
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-calibration-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "INTERPRETATION_CANDIDATES_PATH", "CLARIFICATIONS_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_email_state as S
import eliana_contact_policy as C
import eliana_email_llm as llm
import eliana_email_draft as D
import eliana_email_calibration as CAL
import eliana_email_risk as R
import eliana_email_send as SEND

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


C.upsert_contact("colleague@company.com", relationship="colleague", trust_tier="established")

_DRAFT_V1 = {"to": "colleague@company.com", "subject": "Status update",
            "body": "I hope this email finds you well. Please find the update below.",
            "family": "INFORMATIONAL", "topic_category": "status_update",
            "topic_tier": 1, "topic_tier_reason": "ordinary"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_DRAFT_V1)

result = D.draft_email(instruction="send a status update", to="colleague@company.com")
thread_id = result["thread"]["thread_id"]

# ══════════════════════════════════════════════════════════════════════
# 1. feedback is always logged; multiple rounds remain in history
# ══════════════════════════════════════════════════════════════════════
print("=== feedback is always logged, every round kept ===")
check("no feedback logged yet", CAL.load_feedback(thread_id) == [])

_DRAFT_V2 = {**_DRAFT_V1, "body": "Here's the update.", "subject": "Status update"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_DRAFT_V2)
rev1 = D.revise_draft(thread_id, "use more contractions, less formal")
check("feedback round 1 logged", len(CAL.load_feedback(thread_id)) == 1)
check("logged text matches exactly", CAL.load_feedback(thread_id)[0]["raw_text"] == "use more contractions, less formal")

_DRAFT_V3 = {**_DRAFT_V1, "body": "Quick update below.", "subject": "Status update"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_DRAFT_V3)
rev2 = D.revise_draft(thread_id, "shorter please")
check("feedback round 2 ADDED, round 1 still present (never overwritten)",
      len(CAL.load_feedback(thread_id)) == 2)
check("both rounds' exact text preserved, in order",
      [f["raw_text"] for f in CAL.load_feedback(thread_id)] == ["use more contractions, less formal", "shorter please"])

# ══════════════════════════════════════════════════════════════════════
# 2. revisions create new draft versions; feedback affects the CURRENT draft
# ══════════════════════════════════════════════════════════════════════
print("\n=== revisions create new versions; feedback affects the current draft ===")
check("thread started at version 1", result["thread"]["draft_version"] == 1)
check("after 2 revisions, version is 3", S.get_thread(thread_id)["draft_version"] == 3)
check("2 old versions archived in draft_history", len(S.get_thread(thread_id)["draft_history"]) == 2)
check("archived v1 is the ORIGINAL body", S.get_thread(thread_id)["draft_history"][0]["draft"]["body"]
      == "I hope this email finds you well. Please find the update below.")
check("current draft is the latest revision's body",
      S.get_thread(thread_id)["draft"]["body"] == "Quick update below.")
check("each feedback event recorded the version it was responding to",
      CAL.load_feedback(thread_id)[0]["draft_version"] == 1 and
      CAL.load_feedback(thread_id)[1]["draft_version"] == 2)

# ══════════════════════════════════════════════════════════════════════
# 3. feedback does not leak into an unrelated thread
# ══════════════════════════════════════════════════════════════════════
print("\n=== feedback does not leak into unrelated threads ===")
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps({
    **_DRAFT_V1, "subject": "Different email", "body": "Totally unrelated content."})
other = D.draft_email(instruction="a different email", to="colleague@company.com")
other_id = other["thread"]["thread_id"]
check("the unrelated thread has zero feedback of its own", CAL.load_feedback(other_id) == [])
check("the unrelated thread's draft is untouched by the other thread's revisions",
      S.get_thread(other_id)["draft"]["body"] == "Totally unrelated content.")

# ══════════════════════════════════════════════════════════════════════
# 4. feedback NEVER silently modifies the empirical Gmail style profile
# ══════════════════════════════════════════════════════════════════════
print("\n=== feedback never touches the Gmail style profile ===")
EM.save_style_profile({"version": 1, "approved": True, "fixed_patterns": ["ORIGINAL — untouched"],
                       "negative_constraints": [], "soft_observations": []})
before = EM.load_style_profile()
D.revise_draft(thread_id, "one more round of feedback, be more casual")
after = EM.load_style_profile()
check("style_profile.json is byte-identical after feedback + a revision", before == after)

# ══════════════════════════════════════════════════════════════════════
# 5. repeated feedback does NOT silently create a persistent preference;
#    creation requires an explicit confirmation call
# ══════════════════════════════════════════════════════════════════════
print("\n=== persistent preferences require explicit confirmation, never silent ===")
check("zero persistent preferences exist despite 3 feedback rounds logged so far",
      CAL.get_preferences() == [])

# simulate analyze_feedback_interpretation proposing something (LLM mocked)
# — a PROPOSAL (of either kind) alone must never create a preference. The
# full global/contextual/clarification test matrix lives in
# test_email_interpretation.py; this file just re-confirms the top-level
# "never silent" invariant using the current API.
llm.call_model = lambda system, user, *, model, max_tokens=1200: json.dumps({
    "recurring": True,
    "global_candidate": {"text": "avoid mechanistic prose", "confidence": "low"},
    "contextual_candidate": None, "ambiguous": False, "ambiguity_reason": "",
    "should_ask_clarification": False, "clarification_question": None,
    "event_ids": [CAL.load_feedback(thread_id)[0]["event_id"]]})
analysis = CAL.analyze_feedback_interpretation()
check("an analysis is returned", analysis is not None and analysis["global_candidate"]["text"] == "avoid mechanistic prose")
check("the analysis alone created NO preference (still zero)", CAL.get_preferences() == [])
check("the analysis run itself IS logged (auditable) even though nothing was promoted",
      len(EM.load_interpretation_candidates()) == 1)

# only save_preference(), called after an explicit yes, creates one:
saved = CAL.save_preference(analysis["global_candidate"]["text"], kind="global",
                            source_feedback_event_ids=analysis["event_ids"])
check("explicit confirmation DOES create exactly one preference", len(CAL.get_preferences()) == 1)
check("the saved preference references its source feedback events (traceable, not detached)",
      saved["source_feedback_event_ids"] == analysis["event_ids"])
check("original feedback events are STILL present after promotion (never deleted/rewritten)",
      len(CAL.load_feedback(thread_id)) == 3)

# ══════════════════════════════════════════════════════════════════════
# 6. satisfaction is separate from send authorization
# ══════════════════════════════════════════════════════════════════════
print("\n=== satisfaction != send authorization ===")
check("thread not satisfied after all this revision", CAL.is_satisfactory(thread_id) is False)
try:
    SEND.record_approval(thread_id)
    check("cannot record a send approval before satisfaction", False)
except PermissionError:
    check("cannot record a send approval before satisfaction", True)
CAL.mark_satisfactory(thread_id)
check("marking satisfactory is a SEPARATE, explicit action", CAL.is_satisfactory(thread_id) is True)
check("approvals.json is still empty — satisfaction alone never approves a send",
      thread_id not in EM.load_approvals())

# ══════════════════════════════════════════════════════════════════════
# 7. a revision AFTER satisfaction/approval invalidates both
# ══════════════════════════════════════════════════════════════════════
print("\n=== a revision after satisfaction/approval invalidates both ===")
h = SEND.record_approval(thread_id)
check("approval now recorded", thread_id in EM.load_approvals())
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(
    {**_DRAFT_V1, "body": "one more change after approval"})
D.revise_draft(thread_id, "actually, change the wording again")
check("satisfaction was cleared by the revision", CAL.is_satisfactory(thread_id) is False)
try:
    SEND.send_thread(thread_id)
    check("send refuses — the old approval no longer matches the new (unapproved) content", False)
except PermissionError:
    check("send refuses — the old approval no longer matches the new (unapproved) content", True)

# ══════════════════════════════════════════════════════════════════════
# 8. Tier 0 cannot bypass insufficient calibration; stays category-specific
# ══════════════════════════════════════════════════════════════════════
print("\n=== Tier 0 requires calibration stability, not just a raw streak ===")
CONTACT = {"trust_tier": "established", "sensitivity_flags": []}

# Category A: a clean streak with NO feedback on any of its threads.
for i in range(R.TIER0_GRADUATION_N):
    R.assign_gate(f"clean-{i}", "clean_category", 0, CONTACT)
    R.record_review_outcome(f"clean-{i}", "approved_unmodified")
check(f"clean_category hits the {R.TIER0_GRADUATION_N}-streak bar",
      R.graduation_streak("clean_category") >= R.TIER0_GRADUATION_N)
check("clean_category IS graduation-ready (streak + zero calibration feedback on those threads)",
      R.graduation_ready("clean_category") is True)

# Category B: same streak length, but ONE of the streak's threads had feedback logged.
for i in range(R.TIER0_GRADUATION_N):
    R.assign_gate(f"needy-{i}", "needy_category", 0, CONTACT)
    R.record_review_outcome(f"needy-{i}", "approved_unmodified")
CAL.log_feedback("needy-5", "kept needing a tone correction", category="needy_category", applied=True)
check(f"needy_category ALSO hits the {R.TIER0_GRADUATION_N}-streak bar (same raw count)",
      R.graduation_streak("needy_category") >= R.TIER0_GRADUATION_N)
check("needy_category is NOT graduation-ready — the streak count alone is not enough; "
      "calibration feedback on a streak thread blocks it",
      R.graduation_ready("needy_category") is False)

evidence = R.graduation_evidence("needy_category")
check("graduation_evidence explains WHY: names the thread(s) that needed feedback",
      evidence["threads_in_streak_needing_feedback"] == ["needy-5"] and evidence["calibration_stable"] is False)
check("graduation_evidence for the clean category shows calibration_stable=True",
      R.graduation_evidence("clean_category")["calibration_stable"] is True)

# category-specificity: feedback on needy_category's threads never affects clean_category
check("clean_category's readiness is UNCHANGED by needy_category's feedback (category-specific)",
      R.graduation_ready("clean_category") is True)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all calibration checks passed")
