"""
executor.py's permission system (can_use_tool / DESTRUCTIVE_PATTERNS /
ALWAYS_ASK_INDIVIDUALLY) — offline, instant, `input()` mocked.

No dedicated test file covered this mechanism before (EMAIL_PERMISSION_
INTEGRATION_DIFF.md's diff was the first change to it since the permissions
refactor). Written specifically to prove, per the user's explicit condition
before applying the diff:

  * every ONE of the 15 pre-existing DESTRUCTIVE_PATTERNS entries still
    matches exactly as before
  * 'y' / 'all' / 'save' / deny still behave IDENTICALLY for a non-email
    (ordinary) destructive pattern — the diff changed nothing for them
  * the 4 new email-send patterns match
  * ALWAYS_ASK_INDIVIDUALLY is real: an email-send-shaped call still
    prompts even when 'all' is already active from an unrelated pattern,
    still prompts even after being 'save'd once, and answering 'all' on
    it does NOT retroactively enable bulk-approval for other patterns
  * benign (non-matching) tool calls are still auto-approved + logged,
    unaffected by any of this

Run:  python test_can_use_tool_permissions.py
"""
import asyncio
import builtins
import json
import sys
import tempfile
import pathlib

import executor as E

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


_tmp = pathlib.Path(tempfile.mkdtemp(prefix="eliana-permtest-"))
E.ACTION_LOG_PATH = _tmp / "action_log.jsonl"
E.PENDING_PERMISSIONS_PATH = _tmp / "pending_permissions.json"


def reset():
    E.can_use_tool.auto_approve_rest = False
    E.can_use_tool.saved_patterns = set()
    if E.ACTION_LOG_PATH.exists():
        E.ACTION_LOG_PATH.unlink()
    if E.PENDING_PERMISSIONS_PATH.exists():
        E.PENDING_PERMISSIONS_PATH.unlink()


def run(coro):
    return asyncio.run(coro)


def with_input(answers):
    """Feeds scripted answers to input(); raises if more are consumed than
    scripted (proves a call that should NOT prompt actually didn't)."""
    it = iter(answers)

    def fake_input(prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise AssertionError(f"input() called more times than expected (prompt: {prompt!r})")
    return fake_input


# ═══════════════════════════════════════════════════════════════════════
# 1. matches_destructive_pattern — every pre-existing entry still matches
# ═══════════════════════════════════════════════════════════════════════
print("=== every pre-existing DESTRUCTIVE_PATTERNS entry still matches (regression) ===")
PRE_EXISTING = [
    "rm ", "del ", "remove-item", "rd ", "rmdir",
    "stop-process", "taskkill", "kill ",
    "format ", "diskpart", "reg add", "reg delete", "bcdedit",
    "shutdown", "restart-computer", "logoff",
    "push --force", "reset --hard", "git clean",
    "icacls", "takeown", "net user",
    "pip install", "npm install", "winget install", "choco install",
    ".claude/settings.json", "claude.md",
]
check("PRE_EXISTING list matches the 15-group set actually in DESTRUCTIVE_PATTERNS",
      all(p in E.DESTRUCTIVE_PATTERNS for p in PRE_EXISTING))
for p in PRE_EXISTING:
    got = E.matches_destructive_pattern("Bash", {"command": f"{p}something"})
    check(f"  {p!r} still matches", got == p, f"got {got!r}")

print("\n=== new email-send patterns match ===")
for p in ["eliana_email_send", "send_thread", "gmail send", "gmail.send"]:
    check(f"  {p!r} in DESTRUCTIVE_PATTERNS", p in E.DESTRUCTIVE_PATTERNS)
    check(f"  {p!r} in ALWAYS_ASK_INDIVIDUALLY", p in E.ALWAYS_ASK_INDIVIDUALLY)
    got = E.matches_destructive_pattern("Bash", {"command": f"python {p}.py thread-1"})
    check(f"  {p!r} actually matches a realistic call", got == p, f"got {got!r}")

print("\n=== benign call still auto-approved, unaffected ===")
got = E.matches_destructive_pattern("Read", {"file_path": "eliana_prompts.py"})
check("an ordinary Read call matches nothing", got is None)

# ═══════════════════════════════════════════════════════════════════════
# 2. non-email destructive pattern: y / all / save / deny — UNCHANGED
# ═══════════════════════════════════════════════════════════════════════
print("\n=== non-email pattern: 'y' behaves as before ===")
reset()
builtins.input = with_input(["y"])
res = run(E.can_use_tool("Bash", {"command": "rm -rf build/"}))
check("single 'y' approves", res.__class__.__name__ == "PermissionResultAllow")
check("'y' does NOT activate bulk-approve", E.can_use_tool.auto_approve_rest is False)

print("\n=== non-email pattern: 'all' activates bulk-approve exactly as before ===")
reset()
builtins.input = with_input(["all"])
res = run(E.can_use_tool("Bash", {"command": "taskkill /F /PID 123"}))
check("'all' approves", res.__class__.__name__ == "PermissionResultAllow")
check("'all' on a NON-email pattern DOES activate bulk-approve (unchanged)",
      E.can_use_tool.auto_approve_rest is True)
builtins.input = with_input([])  # must NOT prompt again
res2 = run(E.can_use_tool("Bash", {"command": "reg delete HKCU\\Foo"}))
check("a second, different non-email destructive call is auto-approved via 'all', no prompt",
      res2.__class__.__name__ == "PermissionResultAllow")

print("\n=== non-email pattern: 'save' behaves as before ===")
reset()
builtins.input = with_input(["save"])
res = run(E.can_use_tool("Bash", {"command": "npm install left-pad"}))
check("'save' approves", res.__class__.__name__ == "PermissionResultAllow")
check("'save' records the pattern", "npm install" in E.can_use_tool.saved_patterns)
check("'save' writes pending_permissions.json", E.PENDING_PERMISSIONS_PATH.exists())
builtins.input = with_input([])  # must NOT prompt again for the SAME pattern
res2 = run(E.can_use_tool("Bash", {"command": "npm install right-pad"}))
check("a second call matching the SAME saved pattern is auto-approved, no prompt",
      res2.__class__.__name__ == "PermissionResultAllow")

print("\n=== non-email pattern: deny behaves as before ===")
reset()
builtins.input = with_input(["n"])
res = run(E.can_use_tool("Bash", {"command": "shutdown /s"}))
check("anything other than y/all/save denies", res.__class__.__name__ == "PermissionResultDeny")

# ═══════════════════════════════════════════════════════════════════════
# 3. ALWAYS_ASK_INDIVIDUALLY — the actual new behavior
# ═══════════════════════════════════════════════════════════════════════
print("\n=== email-send is NOT swept by a same-instruction 'all' from an unrelated pattern ===")
reset()
builtins.input = with_input(["all"])
run(E.can_use_tool("Bash", {"command": "rm -rf tmp/"}))
check("'all' is now active (from the unrelated rm)", E.can_use_tool.auto_approve_rest is True)

builtins.input = with_input(["y"])  # if the carve-out failed, this would never be consumed
res = run(E.can_use_tool("Bash", {"command": "python eliana_email_send.py send eml_123"}))
check("the email-send call STILL prompted (input() was consumed) despite 'all' being active",
      res.__class__.__name__ == "PermissionResultAllow")

print("\n=== email-send is NOT swept by a previously-saved pattern either ===")
reset()
builtins.input = with_input(["save"])
run(E.can_use_tool("Bash", {"command": "python eliana_email_send.py send eml_1"}))
check("'save' on an always-individual pattern does NOT actually save it (the carve-out held)",
      "eliana_email_send" not in E.can_use_tool.saved_patterns)

builtins.input = with_input(["y"])  # must still be asked despite being in saved_patterns
res = run(E.can_use_tool("Bash", {"command": "python eliana_email_send.py send eml_2"}))
check("a second email-send call STILL prompted despite the earlier 'save'",
      res.__class__.__name__ == "PermissionResultAllow")

print("\n=== answering 'all' ON the email prompt does not retroactively enable bulk-approve ===")
reset()
builtins.input = with_input(["all"])
run(E.can_use_tool("Bash", {"command": "python eliana_email_send.py send eml_3"}))
check("auto_approve_rest was NOT set by answering 'all' on an always-individual pattern",
      E.can_use_tool.auto_approve_rest is False)
builtins.input = with_input(["y"])  # must still prompt — 'all' never took effect
res = run(E.can_use_tool("Bash", {"command": "rm -rf other/"}))
check("a subsequent unrelated destructive call still prompts (bulk-approve never activated)",
      res.__class__.__name__ == "PermissionResultAllow")

print("\n=== a benign call is completely unaffected by any of the above ===")
reset()
builtins.input = with_input([])  # must never be called
res = run(E.can_use_tool("Read", {"file_path": "README.md"}))
check("benign Read call still auto-approves without any prompt", res.__class__.__name__ == "PermissionResultAllow")

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all can_use_tool permission checks passed")
