"""
eliana_email_format.py — deterministic body/subject normalization for the
JARVIS email pipeline.

Real-world trigger (2026-09-11, found comparing the two real sent Khalil/
Iliya emails against a normally-composed email): LLM drafting output can
carry accidental hard newlines INSIDE what should be one continuous
paragraph — the model wraps prose to a fixed character width the way
plain-text training data often does, or `revise_draft()`'s round-trip
through "CURRENT DRAFT" text in the prompt gives the model a wrapped
example to imitate. Nothing in this codebase calls `textwrap.fill` or
similar — the defect (when it occurs) is in what the LLM emits, not in a
deterministic wrapping step — so the fix is a deterministic UN-wrapping
pass, applied once, at the one place both `draft_email()` and
`revise_draft()` finalize a body (`eliana_email_draft._finalize()`) —
strictly BEFORE the body is ever stored, hashed for approval, or marked
satisfactory. Nothing downstream may touch it again.

Canonical target shape (spec, not a guess):
  greeting line -> blank line -> paragraph (ONE logical line, wraps only
  by container width when rendered) -> blank line -> next paragraph -> ...
  -> blank line -> sign-off block (e.g. "Best,\nName" — a genuine single
  newline, no blank line, intentionally preserved).

Only a blank line (`\n\n`) is ever an intentional paragraph boundary.
Within a paragraph, any single newline is collapsed back to a space —
UNLESS the block looks structural (a bullet/numbered list, or a short
multi-line block like a sign-off or address block), in which case its
internal line breaks are genuine and preserved as-is.
"""

from __future__ import annotations

import re

# A block is a candidate "structural" (line-breaks are real) block when
# every one of its lines is short. Genuine wrapped prose at any normal
# textwrap/LLM fill width (60-100 chars) essentially never produces EVERY
# line under this threshold across a multi-sentence paragraph; a sign-off
# ("Best,\nAhmed Labib"), an address block, or a short list of items does.
_STRUCTURAL_LINE_MAX_CHARS = 45

_LIST_MARKER_RE = re.compile(r"^\s*([-*•‣◦]|\d{1,3}[.)])\s+")


def _is_list_block(lines: list) -> bool:
    return any(_LIST_MARKER_RE.match(ln) for ln in lines if ln.strip())


def _is_short_structural_block(lines: list) -> bool:
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if len(non_empty) < 2:
        return False
    return all(len(ln) <= _STRUCTURAL_LINE_MAX_CHARS for ln in non_empty)


def normalize_email_body(body: str) -> str:
    """Collapse accidental mid-paragraph hard newlines back to a single
    logical line per paragraph, while preserving real structural line
    breaks (blank-line paragraph boundaries; short/list blocks). Safe to
    call on an already-clean body — it is idempotent."""
    if not body:
        return body or ""

    text = body.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        return ""

    blocks = re.split(r"\n[ \t]*\n+", text)
    out_blocks = []
    for block in blocks:
        block = block.strip("\n")
        if not block.strip():
            continue
        lines = block.split("\n")
        if len(lines) == 1:
            out_blocks.append(lines[0].strip())
            continue
        if _is_list_block(lines):
            out_blocks.append("\n".join(ln.rstrip() for ln in lines if ln.strip() != "" or True).strip("\n"))
            continue
        if _is_short_structural_block(lines):
            out_blocks.append("\n".join(ln.strip() for ln in lines if ln.strip()))
            continue
        # genuine wrapped prose: collapse internal single newlines to spaces
        joined = " ".join(ln.strip() for ln in lines if ln.strip())
        joined = re.sub(r"\s{2,}", " ", joined)
        out_blocks.append(joined)

    return "\n\n".join(out_blocks)


def normalize_email_subject(subject: str) -> str:
    """Subjects are always a single logical line — collapse any newline or
    run of whitespace to a single space."""
    if not subject:
        return subject or ""
    return re.sub(r"\s+", " ", subject).strip()
