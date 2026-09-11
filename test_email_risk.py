"""
eliana_email_risk.py — offline, instant (no API — pure combination logic).

Proves:
  * max() combination, never averaged
  * contact-policy floors (first_contact / sensitivity_flags -> Tier 2,
    "new" -> never below Tier 1)
  * classifier-failure (topic_tier=None) safe-falls-back to Tier 2
  * negative-constraint violation forces Tier 2 regardless of topic
  * Tier 0 is DORMANT by default — every category starts unactivated,
    gate_tier_applied == 1 whenever final_tier == 0
  * Tier 1 and Tier 2 are NEVER shadowed — gate == final tier always
  * activation flips the gate for that category only, others unaffected
  * graduation streak: counts trailing consecutive approved_unmodified,
    resets on edited/rejected, unresolved rows don't count either way
  * N=25 is the graduation bar as approved

Run:  python test_email_risk.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as M
M.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-email-risk-"))
for _p in ("TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "CONTACT_POLICY_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "EMAIL_THREADS_PATH"):
    setattr(M, _p, M.DATA_DIR / getattr(M, _p).name)

import eliana_contact_policy as C
import eliana_email_risk as R
import eliana_email_calibration as CAL

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


ESTABLISHED = {"trust_tier": "established", "sensitivity_flags": []}
NEW = {"trust_tier": "new", "sensitivity_flags": []}
FIRST_CONTACT = {"trust_tier": "first_contact", "sensitivity_flags": []}
SENSITIVE = {"trust_tier": "established", "sensitivity_flags": ["hr_adjacent"]}

print("=== contact_policy_tier floors ===")
check("established contact floors to 0", R.contact_policy_tier(ESTABLISHED) == 0)
check("new contact floors to 1 (never 0)", R.contact_policy_tier(NEW) == 1)
check("first_contact floors to 2", R.contact_policy_tier(FIRST_CONTACT) == 2)
check("sensitivity_flags floors to 2 even if established", R.contact_policy_tier(SENSITIVE) == 2)

print("\n=== combine_tier: max(), never averaged ===")
check("low topic + established contact = 0", R.combine_tier(0, ESTABLISHED, False) == 0)
check("low topic + new contact = 1 (contact floor wins)", R.combine_tier(0, NEW, False) == 1)
check("low topic + first_contact = 2 (contact floor wins over low topic)",
      R.combine_tier(0, FIRST_CONTACT, False) == 2)
check("high topic + established contact = 2 (topic wins)", R.combine_tier(2, ESTABLISHED, False) == 2)
check("negative-constraint violation forces 2 regardless of topic/contact",
      R.combine_tier(0, ESTABLISHED, True) == 2)
check("classifier failure (topic_tier=None) safe-falls-back to 2",
      R.combine_tier(None, ESTABLISHED, False) == 2)

print("\n=== Tier 0 is dormant by default (decision 2) ===")
check("category starts unactivated", R.is_category_activated("acknowledgment") is False)
result = R.assign_gate("t-1", "acknowledgment", 0, ESTABLISHED)
check("final_tier computed as 0", result["final_tier"] == 0)
check("gate_tier_applied is 1 (Tier-1 baseline, NOT Tier-0 freeze) while dormant",
      result["gate_tier_applied"] == 1)
check("shadow flag is True", result["shadow"] is True)

result_t1 = R.assign_gate("t-2", "declining_invitation", 1, ESTABLISHED)
check("a real Tier-1 classification is never shadowed", result_t1["shadow"] is False and
      result_t1["gate_tier_applied"] == 1)
result_t2 = R.assign_gate("t-3", "financial_commitment", 2, ESTABLISHED)
check("a real Tier-2 classification is never shadowed", result_t2["shadow"] is False and
      result_t2["gate_tier_applied"] == 2)

print("\n=== activation flips ONE category, not others ===")
R.activate_category("acknowledgment")
check("acknowledgment now activated", R.is_category_activated("acknowledgment") is True)
check("an unrelated category is unaffected", R.is_category_activated("forward_no_comment") is False)
result2 = R.assign_gate("t-4", "acknowledgment", 0, ESTABLISHED)
check("activated category: gate now actually 0, not shadowed",
      result2["gate_tier_applied"] == 0 and result2["shadow"] is False)
result3 = R.assign_gate("t-5", "forward_no_comment", 0, ESTABLISHED)
check("still-dormant category: still shadowed at Tier 1",
      result3["gate_tier_applied"] == 1 and result3["shadow"] is True)
R.deactivate_category("acknowledgment")
check("deactivation reverses it", R.is_category_activated("acknowledgment") is False)

print("\n=== graduation streak ===")
check("N=25 is the confirmed graduation bar", R.TIER0_GRADUATION_N == 25)

cat = "logistics_established_contact"
for i in range(24):
    R.assign_gate(f"g-{i}", cat, 0, ESTABLISHED)
    R.record_review_outcome(f"g-{i}", "approved_unmodified")
check("24 clean approvals: not yet graduation-ready", R.graduation_streak(cat) == 24 and
      not R.graduation_ready(cat))

R.assign_gate("g-24", cat, 0, ESTABLISHED)
R.record_review_outcome("g-24", "approved_unmodified")
check("25th clean approval: streak hits 25", R.graduation_streak(cat) == 25)
check("graduation_ready() now True", R.graduation_ready(cat) is True)

# one edit resets the streak
R.assign_gate("g-25", cat, 0, ESTABLISHED)
R.record_review_outcome("g-25", "edited")
check("a single edited email resets the streak to 0", R.graduation_streak(cat) == 0)
check("no longer graduation-ready", R.graduation_ready(cat) is False)

# unresolved rows (no outcome yet) don't count either way
R.assign_gate("g-26", cat, 0, ESTABLISHED)
R.assign_gate("g-27", cat, 0, ESTABLISHED)
R.record_review_outcome("g-27", "approved_unmodified")
check("an unresolved classification in between doesn't break or inflate the streak",
      R.graduation_streak(cat) == 1, str(R.graduation_streak(cat)))

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-risk checks passed")
