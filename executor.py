"""
Eliana-JARVIS executor: talks to Claude Code via the Agent SDK.

Design:
- A small ALLOWED set of tool patterns (things we've verified are safe:
  launching apps/games, opening URLs, reading files) are pre-approved
  and run instantly, no friction.
- Anything NOT on that list goes through `can_use_tool` — see "Permission
  model" below for the current (risk-based) logic. Genuinely destructive
  actions still ask a human directly, exactly as before.
- Later: swap the destructive-prompt branch of `can_use_tool` to route
  through Eliana instead of a raw terminal prompt. Nothing else in this
  file needs to change.
- Session persists across turns (so "close it" can resolve using
  context from a few turns ago), but recycles automatically after
  MAX_TURNS_PER_SESSION to keep context from growing unbounded.

Cognitive layer + automatic routing:
- Eliana's cognition (eliana_conversational.py / eliana_thinking.py /
  eliana_task.py) sits ABOVE this executor, not inside it. This file
  remains the hands — the only thing that ever calls Session.send() and
  therefore the only thing that ever touches ALLOWED_TOOLS/can_use_tool.
- Plain input with no prefix now goes through a fast LLM classifier
  (classify_mode) that routes it to CONVERSATIONAL, THINKING, or TASK.
  Raw passthrough is no longer the default — use "/raw <text>" for that
  explicitly.
- "/conversation <text>", "/think <text>", and "/task <text>" remain as
  explicit manual overrides/debugging tools — using one skips the
  classifier entirely.
- Once Task mode is awaiting clarification or permission from THIS user,
  the classifier is skipped and the next input routes straight back to
  Task mode (see task_state / run_task_turn) — short replies like "yes"
  or "the second one" would otherwise misclassify.
- "/conversation" and "/think" are pure cognition — they never reach the
  executor session at all, no machine action possible.
- Task mode (whether reached via "/task", automatic routing, or the task
  lock) is the only path with hands: Eliana produces a
  user_facing_response (printed) plus a structured executor_instruction,
  which gets serialized into ONE plain instruction string and handed to
  the *same* Session.send() used by "/raw" — so it goes through the
  identical allow-list, permission callback, and session recycling as
  everything else. Claude Code never sees the user's raw phrasing in this
  path, only Eliana's already-resolved instruction.

Permission model (risk-based, not blanket):
- ALLOWED_TOOLS (unchanged): pre-approved by the SDK itself, before
  can_use_tool is even invoked.
- Everything else used to stop and ask a human for EVERY call. That was
  too much friction for harmless, reversible steps (checking if a
  package is installed, resolving a path) and produced 6-7 prompts for
  a single benign task.
- Now: anything reaching can_use_tool is checked against
  DESTRUCTIVE_PATTERNS. No match -> runs free-form, no prompt, but is
  ALWAYS logged to action_log.jsonl (not optional — since nothing pauses
  for a human to see it live anymore, the log is the only record).
  Match -> still asks a human directly, exactly as before. See
  DESTRUCTIVE_PATTERNS and can_use_tool below for the actual logic.
"""

import asyncio
import concurrent.futures as _futures
import json
import os
import random
import re
import subprocess
import sys
import threading
import time as _time
import tomllib
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions, PermissionResultAllow, PermissionResultDeny

import eliana_conversational
import eliana_prompts
import eliana_thinking
import eliana_task
import eliana_email_task   # conversational email TASK driver (CLAUDE_COMPACT.md §32)
import eliana_history      # canonical semantic conversation ledger + live state
import eliana_context      # the one shared context-assembly layer
import eliana_trace as trace  # diagnostic latency instrumentation only (no cognition)

load_dotenv()

# Model output (Eliana's replies, serialized task instructions) routinely
# contains em dashes, arrows, curly quotes — characters the Windows console
# (cp1252) can't encode, which otherwise raises UnicodeEncodeError mid-turn.
# Degrade un-encodable chars instead of crashing. Console display only; the
# actual strings sent to Hume / the executor are untouched.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

PROJECT_DIR = r"C:\AIProjects\Eliana-JARVIS"
MAX_TURNS_PER_SESSION = 8

ACTION_LOG_PATH = Path(PROJECT_DIR) / "action_log.jsonl"
PENDING_PERMISSIONS_PATH = Path(PROJECT_DIR) / "pending_permissions.json"

# Scopes this project's Claude Code calls to API billing under this key,
# without ever setting a global ANTHROPIC_API_KEY env var (which would
# switch ALL Claude Code usage on this machine, everywhere, to API
# billing). Passed explicitly via ClaudeAgentOptions(env=...) below so it
# only applies to the subprocess this Session spawns. If unset, this
# stays empty and Claude Code falls back to whatever auth it normally
# uses (e.g. your Pro/Max login) — nothing breaks either way.
_anthropic_key = os.getenv("ANTHROPIC_API_KEY")
SDK_ENV = {"ANTHROPIC_API_KEY": _anthropic_key} if _anthropic_key else {}

# Pre-approved, no prompt — only things we've actually verified are safe.
ALLOWED_TOOLS = [
    "Bash(start:*)",
    "Bash(Start-Process:*)",
    "Read",
    "Glob",
    "Grep",
]

# Anything matching these ALWAYS requires explicit approval, no exceptions.
# Keep this list visible and easy to edit — it is the one safety net for
# free-form execution below. When in doubt, ADD to this list, don't remove
# from it. Matching is a case-insensitive substring check against the tool
# name + a flattened dump of its input — deliberately simple, not a parser.
DESTRUCTIVE_PATTERNS = [
    # File/data deletion
    "rm ", "del ", "remove-item", "rd ", "rmdir",
    # Process termination
    "stop-process", "taskkill", "kill ",
    # System-level / disk / registry changes
    "format ", "diskpart", "reg add", "reg delete", "bcdedit",
    # Shutdown/restart
    "shutdown", "restart-computer", "logoff",
    # Destructive git operations
    "push --force", "reset --hard", "git clean",
    # Permission/security/account changes
    "icacls", "takeown", "net user",
    # Installing new software (supply-chain risk — allow only what's
    # already explicitly allow-listed, e.g. python-docx; anything else
    # installing something new should ask)
    "pip install", "npm install", "winget install", "choco install",
    # Meta: changes to the permission/config system itself.
    ".claude/settings.json", "claude.md",
    # JARVIS email sending (JARVIS_EMAIL_HITL_DESIGN.md) — ALWAYS ask, no
    # exceptions. Distinct in kind from everything above: every other
    # pattern here is REVERSIBLE-ish or purely local (a deleted file can be
    # restored, a killed process restarted); a sent email reaches a real
    # person and cannot be unsent. Matches the tool-call shape regardless
    # of how it's invoked (direct Bash, a future dedicated tool).
    "eliana_email_send", "send_thread", "gmail send", "gmail.send",
]

# Patterns that must ALWAYS ask INDIVIDUALLY — never swept by 'all', never
# eligible for 'save'. A strict subset of DESTRUCTIVE_PATTERNS reserved for
# outward-facing, unrecoverable actions, where a bulk-approve granted for
# an unrelated destructive prompt earlier in the same instruction must
# never silently also cover this. Keep this list short and deliberate.
ALWAYS_ASK_INDIVIDUALLY = [
    "eliana_email_send", "send_thread", "gmail send", "gmail.send",
]


def matches_destructive_pattern(tool_name: str, tool_input: dict) -> str | None:
    """Returns the matched pattern, or None if nothing matched."""
    haystack = f"{tool_name} " + " ".join(str(v) for v in tool_input.values())
    haystack = haystack.lower()
    for pattern in DESTRUCTIVE_PATTERNS:
        if pattern.lower() in haystack:
            return pattern
    return None


def log_action(tool_name: str, tool_input: dict, decision: str) -> None:
    """Every free-form (auto-approved) action gets logged — not optional,
    not a user choice. This is the only record now that nothing pauses
    for a human to see it live."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool_name": tool_name,
        "tool_input": tool_input,
        "decision": decision,
    }
    with open(ACTION_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


import re as _re
_EMAIL_THREAD_ID_RE = _re.compile(r"\beml_[0-9a-f]{10}\b")


def _extract_email_thread_id(tool_input: dict) -> "str | None":
    haystack = " ".join(str(v) for v in tool_input.values())
    m = _EMAIL_THREAD_ID_RE.search(haystack)
    return m.group(0) if m else None


def _print_email_approval_prompt(tool_input: dict) -> "str | None":
    """When the matched pattern is an email-send call, render the actual
    recipient/subject/complete-body/risk-tier/style-bucket/negative-
    constraints block (JARVIS_EMAIL_HITL_DESIGN.md Phase 3's minimum
    permission-surface requirement) instead of the raw command string, and
    return the thread_id found (or None if this doesn't look like a real
    email-send call — the generic prompt path still runs as a fallback)."""
    thread_id = _extract_email_thread_id(tool_input)
    if not thread_id:
        return None
    try:
        import eliana_email_send as _email_send
        details = _email_send.get_pending_approval_details(thread_id)
        print(_email_send.render_approval_prompt(details))
        return thread_id
    except Exception as e:
        print(f"[permission] could not render email approval details for {thread_id}: {e}")
        return thread_id  # still block on individual approval even if the pretty-print failed


def save_pending_permission(tool_name: str, tool_input: dict, pattern: str) -> None:
    """'save' during a destructive-pattern prompt: records the request for
    a human to review later and decide whether it should become a
    permanent DESTRUCTIVE_PATTERNS exception or ALLOWED_TOOLS entry. This
    is a record for later review, not a silent bypass — nothing here
    changes what's auto-approved going forward on its own."""
    pending = []
    if PENDING_PERMISSIONS_PATH.exists():
        try:
            pending = json.loads(PENDING_PERMISSIONS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pending = []
    pending.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool_name": tool_name,
        "tool_input": tool_input,
        "matched_pattern": pattern,
    })
    PENDING_PERMISSIONS_PATH.write_text(json.dumps(pending, indent=2), encoding="utf-8")


async def can_use_tool(tool_name: str, tool_input: dict, context=None,
                       preauthorized_answer: str | None = None):
    """
    Called live for anything NOT in ALLOWED_TOOLS (the SDK auto-approves
    ALLOWED_TOOLS entries before this is even reached). Risk-based, not
    blanket:

    `preauthorized_answer` (y / all / save / n): lets a caller OTHER than
    the real Claude Agent SDK subprocess — currently only
    eliana_email_task.py's conversational send-confirmation step — supply
    the human's answer directly instead of blocking on a terminal input().
    It exists because that answer was already given for real, in the live
    conversation ("Send it."), through a channel other than stdin; nothing
    about the gate logic below changes when it's supplied — same pattern
    matching, same record_approval() call, same ALWAYS_ASK_INDIVIDUALLY
    enforcement, same logging. The real SDK-driven path (Session.send()'s
    ClaudeSDKClient, whose can_use_tool= callback the SDK invokes with its
    own (tool_name, tool_input, context) signature and never this kwarg)
    is completely unaffected — it still always falls through to input().

    - Doesn't match DESTRUCTIVE_PATTERNS -> runs free-form, no prompt,
      but is unconditionally logged to action_log.jsonl. This is the
      exact point where Eliana's judgment will eventually replace this
      free-form auto-approval with something more considered (Stage 3
      of the roadmap) — swapping that in later is a one-branch change
      here, not a redesign.
    - Matches DESTRUCTIVE_PATTERNS -> still asks a human directly, same
      as every action used to. This is the one place a human (later:
      Eliana) still gets asked.

    'all' approves this AND every remaining DESTRUCTIVE prompt for the
    CURRENT instruction only (benign actions never prompted in the first
    place, so this only ever applies to the destructive path now).
    'save' approves just this one, and records it to
    pending_permissions.json for a human to review and decide whether it
    should become a permanent exception — not a silent bypass.
    """
    pattern = matches_destructive_pattern(tool_name, tool_input)

    if pattern is None:
        log_action(tool_name, tool_input, decision="auto-approved (no destructive pattern matched)")
        return PermissionResultAllow(updated_input=tool_input)

    always_individual = pattern in ALWAYS_ASK_INDIVIDUALLY

    if can_use_tool.auto_approve_rest and not always_individual:
        print(f"[auto-approved: {tool_name}] (matched destructive pattern {pattern!r}, but 'all' is active for this task)")
        log_action(tool_name, tool_input, decision=f"auto-approved via 'all' (matched {pattern!r})")
        return PermissionResultAllow(updated_input=tool_input)

    if pattern in can_use_tool.saved_patterns and not always_individual:
        print(f"[auto-approved: {tool_name}] (matched destructive pattern {pattern!r}, previously saved for this task)")
        log_action(tool_name, tool_input, decision=f"auto-approved via saved pattern {pattern!r}")
        return PermissionResultAllow(updated_input=tool_input)

    print(f"\n[Permission needed] Claude Code wants to use: {tool_name}")
    email_thread_id = _print_email_approval_prompt(tool_input) if always_individual else None
    if email_thread_id is None:
        print(f"Details: {tool_input}")
    print(f"Matched destructive pattern: {pattern!r}")
    if always_individual:
        print("(this action type always asks individually — 'all'/'save' do not apply to it)")
    if preauthorized_answer is not None:
        answer = preauthorized_answer.strip().lower()
        print(f"Allow this? (y / all / save / n): {answer}  [preauthorized — already given in conversation]")
    else:
        answer = input("Allow this? (y / all / save / n): ").strip().lower()

    def _record_email_approval_if_applicable() -> bool:
        # The ONE place a human's approval of a SPECIFIC recipient/subject/
        # body gets bound to a content hash (JARVIS_EMAIL_HITL_DESIGN.md
        # Phase 3). Runs for any approving answer (y/all/save all reach
        # here only for a single-call approval on an always_individual
        # pattern — their persistent side effects are already suppressed
        # above). eliana_email_send.send_thread() refuses without this.
        # Returns False (never raises) on failure — including the
        # calibration guard (record_approval refuses if the draft hasn't
        # been marked satisfactory yet) — so the caller can deny outright
        # instead of granting a permission that would only fail later,
        # more confusingly, inside send_thread().
        if email_thread_id is None:
            return True
        try:
            import eliana_email_send as _email_send
            _email_send.record_approval(email_thread_id)
            return True
        except Exception as e:
            print(f"[permission] approval NOT recorded for {email_thread_id}: {e}")
            return False

    if answer == "all":
        if not _record_email_approval_if_applicable():
            log_action(tool_name, tool_input, decision=f"denied — approval could not be recorded (matched {pattern!r})")
            return PermissionResultDeny(message="Approval could not be recorded — see printed reason.")
        if not always_individual:
            can_use_tool.auto_approve_rest = True
        log_action(tool_name, tool_input, decision=f"approved by user, 'all' activated (matched {pattern!r})")
        return PermissionResultAllow(updated_input=tool_input)
    if answer == "save":
        if not _record_email_approval_if_applicable():
            log_action(tool_name, tool_input, decision=f"denied — approval could not be recorded (matched {pattern!r})")
            return PermissionResultDeny(message="Approval could not be recorded — see printed reason.")
        if not always_individual:
            can_use_tool.saved_patterns.add(pattern)
            save_pending_permission(tool_name, tool_input, pattern)
        log_action(tool_name, tool_input, decision=f"approved by user, saved pattern {pattern!r} for review")
        return PermissionResultAllow(updated_input=tool_input)
    if answer == "y":
        if not _record_email_approval_if_applicable():
            log_action(tool_name, tool_input, decision=f"denied — approval could not be recorded (matched {pattern!r})")
            return PermissionResultDeny(message="Approval could not be recorded — see printed reason.")
        log_action(tool_name, tool_input, decision=f"approved by user (matched {pattern!r})")
        return PermissionResultAllow(updated_input=tool_input)

    log_action(tool_name, tool_input, decision=f"denied by user (matched {pattern!r})")
    return PermissionResultDeny(message="Denied by user.")


can_use_tool.auto_approve_rest = False
can_use_tool.saved_patterns = set()


class Session:
    def __init__(self):
        self.client = None
        self.turn_count = 0

    async def _ensure_client(self):
        if self.client is None:
            self.client = ClaudeSDKClient(
                options=ClaudeAgentOptions(
                    permission_mode="default",
                    allowed_tools=ALLOWED_TOOLS,
                    can_use_tool=can_use_tool,
                    cwd=PROJECT_DIR,
                    env=SDK_ENV,
                )
            )
            await self.client.__aenter__()
            self.turn_count = 0

    async def _recycle_if_needed(self):
        if self.turn_count >= MAX_TURNS_PER_SESSION:
            print(f"[session recycled after {self.turn_count} turns — starting fresh]")
            await self.client.__aexit__(None, None, None)
            self.client = None

    async def send(self, instruction: str) -> str:
        can_use_tool.auto_approve_rest = False  # reset trust per instruction
        can_use_tool.saved_patterns = set()  # 'save' is scoped to one instruction, not persistent trust
        await self._recycle_if_needed()
        await self._ensure_client()

        await self.client.query(instruction)
        self.turn_count += 1

        final_text = ""
        async for message in self.client.receive_response():
            # Stream assistant text live as it arrives
            if hasattr(message, "content"):
                for block in getattr(message, "content", []):
                    text = getattr(block, "text", None)
                    if text:
                        print(text, end="", flush=True)
            if hasattr(message, "result"):
                final_text = message.result
        print()
        return final_text

    async def close(self):
        if self.client is not None:
            await self.client.__aexit__(None, None, None)
            self.client = None


# MODE_CLASSIFIER_PROMPT (fallback/debug routing only) — source of truth: eliana_prompts.py
MODE_CLASSIFIER_PROMPT = eliana_prompts.MODE_CLASSIFIER_PROMPT

VALID_MODES = {"CONVERSATIONAL", "THINKING", "TASK"}


def classify_mode(user_input: str, recent_history: deque) -> str:
    """Never raises — falls back to CONVERSATIONAL on any failure or
    unexpected output, since that's the safest default (no machine action)."""
    history_text = ""
    for entry in list(recent_history)[-3:]:
        history_text += f"\nUser: {entry['input']}\nEliana: {entry['response']}\n"

    user_message = f"RECENT INTERACTIONS:\n{history_text or 'None.'}\n\nCURRENT INPUT:\n{user_input}"

    trace.span_start("classifier")
    try:
        raw = eliana_conversational.call_model(MODE_CLASSIFIER_PROMPT, user_message, max_tokens=10)
        mode = raw.strip().upper()
        if mode in VALID_MODES:
            trace.span_end("classifier", result=mode, streamed=False)
            return mode
        trace.span_end("classifier", result=f"unexpected:{raw!r}", streamed=False)
        print(f"[classifier warning: unexpected output {raw!r} — defaulting to CONVERSATIONAL]")
    except Exception as e:
        trace.span_end("classifier", result=f"error:{e}", streamed=False)
        print(f"[classifier warning: {e} — defaulting to CONVERSATIONAL]")
    return "CONVERSATIONAL"


# ─────────────────────────────────────────────────────────────────────────
# LOCAL INTENT ESCALATION DETECTOR
#
# Eliana is CONVERSATIONAL by default. THINKING and TASK are activities she
# steps into from conversation on a clear signal — not gates she must pass
# before she is allowed to speak. This detector is deterministic and local:
# NO model call. It only fires on an obvious imperative/action opener (TASK)
# or an explicit request for deliberate reasoning (THINKING). Anything
# ambiguous stays CONVERSATIONAL — that is the safe default (no machine
# action, no added latency). `classify_mode()` above is kept for
# fallback/debugging but is no longer on the normal conversational path.
# ─────────────────────────────────────────────────────────────────────────

# Optional politeness / vocative lead-in that can precede an imperative verb.
_LEAD_IN = r"(?:(?:hey|ok|okay|yo|hi|so|alright|eliana|please|now|could you|can you|would you|will you|i want you to|i need you to|i'd like you to|let's)\b[\s,]*)*"

# Action verbs that, when they OPEN the utterance (after an optional lead-in),
# signal an executable request.
_TASK_VERBS = r"(open|launch|start|run|play|close|quit|kill|shut\s+down|reopen|relaunch|" \
              r"fire\s+up|boot|" \
              r"create|make|build|write|draft|generate|save|export|" \
              r"delete|remove|rename|move|copy|organi[sz]e|" \
              r"send|email|message|text|call|" \
              r"search|google|look\s+up|find|browse|navigate|go\s+to|pull\s+up|" \
              r"set|change|adjust|increase|decrease|raise|lower|mute|unmute|" \
              r"turn(?=\s+(?:\w+\s+){0,3}(?:up|down|on|off)\b)|turn\s+(?:it\s+)?(?:up|down|on|off)|" \
              r"install|update|upgrade|schedule|remind|add|put|download)"

_TASK_RE = re.compile(rf"^\s*{_LEAD_IN}{_TASK_VERBS}\b", re.IGNORECASE)

# §7: an action request embedded LATER in a spoken sentence, e.g.
# "okay that's not what I meant, but can you open mafia?". High-precision:
# a modal + (optional "you") + an action verb + at least one more word.
_TASK_EMBEDDED_RE = re.compile(
    rf"\b(?:can|could|would|will|would\s+you\s+mind)\s+(?:you\s+)?(?:please\s+)?"
    rf"(?:go\s+(?:ahead\s+)?and\s+|just\s+)?{_TASK_VERBS}\s+\S",
    re.IGNORECASE,
)

# Explicit requests for the deliberate reasoning pipeline. Deliberately
# narrow: a plain "why do you think..." or "do you think..." is ordinary
# conversation, NOT a Thinking request. Must stay deterministic (no LLM).
_THINKING_RE = re.compile(
    r"\b("
    r"think\s+(?:carefully|hard|deeply|rigorously|properly|thoroughly|step[-\s]by[-\s]step)"
    r"|think\s+(?:it\s+|this\s+|that\s+)?through\b"
    r"|think\s+really\s+(?:carefully|hard|deeply)"
    r"|really\s+think\s+(?:about|through)"
    r"|reason\s+(?:carefully|rigorously|deeply|thoroughly|through|it\s+out|about\s+this)"
    r"|work\s+(?:this|it)\s+(?:out|through)\s+(?:carefully|properly|rigorously|step[-\s]by[-\s]step)"
    r"|take\s+your\s+time\s+(?:and|to)\s+(?:think|reason)"
    r"|deliberate\s+(?:on|about|over)"
    r"|do\s+(?:a|some)\s+deep\s+(?:dive|analysis|reasoning)"
    r"|deep\s+dive\s+(?:on|into|about)"
    r"|use\s+deep\s+reasoning"
    r"|deep\s+reasoning\s+(?:on|about|for|here)"
    # explicit "thinking mode" regime request
    r"|(?:use|using|switch(?:ing)?\s+to|go(?:ing)?\s+(?:in)?to|enter|activate|turn\s+on)\s+thinking\s+mode"
    r"|thinking\s+mode\s+(?:please|instead|for\s+this|on\s+this|here)"
    r"|walk\s+(?:me\s+)?through\s+.*\s+step[-\s]by[-\s]step"
    r")\b",
    re.IGNORECASE,
)

# Subject extraction for an explicit THINKING request: everything after an
# "about / on / of / over / regarding" pivot that follows a reasoning trigger.
# A trivial referent ("this", "that", "it", ...) is treated as "no subject" so
# the active/recent unresolved objective is recovered instead.
_THINKING_TRIGGER = (
    r"think(?:ing)?|reason(?:ing)?|deliberat\w*|analy[sz]e|analysis|"
    r"deep\s+(?:dive|analysis|reasoning)|deep\s+reasoning|thinking\s+mode"
)
# subject after an "about/on/of/over/regarding" pivot following a reasoning trigger
_THINKING_SUBJECT_RE = re.compile(
    rf"\b(?:{_THINKING_TRIGGER})\b[\w\s'’-]*?\b(?:about|on|of|over|regarding)\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
# subject as the direct object of an analysis verb ("... and analyze X", "figure out X")
_THINKING_SUBJECT_VERB_RE = re.compile(
    r"\b(?:analy[sz]e|examine|evaluate|assess|figure\s+out|work\s+out|break\s+down|"
    r"look\s+(?:closely\s+)?at)\s+(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_TRIVIAL_SUBJECT_RE = re.compile(
    r"^\s*(?:this|that|it|this\s+one|that\s+one|the\s+(?:thing|question|problem|topic|matter)"
    r"|everything|all\s+of\s+(?:this|it|that)|the\s+above|my\s+question)\s*[.?!]*\s*$",
    re.IGNORECASE,
)
_BARE_ACK_RE = re.compile(
    r"^\s*(?:yeah|yes|no|nope|ok|okay|kk|k|sure|right|got\s+it|thanks?|ty|cool|nice|"
    r"mhm|uh\s*huh|yep|yup)\s*[.!]*\s*$",
    re.IGNORECASE,
)


def is_thinking_escalation(text: str) -> bool:
    """Deterministic: does this utterance explicitly ask for the deliberate
    reasoning pipeline (incl. 'use thinking mode')? Same matcher the intent
    detector uses — one source of truth, no LLM."""
    return bool(_THINKING_RE.search((text or "").strip()))


def thinking_request_subject(text: str) -> "str | None":
    """The subject an explicit THINKING request carries in its own words, e.g.
    'think deeply about whether X' -> 'whether X'. Returns None when the request
    is a bare regime switch ('use thinking mode', 'think this through') or only
    references a pronoun — the caller then recovers the unresolved objective."""
    t = text or ""
    m = _THINKING_SUBJECT_RE.search(t) or _THINKING_SUBJECT_VERB_RE.search(t)
    if not m:
        return None
    subj = m.group(1).strip().strip(" .?!,:;")
    if not subj or _TRIVIAL_SUBJECT_RE.match(subj) or len(subj.split()) < 2:
        return None
    return subj


# "do you think ... through", "why does he think it through" — a question ABOUT
# thinking, not a request TO think. Stays conversational even if _THINKING_RE hits
# on a "think ... through" fragment — UNLESS it is an explicit regime request.
_THINKING_QUESTION_RE = re.compile(
    r"\b(?:do|does|did|don'?t|doesn'?t|would|wouldn'?t|why\s+do|why\s+does|"
    r"how\s+do|how\s+does|when\s+do)\s+(?:you|he|she|they|we|i)\s+"
    r"(?:ever\s+|really\s+|even\s+)?think\b",
    re.IGNORECASE)
_THINKING_MODE_PHRASE_RE = re.compile(
    r"\b(?:thinking\s+mode|deep\s+reasoning|deep\s+analysis|deep\s+dive|deliberate|"
    r"(?:think|reason)\s+(?:carefully|hard|deeply|rigorously|properly|thoroughly))",
    re.IGNORECASE)


def detect_intent_escalation(text: str) -> Optional[str]:
    """Returns "TASK", "THINKING", or None (stay conversational). Pure local
    logic — never makes a network call. NO conversational classifier LLM."""
    t = (text or "").strip()
    if not t:
        return None
    if _THINKING_RE.search(t) and not (
            _THINKING_QUESTION_RE.search(t) and not _THINKING_MODE_PHRASE_RE.search(t)):
        return "THINKING"
    if _TASK_RE.search(t) or _TASK_EMBEDDED_RE.search(t):
        return "TASK"
    return None


# ─────────────────────────────────────────────────────────────────────────
# §8 — DETERMINISTIC ACTION REGISTRY
#
# Known, verified machine actions run through a direct local executor — NO
# Claude Agent reasoning, NO Task-cognition LLM call. Anything not in the
# registry (open-ended / needs procedure) still falls through to Claude.
# Small and extensible: add an entry, not a conditional.
# ─────────────────────────────────────────────────────────────────────────
ACTION_REGISTRY = {
    "mafia": {
        "aliases": ["mafia definitive edition", "mafia: definitive edition",
                    "mafia de", "mafia"],
        "kind": "steam_game",
        "display_name": "Mafia: Definitive Edition",
        "app_id": "1030840",                       # verified — do not change
        "launch_uri": "steam://run/1030840",       # verified — do not change
        "process_names": ["mafiadefinitiveedition"],
    },
}

_ACTION_VERB_RE = re.compile(
    r"\b(open|launch|start|run|play|fire\s+up|boot|pull\s+up|bring\s+up)\b", re.I)
# past-tense / hypothetical / "question about" phrasings that must NOT fire
_ACTION_NEGATIVE_RE = re.compile(
    r"\b(opened|launched|started|ran|played|"
    r"can you believe|what happens when|why does|why do you|remember when|"
    r"used to|how do (?:you|i)|what does it (?:mean|do)|is it true that)\b", re.I)


def resolve_registered_action(text: str) -> Optional[dict]:
    """Deterministic: returns a registry entry or None. Needs an action verb
    + a registered name, and rejects past-tense / hypothetical / asking-about
    phrasings ("I opened Mafia yesterday", "can you believe I opened Mafia?",
    "what happens when you open Mafia?")."""
    t = (text or "").lower()
    if not _ACTION_VERB_RE.search(t) or _ACTION_NEGATIVE_RE.search(t):
        return None
    for entry in ACTION_REGISTRY.values():
        if any(re.search(rf"\b{re.escape(a)}\b", t) for a in entry["aliases"]):
            return entry
    return None


def _is_process_running(process_names) -> bool:
    """Cheap best-effort 'already running?' check (Windows tasklist)."""
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=4,
        ).stdout.lower()
    except Exception:
        return False
    return any(f"{n.lower()}.exe" in out or n.lower() in out for n in process_names)


def _launch_uri(uri: str):
    """Hand a URI (steam://, https://, ...) to the Windows shell. Returns
    (ok, error_string)."""
    try:
        os.startfile(uri)  # ShellExecute — same mechanism as `start <uri>`
        return True, ""
    except Exception as e:
        return False, str(e)


# ── Immediate acknowledgments for escalated turns ────────────────────────
# §9: a task has distinct phases — ACK (instant, no LLM) -> EXECUTE ->
# COMPLETE (reflects the ACTUAL result). Ack never promises a future tense
# that execution has already fulfilled by the time it's spoken.
_TASK_ACKS = [
    "Yeah, one sec.",
    "On it.",
    "Sure, give me a moment.",
    "Got it, hang on.",
    "Okay, one sec.",
    "Yep, one moment.",
]
_THINKING_ACKS = [
    "Hmm, let me actually think about this.",
    "Give me a second with this one.",
    "Okay, let me sit with that for a moment.",
    "One sec, thinking it through properly.",
    "Right, let me work through this.",
]
_LAUNCH_DONE = [
    "It's launching now.",
    "It's opening.",
    "Steam's bringing it up.",
    "There it goes.",
]
_TASK_DONE_GENERIC = ["Okay, that's done.", "Done.", "Alright, handled."]


def acknowledgment(kind: str) -> str:
    return random.choice(_TASK_ACKS if kind == "TASK" else _THINKING_ACKS)


def _phrase_completion(exec_result: str) -> str:
    """Turn a raw executor result into a short natural completion line. No
    LLM — template + light success/failure detection."""
    r = (exec_result or "").strip()
    low = r.lower()
    if any(w in low for w in ("error", "failed", "could not", "couldn't", "unable to", "denied")):
        first = r.split("\n", 1)[0][:180]
        return f"That didn't go through — {first}"
    if not r:
        return random.choice(_TASK_DONE_GENERIC)
    # keep it to one natural sentence
    first = r.split("\n", 1)[0].strip()
    if len(first) <= 160 and first:
        return first if first[-1] in ".!?" else first + "."
    return random.choice(_TASK_DONE_GENERIC)


# ─────────────────────────────────────────────────────────────────────────
# §1 + §2 — REQUEST-LOCAL SEMANTIC TURN + Hume partial/revised handling
#
# Hume EVI can end a user turn early (premature endpointing on a pause or a
# trailing "but"/"and") and then, when the user keeps talking, send a SECOND
# CLM request with the fuller transcript. The first request must NOT become
# an independent persistent turn (no history, no memory, no evaluation).
# ─────────────────────────────────────────────────────────────────────────
_SUPERSEDE_WINDOW = float(os.getenv("ELIANA_SUPERSEDE_WINDOW", "9"))
# a byte-identical utterance within this window of a COMPLETED turn is a
# duplicate delivery, not the user re-saying it.
_DUP_DELIVERY_WINDOW = float(os.getenv("ELIANA_DUP_DELIVERY_WINDOW", "2.0"))
_TAIL_FILLER_RE = eliana_history._TAIL_FILLER_RE

# ─────────────────────────────────────────────────────────────────────────
# TURN-TAKING / EXPLICIT-USER-OVERRIDE INTERRUPTION POLICY (2026-08-30)
#
# Eliana does NOT yield the floor merely because the user starts talking over
# her. Three distinct events are told apart at CLM-request arrival:
#
#   TRANSCRIPT_REVISION  same utterance getting more complete (Hume premature
#                        endpointing). Handled by _is_revision/_supersede as
#                        before — the partial never becomes its own turn.
#   ORDINARY_OVERLAP     the user speaks while Eliana is mid-answer, no force
#                        phrase. Eliana keeps the floor: a short in-character
#                        pushback, then she RESUMES the ORIGINAL response from
#                        where it was cut (never regenerated). The overlap
#                        request creates no turn of its own — history, memory
#                        and the evaluator are untouched.
#   FORCE_INTERRUPT      the transcript contains "Eliana stop" (case-insensitive,
#                        punctuation-tolerant, may be embedded mid-sentence).
#                        Absolute override: the active answer is abandoned (its
#                        unspoken remainder is NOT persisted as delivered) and
#                        the remainder of the user's utterance becomes the new
#                        authoritative turn.
#
# Hume's own server-side VAD still stops TTS + aborts the in-flight CLM SSE
# when the user talks past `interruption.min_interruption_ms` (config-level,
# max 2000 ms — we can't disable it). So by the time we see a barge-in CLM
# request, Hume has ALREADY stopped audio; our job is to decide whether to
# resume the original text (overlap) or drop it (force), and Hume re-synthes-
# izes whatever we stream back. The provider stream itself is preserved by a
# background "pump" that fills turn.response_buffer to completion regardless
# of whether the original SSE consumer is still attached.
# ─────────────────────────────────────────────────────────────────────────
_OVERLAP_WINDOW = float(os.getenv("ELIANA_OVERLAP_WINDOW", "15"))

# "Eliana stop" — the explicit force-override phrase. Case-insensitive; only
# punctuation / whitespace may sit between the two words (so "Eliana, can you
# stop the music" does NOT match — that's an ordinary request). Matches even
# when embedded in a longer sentence. Only the COMPLETE word "stop" triggers,
# so a still-arriving partial ("Eliana", "Eliana sto") never fires early.
_FORCE_INTERRUPT_RE = re.compile(
    r"\beliana\b[\s,.\-–—:;!?]*\bstop\b[\s,.\-–—:;!?]*", re.IGNORECASE)
_FORCE_REMAINDER_LEADIN_RE = re.compile(
    r"^(?:because|and|but|so|then|,|for)\s+", re.IGNORECASE)


def split_force_interrupt(text: str) -> tuple[bool, str]:
    """(matched, remainder). `remainder` is everything after "Eliana stop",
    with a single dangling lead-in conjunction trimmed so it reads as its own
    turn. Deterministic — no LLM."""
    if not text:
        return False, ""
    m = _FORCE_INTERRUPT_RE.search(text)
    if not m:
        return False, ""
    remainder = text[m.end():].strip()
    remainder = _FORCE_REMAINDER_LEADIN_RE.sub("", remainder).strip()
    return True, remainder


# Short, playful, personality-consistent floor-retention lines. NOT a single
# hardcoded sentence — rotated so overlap after overlap doesn't sound canned.
_OVERLAP_PUSHBACKS = [
    "Hey, let me finish my thought — rude. If it's actually important, say 'Eliana stop'.",
    "Oi, let me finish.",
    "Rude. Let me finish the thought.",
    "Hang on, I'm still talking.",
    "Let me get through this — if it's urgent, 'Eliana stop' and I'm all yours.",
    "You can bully the floor away from me with 'Eliana stop' if it matters. Otherwise let me finish.",
    "One sec, still talking.",
]
_overlap_pushback_last = {"i": -1}


def _overlap_pushback() -> str:
    choices = [i for i in range(len(_OVERLAP_PUSHBACKS)) if i != _overlap_pushback_last["i"]]
    i = random.choice(choices)
    _overlap_pushback_last["i"] = i
    return _OVERLAP_PUSHBACKS[i]


def _sentence_boundary_before(text: str, pos: int) -> int:
    """Largest index <= pos that starts a fresh sentence, so a resumed
    response doesn't restart mid-word. 0 if none found."""
    if pos <= 0 or pos > len(text):
        pos = len(text)
    cut = max((text.rfind(s, 0, pos) for s in (". ", "! ", "? ", ".\n", "!\n", "?\n", "\n")),
              default=-1)
    return cut + 1 if cut > 0 else 0


# Text normalisation + revision detection live in eliana_history (single
# source of truth — the canonical layer and this TurnContext-level machinery
# must agree). Re-exported so existing call sites / tests keep working.
_normalize_turn_text = eliana_history.normalize_turn_text
_is_revision = eliana_history.is_revision


class TurnContext:
    """Everything REQUEST-LOCAL for one semantic turn. Concurrent CLM
    requests get separate instances; nothing they mutate is shared, so
    request A can never overwrite request B's trace / route / response."""

    __slots__ = ("request_id", "raw_text", "norm_text", "prosody", "is_bootstrap",
                 "route", "t_arrived", "status", "response", "trace", "task",
                 "pending_eval", "turn_version", "source",
                 # turn-taking / resume (2026-08-30)
                 "response_buffer", "delivered_chars", "stream_done", "stream_error",
                 "pump", "interrupted", "t_interrupted", "revised_prev",
                 "history_snapshot", "ctx", "committed", "t_committed",
                 # explicit THINKING-mode escalation (mid-response regime switch)
                 "escalation_objective",
                 # canonical-history turn ids this request produced (provenance)
                 "canonical_user_id", "canonical_assistant_id",
                 # Eden mode: freeform in-character conversation, Grok-backed.
                 # Set from state.eden in _dispatch_user_turn; drives preset +
                 # system-prompt framing + the EDEN canonical mode tag.
                 "eden",
                 # Eden beat (item 4): True when this turn is the objective's
                 # last one (budget spent, still open) -> _commit_conversational
                 # exits Eden after it commits.
                 "eden_beat_failing")

    def __init__(self, text, *, request_id=None, prosody=None,
                 is_bootstrap=False, source="voice"):
        self.raw_text = (text or "").strip()
        self.norm_text = _normalize_turn_text(self.raw_text)
        self.request_id = request_id or ("t-" + uuid.uuid4().hex[:8])
        self.prosody = prosody or {}
        self.is_bootstrap = bool(is_bootstrap)
        self.source = source
        self.route = None
        self.t_arrived = _time.monotonic()
        # in_flight|committed|superseded|cancelled|error|force_interrupted|overlap_ack
        self.status = "in_flight"
        self.response = ""
        self.trace = None
        self.task = None            # asyncio.Task running this turn (cancel target)
        self.pending_eval = None    # this turn's off-path evaluator Task
        self.turn_version = -1
        # ── turn-taking / interruption-resume state ──
        self.response_buffer = []   # every generated delta, filled to completion
                                    # by the background pump even if the SSE detaches
        self.delivered_chars = 0    # chars actually forwarded to Hume by the live SSE
        self.stream_done = False
        self.stream_error = None
        self.pump = None            # asyncio.Task owning the provider stream
        self.interrupted = False    # Hume told us the user talked over this turn
        self.t_interrupted = None
        self.revised_prev = None    # TurnContext this one superseded as a revision
        self.history_snapshot = None
        self.ctx = None
        self.committed = False
        self.t_committed = None
        # set when an explicit "use thinking mode" barge-in abandons an active
        # conversational turn: the FALLBACK objective THINKING runs on only when
        # canonical history is unavailable/corrupted.
        self.escalation_objective = None
        self.canonical_user_id = None
        self.canonical_assistant_id = None
        self.eden = False
        self.eden_beat_failing = False


def register_incoming_turn(state: "ElianaState", turn: TurnContext) -> TurnContext:
    """Called at request arrival, BEFORE dispatch. If `turn` revises a recent
    still-live turn, mark the old one superseded (it will not commit) and, if
    it already committed, undo its history/eval. Returns `turn`."""
    for prev in reversed(state.turn_ledger):
        if prev is turn or prev.status in ("superseded", "cancelled", "overlap_ack",
                                           "force_interrupted"):
            continue
        recent = (turn.t_arrived - prev.t_arrived) <= _SUPERSEDE_WINDOW
        if (prev.status == "in_flight" or recent) and _is_revision(prev.norm_text, turn.norm_text):
            # A byte-identical utterance arriving within ~2s of a turn we are
            # already handling / have just answered is a duplicate DELIVERY
            # (Hume / network re-sent the SAME request), not the user repeating
            # themselves. Let `prev` run/finish; emit NOTHING for this one — no
            # generation, no second canonical turn.
            if (turn.norm_text and turn.norm_text == prev.norm_text
                    and prev.status in ("in_flight", "committed", "completed")
                    and (turn.t_arrived - prev.t_arrived) < _DUP_DELIVERY_WINDOW):
                turn.status = "superseded"
                turn.revised_prev = prev
                _safe_mark(turn.trace, "turn.duplicate_delivery", of=prev.request_id)
                print(f"[turn] {turn.request_id} is a duplicate delivery of "
                      f"{prev.request_id} — emitting nothing", flush=True)
            else:
                _supersede(state, prev, turn)
                turn.revised_prev = prev
        break  # only the single most-recent live turn is a candidate
    state.turn_ledger.append(turn)
    return turn


def _prev_live_turn(state: "ElianaState", exclude: "TurnContext | None" = None) -> "TurnContext | None":
    """Most recent turn that is still live or freshly finished — the candidate
    an incoming barge-in would interrupt or resume."""
    for t in reversed(state.turn_ledger):
        if t is exclude:
            continue
        # A turn flagged `interrupted` stays a valid barge-in target even if
        # the SSE-disconnect race left its status at "cancelled"/"completed"
        # (the pump may still be filling it, or it just committed).
        if (t.status in ("superseded", "cancelled", "overlap_ack",
                         "force_interrupted", "error")
                and not t.interrupted):
            continue
        return t
    return None


def _is_interruptible(prev: "TurnContext", turn: "TurnContext") -> bool:
    """Is `prev` a conversational answer that `turn` (a barge-in) can resume?

    Requires a real Hume `user_interruption` on `prev` (prev.interrupted) — two
    genuinely concurrent-but-independent CLM requests (which Hume also sends)
    must NOT be mistaken for the user talking over Eliana."""
    if prev.is_bootstrap or prev.route != "CONVERSATIONAL":
        return False
    if not (prev.interrupted or prev.status == "interrupted"):
        return False
    if (turn.t_arrived - prev.t_arrived) > _OVERLAP_WINDOW:
        return False
    generated = sum(len(x) for x in prev.response_buffer)
    has_remainder = generated > prev.delivered_chars or not prev.stream_done
    return has_remainder


def _safe_mark(_tr, _event: str, **meta) -> None:
    """Best-effort trace mark. Diagnostics are NOT allowed to terminate a live
    voice session: a metadata key that collides with TurnTrace.mark's own
    positional parameter (the original AEC-verdict `label` crash) — or any other
    trace failure — is caught, every meta key is re-namespaced and retried once,
    and a final failure is logged and swallowed. Never raises. (The signature
    uses `_event`, not `label`, so a literal `label=` in `meta` reaches the
    retry path rather than colliding here.)"""
    if _tr is None:
        return
    try:
        _tr.mark(_event, **meta)
        return
    except TypeError:
        try:
            _tr.mark(_event, **{f"m_{k}": v for k, v in meta.items()})
            return
        except Exception as e:
            _log_trace_failure(_event, e)
    except Exception as e:
        _log_trace_failure(_event, e)


def _log_trace_failure(event: str, exc: BaseException) -> None:
    try:
        print(f"[trace warning: mark({event!r}) failed, continuing: "
              f"{type(exc).__name__}: {exc}]", flush=True)
    except Exception:
        pass


def classify_turn_relationship(state: "ElianaState", turn: "TurnContext") -> str:
    """'force_interrupt' | 'thinking_escalation' | 'overlap' | 'normal'.

    Preserves four distinct events. Order matters:
      1. FORCE_INTERRUPT   — "Eliana stop" (absolute override)
      2. TRANSCRIPT_REVISION — same utterance getting fuller (turn.revised_prev
         is already set by register_incoming_turn); maps to 'normal' here so it
         is never re-classified / duplicated as a THINKING escalation.
      3. THINKING_ESCALATION — an explicit "use thinking mode" / "reason deeply
         about this" spoken WHILE a conversational answer is still in flight:
         abandon that answer (no ordinary-overlap pushback/resume) and reroute
         the unresolved objective to THINKING.
      4. ORDINARY_OVERLAP  — the user talks over a live answer with no force /
         regime phrase: Eliana keeps the floor and resumes.
    Deterministic — no LLM."""
    matched, _ = split_force_interrupt(turn.raw_text)
    if matched:
        return "force_interrupt"
    if turn.revised_prev is not None:
        return "normal"
    if is_thinking_escalation(turn.raw_text):
        prev = _prev_live_turn(state, exclude=turn)
        if (prev is not None and prev.route == "CONVERSATIONAL"
                and not prev.is_bootstrap and not prev.committed
                and prev.status in ("in_flight", "interrupted")
                and (turn.t_arrived - prev.t_arrived) <= _OVERLAP_WINDOW):
            return "thinking_escalation"
        return "normal"   # a fresh THINKING turn — normal dispatch routes it
    prev = _prev_live_turn(state, exclude=turn)
    if prev is not None and _is_interruptible(prev, turn):
        return "overlap"
    return "normal"


def _recent_unresolved_objective(state: "ElianaState",
                                 exclude_turn: "TurnContext | None" = None) -> "str | None":
    """FALLBACK ONLY (canonical history unavailable / corrupted): the last
    substantive user turn to hand THINKING when an explicit escalation carries
    no subject of its own. Canonical history + eliana_context.resolve_thinking_
    objective are the primary mechanism. Deterministic — no LLM."""
    try:
        t = state.history.last_substantive_user()
        if t is not None:
            return t.text
    except Exception:
        pass
    ex = exclude_turn.raw_text if exclude_turn is not None else None
    for tc in reversed(state.turn_ledger):
        if tc is exclude_turn:
            continue
        txt = (tc.raw_text or "").strip()
        if txt and txt != ex and eliana_history.is_substantive(txt):
            return txt
    return None


def _delivered_fragment(turn: "TurnContext") -> str:
    """The assistant content actually delivered to Hume so far, backed up to
    the last sentence boundary — 'as far as the current Hume integration can
    reliably determine'. Never includes the unspoken remainder."""
    buf = "".join(turn.response_buffer)
    n = min(turn.delivered_chars, len(buf))
    cut = _sentence_boundary_before(buf, n)
    frag = buf[:cut].strip() if cut > 0 else buf[:n].strip()
    return frag


def apply_thinking_escalation(state: "ElianaState",
                              turn: "TurnContext") -> "TurnContext | None":
    """THINKING_ESCALATION: an explicit 'use thinking mode' spoken while a
    conversational answer is streaming. Abandon that answer WITHOUT the
    ordinary-overlap pushback/resume — the user asked for a different cognitive
    regime, not a repeat. The abandoned turn is SUPERSEDED (its assistant text
    is never committed to canonical history — see canonical-turn lifecycle);
    the user turn it was answering stays in canonical history, so THINKING
    resolves the referent from the dialogue. Distinct from FORCE_INTERRUPT
    ('Eliana stop') and ORDINARY_OVERLAP."""
    prev = _prev_live_turn(state, exclude=turn)
    if prev is None or prev.committed:
        return None
    # fallback objective only — used if canonical history turns out empty
    try:
        lsu = state.history.last_substantive_user()
        turn.escalation_objective = lsu.text if lsu is not None else prev.raw_text
    except Exception:
        turn.escalation_objective = prev.raw_text
    prev.status = "superseded"   # reuses the pump's no-commit guard
    _safe_mark(prev.trace, "thinking_escalation.abandoned_active_turn", by=turn.request_id)
    if prev.pump is not None and not prev.pump.done():
        prev.pump.cancel()
    if prev.pending_eval is not None and not prev.pending_eval.done():
        prev.pending_eval.cancel()
    if state.active_turn is prev:
        state.active_turn = None
    return prev


def _aec_echo_verdict() -> "dict | None":
    """Acoustic-only self-echo read from eliana_aec, for the SECONDARY guard
    below. Returns None if the AEC path isn't running. Never raises."""
    try:
        import eliana_aec
        return eliana_aec.echo_likelihood()
    except Exception:
        return None


def note_hume_interruption(state: "ElianaState") -> "TurnContext | None":
    """Called from the EVI websocket loop on a `user_interruption` message —
    the user talked over Eliana. Flags the active turn so the follow-up CLM
    request is recognised as ORDINARY_OVERLAP even if its SSE has already been
    torn down by Hume.

    SECONDARY self-echo guard (acoustic echo cancellation is the PRIMARY
    mechanism — see `eliana_aec`): if the AEC path is running and its purely
    acoustic read of the last ~450 ms says this was almost certainly Eliana's
    own speaker echo (reference was active, the APM's own VAD heard no
    near-field voice AFTER cancellation, and the AEC had to remove most of the
    mic energy), the interruption is dropped and Eliana keeps the floor. This
    NEVER consults the transcript and NEVER suppresses genuine speech — the
    decision is energy + VAD only. When AEC is off/unavailable the verdict is
    None and the normal flow proceeds unchanged."""
    prev = state.active_turn or _prev_live_turn(state)
    verdict = _aec_echo_verdict()
    if verdict is not None:
        print(f"[AEC] user_interruption  ref_active={verdict.get('ref_active')} "
              f"apm_voice={verdict.get('apm_voice')} echo_score={verdict.get('echo_score')} "
              f"removed_db={verdict.get('removed_db')} -> {verdict.get('label')}",
              flush=True)
        # The AEC verdict dict contains its OWN `label` key, which collides with
        # TurnTrace.mark()'s positional `label` param — namespace every verdict
        # key (aec_*) and route through _safe_mark so a trace failure here can
        # never terminate the live voice session.
        if prev is not None:
            _safe_mark(prev.trace, "aec.interruption_class",
                       **{f"aec_{k}": verdict[k] for k in
                          ("label", "echo_score", "ref_active", "apm_voice",
                           "removed_db", "voice_frac", "resid_rms") if k in verdict})
        try:
            import eliana_aec
            drop_at = eliana_aec.ECHO_DROP_THRESHOLD
        except Exception:
            drop_at = 0.85
        if (verdict.get("label") == "LIKELY_ECHO"
                and not verdict.get("apm_voice")
                and float(verdict.get("echo_score", 0.0)) >= drop_at):
            print("[AEC] dropping suspected self-echo interruption (reference active, "
                  "no near-field voice post-AEC) - Eliana keeps the floor", flush=True)
            if prev is not None:
                _safe_mark(prev.trace, "aec.interruption_dropped_as_echo")
            return prev  # do NOT flag prev.interrupted

    if prev is not None:
        prev.interrupted = True
        prev.t_interrupted = _time.monotonic()
        if prev.status in ("in_flight", "cancelled", "completed"):
            prev.status = "interrupted"
        _safe_mark(prev.trace, "hume.user_interruption")
    print("[OVERLAP] Hume user_interruption signal"
          + (f" (active turn {prev.request_id})" if prev is not None else " (no active turn)"),
          flush=True)
    return prev


def apply_force_interrupt(state: "ElianaState", turn: "TurnContext") -> "TurnContext | None":
    """FORCE_INTERRUPT: abandon the active answer. The unspoken remainder is
    NEVER persisted. What WAS delivered to Hume (backed to the last sentence
    boundary) is committed to canonical history as an INTERRUPTED assistant
    turn — the autobiographical truth: the user asked, Eliana started, the user
    cut her off. `prev.committed` stays False (this was not a natural
    completion)."""
    prev = _prev_live_turn(state, exclude=turn)
    if prev is None:
        return None
    prev.status = "force_interrupted"
    _safe_mark(prev.trace, "force_interrupt.abandoned_active_turn", by=turn.request_id)
    if prev.pump is not None and not prev.pump.done():
        prev.pump.cancel()
    if prev.pending_eval is not None and not prev.pending_eval.done():
        prev.pending_eval.cancel()
    if not prev.committed and (prev.route or "CONVERSATIONAL") in ("CONVERSATIONAL", "EDEN"):
        frag = _delivered_fragment(prev)
        if frag:
            try:
                a = state.history.commit_assistant(
                    frag, mode=prev.route or "CONVERSATIONAL",
                    request_ids=[prev.request_id], status="interrupted",
                    delivered_text=frag)
                prev.canonical_assistant_id = a.id
            except Exception as e:
                print(f"[HISTORY] force-interrupt commit failed (non-fatal): {e}", flush=True)
    if state.active_turn is prev:
        state.active_turn = None
    return prev


def _supersede(state: "ElianaState", prev: TurnContext, new: TurnContext) -> None:
    print(f"[turn] {new.request_id} supersedes partial turn {prev.request_id}: "
          f"{prev.raw_text!r} -> {new.raw_text!r}")
    prev.status = "superseded"
    # a revised explicit-THINKING escalation inherits the objective the first
    # one abandoned, so the fuller phrasing still reruns the SAME question.
    if getattr(prev, "escalation_objective", None) and not new.escalation_objective:
        new.escalation_objective = prev.escalation_objective
    _safe_mark(prev.trace, "turn.superseded", by=new.request_id)
    # cooperative stop — NOT task.cancel(); the old _run_* checks status per
    # delta and returns cleanly so its SSE still ends with [DONE]. A superseded
    # turn's assistant text is never committed (canonical commit is guarded on
    # status). The user turn it revised is folded in commit_user().
    if prev.pending_eval is not None and not prev.pending_eval.done():
        prev.pending_eval.cancel()
    if getattr(prev, "pump", None) is not None and not prev.pump.done():
        prev.pump.cancel()
    # If `prev` ALREADY committed its canonical user+assistant pair before this
    # revision landed (Hume's first endpoint was short -> fast Terra -> commit,
    # then Hume sent the fuller transcript a beat later), the cooperative stop
    # above is too late. Retract those turns so ONE spoken utterance leaves
    # exactly ONE canonical pair — the fuller `new` turn's own.
    #
    # Guard tightly: retract ONLY when this really is a premature-endpoint
    # fragment growing into the full utterance — `new` is a genuinely FULLER
    # version of `prev` (longer by a real margin) and `prev` was not itself a
    # completed barge-in exchange. A bare retry / an exact-text repeat / the
    # user simply saying the same thing again is a NEW turn, not a retract.
    fuller = (len((new.norm_text or "")) > len((prev.norm_text or "")) + 3)
    committed_ids = [i for i in (getattr(prev, "canonical_user_id", None),
                                 getattr(prev, "canonical_assistant_id", None)) if i]
    if committed_ids and fuller and not getattr(prev, "interrupted", False):
        try:
            state.history.retract(committed_ids)
        except Exception as e:
            print(f"[HISTORY] retract of superseded turn failed (non-fatal): {e}", flush=True)
        prev.canonical_user_id = None
        prev.canonical_assistant_id = None


# ── sync generator -> async iterator bridge ──────────────────────────────
async def _aiter_sync_gen(make_gen):
    """Drive a blocking sync generator (e.g. an SSE stream from the provider)
    on a worker thread and yield its items into the async world as they
    arrive. Upstream exceptions are re-raised on the async side."""
    q: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    _SENTINEL = object()

    def worker():
        try:
            for item in make_gen():
                loop.call_soon_threadsafe(q.put_nowait, item)
        except BaseException as e:  # surface provider errors to the consumer
            loop.call_soon_threadsafe(q.put_nowait, e)
        finally:
            loop.call_soon_threadsafe(q.put_nowait, _SENTINEL)

    threading.Thread(target=worker, name="eliana-stream", daemon=True).start()
    while True:
        item = await q.get()
        if item is _SENTINEL:
            return
        if isinstance(item, BaseException):
            raise item
        yield item


# ── off-path thread isolation (CHECKPOINT 2B.6) ────────────────────────────
# Off-path work — finalize_turn (the evaluator LLM call blocks ~20-35 s),
# consolidation, persistence embeddings, memory writes — runs on its OWN
# bounded pool, NEVER the default asyncio loop executor. 2B.6 root-caused the
# multi-second "PRE-GEN unaccounted" latency to default-threadpool starvation:
# finalize_turn holds a default-executor worker for the whole evaluator HTTP
# call, and after a few rapid turns the next turn's CRITICAL-PATH
# asyncio.to_thread(_make_context / build_streaming_generation / stream_model)
# sat in the run-queue behind those blocked workers. Isolating off-path work
# keeps critical-path to_thread on workers a slow evaluator can never occupy.
_OFFPATH_EXECUTOR = _futures.ThreadPoolExecutor(
    max_workers=int(os.getenv("ELIANA_OFFPATH_WORKERS", "4")),
    thread_name_prefix="eliana-offpath",
)

# CHECKPOINT 2B.7 — the critical path (context build + prompt assembly) gets its
# OWN dedicated pool too. `asyncio.to_thread` uses the loop's DEFAULT executor,
# which is also used by Starlette/uvicorn for sync route handlers, file ops, and
# anything else in-process that calls run_in_executor(None, ...). On an
# ElevenLabs session the browser fires many concurrent /api/voice/tts + phase
# POSTs; any sync work they trigger on the default pool then queues the next
# turn's context/prompt to_thread behind it. A dedicated critical pool that
# NOTHING else touches removes that coupling.
_CRIT_EXECUTOR = _futures.ThreadPoolExecutor(
    max_workers=int(os.getenv("ELIANA_CRIT_WORKERS", "4")),
    thread_name_prefix="eliana-crit",
)


async def _offpath_to_thread(fn, *args):
    """asyncio.to_thread equivalent, pinned to the dedicated off-path pool so
    it can never steal a critical-path worker. A coroutine (not a bare Future)
    so _spawn_bg / create_task accept it exactly like asyncio.to_thread(...)."""
    return await asyncio.get_running_loop().run_in_executor(_OFFPATH_EXECUTOR, fn, *args)


async def _crit_to_thread(fn, *args):
    """asyncio.to_thread for critical-path retrieval/prompt work — dedicated
    pool, isolated from the loop default executor and from off-path work."""
    return await asyncio.get_running_loop().run_in_executor(_CRIT_EXECUTOR, fn, *args)


def _pool_stats(ex: "_futures.ThreadPoolExecutor") -> dict:
    """Best-effort snapshot of a ThreadPoolExecutor's saturation (CPython
    internals; guarded)."""
    try:
        qsize = ex._work_queue.qsize()
    except Exception:
        qsize = -1
    try:
        threads = len(ex._threads)
    except Exception:
        threads = -1
    return {"queued": qsize, "threads": threads, "max": getattr(ex, "_max_workers", -1)}


# ── event-loop lag monitor + block profiler (2B.7 / 2B.8) ─────────────────
# A cheap heartbeat: schedule a callback every 40 ms and measure how late it
# actually fires. `lag_ms` is the worst overrun since the last read — a direct
# readout of "the event loop was blocked" (sync CPU work on the loop, a
# call_soon storm, GC). Started lazily on the first turn.
#
# 2B.8: the heartbeat alone told us THAT the loop stalled, not WHY. A separate
# WATCHDOG THREAD now samples the loop thread's actual Python stack
# (`sys._current_frames()` — needs no cooperation from the stalled thread) the
# moment the heartbeat goes stale past `ELIANA_LOOP_BLOCK_MS` (default 250 ms,
# matching the task's acceptance bar), and prints it as `[LOOP BLOCK]` — the
# exact blocking code region, not a guess. Cheap when nothing is blocked (a
# thread sleeping in a loop); the only "expensive" part (formatting a stack
# trace) only runs during an actual stall.
_LOOP_LAG = {"max": 0.0, "last": 0.0, "task": None,
             "last_tick": 0.0, "loop_thread_id": None,
             "watchdog": None, "reported_this_stall": False}
_LOOP_BLOCK_MS = float(os.getenv("ELIANA_LOOP_BLOCK_MS", "250"))


async def _loop_lag_monitor():
    import time as _t
    _LOOP_LAG["loop_thread_id"] = threading.get_ident()
    period = 0.04
    while True:
        t0 = _t.monotonic()
        await asyncio.sleep(period)
        now = _t.monotonic()
        over = (now - t0 - period) * 1000.0
        _LOOP_LAG["last"] = over
        _LOOP_LAG["last_tick"] = now
        _LOOP_LAG["reported_this_stall"] = False   # heartbeat resumed -> arm the watchdog again
        if over > _LOOP_LAG["max"]:
            _LOOP_LAG["max"] = over


def _loop_block_watchdog():
    """Runs on its OWN thread — never touches the event loop. Polls the
    heartbeat's last-tick time; if it's stale past `_LOOP_BLOCK_MS`, the loop
    thread is mid-block RIGHT NOW, so grab its live stack and print exactly
    where. Reports once per stall episode (not once per poll)."""
    import time as _t
    import traceback as _tb
    while True:
        _t.sleep(0.1)
        tid = _LOOP_LAG["loop_thread_id"]
        if tid is None or _LOOP_LAG["reported_this_stall"]:
            continue
        last = _LOOP_LAG["last_tick"]
        if last <= 0:
            continue
        stalled_ms = (_t.monotonic() - last) * 1000.0
        if stalled_ms < _LOOP_BLOCK_MS:
            continue
        _LOOP_LAG["reported_this_stall"] = True
        frame = sys._current_frames().get(tid)
        stack = "".join(_tb.format_stack(frame)) if frame else "(no frame captured)"
        try:
            import eliana_tts as _tts
            tts_active = _tts.active_requests()
        except Exception:
            tts_active = -1
        print(f"[LOOP BLOCK] lag_ms={stalled_ms:.0f} "
              f"crit_pool={_pool_stats(_CRIT_EXECUTOR)} offpath_pool={_pool_stats(_OFFPATH_EXECUTOR)} "
              f"tts_active={tts_active} threads={threading.active_count()}\n"
              f"{stack}", flush=True)


def _ensure_loop_monitor():
    if _LOOP_LAG["task"] is None or _LOOP_LAG["task"].done():
        try:
            _LOOP_LAG["task"] = asyncio.get_running_loop().create_task(_loop_lag_monitor())
        except RuntimeError:
            pass
    if _LOOP_LAG["watchdog"] is None and os.getenv("ELIANA_LOOP_WATCHDOG", "1") not in ("0", "false", "False"):
        t = threading.Thread(target=_loop_block_watchdog, name="eliana-loop-watchdog", daemon=True)
        t.start()
        _LOOP_LAG["watchdog"] = t


def _loop_lag_read_reset() -> float:
    v = _LOOP_LAG["max"]
    _LOOP_LAG["max"] = 0.0
    return round(v, 1)


def _spawn_bg(coro, name: str) -> asyncio.Task:
    """Schedule a background task (off-path evaluator/persistence) and make
    any failure LOUD — a diagnostic requirement: an exception escaping a
    fire-and-forget task must never be silently swallowed. Returns the task
    so the §4 barrier can still await it."""
    task = asyncio.create_task(coro, name=name)

    def _done(t: asyncio.Task):
        if t.cancelled():
            print(f"[bg-task {name}] CANCELLED")
            return
        exc = t.exception()
        if exc is not None:
            import traceback
            print(f"[bg-task {name}] EXCEPTION {type(exc).__name__}: {exc}")
            traceback.print_exception(type(exc), exc, exc.__traceback__)

    task.add_done_callback(_done)
    return task


async def run_task_turn(turn: "TurnContext", session: Session, state: "ElianaState",
                         task_state: dict, defer_finalize: bool = False) -> dict:
    """
    Runs one open-ended Task-mode cognition turn (Claude Agent path — used
    only when the deterministic registry doesn't cover the request), then —
    if ready_to_execute — hands the serialized instruction to Session.send().

    Returns a dict: {"user_facing", "state", "executed", "exec_result"} so
    the caller can speak a COMPLETION that reflects the ACTUAL result (§9).
    Canonical history commits are done by _run_task, not here.

    Email requests are routed to eliana_email_task.py's dedicated
    conversational driver instead — in-process, no generic Claude Agent
    subprocess (§32). Either an email task is already active (the same
    task_state lock this function's caller already honors) or the current
    utterance looks email-shaped (eliana_email_task.looks_like_email_task,
    a deterministic check — no LLM call spent just to decide the domain).
    The real send still goes through THIS SAME module's can_use_tool, just
    invoked directly rather than via Session.send()'s SDK subprocess.
    """
    text = turn.raw_text
    email_state = state.email_task_state
    if email_state.get("active") or eliana_email_task.looks_like_email_task(text):
        result = await eliana_email_task.handle_turn(text, email_state, can_use_tool)
        etstate = result.get("task_state", "complete")
        if etstate == "awaiting_clarification":
            task_state["active"] = True
            task_state["status"] = "awaiting_clarification"
        else:
            task_state["active"] = False
            task_state["status"] = None
        return {"user_facing": result.get("user_facing_response", ""),
               "state": etstate,
               "executed": result.get("executed", False),
               "exec_result": result.get("exec_result", "")}

    _tr = trace.get()
    bundle = await _crit_to_thread(_make_context, "TASK", turn, state)
    _log_context(bundle)
    src_ids = [i for i in (turn.canonical_user_id,) if i]
    try:
        with trace.span("task_cognition"):
            result = await asyncio.to_thread(
                eliana_task.generate_task_response,
                text, bundle.history_pairs, defer_finalize, _tr,
                bundle.retrieved, bundle.evaluator_feedback, src_ids,
            )
    except ValueError as e:
        print(f"[ERROR] {e}")
        return {"user_facing": f"[Task error: {e}]", "state": "failed",
                "executed": False, "exec_result": str(e)}

    user_facing = result.get("user_facing_response", "")
    tstate = result.get("task_state", "complete")

    if tstate in {"awaiting_clarification", "awaiting_permission"}:
        task_state["active"] = True
        task_state["status"] = tstate
        return {"user_facing": user_facing, "state": tstate,
                "executed": False, "exec_result": ""}

    task_state["active"] = True
    task_state["status"] = "executing"

    executed, exec_result = False, ""
    executor_instruction = result.get("executor_instruction")
    if tstate == "ready_to_execute" and executor_instruction is not None:
        serialized = eliana_task.serialize_executor_instruction(executor_instruction)
        print(f"\n[executor instruction]: {serialized}")
        trace.span_start("executor")
        exec_result = await session.send(serialized)
        trace.span_end("executor")
        executed = True
        print("\n--- Executor Result ---")
        print(exec_result)

    task_state["active"] = False
    task_state["status"] = None
    return {"user_facing": user_facing, "state": tstate,
            "executed": executed, "exec_result": exec_result or ""}


# ─────────────────────────────────────────────────────────────────────────────
# EDEN MODE session flag — small sidecar so the "an Eden conversation is
# underway" state survives a backend restart. It is per-session working state,
# not curated memory: New Session / Clear Session / Clear All reset it, and
# eliana_memory.wipe("all") deletes the file.
# ─────────────────────────────────────────────────────────────────────────────
_EDEN_STATE_PATH = Path(__file__).resolve().parent / "eliana_memory" / "eden_mode.json"
_EDEN_BEATS_PATH = Path(__file__).resolve().parent / "ui" / "eden_mode" / "beats.toml"
_EDEN_BEATS_CACHE: "list | None" = None

# The engine's canonical beat structure. TOML (beats.toml) is only the
# authoring/storage format — _load_eden_beats() parses it and normalises it
# into a plain list of dicts with exactly these keys. Nothing downstream
# depends on TOML: swap the file for JSON or a DB and only this function changes.
_EDEN_BEAT_STR_FIELDS = (
    "id", "title", "player_objective", "player_hint", "adam_wants",
    "eliana_awareness", "disposition", "fulfilment",
    "on_success_note", "on_failure_note", "ui_success", "ui_failure",
)

# The model the most recent conversational turn ACTUALLY generated on (voice/text
# split + Eden preset resolve per-turn — the global conversational_model() is
# only the voice default). Set in _pump_conversational; read by eliana_ui.
_LAST_CONVERSATIONAL_MODEL: "dict | None" = None


def _normalize_eden_beat(raw: dict) -> dict:
    """One raw [[beats]] table -> the engine's canonical beat dict. String
    fields are stripped (the multi-line TOML container leaves no meaningful
    leading/trailing whitespace); turn_budget is coerced to int. Unknown keys
    are dropped so nothing downstream can start depending on them by accident;
    validate_beats.py is where unknown keys get flagged to the author."""
    beat = {}
    for k in _EDEN_BEAT_STR_FIELDS:
        v = raw.get(k)
        beat[k] = v.strip() if isinstance(v, str) else ("" if v is None else str(v))
    try:
        beat["turn_budget"] = int(raw.get("turn_budget", 12) or 12)
    except (TypeError, ValueError):
        beat["turn_budget"] = 12
    return beat


def _load_eden_beats() -> list:
    """The beat definitions from ui/eden_mode/beats.toml (item 4), normalised
    into the engine's canonical structure. Cached; never raises — a missing or
    broken file just means no beats (Eden stays freeform)."""
    global _EDEN_BEATS_CACHE
    if _EDEN_BEATS_CACHE is None:
        try:
            with _EDEN_BEATS_PATH.open("rb") as fh:
                doc = tomllib.load(fh)
            raw_beats = doc.get("beats") or []
            _EDEN_BEATS_CACHE = [_normalize_eden_beat(b) for b in raw_beats
                                 if isinstance(b, dict)]
        except Exception as e:  # noqa: BLE001
            print(f"[eden] beats.toml unavailable ({e}) — Eden runs beat-free", flush=True)
            _EDEN_BEATS_CACHE = []
    return _EDEN_BEATS_CACHE


def _eden_beat_def(beat_id: str) -> "dict | None":
    return next((b for b in _load_eden_beats() if b.get("id") == beat_id), None)


def _first_eden_beat_id() -> "str | None":
    beats = _load_eden_beats()
    return beats[0].get("id") if beats else None


def _current_eden_beat(state: "ElianaState") -> tuple:
    """(beat_def, beat_state) for the session's active beat, or (None, None).
    beat_state is the live dict on state.eden['beat'] ({id, turns_used, status,
    evidence}); beat_def is its canonical ui/eden_mode/beats.toml entry."""
    bs = (getattr(state, "eden", None) or {}).get("beat")
    if not isinstance(bs, dict) or not bs.get("id"):
        return None, None
    return _eden_beat_def(bs["id"]), bs


def _load_eden_state() -> dict:
    try:
        d = json.loads(_EDEN_STATE_PATH.read_text(encoding="utf-8"))
        out = {"active": bool(d.get("active")),
               "started_at": d.get("started_at") if isinstance(d.get("started_at"), (int, float)) else None,
               "beat": None}
        b = d.get("beat")
        if isinstance(b, dict) and b.get("id"):
            out["beat"] = {"id": b["id"],
                           "turns_used": int(b.get("turns_used", 0) or 0),
                           "status": b.get("status") if b.get("status") in ("open", "met", "failed") else "open",
                           "evidence": b.get("evidence") or ""}
        return out
    except Exception:
        return {"active": False, "started_at": None, "beat": None}


def _persist_eden(state: "ElianaState") -> None:
    try:
        _EDEN_STATE_PATH.parent.mkdir(exist_ok=True)
        _EDEN_STATE_PATH.write_text(json.dumps(state.eden), encoding="utf-8")
    except Exception as e:  # noqa: BLE001 — never fatal
        print(f"[eden] state persist failed (non-fatal): {e}", flush=True)


def _commit_eden_prologue(state: "ElianaState") -> bool:
    """The 16-panel Genesis cutscene is client-side scripted playback that never
    reaches process_user_turn, so its dialogue never lands in canonical history
    (bug: Eden Eliana had only EDEN_PANEL16_SEED's generic summary, not what
    actually happened). At the ?enter=eden handoff, commit a condensed prologue
    ONCE per session so Eden generation + retrieval have the real content.

    Gated purely on canonical history (mode EDEN / EDEN_PROLOGUE present) — this
    auto-scopes to the session exactly like the Panel-16 seed: re-commits after
    New Session (history cleared), not on a plain exit/resume. The synthetic
    turns use mode="EDEN_PROLOGUE" so they do NOT satisfy the Panel-16 seed gate
    and are hidden from the visible Eden transcript. Never raises; returns
    whether it committed this call."""
    try:
        if any((t.mode or "") in ("EDEN", "EDEN_PROLOGUE") for t in state.history.turns):
            return False
        import eliana_memory as _m
        ep = eliana_prompts
        u = state.history.commit_user(ep.EDEN_PROLOGUE_NARRATOR_TURN,
                                      request_ids=["eden-prologue"], mode="EDEN_PROLOGUE")
        a = state.history.commit_assistant(ep.EDEN_PROLOGUE_ELIANA_TURN,
                                           mode="EDEN_PROLOGUE", request_ids=["eden-prologue"])
        src_ids = [t.id for t in (u, a) if t is not None]
        try:
            if not (_m.load_narrative() or "").strip():
                _m.save_narrative(ep.EDEN_PROLOGUE_NARRATIVE)
        except Exception as e:  # noqa: BLE001
            print(f"[eden] prologue narrative skipped (non-fatal): {e}", flush=True)
        for text, tags in ep.EDEN_PROLOGUE_MEMORIES:
            try:
                _m.add_memory(text=text, retrieval_text=text, tags=tags,
                              importance=0.8, confidence=0.95, source_turn_ids=src_ids)
            except Exception as e:  # noqa: BLE001
                print(f"[eden] prologue memory skipped (non-fatal): {e}", flush=True)
        print(f"[eden] prologue committed to canonical history ({src_ids})", flush=True)
        return True
    except Exception as e:  # noqa: BLE001 — never block entering Eden
        print(f"[eden] prologue commit failed (non-fatal): {type(e).__name__}: {e}", flush=True)
        return False


def enter_eden(state: "ElianaState") -> dict:
    """Enter Eden mode on the current session. Does NOT rotate, clear, or
    consolidate — the canonical conversation is untouched. Idempotent.

    First entry of a session also commits the Genesis-cutscene prologue into
    canonical history + memory (_commit_eden_prologue) so Eden generation has
    the real prologue content, not just EDEN_PANEL16_SEED's summary."""
    if not state.eden.get("started_at"):
        state.eden["started_at"] = _time.time()
    state.eden["active"] = True
    _commit_eden_prologue(state)
    # Start beat 1 (item 4) whenever there is no beat dict yet — fresh session,
    # post-New-Session, or a backend restart that left the beat unset. A beat
    # that is already open / met / failed is left alone (exit+re-enter resumes
    # it; a resolved beat stays resolved — the dev "beat reset" tool replays it).
    if not isinstance(state.eden.get("beat"), dict):
        bid = _first_eden_beat_id()
        if bid:
            state.eden["beat"] = {"id": bid, "turns_used": 0, "status": "open", "evidence": ""}
            print(f"[eden] beat '{bid}' started", flush=True)
    _persist_eden(state)
    print(f"[eden] entered (started_at={state.eden['started_at']})", flush=True)
    return dict(state.eden)


def exit_eden(state: "ElianaState") -> dict:
    """Leave Eden mode back to normal chat. Tears down NOTHING — `started_at`
    is kept so the same in-progress Eden conversation can be resumed later."""
    state.eden["active"] = False
    _persist_eden(state)
    print("[eden] exited (conversation preserved for resume)", flush=True)
    return dict(state.eden)


# ═════════════════════════════════════════════════════════════════════════
# DEV-ONLY — temporary Eden iteration tools (CLAUDE_COMPACT §13.6).
# Visible in the UI, not flag-gated. Expected to be reworked/removed before
# any real launch — replace with proper Session & Data controls then.
# Delete this block + ui/dev/ + the DEV-ONLY routes in eliana_ui.py to remove.
# ═════════════════════════════════════════════════════════════════════════
def _dev_eden_wipe(state: "ElianaState") -> dict:
    """Reset Eden as if it was never entered — NARROWER than New Session: no
    consolidation, no session archive/rotation, no greeting-latch reset. Tavern
    history + all non-Eden memory are untouched. Never raises."""
    report = {"turns_retracted": 0, "memories_removed": 0, "narrative_reset": False,
              "sidecar_deleted": False}
    try:
        ids = [t.id for t in state.history.turns if (t.mode or "") in ("EDEN", "EDEN_PROLOGUE")]
        if ids:
            report["turns_retracted"] = state.history.retract(ids)
    except Exception as e:  # noqa: BLE001
        print(f"[dev] eden wipe: retract failed (non-fatal): {e}", flush=True)
    try:
        import eliana_memory as _m
        report["memories_removed"] = _m.remove_memories_by_tag("prologue")
        if (_m.load_narrative() or "").strip() == eliana_prompts.EDEN_PROLOGUE_NARRATIVE.strip():
            _m.save_narrative("")
            report["narrative_reset"] = True
    except Exception as e:  # noqa: BLE001
        print(f"[dev] eden wipe: memory cleanup failed (non-fatal): {e}", flush=True)
    state.eden = {"active": False, "started_at": None, "beat": None}
    try:
        if _EDEN_STATE_PATH.exists():
            _EDEN_STATE_PATH.unlink()
            report["sidecar_deleted"] = True
    except Exception as e:  # noqa: BLE001
        print(f"[dev] eden wipe: sidecar unlink failed (non-fatal): {e}", flush=True)
    try:
        eliana_conversational.reset_caches()   # drop any cached _last_evaluation (may hold eden_objective)
    except Exception:
        pass
    print(f"[dev] eden wiped: {report}", flush=True)
    return {"ok": True, "eden": dict(state.eden), **report}


def _dev_eden_reset_beat(state: "ElianaState") -> dict:
    """Replay the current beat from turn 1 — keeps Eden entered/active, resets
    only the beat's own progress. Never raises."""
    bs = state.eden.get("beat") if isinstance(getattr(state, "eden", None), dict) else None
    bid = (bs or {}).get("id") or _first_eden_beat_id()
    if not bid:
        return {"ok": False, "error": "no beat to reset"}
    state.eden["beat"] = {"id": bid, "turns_used": 0, "status": "open", "evidence": ""}
    _persist_eden(state)
    try:
        _le = getattr(eliana_conversational, "_last_evaluation", None)
        if isinstance(_le, dict):
            _le.pop("eden_objective", None)
    except Exception:
        pass
    print(f"[dev] eden beat '{bid}' reset to turn 0", flush=True)
    return {"ok": True, "eden": dict(state.eden)}


class ElianaState:
    """
    Everything one running Eliana-JARVIS process needs to carry between
    turns, bundled so it can be handed to process_user_turn() by either
    the typed CLI loop or the Hume voice adapter — both reach the exact
    same state, not two parallel copies of it.
    """

    def __init__(self):
        # THE canonical semantic conversation ledger — one cross-mode source of
        # truth for "what conversation occurred". Persisted locally; loads any
        # prior session's record on start. Transport artifacts (streamed chunks,
        # transcript revisions, premature-endpoint fragments, bootstrap prompts,
        # superseded generations, transition acks, overlap pushbacks) never
        # enter it. Every regime gets a bounded VIEW via eliana_context, never a
        # different version.
        self.history = eliana_history.ConversationHistory()

        # Session identity. ONE backend process can run many conversational
        # SESSIONS without restarting (New Session in the UI): each has its own
        # id + working canonical history + one-shot greeting; long-term memory
        # persists across all of them. `session_id` mirrors `history.session_id`.
        self.session_id: str = self.history.session_id
        self.session_started_at: float = _time.time()

        # Tiny in-memory task lock. While active and awaiting
        # clarification or permission, intent detection is skipped entirely
        # and input routes straight back to Task mode.
        self.task_state = {"active": False, "status": None}

        # Conversational email TASK state (eliana_email_task.py, §32). Only
        # "which thread this conversation is currently about, and — before
        # one exists — the context gathered so far" lives here; the real
        # durable state (draft/version/satisfaction/approval) is always
        # re-read fresh from eliana_email_state/eliana_email_calibration by
        # thread_id, same as the CLI-driven path. Uses the SAME task_state
        # lock above (status "awaiting_clarification") so the existing
        # active-task-lock routing in _dispatch_user_turn needs no changes.
        self.email_task_state: dict = {"active": False}

        # Serializes the COMMIT (history append) + dispatch so two genuinely
        # concurrent turns can't interleave their history writes. Held only
        # across dispatch, not across the whole SSE stream lifecycle.
        self.turn_lock = asyncio.Lock()

        # §1/§2: recent semantic turns (TurnContext) for partial/revised
        # detection, and a monotonic version stamped on each committed turn
        # so a slow off-path evaluator can't overwrite newer feedback (§11).
        self.turn_ledger: "deque[TurnContext]" = deque(maxlen=8)
        # CONTINUE the persisted affect/eval version rather than restarting at 0.
        # `eliana_affect.commit_from_evaluation` version-guards each turn's affect
        # update against the value stored in affect_state.json; if this counter
        # restarted at 0 every process, the first ~N turns of every session
        # (N = the persisted turn_version) would be silently rejected as "stale"
        # and NEITHER text nor voice affect/sensitivities would move. Seeding it
        # here keeps the guard comparing like-for-like while still giving intra-
        # process stale-write protection (turn N+1 > turn N).
        try:
            import eliana_affect
            self.turn_version = max(0, eliana_affect.committed_turn_version())
        except Exception:
            self.turn_version = 0

        # Most recent off-path evaluator Task — handed to trace.end_turn so
        # its timing lands in the log. NOT a barrier: no turn ever waits on
        # it (§11).
        self.pending_post_turn: Optional[asyncio.Task] = None

        # The conversational turn currently generating / most-recently spoken —
        # the target a barge-in (ORDINARY_OVERLAP / FORCE_INTERRUPT) acts on.
        self.active_turn: Optional[TurnContext] = None

        # §6: Hume re-injects its synthetic "Speak your greeting to the user."
        # on EVERY EVI (re)connect. The greeting is generated exactly once per
        # backend process; this latch (set by the CLM adapter before it
        # dispatches the greeting) makes every later bootstrap a no-op —
        # regardless of reconnect timing or canonical-history state.
        self.greeting_emitted: bool = False

        # Eden mode: a per-SESSION flag (not a separate concurrent session).
        # {"active": bool, "started_at": float|None}. `active` toggles as the
        # player enters/leaves Eden; `started_at` (set once, on first entry)
        # marks that an Eden conversation exists so the UI can offer "resume"
        # instead of replaying the cutscene. Mirrored to
        # eliana_memory/eden_mode.json so it survives a backend restart.
        # Reset by New Session / Clear Current Session / Clear All (via
        # _reset_transient) — those end or discard the conversation it points at.
        self.eden: dict = _load_eden_state()

    # ── read-only compat views over the canonical ledger ──────────────
    # These derive from self.history — the single source of truth. Anything
    # that used to MUTATE state.*_history now commits through self.history
    # (via the _run_* / _commit_* functions).
    @staticmethod
    def _plain(pairs):
        return [{"input": p.get("input", ""), "response": p.get("response", "")} for p in pairs]

    @property
    def conversational_history(self) -> list:
        return self._plain(self.history.all_pairs())

    @property
    def recent_history(self) -> list:
        return self._plain(self.history.all_pairs())

    @property
    def thinking_history(self) -> list:
        return self._plain(self.history.recent_pairs(
            len(self.history.turns) + 4 or 1, exclude_pending_user=False,
            mode_filter=("THINKING",)))

    @property
    def task_history(self) -> list:
        return self._plain(self.history.recent_pairs(
            len(self.history.turns) + 4 or 1, exclude_pending_user=False,
            mode_filter=("TASK", "TASK_FAST", "TASK_LOCK")))

    # ── session lifecycle: transient reset (shared by rotate + clear) ──────
    def _reset_transient(self) -> None:
        """Drop per-session working state. Long-term memory and the canonical
        history file are NOT touched here (the caller decides history's fate)."""
        self.task_state = {"active": False, "status": None}
        self.email_task_state = {"active": False}
        self.turn_ledger.clear()
        self.active_turn = None
        self.pending_post_turn = None
        # Eden is per-session working state — a rotate/clear/wipe ends or
        # discards the conversation the "resume" marker points at.
        self.eden = {"active": False, "started_at": None, "beat": None}
        _persist_eden(self)


# ═════════════════════════════════════════════════════════════════════════
# SESSION LIFECYCLE + centralized data controls
#
# The backend process is NOT restarted for any of these. `--ui` holds ONE
# Session + ElianaState; these operate on it in place.
# ═════════════════════════════════════════════════════════════════════════
def _reset_derived_caches() -> None:
    """Module-cached derived state that must not survive a session rotate /
    data wipe (else a cleared store would still 'echo' for a turn or two)."""
    try:
        eliana_conversational.reset_caches()
    except Exception as e:
        print(f"[session] conversational cache reset skipped: {e}", flush=True)
    try:
        import eliana_affect
        eliana_affect.reset_cache()
    except Exception as e:
        print(f"[session] affect cache reset skipped: {e}", flush=True)
    try:
        import eliana_relationship
        eliana_relationship.reset_cache()
    except Exception as e:
        print(f"[session] relationship-ledger cache reset skipped: {e}", flush=True)
    try:
        import eliana_digest
        eliana_digest.reset_cadence()
    except Exception as e:
        print(f"[session] digest cadence reset skipped: {e}", flush=True)


async def rotate_session(state: ElianaState) -> dict:
    """NEW SESSION — freeze the completed session, run ONE off-path
    consolidation pass, save a capsule, clear transient state, then start a
    clean working session (which gets exactly one fresh bootstrap greeting).
    Long-term memory is preserved. Consolidation failure is non-destructive."""
    import eliana_consolidation

    old_id = state.session_id
    frozen = state.history.frozen_snapshot()
    frozen_ids = [t.id for t in frozen]
    consolidation: dict = {"applied": [], "skipped": [], "errors": [], "capsule_ok": False,
                           "op_count": 0, "ran": False}
    try:
        # session-close (user idle) — heavy LLM call; keep it OFF the default
        # loop executor. functools.partial: run_in_executor takes no kwargs.
        import functools as _ft
        result = await _offpath_to_thread(_ft.partial(
            eliana_consolidation.run_session_consolidation, frozen, session_id=old_id))
        applied = await _offpath_to_thread(_ft.partial(
            eliana_consolidation.apply_operations, result,
            session_id=old_id, source_turn_ids=frozen_ids))
        consolidation = {**applied, "ran": True,
                         "call_error": result.get("error"),
                         "skipped_reason": result.get("skipped_reason")}
    except Exception as e:  # noqa: BLE001 — never block the new session
        print(f"[session] consolidation failed, memory untouched: "
              f"{type(e).__name__}: {e}", flush=True)
        consolidation["error"] = f"{type(e).__name__}: {e}"

    # start the clean session
    new_id = state.history.start_new_session()
    state.session_id = new_id
    state.session_started_at = _time.time()
    state.greeting_emitted = False        # the NEW session gets one fresh greeting
    state._reset_transient()
    _reset_derived_caches()

    print(f"[session] rotated {old_id} -> {new_id} "
          f"(consolidation: {consolidation.get('op_count', 0)} ops, "
          f"capsule={consolidation.get('capsule_ok')})", flush=True)
    return {"old_session": old_id, "new_session": new_id,
            "frozen_turns": len(frozen), "consolidation": consolidation}


def clear_session(state: ElianaState) -> dict:
    """CLEAR CURRENT SESSION — discard the visible conversation + the current
    canonical session (in memory AND from the file) + transient buffers. NO
    consolidation. Long-term memory and archived sessions are NOT touched. The
    discarded conversation does not resurrect into memory."""
    old_id = state.session_id
    removed = state.history.clear_current_session()
    state._reset_transient()
    # keep the SAME session id + greeting latch — this is not a new backend
    # session, so no fresh bootstrap greeting.
    _reset_derived_caches()
    print(f"[session] cleared current session {old_id} ({removed} turns, no consolidation)", flush=True)
    return {"session": old_id, "turns_discarded": removed, "consolidated": False}


def wipe_data(scope: str, state: "ElianaState | None" = None) -> dict:
    """CLEAR MEMORIES ("memories") or CLEAR ALL STORED ELIANA DATA ("all").
    Centralized, server-side. `eliana_memory.wipe` is the only code that
    deletes files; it refuses anything outside eliana_memory/. Prompts, config,
    API keys, and unrelated settings are never touched.

    For scope "all", the currently-loaded live session is also cleared."""
    import eliana_memory
    result = eliana_memory.wipe(scope)
    if scope == "all" and state is not None:
        try:
            state.history.clear_current_session()
            state.history.start_new_session()
            state.session_id = state.history.session_id
            state.session_started_at = _time.time()
            state.greeting_emitted = False
            state._reset_transient()
        except Exception as e:  # noqa: BLE001
            result.setdefault("errors", []).append(
                {"name": "live_session", "error": f"{type(e).__name__}: {e}"})
    _reset_derived_caches()
    return result


async def process_user_turn(turn, session: Session, state: ElianaState):
    """
    THE reusable boundary: process one user turn (typed OR spoken).

    ASYNC GENERATOR — yields Eliana's spoken-aloud text as it is produced.
    `turn` is a TurnContext (voice path builds it with request id + prosody
    + bootstrap flag) OR a plain str (typed CLI). Yields nothing for a
    superseded partial turn or paths with no spoken response (e.g. /raw).

    §11: there is NO post-turn barrier — a turn never waits on a previous
    turn's evaluator. Evaluator feedback is read whenever it is committed.
    """
    if isinstance(turn, str):
        turn = TurnContext(turn, source="typed")
    turn.task = asyncio.current_task()

    _trace_started_here = turn.trace is None
    if _trace_started_here:
        turn.trace = trace.begin(turn.source, turn.raw_text)
        register_incoming_turn(state, turn)  # voice path already registered

    if turn.status == "superseded":
        # A fuller utterance already replaced this partial one. Emit nothing.
        trace.mark("turn.superseded")
        if _trace_started_here:
            trace.end_turn(outcome="superseded")
        return

    trace.mark("turn.start", request_id=turn.request_id)
    try:
        async for delta in _dispatch_user_turn(turn, session, state):
            yield delta
    except asyncio.CancelledError:
        if turn.status == "in_flight":
            # A live detachable pump means this is a barge-in / client
            # disconnect, not a genuine cancel — the pump will still finish
            # and commit the ORIGINAL response (or a FORCE_INTERRUPT drops
            # it). Mark it so the barge-in classifier can still see it.
            if getattr(turn, "pump", None) is not None and not turn.pump.done():
                turn.status = "interrupted"
            else:
                turn.status = "cancelled"
        trace.mark("turn.cancelled", status=turn.status)
        raise
    finally:
        if turn.status == "in_flight":
            turn.status = "completed"
        if _trace_started_here:
            trace.end_turn(pending_task=state.pending_post_turn, outcome=turn.status)


def _committed(turn: TurnContext) -> bool:
    """Skip a commit/yield if the turn was superseded or cancelled while
    running (§1)."""
    return turn.status not in ("superseded", "cancelled")


def _commit_user_turn(turn: TurnContext, state: ElianaState, mode: "str | None" = None) -> None:
    """Record the semantic USER turn in the canonical ledger. Idempotent
    (guarded on turn.canonical_user_id). Skipped for the synthetic bootstrap
    prompt. A Hume transcript revision folds into the same canonical turn
    inside commit_user()."""
    if turn.canonical_user_id or turn.is_bootstrap:
        return
    revises = turn.revised_prev.request_id if turn.revised_prev is not None else None
    try:
        c = state.history.commit_user(turn.raw_text, request_ids=[turn.request_id],
                                      mode=mode, revises=revises)
        turn.canonical_user_id = c.id if c is not None else None
    except Exception as e:
        print(f"[HISTORY] commit_user failed (non-fatal): {e}", flush=True)


def _log_context(bundle, *, extra: str = "") -> None:
    try:
        st = bundle.conversation_state
        print(f"[CONTEXT] mode={bundle.mode} recent_turns={len(bundle.history_turns)} "
              f"memories={len((bundle.retrieved or {}).get('retrieved_memories', []))} "
              f"user_model={len((bundle.retrieved or {}).get('retrieved_user_model', []))} "
              f"relationship={len((bundle.retrieved or {}).get('relationship', []))} "
              f"self={len((bundle.retrieved or {}).get('self_model', []))} "
              f"threads={len(st.open_threads) if st else 0}{(' ' + extra) if extra else ''}",
              flush=True)
    except Exception:
        pass


def _make_context(mode: str, turn: TurnContext, state: ElianaState):
    """Blocking (retrieval + embedding) — call via _crit_to_thread. Wrapped in
    a `context_build` span so the whole retrieval/embedding cost is visible in
    the trace, not hidden inside PRE-GENERATION TOTAL. `context_build.worker_*`
    marks bound the ACTUAL CPU window inside the pool thread (2B.7), separating
    it from pool queue wait + loop-resume delay."""
    tr = trace.bind(turn.trace) if turn.trace else trace
    tr.mark("context_build.worker_begin", thread=threading.current_thread().name)
    tr.span_start("context_build", mode=mode)
    try:
        return eliana_context.build_context(
            mode, turn.raw_text, state.history, None,
            prosody=(turn.prosody or None))
    finally:
        tr.span_end("context_build")
        tr.mark("context_build.worker_end")


def _assemble_prompt(tr, *args):
    """build_streaming_generation on the critical pool, with worker-window
    marks (2B.7)."""
    tr.mark("prompt_assembly.worker_begin", thread=threading.current_thread().name)
    try:
        return eliana_conversational.build_streaming_generation(*args)
    finally:
        tr.mark("prompt_assembly.worker_end")


async def _pump_conversational(turn: TurnContext, state: ElianaState, system_prompt: str):
    """Owns the provider stream for one conversational turn. Fills
    turn.response_buffer to completion regardless of whether the original SSE
    consumer is still attached — so an ORDINARY_OVERLAP can resume the exact
    ORIGINAL response and a plain client disconnect still lands the turn in
    memory. Commits the turn (history + off-path evaluator) on NATURAL
    completion only — never when superseded or force-interrupted."""
    ec = eliana_conversational
    # Per-turn generator model (preset= keeps global conversational_model()
    # untouched — it stays the VOICE model). Priority: Eden > typed-text split >
    # voice/global. Eden turns use the FAST Grok preset; a TYPED turn uses the
    # text model (Sonnet 5 by default — see eliana_conversational.text_model());
    # a VOICE turn falls through to conversational_model() (low-TTFT Grok).
    if getattr(turn, "eden", False):
        _preset = ec.eden_model()
    elif getattr(turn, "source", "voice") in ("text", "typed"):
        _preset = ec.text_model()   # None when the split is disabled / overridden
    else:
        _preset = None
    _cm = _preset or ec.conversational_model()
    # Record the ACTUAL model this turn ran on so the UI pill / RUNTIME view can
    # show what really generated (not the global VOICE default). Read by
    # eliana_ui._runtime_view().
    global _LAST_CONVERSATIONAL_MODEL
    _LAST_CONVERSATIONAL_MODEL = {**_cm, "source": getattr(turn, "source", "voice"),
                                  "eden": bool(getattr(turn, "eden", False))}
    # The pump is a detached task; bind its trace calls explicitly rather
    # than relying on the ContextVar propagating intact across create_task.
    tr = trace.bind(turn.trace)
    tr.span_start("final_llm", streamed=True, max_tokens=2200,
                  model_alias=_cm.get("alias"), provider=_cm["provider"], model=_cm["model"])
    tr.mark("final_llm.dispatch")   # pump coroutine reached the stream call

    def _open_stream():
        # pass the bound trace for the TTFT-split marks; tolerate a stream_model
        # (e.g. a test double) that doesn't accept the optional args.
        try:
            return ec.stream_model(system_prompt, turn.raw_text, 2200, tr, preset=_preset)
        except TypeError:
            return ec.stream_model(system_prompt, turn.raw_text, 2200)

    aborted = None
    try:
        async for delta in _aiter_sync_gen(_open_stream):
            if turn.status in ("superseded", "force_interrupted"):
                aborted = turn.status
                break
            turn.response_buffer.append(delta)
    except asyncio.CancelledError:
        aborted = aborted or "cancelled"
        turn.stream_done = True
        tr.span_end("final_llm", streamed=True, aborted="cancelled",
                    chars=sum(len(x) for x in turn.response_buffer))
        raise
    except BaseException as e:
        turn.stream_error = e
        turn.stream_done = True
        tr.span_end("final_llm", streamed=True, error=f"{type(e).__name__}: {e}")
        return
    turn.stream_done = True
    response = "".join(turn.response_buffer).strip() or "..."
    turn.response = response
    tr.span_end("final_llm", streamed=True, chars=len(response),
                aborted=aborted or False)
    if aborted or turn.status in ("superseded", "force_interrupted"):
        return
    _commit_conversational(turn, state, response)


def _commit_conversational(turn: TurnContext, state: ElianaState, response: str) -> None:
    """Synchronous (no await) so concurrent turn commits can't interleave on
    the event loop. Idempotent. Commits the delivered assistant turn to the
    canonical ledger, then schedules the off-path evaluator / consolidation."""
    if turn.committed:
        return
    ec = eliana_conversational
    _mode = turn.route if getattr(turn, "route", None) in ("CONVERSATIONAL", "EDEN") else "CONVERSATIONAL"
    state.turn_version += 1
    turn.turn_version = state.turn_version
    _commit_user_turn(turn, state, mode=_mode)
    try:
        a = state.history.commit_assistant(response, mode=_mode,
                                           request_ids=[turn.request_id])
        turn.canonical_assistant_id = a.id
    except Exception as e:
        print(f"[HISTORY] commit_assistant failed (non-fatal): {e}", flush=True)
    turn.status = "committed"
    turn.committed = True
    turn.t_committed = _time.monotonic()

    # ── Eden beat bookkeeping (item 4) ─────────────────────────────────────
    # Count this Eliana turn against the beat budget (executor owns the count —
    # the evaluator's is advisory). If this was the budget's last turn and the
    # objective is still open, the scene ends now: mark failed + leave Eden. The
    # user disclosures this turn still consolidate off-path like any Eden turn.
    if _mode == "EDEN" and isinstance(getattr(state, "eden", None), dict) \
            and isinstance(state.eden.get("beat"), dict):
        _b = state.eden["beat"]
        if _b.get("status") == "open":
            _b["turns_used"] = int(_b.get("turns_used", 0) or 0) + 1
        if getattr(turn, "eden_beat_failing", False) and _b.get("status") == "open":
            _b["status"] = "failed"
            _b["evidence"] = _b.get("evidence") or "ran out of road — she walked back into the trees rather than go down to the water with him"
            try:
                exit_eden(state)
                print(f"[eden] beat '{_b['id']}' failed on budget — scene ended", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[eden] beat exit failed (non-fatal): {e}", flush=True)
        _persist_eden(state)

    _tr = turn.trace
    trace.bind(_tr).mark("evaluator.deferred")
    src_ids = [i for i in (turn.canonical_user_id, turn.canonical_assistant_id) if i]
    turn.pending_eval = _spawn_bg(
        _offpath_to_thread(ec.finalize_turn, turn.raw_text, response,
                           turn.history_snapshot, turn.ctx, _tr, turn.turn_version, src_ids),
        name=f"finalize-conv-{_tr.turn_id if _tr else '?'}",
    )
    state.pending_post_turn = turn.pending_eval


async def _consume_from_buffer(turn: TurnContext):
    """The ORIGINAL SSE consumer: yield turn.response_buffer as the pump fills
    it, tracking how much actually reached Hume (turn.delivered_chars)."""
    idx = 0
    while True:
        while idx < len(turn.response_buffer):
            piece = turn.response_buffer[idx]
            idx += 1
            turn.delivered_chars += len(piece)
            yield piece
        if turn.stream_done:
            if turn.stream_error is not None and turn.delivered_chars == 0:
                raise turn.stream_error
            return
        await asyncio.sleep(0.02)


async def _run_conversational(turn: TurnContext, state: ElianaState):
    """Default path. Retrieve context -> build the ONE generation prompt
    (affective/reflective cognition folded in) -> STREAM that single call via
    a detachable background pump (turn-taking / resume). Evaluator +
    persistence scheduled AFTER the last token, off-path (§11)."""
    ec = eliana_conversational
    ec._ensure_last_evaluation_loaded()

    if turn.is_bootstrap:
        turn.route = "GREETING"
        async for d in _run_greeting(turn, state):
            yield d
        return

    eden = bool(getattr(turn, "eden", False))
    turn.route = "EDEN" if eden else "CONVERSATIONAL"
    # Panel-16 "furious" seed fires EXACTLY ONCE — only when no EDEN assistant
    # turn exists yet in this session's canonical ledger. A later resume (Eden
    # turns already present) never re-fires it; her state is carried forward by
    # canonical history + eliana_affect like any conversation.
    eden_seed = eden and not any(
        (t.mode or "") == "EDEN" and t.role == "assistant" for t in state.history.turns)
    trace.mark("route.forced", mode=turn.route, eden_seed=eden_seed)

    # ── Eden beat / objective (item 4) ──────────────────────────────────────
    # The off-path evaluator judged the PREVIOUS turn's objective status; fold
    # its verdict in now, then decide this turn's beat block. `failing` = the
    # turn budget is spent and the objective is still open -> this is the
    # scene's last turn (Eliana lands it in character, then _commit_conversational
    # exits Eden).
    eden_beat = None
    turn.eden_beat_failing = False
    if eden:
        _bdef, _bstate = _current_eden_beat(state)
        if _bdef and _bstate and _bstate.get("status") == "open":
            _le = getattr(ec, "_last_evaluation", None) or {}
            _eo = _le.get("eden_objective") if isinstance(_le, dict) else None
            if isinstance(_eo, dict) and _eo.get("status") in ("met", "failed"):
                _bstate["status"] = _eo["status"]
                _bstate["evidence"] = _eo.get("evidence") or _bstate.get("evidence", "")
                _persist_eden(state)
                print(f"[eden] beat '{_bstate['id']}' -> {_bstate['status']} "
                      f"({_bstate['evidence'][:80]!r})", flush=True)
            if _bstate.get("status") == "open":
                _used = int(_bstate.get("turns_used", 0) or 0)
                _budget = int(_bdef.get("turn_budget", 12) or 12)
                turn.eden_beat_failing = _used >= _budget
                eden_beat = {**_bdef, **_bstate, "failing": turn.eden_beat_failing}
    _ensure_loop_monitor()
    _tr = trace.bind(turn.trace)
    _loop_lag_read_reset()   # start a fresh lag window for this turn's pre-gen

    # dispatch marks bracket every critical-path to_thread hop so the trace can
    # attribute pool queue wait (dispatch -> worker_begin), worker CPU
    # (worker_begin -> worker_end) and loop-resume delay (worker_end -> next
    # loop mark) separately — 2B.7.
    _tr.mark("ctx.dispatch", crit_pool=_pool_stats(_CRIT_EXECUTOR),
             offpath_pool=_pool_stats(_OFFPATH_EXECUTOR),
             threads=threading.active_count())
    # Eden mode shares the CONVERSATIONAL context universe exactly (same budget,
    # same retrieval, one memory universe) — only the canonical turn tag, the
    # model preset, and the prompt framing differ. Context build stays on the
    # crit pool (2B.7 invariant).
    bundle = await _crit_to_thread(_make_context, "CONVERSATIONAL", turn, state)
    _tr.mark("ctx.resumed", loop_lag_ms=_loop_lag_read_reset())
    if not _committed(turn):     # superseded during retrieval -> leave no trace
        return
    _commit_user_turn(turn, state, mode=turn.route)
    _log_context(bundle)
    # carry prosody into the off-path finalize so the evaluator's USER-affect
    # estimate can use it (prosody lives on bundle.prosody, not bundle.retrieved)
    turn.ctx = dict(bundle.retrieved or {})
    turn.ctx["prosody"] = bundle.prosody
    turn.ctx["eden"] = eden   # off-path evaluator mines Eden turns as REAL self-disclosure
    turn.ctx["eden_beat"] = eden_beat   # off-path evaluator judges the objective
    turn.history_snapshot = bundle.history_pairs
    _tr_pa = trace.bind(turn.trace)
    _tr_pa.mark("prompt_assembly.dispatch", crit_pool=_pool_stats(_CRIT_EXECUTOR),
                offpath_pool=_pool_stats(_OFFPATH_EXECUTOR))
    _tr_pa.span_start("prompt_assembly")
    try:
        system_prompt = await _crit_to_thread(
            _assemble_prompt, _tr_pa,
            turn.raw_text, bundle.history_pairs,
            {"memory_section": bundle.memory_section, "last_feedback": bundle.evaluator_feedback,
             "eden_beat": eden_beat},
            bundle.sensitivities, None, bundle.prosody, bundle.affect,
            eden, eden_seed,
        )
    finally:
        _tr_pa.span_end("prompt_assembly")
    _tr_pa.mark("prompt_assembly.resumed", loop_lag_ms=_loop_lag_read_reset())
    if not _committed(turn):
        return
    ec._last_system_prompt = system_prompt

    turn.pump = _spawn_bg(
        _pump_conversational(turn, state, system_prompt),
        name=f"pump-conv-{turn.trace.turn_id if turn.trace else '?'}",
    )
    state.active_turn = turn

    _tr = trace.bind(turn.trace)
    first = True
    async for delta in _consume_from_buffer(turn):
        if turn.status in ("superseded", "force_interrupted"):   # cooperative stop
            _tr.mark("final_llm.aborted", status=turn.status)
            return
        if first:
            _tr.mark("final_llm.first_token", streamed=True)
            first = False
        yield delta


async def stream_overlap_response(ack_turn: TurnContext, prev: "TurnContext | None",
                                  state: ElianaState):
    """ORDINARY_OVERLAP: Eliana keeps the floor. Yield a short in-character
    pushback, then RESUME `prev`'s original response from where delivery
    stopped (backed up to the last sentence boundary). `ack_turn` creates no
    conversational turn of its own — prev's history entry / evaluator are
    whatever the pump commits, untouched by this."""
    print("[OVERLAP] user interrupted active assistant turn", flush=True)
    if prev is not None and prev.trace is not None:
        prev.trace.mark("overlap.detected", by=ack_turn.request_id)
    trace.mark("overlap.detected", prev_turn=(prev.request_id if prev else None))

    pushback = _overlap_pushback()
    print("[OVERLAP] Eliana retains floor", flush=True)
    trace.mark("overlap.retains_floor")
    if prev is not None:
        prev.interrupted = False   # this overlap consumes the signal
    yield pushback

    if prev is None:
        return

    consumed = len(prev.response_buffer)
    so_far = "".join(prev.response_buffer[:consumed])
    resume_at = _sentence_boundary_before(so_far, prev.delivered_chars)
    tail = so_far[resume_at:]
    resumed = False
    if tail.strip():
        resumed = True
        print("[OVERLAP] original response resumed", flush=True)
        if prev.trace is not None:
            prev.trace.mark("overlap.resumed", from_char=resume_at)
        trace.mark("overlap.resumed", from_char=resume_at)
        prev.delivered_chars = len(so_far)
        yield " " + tail

    # keep streaming any still-arriving chunks of the ORIGINAL response
    while not prev.stream_done or consumed < len(prev.response_buffer):
        if consumed < len(prev.response_buffer):
            piece = prev.response_buffer[consumed]
            consumed += 1
            prev.delivered_chars += len(piece)
            if not resumed:
                resumed = True
                print("[OVERLAP] original response resumed", flush=True)
                trace.mark("overlap.resumed")
            yield piece
            continue
        await asyncio.sleep(0.02)

    trace.mark("overlap.complete", resumed=resumed)


async def _run_greeting(turn: TurnContext, state: ElianaState):
    """§6: Hume's synthetic 'Speak your greeting to the user.' is a bootstrap
    event, NOT user speech. Generate a real greeting, but do NOT feed the
    fake user text to memory/user-model/narrative/evaluator."""
    ec = eliana_conversational
    turn.route = "GREETING"
    trace.mark("route.forced", mode="GREETING")
    bundle = await _crit_to_thread(
        eliana_context.build_context, "GREETING", "", state.history, None)
    _log_context(bundle)
    seed = eliana_prompts.GREETING_SEED
    system_prompt = await _crit_to_thread(
        ec.build_streaming_generation, seed, bundle.history_pairs,
        {"memory_section": bundle.memory_section, "last_feedback": bundle.evaluator_feedback},
        bundle.sensitivities, None, None, bundle.affect,
    )
    _cm = ec.conversational_model()
    trace.span_start("final_llm", streamed=True, max_tokens=400,
                     model_alias=_cm["alias"], provider=_cm["provider"], model=_cm["model"])
    parts, first = [], True
    async for delta in _aiter_sync_gen(lambda: ec.stream_model(system_prompt, seed, 400)):
        if first:
            trace.mark("final_llm.first_token", streamed=True)
            first = False
        parts.append(delta)
        yield delta
    greeting = "".join(parts).strip() or "Hey — I'm here."
    trace.span_end("final_llm", streamed=True, chars=len(greeting))
    turn.response = greeting
    turn.status = "committed"
    # Eliana remembers she greeted (continuity) — an assistant-only canonical
    # turn, mode=GREETING. The synthetic "Speak your greeting" control string
    # never enters the ledger. No evaluator / no memory distillation.
    try:
        a = state.history.commit_assistant(greeting, mode="GREETING", status="greeting",
                                           request_ids=[turn.request_id])
        turn.canonical_assistant_id = a.id
    except Exception as e:
        print(f"[HISTORY] greeting commit failed (non-fatal): {e}", flush=True)
    trace.mark("greeting.no_evaluator")


async def _run_thinking(turn: TurnContext, state: ElianaState, ack: bool,
                        recover_objective: bool = False):
    """Thinking activity. Short transition ACK (no model call, NOT persisted as
    dialogue), then the deliberate pipeline STREAMING only the final visible
    answer, then the off-path Thinking evaluator + phi update.

    `recover_objective` (auto-escalation + mid-response 'use thinking mode',
    NOT the manual /think prefix): the message stays as the user said it; if it
    is a bare mode-control phrase ('can you use thinking mode for this?'),
    THINKING resolves the referent from the CANONICAL DIALOGUE it is handed —
    we do NOT rewrite the utterance into a guessed old question. An explicit
    subject in the request ('use thinking mode and analyze X') wins. The
    escalation_objective / active_objective heuristic is used ONLY when
    canonical history has no substantive user turn (empty / corrupted).
    eliana_thinking.py / Phi are untouched.
    """
    turn.route = "THINKING"
    trace.mark("route.forced", mode="THINKING")
    # commit the user turn FIRST so the just-abandoned substantive question is
    # visible to THINKING as prior (unanswered) dialogue; the escalation turn
    # itself is the trailing pending turn that recent() excludes.
    _commit_user_turn(turn, state, mode="THINKING")
    if not _committed(turn):
        return

    bundle = await _crit_to_thread(_make_context, "THINKING", turn, state)
    if not _committed(turn):
        return

    subject = thinking_request_subject(turn.raw_text) if recover_objective else None
    gen_message, src = eliana_context.resolve_thinking_objective(
        turn.raw_text, state.history, bundle.conversation_state,
        explicit_subject=subject,
        escalation_objective=getattr(turn, "escalation_objective", None))
    bundle.escalation_source = src
    _log_context(bundle, extra=f"escalation_source={src}")
    print(f"[THINKING] escalation source={src}", flush=True)
    print(f"[THINKING] current={turn.raw_text!r}"
          + (f"  gen_message={gen_message!r}" if gen_message != turn.raw_text else ""), flush=True)
    trace.mark("thinking.objective", source=src,
               rewritten=(gen_message != turn.raw_text))

    if ack:
        ack_text = acknowledgment("THINKING")
        trace.mark("ack.emitted", kind="THINKING", text=ack_text)
        yield ack_text
    if not _committed(turn):
        return

    _tr = turn.trace
    src_ids = [i for i in (turn.canonical_user_id,) if i]
    trace.span_start("thinking_pipeline")
    parts = []
    spoke_any = False
    async for frag in _aiter_sync_gen(lambda: eliana_thinking.stream_thinking(
            gen_message, bundle.history_pairs, _tr,
            retrieved=bundle.retrieved, evaluator_feedback=bundle.evaluator_feedback,
            source_turn_ids=src_ids)):
        if turn.status in ("superseded", "force_interrupted", "cancelled"):
            trace.mark("thinking.aborted", status=turn.status)
            return
        if not frag:
            continue
        parts.append(frag)
        if not spoke_any:
            spoke_any = True
            yield (" " if ack else "") + frag
        else:
            yield frag
    trace.span_end("thinking_pipeline")
    if not _committed(turn):
        return

    answer = "".join(parts).strip() or "I don't have an answer to give here."
    turn.response = answer
    turn.status = "committed"
    try:
        a = state.history.commit_assistant(answer, mode="THINKING",
                                           request_ids=[turn.request_id])
        turn.canonical_assistant_id = a.id
    except Exception as e:
        print(f"[HISTORY] thinking commit failed (non-fatal): {e}", flush=True)

    trace.mark("evaluator.deferred")
    turn.pending_eval = _spawn_bg(
        _offpath_to_thread(eliana_thinking.run_pending_finalize),
        name=f"finalize-thinking-{_tr.turn_id if _tr else '?'}",
    )
    state.pending_post_turn = turn.pending_eval


async def _run_registered_game(turn: TurnContext, entry: dict, state: ElianaState):
    """§8/§9 fast path: ACK -> direct launch (NO Claude Agent) -> COMPLETE
    reflecting the actual result."""
    turn.route = "TASK_FAST"
    trace.mark("route.forced", mode="TASK_FAST", action=entry["display_name"])
    _commit_user_turn(turn, state, mode="TASK_FAST")
    ack = acknowledgment("TASK")
    trace.mark("ack.emitted", kind="TASK", text=ack)
    yield ack

    trace.span_start("executor", kind="registered_steam_game")
    running = await asyncio.to_thread(_is_process_running, entry["process_names"])
    if running:
        status, msg = "already_running", "It's already open."
    else:
        ok, err = await asyncio.to_thread(_launch_uri, entry["launch_uri"])
        if ok:
            status, msg = "launched", random.choice(_LAUNCH_DONE)
        else:
            status, msg = "failed", f"Couldn't launch it — {err}"
    trace.span_end("executor", status=status)
    trace.mark("task.completion_emitted", status=status)
    print(f"[TASK_FAST] {entry['display_name']} -> {status}")
    yield " " + msg

    if _committed(turn):
        state.turn_version += 1
        turn.turn_version = state.turn_version
        line = f"{ack} {msg}"
        try:
            a = state.history.commit_assistant(line, mode="TASK_FAST",
                                               request_ids=[turn.request_id])
            turn.canonical_assistant_id = a.id
        except Exception as e:
            print(f"[HISTORY] task-fast commit failed (non-fatal): {e}", flush=True)
        turn.status = "committed"
        turn.response = line
    # No evaluator LLM for a trivial registered action.


async def _run_task(turn: TurnContext, session: Session, state: ElianaState, ack: bool):
    """Task activity. Registered deterministic actions take the fast path;
    everything else: ACK (instant) -> Claude Agent cognition+execution ->
    COMPLETION reflecting the actual result."""
    entry = resolve_registered_action(turn.raw_text)
    if entry is not None and entry.get("kind") == "steam_game":
        async for d in _run_registered_game(turn, entry, state):
            yield d
        return

    turn.route = "TASK"
    trace.mark("route.forced", mode="TASK")
    _commit_user_turn(turn, state, mode="TASK")
    if ack:
        ack_text = acknowledgment("TASK")
        trace.mark("ack.emitted", kind="TASK", text=ack_text)
        yield ack_text
    if not _committed(turn):
        return

    result = await run_task_turn(turn, session, state, state.task_state, defer_finalize=True)
    if not _committed(turn):
        return

    if state.task_state["active"]:
        # awaiting clarification/permission — speak the question itself and
        # record it as a delivered assistant turn (the follow-up reply pairs
        # with it).
        q = result.get("user_facing")
        if q:
            yield (" " if ack else "") + q
            try:
                a = state.history.commit_assistant(q, mode="TASK", request_ids=[turn.request_id])
                turn.canonical_assistant_id = a.id
            except Exception as e:
                print(f"[HISTORY] task clarification commit failed (non-fatal): {e}", flush=True)
        return

    # completed — speak a completion that reflects the actual outcome
    if result.get("executed"):
        completion = _phrase_completion(result.get("exec_result", ""))
    else:
        completion = result.get("user_facing") or random.choice(_TASK_DONE_GENERIC)
    trace.mark("task.completion_emitted")
    yield (" " if ack else "") + completion
    turn.status = "committed"
    turn.response = completion
    try:
        a = state.history.commit_assistant(completion, mode="TASK", request_ids=[turn.request_id])
        turn.canonical_assistant_id = a.id
    except Exception as e:
        print(f"[HISTORY] task commit failed (non-fatal): {e}", flush=True)

    trace.mark("evaluator.deferred")
    _tr = turn.trace
    turn.pending_eval = _spawn_bg(
        _offpath_to_thread(eliana_task.run_pending_finalize),
        name=f"finalize-task-{_tr.turn_id if _tr else '?'}",
    )
    state.pending_post_turn = turn.pending_eval


async def _dispatch_user_turn(turn: TurnContext, session: Session, state: ElianaState):
    text = turn.raw_text
    async with state.turn_lock:
        trace.mark("turn_lock.acquired")

        # ── manual overrides (typed CLI) — explicit, skip intent detection ──
        if text.startswith("/conversation "):
            turn.raw_text = text[len("/conversation "):]
            trace.mark("route.forced", mode="CONVERSATIONAL")
            async for d in _run_conversational(turn, state):
                yield d
            return
        if text.startswith("/think "):
            turn.raw_text = text[len("/think "):]
            trace.mark("route.forced", mode="THINKING")
            async for d in _run_thinking(turn, state, ack=False):
                yield d
            return
        if text.startswith("/task "):
            turn.raw_text = text[len("/task "):]
            trace.mark("route.forced", mode="TASK")
            async for d in _run_task(turn, session, state, ack=False):
                yield d
            return
        if text.startswith("/raw "):
            trace.mark("route.forced", mode="RAW")
            result = await session.send(text[len("/raw "):])
            print("\n--- Result ---")
            print(result)
            return

        # ── bootstrap greeting (Hume synthetic) ──
        if turn.is_bootstrap:
            async for d in _run_greeting(turn, state):
                yield d
            return

        # ── task lock: awaiting clarification/permission -> straight to Task ──
        if state.task_state["active"] and state.task_state["status"] in {"awaiting_clarification", "awaiting_permission"}:
            trace.mark("route.forced", mode="TASK_LOCK")
            async for d in _run_task(turn, session, state, ack=False):
                yield d
            return

        # ── Eden mode: freeform in-character conversation, Grok-backed. A
        # session flag, not a separate session. Skips intent escalation
        # entirely — Eden turns never trigger Task/Thinking or machine actions;
        # they flow through the SAME _run_conversational -> canonical history /
        # memory / affect pipeline, tagged mode="EDEN". ──
        if getattr(state, "eden", None) and state.eden.get("active"):
            turn.eden = True
            trace.mark("route.forced", mode="EDEN")
            async for d in _run_conversational(turn, state):
                yield d
            return

        # ── DEFAULT: conversational. Local deterministic escalation only —
        # NO classifier LLM. ──
        trace.span_start("intent_detector")
        escalation = detect_intent_escalation(text)
        if escalation is None and resolve_registered_action(text) is not None:
            escalation = "TASK"  # embedded imperative for a KNOWN action
        if escalation is None and eliana_email_task.looks_like_email_task(text):
            # _TASK_RE/_TASK_EMBEDDED_RE anchor on an imperative opener or a
            # can/could/would-you modal; "I need to email Sarah about..." is
            # neither (its lead-in isn't "I need YOU to") and would otherwise
            # fall through to CONVERSATIONAL despite unambiguously being an
            # email request — a real gap this closes narrowly (email only,
            # not a change to the general TASK grammar other actions rely on).
            escalation = "TASK"
        trace.span_end("intent_detector", result=escalation or "CONVERSATIONAL")

        if escalation == "TASK":
            print("[escalated: TASK]")
            async for d in _run_task(turn, session, state, ack=True):
                yield d
            return
        if escalation == "THINKING":
            print("[escalated: THINKING]")
            # recover_objective: a bare "use thinking mode" / "think this
            # through" reroutes the recent unresolved question; an explicit
            # "think deeply about X" uses X directly.
            async for d in _run_thinking(turn, state, ack=True, recover_objective=True):
                yield d
            return

        async for d in _run_conversational(turn, state):
            yield d


def _print_inspection(cmd: str, state: "ElianaState") -> None:
    """CLI-only continuity inspection. Prints concise views — never full private
    stores with embeddings, never full prompts."""
    import eliana_memory as _m
    try:
        if cmd == "/history":
            for t in state.history.recent(20, exclude_pending_user=False):
                tag = f"{t.role}/{t.mode or '-'}/{t.status}"
                txt = t.visible_text.replace("\n", " ")
                print(f"  [{t.id}] {tag:28} {txt[:110]}")
            print(f"  ({len(state.history.turns)} canonical turns total)")
        elif cmd == "/state":
            print(json.dumps(state.history.snapshot_state(
                _m.retrieve_pending_threads("")).as_dict(), indent=2))
        elif cmd == "/relationship":
            for e in _m.strip_embeddings(_m.load_relationship()):
                print(f"  ({e.get('confidence',0):.2f} {e.get('stability','?'):9} "
                      f"obs={e.get('observation_count',1)}) {e.get('text','')}")
        elif cmd == "/self":
            for e in _m.strip_embeddings(_m.load_self_model()):
                print(f"  ({e.get('confidence',0):.2f} {e.get('stability','?'):9} "
                      f"{e.get('kind','?')}) {e.get('text','')}")
        elif cmd == "/threads":
            for t in _m.strip_embeddings(_m.load_pending_threads()):
                print(f"  [{t.get('status','?'):9}] ({t.get('importance',0):.2f}) {t.get('topic','')}")
        elif cmd in ("/memory",):
            for e in _m.strip_embeddings(_m.load_memories())[-20:]:
                print(f"  ({e.get('confidence',0):.2f} obs={e.get('observation_count',1)}) {e.get('text','')}")
        elif cmd == "/user":
            for e in _m.strip_embeddings(_m.load_user_model()):
                print(f"  ({e.get('confidence',0):.2f} {e.get('stability','?')}) {e.get('text','')}")
        elif cmd == "/narrative":
            print("  " + (_m.load_narrative() or "(none)"))
        elif cmd == "/affect":
            import eliana_affect as _af
            print(_af.describe())
    except Exception as e:
        print(f"  [inspection error: {e}]")


async def main():
    session = Session()
    state = ElianaState()

    print("Eliana is conversational by default. She steps into TASK / THINKING on a clear cue.")
    print("Manual overrides: /conversation <text>  /think <text>  /task <text>  /raw <text>")
    print("Inspect: /history  /state  /relationship  /self  /threads  /memory  /narrative  /affect")
    print("Voice: /voice  /voice <name>\n")

    try:
        while True:
            # input() on a thread so the event loop stays free to run the
            # previous turn's off-path evaluator during the user's think-time
            instruction = await asyncio.to_thread(input, "\nInstruction (or 'quit'): ")
            if instruction.lower() == "quit":
                break
            if not instruction.strip():
                continue

            cmd = instruction.strip().lower()
            if cmd == "/voice" or cmd.startswith("/voice "):
                import eliana_voice
                print(await eliana_voice.handle_voice_command(instruction))
                continue
            if cmd in ("/history", "/state", "/relationship", "/self", "/threads",
                       "/memory", "/user", "/narrative", "/affect"):
                _print_inspection(cmd, state)
                continue

            print("Working...\n")

            # Consume the streaming turn, printing tokens as they arrive.
            spoke = False
            async for delta in process_user_turn(instruction, session, state):
                if not delta:
                    continue
                if not spoke:
                    print("Eliana: ", end="", flush=True)
                    spoke = True
                print(delta, end="", flush=True)
            if spoke:
                print()
    finally:
        await session.close()


async def main_voice():
    """Voice entrypoint: python executor.py --voice. Typed input keeps
    working normally (python executor.py) — voice mode is opt-in, never
    mandatory, and never starts a microphone/Hume connection on its own."""
    import eliana_voice
    session = Session()
    state = ElianaState()
    try:
        await eliana_voice.run_voice_mode(session, state)
    finally:
        await session.close()


async def main_ui():
    """Web entrypoint: python executor.py --ui. Starts the Eliana V-Model
    interface (eliana_ui.py) — a read-only view layer over THIS same
    Session + ElianaState. Text and browser-voice turns both reach
    process_user_turn(); the CLI / Hume paths are untouched and this never
    starts a microphone or a Hume connection."""
    import eliana_ui
    session = Session()
    state = ElianaState()
    try:
        await eliana_ui.run_ui_mode(session, state)
    finally:
        await session.close()


async def main_clm_server():
    """Bootstrap entrypoint: python executor.py --clm-server. Brings up
    ONLY the local CLM HTTP endpoint (the same one --voice uses) with no
    Hume connection and no HUME_CONFIG_ID requirement, so a tunnel has
    something live to point at while you create your first Hume EVI
    config in the dashboard. See CLAUDE.md's one-time Hume setup."""
    import eliana_voice
    session = Session()
    state = ElianaState()
    try:
        await eliana_voice.run_clm_server_only(session, state)
    finally:
        await session.close()


def _parse_model_arg(argv) -> Optional[str]:
    """--model <alias> or --model=<alias>. Selects the CONVERSATIONAL preset
    only (Thinking / Task / evaluator / embeddings unaffected)."""
    for i, a in enumerate(argv):
        if a == "--model" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--model="):
            return a.split("=", 1)[1]
    return None


if __name__ == "__main__":
    _alias = _parse_model_arg(sys.argv)
    try:
        _alias, _preset = eliana_conversational.set_conversational_model(_alias)
    except KeyError as e:
        _avail = ", ".join(eliana_conversational.CONVERSATIONAL_MODELS)
        print(f"Unknown conversational model preset {e.args[0]!r}.\nAvailable: {_avail}")
        sys.exit(2)
    print(f"[MODEL] Conversational: {_alias} -> {_preset['provider']} / {_preset['model']}")
    _evm = eliana_conversational.evaluator_model()
    print(f"[MODEL] Evaluator/consolidation: {_evm['provider']} / {_evm['model']}   "
          f"Thinking/Task: {eliana_thinking.MODEL_PROVIDER} / "
          f"{eliana_thinking.GROK_MODEL if eliana_thinking.MODEL_PROVIDER == 'grok' else eliana_thinking.OPENAI_MODEL if eliana_thinking.MODEL_PROVIDER == 'openai' else eliana_thinking.CLAUDE_MODEL}")
    print("[MODEL] (2026-09-07: OpenAI + Anthropic credit-blocked -> Grok defaults; "
          "revert: ELIANA_DEFAULT_MODEL / ELIANA_DEFAULT_EVALUATOR / ELIANA_MODEL_PROVIDER. "
          "Embeddings: OpenAI attempt -> lexical fallback, unchanged.)")

    if "--voice" in sys.argv:
        asyncio.run(main_voice())
    elif "--clm-server" in sys.argv:
        asyncio.run(main_clm_server())
    elif "--ui" in sys.argv:
        asyncio.run(main_ui())
    else:
        asyncio.run(main())