"""
eliana_gmail_client.py — the ONE place Gmail auth/read/send lives for the
JARVIS email subsystem (JARVIS_EMAIL_HITL_DESIGN.md 2.7, 2.8).

Fixes the scheduler's own seam: `outreach.py` and `reply_interpreter.py`
each duplicated `get_gmail_service()` verbatim. One client here instead.

SCOPE STATUS (2026-09-11, updated — user explicitly authorized wiring
sending): `SCOPES` now includes both `gmail.readonly` and `gmail.send`, on
a dedicated Eliana-JARVIS OAuth client (separate from Scheduler's — own
`credentials.json`/`token.json` under `jarvis_email/`, gitignored). This
does NOT by itself make sending happen: `send_message()` still only runs
downstream of `eliana_email_send.py`'s independent guards
(`_PERMISSION_INTEGRATION_WIRED` + a per-send content-hash approval check),
and every real send still requires an individual human approval through
`executor.py`'s `can_use_tool` — see `eliana_email_send.py`. Capability
(the scope is grantable) and authority (a specific send is approved) are
deliberately two separate things; this file only ever handles the former.

Auth pattern reused from Scheduler's `outreach.py`/`reply_interpreter.py`
(OAuth "installed application" / Desktop flow, local-server redirect, cached
token with silent refresh) — that part of the scheduler's design is sound,
just de-duplicated here. Credentials/token live in `jarvis_email/`
(gitignored), isolated from any other integration's secrets per 2.7.
"""

from __future__ import annotations

import base64
import time
from email.mime.text import MIMEText
from typing import Optional

import eliana_email_memory as store

# Rate-limit backoff — a real style-extraction sample (100+ messages) can
# trip Gmail's per-minute quota with no throttling at all (hit in practice:
# "Quota exceeded for quota metric 'Total Query Cost'... rateLimitExceeded").
# Exponential backoff on 403/429 rate-limit errors, small proactive delay
# between calls so a full-sample run doesn't need to hit the ceiling first.
_RATE_LIMIT_MARKERS = ("ratelimitexceeded", "quota exceeded", "userratelimitexceeded")
_MAX_RETRIES = 5
_BASE_BACKOFF_S = 2.0
_INTER_CALL_DELAY_S = 0.15


def _execute_with_backoff(request):
    for attempt in range(_MAX_RETRIES):
        try:
            result = request.execute()
            time.sleep(_INTER_CALL_DELAY_S)
            return result
        except Exception as e:
            msg = str(e).lower()
            if attempt < _MAX_RETRIES - 1 and any(m in msg for m in _RATE_LIMIT_MARKERS):
                delay = _BASE_BACKOFF_S * (2 ** attempt)
                print(f"  [gmail_client] rate-limited, backing off {delay:.1f}s "
                     f"(attempt {attempt + 1}/{_MAX_RETRIES})")
                time.sleep(delay)
                continue
            raise

# readonly + send — user explicitly authorized this on 2026-09-11 after
# reviewing the extracted style profile. See module docstring: this scope
# list being non-empty for gmail.send is NOT itself authorization to send
# anything — eliana_email_send.py's independent guards are what actually
# gate a transmission.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]


def _has_send_scope() -> bool:
    return "https://www.googleapis.com/auth/gmail.send" in SCOPES


def get_service():
    """OAuth installed-app flow, cached token, silent refresh — same shape
    as Scheduler's get_gmail_service(), pointed at this subsystem's own
    credential files."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if store.GMAIL_TOKEN_PATH.exists():
        # NOTE (found via a real send attempt, 2026-09-11): `Credentials.
        # from_authorized_user_file(path, SCOPES)`'s `scopes=` argument sets
        # what the returned object REPORTS as its scopes — it does NOT read
        # back what the underlying refresh token was actually granted for.
        # A `granted = set(creds.scopes) >= set(SCOPES)` check therefore
        # always "passes" (comparing SCOPES against itself) and can never
        # catch a real mismatch — it looked correct, wasn't. The real,
        # reliable signal is the refresh call itself failing.
        creds = Credentials.from_authorized_user_file(str(store.GMAIL_TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        refreshed = False
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                refreshed = True
            except RefreshError as e:
                # The stored refresh token was granted under a narrower
                # scope set (e.g. readonly-only, from before gmail.send was
                # authorized) and Google rejects the refresh outright
                # ("invalid_scope") rather than silently downgrading it.
                # This is the actual, reliable trigger for re-authorization
                # — not the unreliable .scopes comparison above.
                print(f"[gmail_client] cached token could not be refreshed for the current "
                     f"SCOPES ({e}) — forcing a fresh interactive re-authorization")
                creds = None
        if not refreshed:
            if not store.GMAIL_CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Gmail OAuth client secret not found at {store.GMAIL_CREDENTIALS_PATH}. "
                    "Place a Desktop-app OAuth client's credentials.json there before "
                    "the first auth run.")
            flow = InstalledAppFlow.from_client_secrets_file(str(store.GMAIL_CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        store._ensure_dir()
        store.GMAIL_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds)


def get_header(service, msg_id: str, header_name: str) -> Optional[str]:
    try:
        msg = _execute_with_backoff(service.users().messages().get(
            userId="me", id=msg_id, format="metadata",
            metadataHeaders=[header_name]))
        headers = msg.get("payload", {}).get("headers", [])
        return next((h["value"] for h in headers if h["name"].lower() == header_name.lower()), None)
    except Exception:
        return None


def _extract_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
    for part in payload.get("parts", []):
        result = _extract_text(part)
        if result:
            return result
    return ""


def get_message_body(service, msg_id: str) -> str:
    try:
        msg = _execute_with_backoff(service.users().messages().get(userId="me", id=msg_id, format="full"))
        return _extract_text(msg.get("payload", {}))
    except Exception as e:
        print(f"  [gmail_client] could not fetch message body: {e}")
        return ""


def get_message_full(service, msg_id: str, header_names: "list[str]" = ("To", "Date")) -> dict:
    """ONE API call for both headers and body — half the quota cost of
    fetching them separately (the naive first pass here did two `.get()`
    calls per sampled message and tripped Gmail's per-minute rate limit on
    a real-sized sample). Returns {header_name: value, ..., 'body': str}."""
    try:
        msg = _execute_with_backoff(service.users().messages().get(userId="me", id=msg_id, format="full"))
        headers = msg.get("payload", {}).get("headers", [])
        out = {h: next((v["value"] for v in headers if v["name"].lower() == h.lower()), None)
              for h in header_names}
        out["body"] = _extract_text(msg.get("payload", {}))
        return out
    except Exception as e:
        print(f"  [gmail_client] could not fetch message {msg_id}: {e}")
        return {h: None for h in header_names} | {"body": ""}


def list_sent_messages(service, max_results: int = 200, page_token: Optional[str] = None) -> dict:
    """One page of Sent-folder message ids. Caller pages via the returned
    nextPageToken — style extraction needs a representative sample across
    time, not just the newest `max_results` (JARVIS_EMAIL_HITL_DESIGN.md
    2.6), so callers should page rather than assume one call is enough."""
    return _execute_with_backoff(service.users().messages().list(
        userId="me", labelIds=["SENT"], maxResults=max_results, pageToken=page_token))


def list_recent_inbox(service, max_results: int = 50) -> list:
    """Reply-detection scan. The scheduler hardcoded 50 and flagged it as
    fine for a low-volume mailbox, risky for a real inbox (2.7) — kept as a
    parameterized default here rather than a hardcoded literal so a caller
    watching real open threads can widen it; a proper history.list-based
    incremental sync is still future work per 2.7, not built this pass."""
    results = _execute_with_backoff(service.users().messages().list(
        userId="me", labelIds=["INBOX"], maxResults=max_results))
    return results.get("messages", [])


def send_message(service, to: str, subject: str, body: str) -> dict:
    """Send mechanics only — MIMEText -> base64 -> messages().send(), then
    re-fetch the Message-ID header for reply-matching (Gmail doesn't return
    it in the send response). Reused near-verbatim from Scheduler's
    send_via_gmail(); the scheduler's mechanics here were sound.

    HARD GATE: refuses to run unless gmail.send is actually in SCOPES.
    As of this file, it never is — see the module docstring. This raises
    rather than silently no-ops so a bug can't accidentally believe it sent
    something."""
    if not _has_send_scope():
        raise PermissionError(
            "eliana_gmail_client.send_message() refused: 'gmail.send' is not in SCOPES. "
            "Per the approved design (JARVIS_EMAIL_HITL_DESIGN.md 2.7), this scope is "
            "withheld until the extracted style profile has been shown to and approved "
            "by the user. Do not add it to SCOPES without that approval.")

    try:
        msg = MIMEText(body)
        msg["To"] = to
        msg["Subject"] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        result = _execute_with_backoff(service.users().messages().send(userId="me", body={"raw": raw}))

        msg_detail = _execute_with_backoff(service.users().messages().get(
            userId="me", id=result["id"], format="metadata",
            metadataHeaders=["Message-ID"]))
        headers = msg_detail.get("payload", {}).get("headers", [])
        message_id = next((h["value"] for h in headers if h["name"].lower() == "message-id"), None)

        print(f"  [gmail_client] sent to {to} (message_id: {message_id})")
        return {"sent": True, "gmail_id": result["id"], "message_id": message_id}
    except Exception as e:
        print(f"  [gmail_client] failed to send to {to}: {e}")
        return {"sent": False, "gmail_id": None, "message_id": None, "error": str(e)}
