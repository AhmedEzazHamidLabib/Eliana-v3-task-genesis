# Email-send permission integration — proposed `executor.py` diff (NOT applied)

Per your explicit condition: nothing in this file is applied. This is the
diff for your review. `eliana_email_send.py`'s `send_thread()` stays hard-
blocked (`_PERMISSION_INTEGRATION_WIRED = False`) until you approve this
and I actually apply it — see `eliana_email_send.py`'s own docstring.

**Correction reminder** (already flagged in-conversation, restated here for
the record): the file that matters is `executor.py`, not
`.claude/settings.local.json`. That file governs this Claude Code session's
own tool permissions — unrelated to Eliana/JARVIS at runtime. It is not
touched by this diff at all.

## Why a diff is needed here, not optional

I checked what happens with NO change at all. `ALLOWED_TOOLS`
(`executor.py:118`) is `["Bash(start:*)", "Bash(Start-Process:*)", "Read",
"Glob", "Grep"]` — a general `Bash` call to run `eliana_email_send.py` is
**not** in that list, so it reaches `can_use_tool`. There, if it doesn't
match anything in `DESTRUCTIVE_PATTERNS`, the existing rule is:

```python
if pattern is None:
    log_action(tool_name, tool_input, decision="auto-approved (no destructive pattern matched)")
    return PermissionResultAllow(updated_input=tool_input)
```

**So without this diff, a Bash call shaped like an email send would be
auto-approved and merely logged — not asked.** Adding a pattern isn't
optional caution, it's required to get the "always ask" behavior you'd
expect at all.

## The diff

### 1. `DESTRUCTIVE_PATTERNS` — add one line

```diff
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
+    # JARVIS email sending (JARVIS_EMAIL_HITL_DESIGN.md) — ALWAYS ask, no
+    # exceptions. Distinct in kind from everything above: every other
+    # pattern here is REVERSIBLE-ish or purely local (a deleted file can be
+    # restored, a killed process restarted); a sent email reaches a real
+    # person and cannot be unsent. Matches the tool-call shape regardless
+    # of how it's invoked (direct Bash, a future dedicated tool).
+    "eliana_email_send", "send_thread", "gmail send", "gmail.send",
 ]
```

Every existing pattern's own matching is byte-identical — this is a pure
append to the list, nothing removed or reordered, nothing about how
`matches_destructive_pattern()` evaluates the OTHER 15 patterns changes.

### 2. A carve-out so email-send can never be swept by `'all'` or `'save'`

This is the part that's new thinking, not just "add a pattern," and the
part I want you to look at closely. Today, `'all'` approves the matched
prompt **and every remaining destructive prompt for the rest of that one
instruction**. That's reasonable for, say, a task that touches several
files and deletes a few along the way — but it means if a single JARVIS
instruction happened to trigger an unrelated destructive prompt (a `git
reset --hard`, say) AND a drafted email send later in the same
instruction, typing `'all'` on the first one would silently also approve
the email — never showing you the actual email content at all. Given
sending reaches an outward, unrecoverable action, I don't think that's an
acceptable exposure for this one category, so I'm proposing a second,
narrower carve-out on top of the `DESTRUCTIVE_PATTERNS` entry:

```diff
+# Patterns that must ALWAYS ask INDIVIDUALLY — never swept by 'all', never
+# eligible for 'save'. A strict subset of DESTRUCTIVE_PATTERNS reserved for
+# outward-facing, unrecoverable actions, where a bulk-approve granted for
+# an unrelated destructive prompt earlier in the same instruction must
+# never silently also cover this. Keep this list short and deliberate.
+ALWAYS_ASK_INDIVIDUALLY = [
+    "eliana_email_send", "send_thread", "gmail send", "gmail.send",
+]
+
+
 async def can_use_tool(tool_name: str, tool_input: dict, context=None):
     ...
     pattern = matches_destructive_pattern(tool_name, tool_input)

     if pattern is None:
         log_action(tool_name, tool_input, decision="auto-approved (no destructive pattern matched)")
         return PermissionResultAllow(updated_input=tool_input)

-    if can_use_tool.auto_approve_rest:
+    always_individual = pattern in ALWAYS_ASK_INDIVIDUALLY
+
+    if can_use_tool.auto_approve_rest and not always_individual:
         print(f"[auto-approved: {tool_name}] (matched destructive pattern {pattern!r}, but 'all' is active for this task)")
         log_action(tool_name, tool_input, decision=f"auto-approved via 'all' (matched {pattern!r})")
         return PermissionResultAllow(updated_input=tool_input)

-    if pattern in can_use_tool.saved_patterns:
+    if pattern in can_use_tool.saved_patterns and not always_individual:
         print(f"[auto-approved: {tool_name}] (matched destructive pattern {pattern!r}, previously saved for this task)")
         log_action(tool_name, tool_input, decision=f"auto-approved via saved pattern {pattern!r}")
         return PermissionResultAllow(updated_input=tool_input)

     print(f"\n[Permission needed] Claude Code wants to use: {tool_name}")
     print(f"Details: {tool_input}")
     print(f"Matched destructive pattern: {pattern!r}")
+    if always_individual:
+        print("(this action type always asks individually — 'all'/'save' do not apply to it)")
     answer = input("Allow this? (y / all / save / n): ").strip().lower()

     if answer == "all":
-        can_use_tool.auto_approve_rest = True
+        if not always_individual:
+            can_use_tool.auto_approve_rest = True
         log_action(tool_name, tool_input, decision=f"approved by user, 'all' activated (matched {pattern!r})")
         return PermissionResultAllow(updated_input=tool_input)
     if answer == "save":
-        can_use_tool.saved_patterns.add(pattern)
-        save_pending_permission(tool_name, tool_input, pattern)
+        if not always_individual:
+            can_use_tool.saved_patterns.add(pattern)
+            save_pending_permission(tool_name, tool_input, pattern)
         log_action(tool_name, tool_input, decision=f"approved by user, saved pattern {pattern!r} for review")
         return PermissionResultAllow(updated_input=tool_input)
     if answer == "y":
         log_action(tool_name, tool_input, decision=f"approved by user (matched {pattern!r})")
         return PermissionResultAllow(updated_input=tool_input)

     log_action(tool_name, tool_input, decision=f"denied by user (matched {pattern!r})")
     return PermissionResultDeny(message="Denied by user.")
```

**What this changes for every OTHER pattern (`rm `, `taskkill`, `pip
install`, etc.): nothing.** `always_individual` is `False` for all of them
(`pattern in ALWAYS_ASK_INDIVIDUALLY` only matches the 4 new email-send
strings), so every existing `if ... and not always_individual:` branch
behaves exactly as `if ...:` did before for those 15 other patterns — same
auto-approve-via-'all', same save-for-later, same single-`y` approval, same
log lines. The ONLY behavioral change for anything pre-existing is: typing
`answer == "y"` for a single email-send prompt still works exactly as
before (still one-time approval for that one call) — `'all'` and `'save'`
just stop being able to reach it. If you'd rather NOT add this carve-out
and accept that `'all'` from an unrelated earlier prompt could sweep an
email send too, say so and I'll drop piece 2 and keep only piece 1 — the
`DESTRUCTIVE_PATTERNS` entry alone is still a real improvement over today
(auto-approved) even without the carve-out.

## What this diff does NOT do

- Does not touch `.claude/settings.local.json` at all.
- Does not register email-send as an actual MCP tool or wire
  `eliana_email_send.py` into `executor.py`'s `Session`/`ClaudeSDKClient` —
  that's a separate, later piece of work (giving Eliana's TASK-mode agent
  an actual callable capability). This diff only makes sure that WHEN that
  wiring happens, whatever shape the call takes (direct Bash to the script,
  or a dedicated tool later), the phrase-matching in `can_use_tool` already
  catches it and asks — the guardrail exists ahead of the capability, not
  after.
- Does not change `ALLOWED_TOOLS`, `matches_destructive_pattern()`'s
  matching algorithm, `log_action()`, `save_pending_permission()`, or any
  other pattern's entry.

## Status

Not applied. Waiting on your review of both pieces (the append-only
`DESTRUCTIVE_PATTERNS` line, and the `ALWAYS_ASK_INDIVIDUALLY` carve-out)
before either lands in `executor.py`, and before `eliana_email_send.py`'s
`_PERMISSION_INTEGRATION_WIRED` flips to `True`.
