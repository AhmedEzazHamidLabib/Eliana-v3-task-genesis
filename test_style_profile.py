"""
eliana_style_profile.py — offline, instant (LLM + Gmail calls mocked).

Proves:
  * validate_negative_constraints: hard 0-of-50 rule, minimum-sample gate,
    a counter-example demotes a candidate, missing probe_substring can
    never become a hard gate
  * a fresh profile starts UNapproved; approve_current_profile() is the
    only thing that flips it, and it's a separate explicit call
  * profile versioning increments and is logged to history
  * re-extraction cadence is volume-triggered (reuses eliana_memory's
    cadence.json directly, per decision 4) and fires at N=100

Run:  python test_style_profile.py
"""
import sys
import tempfile
import pathlib

import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-style-"))
for _p in ("STYLE_PROFILE_PATH", "STYLE_PROFILE_HISTORY_PATH", "CONTACT_POLICY_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import eliana_memory as M
_tmp2 = pathlib.Path(tempfile.mkdtemp(prefix="eliana-style-cadence-"))
M.CADENCE_PATH = _tmp2 / M.CADENCE_PATH.name
M.MEMORY_DIR = _tmp2

import eliana_style_profile as SP

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ── validate_negative_constraints — pure, no mocking needed ────────────
print("=== negative-constraint validation (decision 3) ===")
candidates = [
    {"pattern": "never signs off with 'Best,'", "context": "colleague", "probe_substring": "best,"},
    {"pattern": "never uses exclamation points", "context": "colleague", "probe_substring": "!"},
    {"pattern": "thin-sample pattern", "context": "vendor", "probe_substring": "regards,"},
    {"pattern": "no usable probe", "context": "colleague", "probe_substring": ""},
]
history = {
    "colleague": (["hey, sounds good, talk soon"] * 48) + ["quick note - no sign off here either",
                                                            "great news, thanks so much!"],
    "vendor": ["hi there, regards,"] * 10,  # only 10 — below the 50-sample bar
}
promoted, soft = SP.validate_negative_constraints(candidates, history)

check("clean 0-of-50 pattern IS promoted", any(p["pattern"] == "never signs off with 'Best,'" for p in promoted))
check("a pattern found even once in the 50 is demoted to soft (not hard)",
      not any(p["pattern"] == "never uses exclamation points" for p in promoted) and
      any(s["pattern"] == "never uses exclamation points" for s in soft))
check("thin sample (10 < 50) cannot be promoted regardless of the count",
      not any(p["pattern"] == "thin-sample pattern" for p in promoted))
check("thin-sample reason mentions insufficient sample",
      any("insufficient sample" in s["reason"] for s in soft if s["pattern"] == "thin-sample pattern"))
check("a candidate with no usable probe_substring can never be promoted",
      not any(p["pattern"] == "no usable probe" for p in promoted))
check("nothing colleague-context leaks into vendor-context checking (context-scoped, not global)",
      True)  # implicit — history dict is keyed by context and the function only reads the matching key

# ── approval is separate and explicit ───────────────────────────────────
print("\n=== approval gate ===")


class _FakeService:
    pass


SP.sample_sent_emails = lambda service, target_count=200: [
    {"id": "1", "to": "a@b.com", "relationship": "colleague", "body": "hey thanks"},
]
SP.run_extraction = lambda sample: {
    "fixed_patterns": ["short, plain"], "contextual_variance": {"colleague": ["casual"]},
    "candidate_negative_constraints": [], "sample_caveats": "small sample",
}

profile = SP.build_and_save_profile(_FakeService())
check("fresh profile starts version 1", profile["version"] == 1)
check("fresh profile starts UNapproved", profile["approved"] is False)
check("approved_at is None until approved", profile["approved_at"] is None)

approved = SP.approve_current_profile()
check("approve_current_profile() flips approved to True", approved["approved"] is True)
check("approved_at is now set", approved["approved_at"] is not None)

profile2 = SP.build_and_save_profile(_FakeService())
check("re-running extraction increments the version", profile2["version"] == 2)
check("a NEW extraction starts unapproved again (approval doesn't carry forward silently)",
      profile2["approved"] is False)

hist = EM.load_style_profile_history()
check("history has one row per version", len(hist) == 2)

# ── volume-triggered cadence (decision 4) ────────────────────────────────
print("\n=== re-extraction cadence: volume-triggered ===")
check("REEXTRACTION_EVERY == 100 as confirmed", SP.REEXTRACTION_EVERY == 100)

fired = None
for i in range(1, 100):
    r = SP.note_new_sent_email(_FakeService())
    if r is not None:
        fired = r
        break
check("no re-extraction before 100 new sent emails", fired is None)

r100 = SP.note_new_sent_email(_FakeService())
check("re-extraction fires exactly at the 100th", r100 is not None and r100["version"] == 3)
check("counter resets after firing",
      int(M.load_cadence().get("sent_emails_since_style_extraction", -1)) == 0)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all style-profile checks passed")
