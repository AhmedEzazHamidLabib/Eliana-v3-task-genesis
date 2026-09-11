"""
Approved drafts as positive calibration evidence + "learn richly, render
sparsely" (eliana_email_calibration.py, extended 2026-09-11). Offline, LLM
calls mocked.

Proves:
  * mark_satisfactory() records the exact final version as positive
    evidence, with its real context and revision path
  * absence of feedback is NOT approval — only the explicit mark_
    satisfactory() call creates positive evidence
  * approved evidence never creates a persistent preference by itself
  * analyze_feedback_interpretation() uses BOTH corrective feedback and
    approved evidence, combined, for recurrence — a global candidate can
    be reached from positive evidence alone (repeated non-mechanistic
    approvals in different contexts)
  * the compact drafting context (_style_context) does NOT grow as
    feedback/approval history accumulates — bounded by the number of
    CONFIRMED preferences only, never by raw history volume

Run:  python test_email_positive_evidence.py
"""
import json
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-posev-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "INTERPRETATION_CANDIDATES_PATH", "CLARIFICATIONS_PATH", "APPROVED_EVIDENCE_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_contact_policy as C
import eliana_email_state as S
import eliana_email_llm as llm
import eliana_email_draft as D
import eliana_email_calibration as CAL

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


C.upsert_contact("colleague@company.com", relationship="colleague", trust_tier="established")

# ══════════════════════════════════════════════════════════════════════
# 1. mark_satisfactory records positive evidence with real context
# ══════════════════════════════════════════════════════════════════════
print("=== mark_satisfactory records positive evidence ===")
_MOCK = {"to": "colleague@company.com", "subject": "Update", "body": "Here's the update.",
        "family": "INFORMATIONAL", "topic_category": "status_update", "topic_tier": 0,
        "topic_tier_reason": "routine"}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_MOCK)
result = D.draft_email(instruction="send an update", to="colleague@company.com")
thread_id = result["thread"]["thread_id"]

check("no positive evidence exists yet — nothing was approved", CAL.load_approved_evidence(thread_id) == [])
CAL.mark_satisfactory(thread_id)
evidence = CAL.load_approved_evidence(thread_id)
check("exactly one positive evidence record now exists", len(evidence) == 1)
check("it captures the exact final draft content", evidence[0]["final_draft"]["body"] == "Here's the update.")
check("it captures the draft version approved", evidence[0]["draft_version"] == 1)
check("it captures known context (relationship)", evidence[0]["context"].get("relationship") == "colleague")
check("it captures the revision path (feedback event ids leading to this version)",
      evidence[0]["revision_path_event_ids"] == [])  # no revisions happened on this thread

# ══════════════════════════════════════════════════════════════════════
# 2. absence of feedback is NOT approval
# ══════════════════════════════════════════════════════════════════════
print("\n=== absence of feedback/complaint is NOT positive evidence ===")
result2 = D.draft_email(instruction="another update", to="colleague@company.com")
thread2 = result2["thread"]["thread_id"]
check("a freshly drafted, never-reviewed thread has ZERO positive evidence "
      "(nobody complaining is not the same as somebody approving)",
      CAL.load_approved_evidence(thread2) == [])

# ══════════════════════════════════════════════════════════════════════
# 3. positive evidence never creates a preference by itself
# ══════════════════════════════════════════════════════════════════════
print("\n=== positive evidence alone never creates a persistent preference ===")
check("zero preferences despite recorded approval", CAL.get_preferences() == [])

# ══════════════════════════════════════════════════════════════════════
# 4. analyze_feedback_interpretation uses BOTH sources — a global
#    candidate can be reached from approved evidence alone
# ══════════════════════════════════════════════════════════════════════
print("\n=== interpretation analysis combines corrective feedback AND approved evidence ===")
# a second, independently-approved thread with a DIFFERENT category, so the
# recurrence is genuinely cross-context, not just the same thread twice.
C.upsert_contact("stranger@x.com", relationship="stranger", trust_tier="first_contact")
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(
    {**_MOCK, "to": "stranger@x.com", "subject": "Intro", "body": "Quick, direct note.",
    "topic_category": "first_contact"})
result3 = D.draft_email(instruction="a cold intro", to="stranger@x.com")
thread3 = result3["thread"]["thread_id"]
CAL.mark_satisfactory(thread3)
check("second positive evidence record exists, different context", len(CAL.load_approved_evidence()) == 2)

_ANALYSIS = {
    "recurring": True,
    "global_candidate": {"text": "communicative, unpolished prose is consistently approved across "
                                 "very different relationship contexts", "confidence": "medium"},
    "contextual_candidate": None, "ambiguous": False, "ambiguity_reason": "",
    "should_ask_clarification": False, "clarification_question": None,
    "event_ids": [],
}
llm.call_model = lambda system, user, *, model, max_tokens=1200: json.dumps(_ANALYSIS)
analysis = CAL.analyze_feedback_interpretation(min_occurrences=2)
check("recurrence found from TWO APPROVED-evidence records with zero corrective feedback events",
      analysis is not None and analysis["recurring"] is True)
check("analysis run logged for auditability", len(EM.load_interpretation_candidates()) == 1)
check("still no preference created — analysis alone never promotes", CAL.get_preferences() == [])

# ══════════════════════════════════════════════════════════════════════
# 5. "learn richly, render sparsely" — drafting context does NOT grow
#    with accumulated feedback/approval history
# ══════════════════════════════════════════════════════════════════════
print("\n=== compact drafting context does not bloat with history volume (regression) ===")
import eliana_email_llm as _llm_mod

captured_prompts = []
_real_call_model = _llm_mod.call_model


def _capture(system, user, *, model, max_tokens=1800):
    captured_prompts.append(user)
    return json.dumps(_MOCK)


_llm_mod.call_model = _capture
D.draft_email(instruction="baseline draft before history accumulates", to="colleague@company.com")
baseline_len = len(captured_prompts[-1])

# accumulate a LOT of feedback + approved-evidence history — none of it
# should ever be pasted into a normal drafting prompt.
for i in range(60):
    CAL.log_feedback(thread_id, f"feedback round {i} — some long-ish correction text " * 5)
for i in range(60):
    t = S.create_thread(f"hist-{i}", S.Family.INFORMATIONAL, contact="colleague@company.com",
                        draft={"to": "colleague@company.com", "subject": f"s{i}",
                              "body": "a fairly long approved body of text " * 10})
    CAL.mark_satisfactory(f"hist-{i}")

check(f"accumulated {len(CAL.load_feedback())} feedback events + "
     f"{len(CAL.load_approved_evidence())} approved-evidence records",
     len(CAL.load_feedback()) >= 60 and len(CAL.load_approved_evidence()) >= 60)

captured_prompts.clear()
D.draft_email(instruction="baseline draft after history accumulates", to="colleague@company.com")
after_len = len(captured_prompts[-1])

check("drafting prompt length is essentially UNCHANGED despite 60+ feedback events and "
     "60+ approved drafts accumulated in history (bounded by confirmed preferences only, "
     "not by raw history volume)",
     abs(after_len - baseline_len) < 50, f"baseline={baseline_len} after={after_len}")
check("no feedback text leaked into the drafting prompt",
      "feedback round" not in captured_prompts[-1])
check("no old approved-draft body leaked into the drafting prompt",
      "approved body of text" not in captured_prompts[-1])

_llm_mod.call_model = _real_call_model

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all positive-evidence / compact-rendering checks passed")
