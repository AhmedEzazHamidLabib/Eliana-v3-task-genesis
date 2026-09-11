"""
eliana_gmail_client.py — the scope gate, offline (no real Gmail/API calls).

UPDATED 2026-09-11: SCOPES now includes gmail.send (explicit user
authorization, after reviewing the real extracted style profile — see
JARVIS_EMAIL_HITL_DESIGN.md Phase 2). This file was rewritten, not
patched, to test the CURRENT reality: _has_send_scope() is a real,
mechanical check of SCOPES membership, not a hardcoded assumption either
way — proven by flipping SCOPES both directions and confirming the gate
tracks it exactly. send_message() itself is exercised with a mocked
Gmail service (no real network call) to confirm it now actually attempts
to send once the scope guard passes — this file only proves the SCOPE
guard; the send-side content-hash approval guard (eliana_email_send.py's
independent gate) is what actually authorizes any real transmission — see
test_email_send_gate.py and test_email_send_permission_integration.py.

Run:  python test_gmail_client_scope_gate.py
"""
import sys

import eliana_gmail_client as G

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


print("=== SCOPES reflects the current, explicitly authorized state ===")
check("SCOPES includes gmail.readonly",
      "https://www.googleapis.com/auth/gmail.readonly" in G.SCOPES)
check("SCOPES includes gmail.send (authorized 2026-09-11)",
      "https://www.googleapis.com/auth/gmail.send" in G.SCOPES)
check("SCOPES requests exactly these two — nothing broader "
      "(no gmail.modify, gmail.compose, mail.google.com, etc.)",
      set(G.SCOPES) == {"https://www.googleapis.com/auth/gmail.readonly",
                        "https://www.googleapis.com/auth/gmail.send"},
      str(G.SCOPES))
check("_has_send_scope() is True given the current SCOPES", G._has_send_scope() is True)

print("\n=== the gate is a real, mechanical check — proven both directions ===")
_orig = G.SCOPES
try:
    G.SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
    check("removing gmail.send from SCOPES flips the gate closed",
          G._has_send_scope() is False)
    try:
        G.send_message(service=None, to="x@example.com", subject="s", body="b")
        check("send_message refuses when SCOPES lacks gmail.send", False)
    except PermissionError:
        check("send_message refuses when SCOPES lacks gmail.send", True)
finally:
    G.SCOPES = _orig
check("SCOPES restored to the real authorized state", G.SCOPES == _orig)
check("_has_send_scope() is True again", G._has_send_scope() is True)

print("\n=== send_message actually attempts to send once the scope guard passes ===")


class _FakeMessages:
    def __init__(self):
        self.sent = []

    def send(self, userId, body):
        self.sent.append(body)
        class _Req:
            def execute(_self):
                return {"id": "fake-id-1"}
        return _Req()

    def get(self, userId, id, format, metadataHeaders=None):
        class _Req:
            def execute(_self):
                return {"payload": {"headers": [{"name": "Message-ID", "value": "<fake@mail>"}]}}
        return _Req()


class _FakeUsers:
    def __init__(self):
        self._messages = _FakeMessages()

    def messages(self):
        return self._messages


class _FakeService:
    def __init__(self):
        self._users = _FakeUsers()

    def users(self):
        return self._users


svc = _FakeService()
result = G.send_message(svc, "person@example.com", "Subject line", "Body text")
check("send_message no longer refuses on the scope guard (it's satisfied)", result.get("sent") is True)
check("the fake Gmail service actually received exactly one send() call",
      len(svc._users._messages.sent) == 1)

print()
if fails:
    print(f"{fails} FAILED")
    sys.exit(1)
print("all gmail-client scope-gate checks passed")
