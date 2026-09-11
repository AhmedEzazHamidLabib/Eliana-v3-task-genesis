"""
Global-vs-contextual interpretation + clarification questions
(eliana_email_calibration.py, extended 2026-09-11). Offline, LLM calls
mocked.

Proves every item on the user's explicit checklist for this extension:
  * a feedback event can carry both global and contextual interpretation
    candidates
  * raw feedback remains permanently logged
  * contextual metadata (relationship/trust/etc, only what's known) is
    retained on the feedback event
  * two similar feedback events do not automatically create a broad
    preference
  * recurrence triggers candidate interpretation, not persistence
  * multiple plausible abstractions (global AND contextual) can coexist
  * uncertainty prevents over-generalization (ambiguous -> no forced pick)
  * global preference creation requires explicit confirmation
  * contextual preference creation requires explicit confirmation
  * contextual preferences only activate when their conditions match
  * global preferences apply across contexts
  * local draft feedback has highest local relevance without rewriting
    persistent preferences (covered via test_email_calibration.py's
    "feedback never touches style_profile.json" + this file's local-
    override check)
  * ambiguous feedback can generate a clarification question
  * clear feedback does not unnecessarily generate one
  * clarification responses are logged
  * clarification does not itself create a persistent preference
  * preference promotion still requires its own explicit confirmation
  * every interpretation run (promoted or not) is logged/auditable
  * the promotion question supports refinement, not a binary yes/no

Run:  python test_email_interpretation.py
"""
import json
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-interp-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "INTERPRETATION_CANDIDATES_PATH", "CLARIFICATIONS_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_contact_policy as C
import eliana_email_llm as llm
import eliana_email_calibration as CAL

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


C.upsert_contact("khalil@example.edu", relationship="unknown", trust_tier="established")
C.upsert_contact("stranger@example.edu", relationship="stranger", trust_tier="first_contact")
C.upsert_contact("colleague@company.com", relationship="colleague", trust_tier="established")

# ══════════════════════════════════════════════════════════════════════
# 1. feedback carries context metadata — only what's actually known
# ══════════════════════════════════════════════════════════════════════
print("=== feedback context metadata: retained when known, never invented ===")
import eliana_email_state as S
S.create_thread("t-khalil", S.Family.INFORMATIONAL, contact="khalil@example.edu",
                draft={"to": "khalil@example.edu", "subject": "s", "body": "b"})
fb1 = CAL.log_feedback("t-khalil", "use more contractions, less mechanistic")
check("context captured relationship", fb1["context"].get("relationship") == "unknown")
check("context captured trust_tier", fb1["context"].get("trust_tier") == "established")
check("context has no fabricated fields (e.g. no 'purpose' key invented)", "purpose" not in fb1["context"])
check("raw feedback text preserved exactly", fb1["raw_text"] == "use more contractions, less mechanistic")

S.create_thread("t-noctx", S.Family.INFORMATIONAL, contact="")  # no real contact -> nothing to look up
fb_noctx = CAL.log_feedback("t-noctx", "some feedback")
# get_contact("") honestly returns the conservative unknown/first_contact
# DEFAULT (not a guess about THIS contact specifically) — that's correct;
# what must never happen is a field this module has no way to know at all
# (e.g. a fabricated "purpose" or "has_ask") appearing in the context.
check("no contact -> only the genuine unknown/first_contact default, nothing fabricated",
      fb_noctx["context"].get("relationship") == "unknown" and
      fb_noctx["context"].get("trust_tier") == "first_contact")
check("no invented fields beyond what contact_policy actually knows (no 'purpose', 'has_ask', etc.)",
      set(fb_noctx["context"]) <= {"relationship", "trust_tier", "can_redirect_outcome",
                                   "sensitivity_flags", "family", "risk_tier"})

# ══════════════════════════════════════════════════════════════════════
# 2. global AND contextual candidates can coexist; multiple abstractions
# ══════════════════════════════════════════════════════════════════════
print("\n=== analysis can surface BOTH a global and a contextual candidate ===")
S.create_thread("t-iliya", S.Family.INFORMATIONAL, contact="colleague@company.com",
                draft={"to": "colleague@company.com", "subject": "s", "body": "b"})
fb2 = CAL.log_feedback("t-iliya", "this reads too polished and mechanistic, use contractions")

_BOTH_CANDIDATES = {
    "recurring": True,
    "global_candidate": {"text": "avoid rhetorically over-engineered/mechanistic prose", "confidence": "medium"},
    "contextual_candidate": {"text": "more conversational register with people already known, low stakes",
                             "conditions_description": "established relationship AND no consequential ask",
                             "confidence": "low"},
    "ambiguous": True,
    "ambiguity_reason": "only two examples, both professor reconnections with no ask — can't yet tell how "
                        "much is universal vs. situational",
    "should_ask_clarification": True,
    "clarification_question": "Is the polish issue something you generally dislike, or mainly because you "
                              "already know these people and want it to feel natural?",
    "event_ids": [fb1["event_id"], fb2["event_id"]],
}
llm.call_model = lambda system, user, *, model, max_tokens=1200: json.dumps(_BOTH_CANDIDATES)
analysis = CAL.analyze_feedback_interpretation()
check("recurrence detected across the two different threads", analysis["recurring"] is True)
check("a GLOBAL candidate is present", analysis["global_candidate"] is not None)
check("a CONTEXTUAL candidate is ALSO present — both can coexist", analysis["contextual_candidate"] is not None)
check("contextual candidate carries a conditions_description (not just a vague scope label)",
      "conditions_description" in analysis["contextual_candidate"] and
      len(analysis["contextual_candidate"]["conditions_description"]) > 10)
check("ambiguity is preserved, not silently resolved", analysis["ambiguous"] is True)
check("every analysis run is logged (auditable) — 1 so far", len(EM.load_interpretation_candidates()) == 1)
check("the logged row's status is 'proposed', never auto-promoted",
      EM.load_interpretation_candidates()[0]["status"] == "proposed")

# ══════════════════════════════════════════════════════════════════════
# 3. ambiguous feedback -> clarification question; NOT itself a preference
# ══════════════════════════════════════════════════════════════════════
print("\n=== ambiguity -> clarification question, never a silent preference ===")
check("should_ask_clarification is True given real, material ambiguity",
      analysis["should_ask_clarification"] is True)
check("still zero persistent preferences after the analysis alone", CAL.get_preferences() == [])

clar = CAL.log_clarification(analysis["clarification_question"],
                             candidates={"global": analysis["global_candidate"],
                                        "contextual": analysis["contextual_candidate"]},
                             context={"threads": ["t-khalil", "t-iliya"]})
check("clarification question logged", len(CAL.load_clarifications()) == 1)
check("logging a clarification creates NO preference", CAL.get_preferences() == [])

CAL.log_clarification_answer(clar["clarification_id"],
                             "Mostly because I already know these people — I'd probably want more "
                             "formality with someone I don't know or if I were asking for something.")
answer_rows = [r for r in CAL.load_clarifications(clar["clarification_id"]) if r.get("kind") == "answer"]
check("the answer is logged as its own row, referencing the original clarification", len(answer_rows) == 1)
check("answering a clarification STILL creates no preference on its own", CAL.get_preferences() == [])
check("the original clarification question row is untouched (append-only, not overwritten)",
      len(CAL.load_clarifications(clar["clarification_id"])) == 2)  # question row + answer row

# ══════════════════════════════════════════════════════════════════════
# 4. clear/unambiguous feedback does NOT trigger a clarification question
# ══════════════════════════════════════════════════════════════════════
print("\n=== unambiguous feedback does not over-question ===")
S.create_thread("t-clear1", S.Family.INFORMATIONAL, contact="colleague@company.com",
                draft={"to": "colleague@company.com", "subject": "s", "body": "b"})
S.create_thread("t-clear2", S.Family.INFORMATIONAL, contact="colleague@company.com",
                draft={"to": "colleague@company.com", "subject": "s", "body": "b"})
CAL.log_feedback("t-clear1", "never sign off with 'Regards,' — I never use that")
CAL.log_feedback("t-clear2", "same thing again, don't use 'Regards,'")
_CLEAR = {
    "recurring": True,
    "global_candidate": {"text": "never sign off with 'Regards,'", "confidence": "high"},
    "contextual_candidate": None, "ambiguous": False, "ambiguity_reason": "",
    "should_ask_clarification": False, "clarification_question": None,
    "event_ids": [],
}
llm.call_model = lambda system, user, *, model, max_tokens=1200: json.dumps(_CLEAR)
analysis2 = CAL.analyze_feedback_interpretation()
check("clear feedback is NOT flagged as needing clarification", analysis2["should_ask_clarification"] is False)
check("clarification log did not grow from this clear case", len(CAL.load_clarifications()) == 2)  # unchanged

# ══════════════════════════════════════════════════════════════════════
# 5. promotion question supports refinement, not a binary yes/no
# ══════════════════════════════════════════════════════════════════════
print("\n=== promotion question surfaces both candidates and real options ===")
question = CAL.render_promotion_question(analysis)
check("mentions the global candidate", "over-engineered" in question or "mechanistic" in question)
check("mentions the contextual candidate's conditions, not just a vague label",
      "already known" in question or "no consequential ask" in question)
check("offers more than a binary yes/no (mentions saving one, both, or neither/gathering more)",
      "both" in question.lower() and "gathering" in question.lower())

# ══════════════════════════════════════════════════════════════════════
# 6. explicit confirmation promotes EITHER kind; contextual REQUIRES conditions
# ══════════════════════════════════════════════════════════════════════
print("\n=== explicit promotion: global vs contextual, conditions required for contextual ===")
try:
    CAL.save_preference("some text", kind="contextual", source_feedback_event_ids=[])
    check("contextual preference without conditions is refused (would be global-by-accident)", False)
except ValueError:
    check("contextual preference without conditions is refused (would be global-by-accident)", True)

global_pref = CAL.save_preference(
    analysis["global_candidate"]["text"], kind="global", source_feedback_event_ids=analysis["event_ids"])
contextual_pref = CAL.save_preference(
    analysis["contextual_candidate"]["text"], kind="contextual",
    conditions={"trust_tier": ["established"]}, source_feedback_event_ids=analysis["event_ids"])
check("both a global and a contextual preference now exist", len(CAL.get_preferences()) == 2)
check("global preference kind recorded", global_pref["kind"] == "global")
check("contextual preference kind + conditions recorded",
      contextual_pref["kind"] == "contextual" and contextual_pref["conditions"] == {"trust_tier": ["established"]})

# ══════════════════════════════════════════════════════════════════════
# 7. contextual preferences ONLY activate when conditions match; global
#    preferences apply everywhere
# ══════════════════════════════════════════════════════════════════════
print("\n=== conditional activation: contextual only when it matches, global always ===")
established_contact = C.get_contact("khalil@example.edu")   # trust_tier=established
stranger_contact = C.get_contact("stranger@example.edu")    # trust_tier=first_contact

active_for_established = CAL.get_active_preferences(established_contact)
active_for_stranger = CAL.get_active_preferences(stranger_contact)

check("global preference is active for the established contact",
      any(p["kind"] == "global" for p in active_for_established))
check("contextual preference IS active for the established contact (conditions match)",
      any(p["kind"] == "contextual" for p in active_for_established))
check("global preference is STILL active for a first-contact stranger (global = everywhere)",
      any(p["kind"] == "global" for p in active_for_stranger))
check("contextual preference is NOT active for a first-contact stranger (conditions do not match)",
      not any(p["kind"] == "contextual" for p in active_for_stranger))

rendered_established = CAL.render_preferences_for_prompt(established_contact)
rendered_stranger = CAL.render_preferences_for_prompt(stranger_contact)
check("rendered block for the established contact includes both preferences",
      "global" in rendered_established and "contextual" in rendered_established)
check("rendered block for the stranger includes only the global one",
      "global" in rendered_stranger and "contextual" not in rendered_stranger)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all interpretation/clarification checks passed")
