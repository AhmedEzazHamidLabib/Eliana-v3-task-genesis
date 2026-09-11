"""
eliana_email_draft.py — offline, instant (LLM call mocked).

Proves:
  * a successful draft call creates a thread in the right family, at the
    right risk tier
  * a negative-constraint violation in the drafted body forces Tier 2
    regardless of what the model itself reported as topic_tier
  * a failed draft call still creates a thread (Tier 2, safe fallback) —
    never silently drops the request
  * nothing sends anything (no gmail_client.send_message call site exists
    in this module at all)

Run:  python test_email_draft.py
"""
import sys
import tempfile
import pathlib
import json

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-email-draft-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_email_llm as llm
import eliana_email_draft as D
import eliana_email_state as S
import eliana_contact_policy as C

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


_MOCK = {"json": None, "raise_": False}


def _fake_call_model(system, user, *, model, max_tokens=1800):
    if _MOCK["raise_"]:
        raise RuntimeError("model unavailable")
    return json.dumps(_MOCK["json"])


llm.call_model = _fake_call_model

# ── successful, low-risk draft ───────────────────────────────────────────
print("=== successful draft, established contact, routine content ===")
C.upsert_contact("colleague@company.com", relationship="colleague", trust_tier="established")
_MOCK["json"] = {"to": "colleague@company.com", "subject": "Re: doc", "body": "thanks, got it",
                 "family": "INFORMATIONAL", "topic_category": "acknowledgment",
                 "topic_tier": 0, "topic_tier_reason": "simple acknowledgment"}
result = D.draft_email(instruction="ack receipt of the doc", to="colleague@company.com")
check("thread created", result["thread"]["thread_id"].startswith("eml_"))
check("family is INFORMATIONAL", result["thread"]["family"] == S.Family.INFORMATIONAL)
check("draft body carried through", result["draft"]["body"] == "thanks, got it")
check("risk tier is 0 (established contact, routine topic)", result["risk"]["final_tier"] == 0)
check("gate is shadowed at 1 (Tier 0 dormant by default)", result["risk"]["gate_tier_applied"] == 1
      and result["risk"]["shadow"] is True)
check("no negative-constraint violations (no profile yet)", result["negative_constraint_violations"] == [])

# ── negative-constraint violation forces Tier 2 regardless of model's own tier ──
print("\n=== negative-constraint violation forces Tier 2 ===")
EM.save_style_profile({
    "version": 1, "approved": True,
    "negative_constraints": [{"pattern": "never signs off with Best,", "context": "colleague",
                              "probe_substring": "best,"}],
})
_MOCK["json"] = {"to": "colleague@company.com", "subject": "note", "body": "hi there,\n\nBest,\nMe",
                 "family": "INFORMATIONAL", "topic_category": "acknowledgment",
                 "topic_tier": 0, "topic_tier_reason": "model thought this was routine"}
result2 = D.draft_email(instruction="say hi", to="colleague@company.com")
check("violation detected", len(result2["negative_constraint_violations"]) == 1)
check("tier forced to 2 despite model saying topic_tier=0", result2["risk"]["final_tier"] == 2)
check("gate applied is 2, never shadowed at a forced tier", result2["risk"]["gate_tier_applied"] == 2
      and result2["risk"]["shadow"] is False)

# ── unknown/first-contact recipient floors at Tier 2 regardless of content ──
print("\n=== first-contact recipient floors at Tier 2 ===")
_MOCK["json"] = {"to": "stranger@nowhere.com", "subject": "hi", "body": "hello",
                 "family": "INFORMATIONAL", "topic_category": "acknowledgment",
                 "topic_tier": 0, "topic_tier_reason": "trivial"}
result3 = D.draft_email(instruction="say hi", to="stranger@nowhere.com")
check("contact floor overrides a trivial topic tier", result3["risk"]["final_tier"] == 2)

# ── model call failure never drops the request ───────────────────────────
print("\n=== drafting call failure -> safe Tier-2 fallback, never dropped ===")
_MOCK["raise_"] = True
result4 = D.draft_email(instruction="something", to="colleague@company.com")
check("a thread is still created on failure", result4["thread"]["thread_id"].startswith("eml_"))
check("failure lands at the safe Tier-2 fallback", result4["risk"]["final_tier"] == 2)
_MOCK["raise_"] = False

# ── this module never sends ──────────────────────────────────────────────
print("\n=== no send capability in this module ===")
check("eliana_email_draft.py has no module-level import of the send/gmail-send modules",
      "eliana_email_send" not in dir(D) and "gmail" not in dir(D) and
      not any(hasattr(D, n) and callable(getattr(D, n)) and "send" in n.lower() for n in dir(D)))

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-draft checks passed")
