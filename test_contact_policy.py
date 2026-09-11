"""
eliana_contact_policy.py — offline, instant (no API).

Run:  python test_contact_policy.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as M
M.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-contactpolicy-"))
M.CONTACT_POLICY_PATH = M.DATA_DIR / M.CONTACT_POLICY_PATH.name

import eliana_contact_policy as C

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


print("=== unknown contact — conservative default ===")
rec = C.get_contact("nobody@example.com")
check("defaults to unknown relationship", rec["relationship"] == "unknown")
check("defaults to first_contact trust (conservative, not established)", rec["trust_tier"] == "first_contact")
check("defaults can_redirect_outcome False", rec["can_redirect_outcome"] is False)
check("defaults linked_commitments_group None", rec["linked_commitments_group"] is None)

print("\n=== known relationship type gets its default profile ===")
vendor = C.get_contact("newvendor@example.com")
check("no record yet still returns a usable default (not stored)", "newvendor@example.com" not in C.load_all())

print("\n=== upsert + persistence ===")
C.upsert_contact("jane@company.com", relationship="colleague", can_redirect_outcome=True, trust_tier="established")
rec = C.get_contact("jane@company.com")
check("upserted relationship persisted", rec["relationship"] == "colleague")
check("upserted can_redirect_outcome persisted", rec["can_redirect_outcome"] is True)
check("observation_count increments", rec["observation_count"] == 1)
C.upsert_contact("jane@company.com", sensitivity_flags=["hr_adjacent"])
rec = C.get_contact("jane@company.com")
check("second upsert merges rather than replaces (relationship still colleague)", rec["relationship"] == "colleague")
check("second upsert applied new field", rec["sensitivity_flags"] == ["hr_adjacent"])
check("observation_count now 2", rec["observation_count"] == 2)

print("\n=== unknown fields are ignored, not stored ===")
C.upsert_contact("bob@x.com", not_a_real_field="whatever", relationship="stranger")
rec = C.get_contact("bob@x.com")
check("unknown field never lands in the record", "not_a_real_field" not in rec)
check("stranger defaults to first_contact trust", rec["trust_tier"] == "first_contact")

print("\n=== email is case/whitespace normalized ===")
C.upsert_contact("  CASE@Example.COM  ", relationship="friend")
rec = C.get_contact("case@example.com")
check("lookup is case-insensitive", rec["relationship"] == "friend")

print("\n=== reference function ===")
ref = C.contact_policy_reference()
check("reference lists every field", all(k in ref for k in C.FIELD_KEYS))
check("reference lists relationship types", "colleague" in ref and "stranger" in ref)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all contact-policy checks passed")
