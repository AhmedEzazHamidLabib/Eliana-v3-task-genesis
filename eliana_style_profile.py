"""
eliana_style_profile.py — writing-style CSP extraction pipeline
(JARVIS_EMAIL_HITL_DESIGN.md 2.6).

Runs on `gmail.readonly` only (eliana_gmail_client.SCOPES) — this pipeline
IS the reason that scope exists right now; it produces a profile for the
user to review and approve. Nothing here ever requests or needs gmail.send.

Pipeline: sample Sent mail -> one LLM extraction call (fixed patterns +
contextual variance + CANDIDATE negative constraints) -> validate each
candidate against real history with the hard 0-of-last-50-relevant rule
(decision 3) -> version + persist -> approval is a separate, external step
(the caller shows the profile to the user; this module does not gate on
approval itself, it just never lets an unapproved profile silently become
"trusted" — see `approved` field below).

Re-extraction is volume-triggered (decision 4): reuses eliana_memory's
cadence.json directly (the one explicit file-reuse in the approved design),
not eliana_email_memory's own store.
"""

from __future__ import annotations

import os
from typing import Optional

import eliana_email_llm as llm
import eliana_email_memory as store
import eliana_gmail_client as gmail
import eliana_contact_policy as contacts
import eliana_prompts as _prompts
import eliana_memory as eliana_memory  # ONE explicit reuse: cadence.json (decision 4)

NEG_CONSTRAINT_MIN_SAMPLE = 50    # decision 3, hard rule
REEXTRACTION_EVERY = int(os.getenv("ELIANA_EMAIL_REEXTRACT_EVERY", "100"))  # decision 4, tunable
_CADENCE_KEY = "sent_emails_since_style_extraction"

SAMPLE_TARGET = int(os.getenv("ELIANA_EMAIL_STYLE_SAMPLE", "200"))


# ─────────────────────────────────────────────────────────────────────────
# 1. sampling — needs a real (or mocked) Gmail service
# ─────────────────────────────────────────────────────────────────────────
def sample_sent_emails(service, target_count: int = SAMPLE_TARGET) -> list:
    """Pages through Sent (not just the newest N — 2.6 explicitly wants a
    representative sample across time and recipients, recency-only sampling
    would miss established but less-active contacts). Each row tagged with
    the recipient's contact-policy relationship type. Never raises — a
    failure mid-page returns whatever was collected so far."""
    collected = []
    page_token = None
    try:
        while len(collected) < target_count:
            page = gmail.list_sent_messages(service, max_results=min(100, target_count - len(collected)),
                                            page_token=page_token)
            for m in page.get("messages", []) or []:
                try:
                    # ONE API call for headers + body (a first real run at
                    # SAMPLE_TARGET=200 with the old two-calls-per-message
                    # shape tripped Gmail's per-minute rate limit partway
                    # through sampling — see eliana_gmail_client.get_message_full).
                    fetched = gmail.get_message_full(service, m["id"], ["To"])
                    to = (fetched.get("To") or "").split(",")[0].split("<")[-1].strip(">").strip().lower()
                    body = fetched.get("body") or ""
                    if not to or not body:
                        continue
                    relationship = contacts.get_contact(to).get("relationship", "unknown")
                    collected.append({"id": m["id"], "to": to, "relationship": relationship, "body": body})
                except Exception as e:
                    print(f"[style_profile] skipped one sent message: {e}")
                    continue
            page_token = page.get("nextPageToken")
            if not page_token:
                break
    except Exception as e:
        print(f"[style_profile] sampling stopped early: {e}")
    return collected


# ─────────────────────────────────────────────────────────────────────────
# 2. extraction — one LLM call
# ─────────────────────────────────────────────────────────────────────────
def _format_sample_for_prompt(sample: list) -> str:
    lines = []
    for row in sample:
        body = (row["body"] or "").strip().replace("\n", " ")[:600]
        lines.append(f"[relationship={row['relationship']}]\n{body}")
    return "\n\n---\n\n".join(lines)


def run_extraction(sample: list) -> dict:
    """The LLM call. Returns the raw extraction result (candidates, not yet
    validated). Never raises — a failure returns an empty-but-well-formed
    result so the caller can decide not to overwrite the existing profile."""
    if not sample:
        return {"fixed_patterns": [], "contextual_variance": {}, "candidate_negative_constraints": [],
               "sample_caveats": "empty sample — extraction not run"}
    try:
        model = llm.resolve_model("DEFAULT_EMAIL_STYLE_EXTRACTION", "ELIANA_EMAIL_STYLE_MODEL")
        # A real sample (100+ emails across several relationship contexts)
        # produces a genuinely large extraction (fixed patterns + several
        # contextual-variance buckets + candidate negative constraints) —
        # 2000 tokens truncated the JSON mid-object on the first real run.
        raw = llm.call_model(_prompts.STYLE_EXTRACTION_SYSTEM, _format_sample_for_prompt(sample),
                             model=model, max_tokens=8000)
        result = llm.extract_json(raw)
    except Exception as e:
        print(f"[style_profile] extraction call failed: {e}")
        return {"fixed_patterns": [], "contextual_variance": {}, "candidate_negative_constraints": [],
               "sample_caveats": f"extraction call failed: {e}"}
    result.setdefault("fixed_patterns", [])
    result.setdefault("contextual_variance", {})
    result.setdefault("candidate_negative_constraints", [])
    result.setdefault("sample_caveats", "")
    return result


# ─────────────────────────────────────────────────────────────────────────
# 3. validation — the hard 0-of-last-50-relevant rule (decision 3), PURE
#    (no LLM, no network) so it's fully unit-testable against known data.
# ─────────────────────────────────────────────────────────────────────────
def validate_negative_constraints(candidates: list, relevant_history_by_context: dict) -> tuple:
    """`relevant_history_by_context`: {context: [body_text, ...]} — the
    caller supplies up to the last 50 relevant sent-email BODIES for each
    context a candidate touches (the FULL history, not just the extraction
    sample — a candidate can be proposed from a 30-email sample but needs
    the real last-50 to be promoted).

    Returns (promoted, soft) — promoted are hard NEGATIVE CONSTRAINTS
    (0-of-50, sample size >= 50); soft are everything else (thin sample or
    a counter-example found), each carrying a reason."""
    promoted, soft = [], []
    for c in candidates:
        context = c.get("context") or "all"
        probe = (c.get("probe_substring") or "").strip().lower()
        history = relevant_history_by_context.get(context, [])
        if not probe:
            soft.append({**c, "reason": "no usable probe_substring — cannot be a mechanical hard gate"})
            continue
        if len(history) < NEG_CONSTRAINT_MIN_SAMPLE:
            soft.append({**c, "reason": f"insufficient sample: {len(history)} of "
                        f"{NEG_CONSTRAINT_MIN_SAMPLE} required relevant sent emails in context "
                        f"{context!r} — tracked as a soft observation until the sample exists"})
            continue
        recent = history[-NEG_CONSTRAINT_MIN_SAMPLE:]
        occurrences = sum(1 for body in recent if probe in (body or "").lower())
        if occurrences == 0:
            promoted.append({"pattern": c.get("pattern", ""), "context": context,
                            "probe_substring": probe, "verified_sample_size": len(recent)})
        else:
            soft.append({**c, "reason": f"found in {occurrences} of the last {len(recent)} "
                        f"relevant sent emails — not a hard 'never', demoted to a soft observation"})
    return promoted, soft


# ─────────────────────────────────────────────────────────────────────────
# 4. persistence + versioning
# ─────────────────────────────────────────────────────────────────────────
def build_and_save_profile(service) -> dict:
    """The full pipeline: sample -> extract -> validate -> version -> save.
    `approved` starts False — a separate, explicit human action (per 2.6's
    transparency requirement) is what flips it; nothing in this module ever
    sets it True on its own."""
    sample = sample_sent_emails(service)
    extraction = run_extraction(sample)

    # build the relevant-history-by-context map from the SAME sample for now
    # (a full separate re-fetch of "the last 50 relevant" per context is the
    # natural extension once this runs against a real large mailbox; for a
    # freshly-sampled batch the sample itself is the best available proxy).
    by_context: dict = {}
    for row in sample:
        by_context.setdefault(row["relationship"], []).append(row["body"])

    promoted, soft = validate_negative_constraints(
        extraction.get("candidate_negative_constraints", []), by_context)

    prev = store.load_style_profile()
    version = (prev.get("version", 0) + 1) if prev else 1

    profile = {
        "version": version,
        "extracted_at": store._now_iso(),
        "sample_size": len(sample),
        "fixed_patterns": extraction.get("fixed_patterns", []),
        "contextual_variance": extraction.get("contextual_variance", {}),
        "negative_constraints": promoted,
        "soft_observations": soft,
        "sample_caveats": extraction.get("sample_caveats", ""),
        "approved": False,   # only a human review step sets this True
        "approved_at": None,
    }
    store.save_style_profile(profile)
    store.append_style_profile_history({**profile, "kind": "version_snapshot"})
    print(f"[style_profile] v{version} extracted: {len(sample)} sample email(s), "
         f"{len(promoted)} negative constraint(s) promoted, {len(soft)} soft observation(s). "
         f"AWAITING USER APPROVAL before use in drafting.")
    return profile


def approve_current_profile() -> dict:
    """The explicit human action (2.6 transparency requirement). Called
    ONLY after the user has reviewed the profile shown to them."""
    profile = store.load_style_profile()
    if not profile:
        raise ValueError("no style profile to approve — run build_and_save_profile() first")
    profile["approved"] = True
    profile["approved_at"] = store._now_iso()
    store.save_style_profile(profile)
    print(f"[style_profile] v{profile['version']} APPROVED by user.")
    return profile


# ─────────────────────────────────────────────────────────────────────────
# 5. volume-triggered re-extraction cadence (decision 4)
# ─────────────────────────────────────────────────────────────────────────
def note_new_sent_email(service) -> Optional[dict]:
    """Call once per newly-observed sent email (from whatever poller watches
    Sent — eliana_email_reply_watch.py or a dedicated poll). Increments the
    shared cadence counter; fires a full re-extraction when it crosses
    REEXTRACTION_EVERY and resets. Returns the new profile on a fire, else
    None. Never raises."""
    try:
        cad = eliana_memory.load_cadence()
    except Exception:
        cad = {}
    n = int(cad.get(_CADENCE_KEY, 0) or 0) + 1
    cad[_CADENCE_KEY] = n
    try:
        eliana_memory.save_cadence(cad)
    except Exception:
        pass

    if n < REEXTRACTION_EVERY:
        return None

    cad[_CADENCE_KEY] = 0
    try:
        eliana_memory.save_cadence(cad)
    except Exception:
        pass
    print(f"[style_profile] volume trigger reached ({REEXTRACTION_EVERY} new sent emails) — re-extracting")
    return build_and_save_profile(service)
