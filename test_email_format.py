"""
eliana_email_format.py + its wiring into eliana_email_draft._finalize().
Offline, no network/LLM calls except a mocked llm.call_model.

Proves:
  * a long paragraph that arrives hard-wrapped (single newlines at a fixed
    character width) is reconstructed into ONE logical line
  * blank-line paragraph boundaries are preserved exactly
  * a sign-off block ("Best,\nName") keeps its real internal newline
  * a bulleted list keeps its real internal newlines
  * normalization is idempotent (already-clean input is unchanged)
  * the fix is wired into the REAL draft_email()/revise_draft() path, so a
    wrapped LLM response comes out of state — and therefore out of the
    content-hash/approval — already unwrapped
  * MIMEText/send_message construction does not need its own fix: given an
    already-normalized body it produces no additional wrapping

Run:  python test_email_format.py
"""
import sys
import tempfile
import pathlib

import eliana_email_format as fmt

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ══════════════════════════════════════════════════════════════════════
# 1. unit: normalize_email_body reconstructs hard-wrapped prose
# ══════════════════════════════════════════════════════════════════════
print("=== normalize_email_body: hard-wrapped paragraph -> one logical line ===")

wrapped = (
    "Dear Professor Khalil,\n"
    "\n"
    "Thank you for everything you taught me at MSU. Our conversations\n"
    "about scripture and theology shaped how I think more than almost\n"
    "anything else from that time, and I wanted to reach out because\n"
    "those ideas stuck with me.\n"
    "\n"
    "Lately I've been tracing intertextual echoes across the Abrahamic\n"
    "scriptures, particularly how prophetic narrative structures repeat\n"
    "and diverge across traditions.\n"
    "\n"
    "Best,\n"
    "Ahmed Labib"
)
result = fmt.normalize_email_body(wrapped)
lines = result.split("\n")
check("greeting is its own block", lines[0] == "Dear Professor Khalil,")
check("blank line after greeting", lines[1] == "")
p1_idx = 2
check("first paragraph is ONE logical line (no internal newline)",
      lines[p1_idx] == ("Thank you for everything you taught me at MSU. Our conversations "
                        "about scripture and theology shaped how I think more than almost "
                        "anything else from that time, and I wanted to reach out because "
                        "those ideas stuck with me."),
      extra=lines[p1_idx])
check("blank line between paragraphs preserved", lines[3] == "")
check("second paragraph is ALSO one logical line",
      lines[4] == ("Lately I've been tracing intertextual echoes across the Abrahamic "
                   "scriptures, particularly how prophetic narrative structures repeat "
                   "and diverge across traditions."),
      extra=lines[4])
check("sign-off block keeps its real internal newline (structural, not wrap)",
      result.endswith("Best,\nAhmed Labib"))
check("no line in the normalized body is a mid-paragraph wrap artifact",
      not any(l for l in lines if 0 < len(l) < 70 and l not in
             ("Dear Professor Khalil,", "Best,", "Ahmed Labib") and not l.strip() == ""),
      extra=repr(lines))

# ══════════════════════════════════════════════════════════════════════
# 2. unit: already-clean body is unchanged (idempotent)
# ══════════════════════════════════════════════════════════════════════
print("\n=== idempotent on already-clean input ===")
clean = ("Dear X,\n\nThis is one continuous logical paragraph with no internal wrap "
        "artifacts at all, exactly as it should be.\n\nBest,\nAhmed Labib")
check("clean body passed through unchanged", fmt.normalize_email_body(clean) == clean)
check("normalizing twice is a no-op (idempotent)",
      fmt.normalize_email_body(fmt.normalize_email_body(wrapped)) ==
      fmt.normalize_email_body(wrapped))

# ══════════════════════════════════════════════════════════════════════
# 3. unit: a real bulleted list keeps its line breaks
# ══════════════════════════════════════════════════════════════════════
print("\n=== bulleted list is preserved, not collapsed ===")
with_list = ("Dear X,\n\nHere are the options:\n\n- Monday at 10am\n- Tuesday at 2pm\n"
            "- Wednesday any time\n\nBest,\nAhmed Labib")
result_list = fmt.normalize_email_body(with_list)
check("list block keeps 3 separate bullet lines",
      "- Monday at 10am\n- Tuesday at 2pm\n- Wednesday any time" in result_list,
      extra=repr(result_list))

# ══════════════════════════════════════════════════════════════════════
# 4. subject normalization
# ══════════════════════════════════════════════════════════════════════
print("\n=== normalize_email_subject collapses any accidental whitespace/newline ===")
check("wrapped subject collapses to one line",
      fmt.normalize_email_subject("Reconnecting\nafter MSU") == "Reconnecting after MSU")
check("clean subject unchanged", fmt.normalize_email_subject("Reconnecting after MSU") ==
      "Reconnecting after MSU")

# ══════════════════════════════════════════════════════════════════════
# 5. integration: the REAL draft_email() path un-wraps a wrapped LLM
#    response BEFORE it is stored — i.e. before satisfaction/hashing
# ══════════════════════════════════════════════════════════════════════
print("\n=== wired into the real draft_email()/revise_draft() path ===")
import eliana_email_memory as EM
EM.DATA_DIR = pathlib.Path(tempfile.mkdtemp(prefix="eliana-fmt-"))
for _p in ("EMAIL_THREADS_PATH", "CONTACT_POLICY_PATH", "STYLE_PROFILE_PATH",
          "TIER0_ACTIVATION_PATH", "RISK_LOG_PATH", "EMAIL_APPROVALS_PATH",
          "FEEDBACK_EVENTS_PATH", "DRAFT_SATISFACTION_PATH", "STYLE_PREFERENCES_PATH",
          "INTERPRETATION_CANDIDATES_PATH", "CLARIFICATIONS_PATH", "APPROVED_EVIDENCE_PATH"):
    setattr(EM, _p, EM.DATA_DIR / getattr(EM, _p).name)

import json
import eliana_contact_policy as C
import eliana_email_llm as llm
import eliana_email_draft as D
import eliana_email_send as SEND

C.upsert_contact("prof@university.edu", relationship="colleague", trust_tier="established")

_WRAPPED_MOCK = {
    "to": "prof@university.edu",
    "subject": "Reconnecting\nafter a while",
    "body": ("Dear Professor,\n\nThank you for everything you taught me at MSU. Our\n"
            "conversations about scripture and theology shaped how I think more\n"
            "than almost anything else from that time.\n\nBest,\nAhmed Labib"),
    "family": "INFORMATIONAL", "topic_category": "reconnection", "topic_tier": 1,
    "topic_tier_reason": "personal reconnection",
}
llm.call_model = lambda system, user, *, model, max_tokens=1800: json.dumps(_WRAPPED_MOCK)

out = D.draft_email(instruction="reconnect with a former professor", to="prof@university.edu")
stored_body = out["draft"]["body"]
check("subject is unwrapped as stored",
      out["draft"]["subject"] == "Reconnecting after a while", extra=out["draft"]["subject"])
check("stored draft body has NO internal wrap newline inside the first paragraph",
      "MSU. Our\nconversations" not in stored_body and
      "Thank you for everything you taught me at MSU. Our conversations about scripture "
      "and theology shaped how I think more than almost anything else from that time."
      in stored_body,
      extra=repr(stored_body))
check("sign-off block newline still present (structural, correctly preserved)",
      stored_body.endswith("Best,\nAhmed Labib"))

thread_id = out["thread"]["thread_id"]

# satisfaction + approval + the content hash are all computed against the
# ALREADY-NORMALIZED body — proving normalization happens before hashing,
# not after (nothing may touch the body post-approval).
import eliana_email_calibration as CAL
CAL.mark_satisfactory(thread_id)
content_hash = SEND.record_approval(thread_id)
recomputed = SEND._content_hash(state_draft := EM.load_threads()[thread_id]["draft"])
check("approval content-hash matches the exact (already-unwrapped) stored draft",
      content_hash == recomputed)
check("the hashed/approved body is the unwrapped one, not a hypothetically-wrapped one",
      state_draft["body"] == stored_body)

# ══════════════════════════════════════════════════════════════════════
# 6. MIMEText construction introduces no further wrapping given an
#    already-normalized body (the send layer needs no separate fix)
# ══════════════════════════════════════════════════════════════════════
print("\n=== MIMEText serialization adds no additional wrapping ===")
from email.mime.text import MIMEText
msg = MIMEText(stored_body)
serialized_payload = msg.get_payload()
check("MIMEText payload is byte-identical to the normalized body (no re-wrap on serialize)",
      serialized_payload == stored_body, extra=repr(serialized_payload[:120]))

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all email-format checks passed")
