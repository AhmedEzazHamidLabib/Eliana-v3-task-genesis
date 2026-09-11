"""
eliana_email_state.py — the two-layer email state machine
(JARVIS_EMAIL_HITL_DESIGN.md 2.2).

Direct descendant of Scheduler's `state.py`: the same `Status` enum shape,
the same `VALID_TRANSITIONS`-dict + `transition()`-raises-on-invalid-move
enforcement (the one piece of real correctness guarantee the scheduler had).
Generalized to TWO families instead of one negotiation-only machine, decided
by the intent classifier in `eliana_email_draft.py`:

  INFORMATIONAL family — no outcome pursued, nothing to negotiate:
      DRAFT -> SENT -> CLOSED

  NEGOTIATION family — JARVIS is asking for / offering something the
  recipient could accept, decline, or counter. The scheduler's 5-state
  machine, verbatim:
      DRAFT -> PROPOSED -> {CONFIRMED, COUNTER_PROPOSED, ESCALATED}
      COUNTER_PROPOSED -> {PROPOSED, DRAFT, ESCALATED}
      ESCALATED -> {PROPOSED, CONFIRMED}
      CONFIRMED -> ()  (terminal)

A thread cannot transition into a family it doesn't belong to (e.g. an
INFORMATIONAL thread can never reach PROPOSED) — `family` is fixed at
`create_thread()` and never changes; a proposal discovered mid-conversation
becomes a NEW thread of the NEGOTIATION family (2.2), never a promotion of
the existing one.

Persistence: `eliana_email_memory.load_threads()/save_threads()` — a single
JSON dict keyed by `thread_id`, atomic-write + lock protected (the scheduler's
own `state.json` had neither).
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

import eliana_email_memory as store


class Family(str, Enum):
    INFORMATIONAL = "INFORMATIONAL"
    NEGOTIATION = "NEGOTIATION"


class Status(str, Enum):
    DRAFT = "DRAFT"
    SENT = "SENT"                          # informational only
    CLOSED = "CLOSED"                      # informational only, terminal
    PROPOSED = "PROPOSED"                  # negotiation only
    COUNTER_PROPOSED = "COUNTER_PROPOSED"  # negotiation only
    ESCALATED = "ESCALATED"                # either family
    CONFIRMED = "CONFIRMED"                # negotiation only, terminal


_INFORMATIONAL_TRANSITIONS = {
    Status.DRAFT: [Status.SENT, Status.ESCALATED],
    Status.SENT: [Status.CLOSED, Status.ESCALATED],
    Status.CLOSED: [],
    Status.ESCALATED: [Status.SENT, Status.CLOSED],
}

_NEGOTIATION_TRANSITIONS = {
    Status.DRAFT: [Status.PROPOSED],
    Status.PROPOSED: [Status.CONFIRMED, Status.COUNTER_PROPOSED, Status.ESCALATED],
    Status.COUNTER_PROPOSED: [Status.PROPOSED, Status.DRAFT, Status.ESCALATED],
    Status.ESCALATED: [Status.PROPOSED, Status.CONFIRMED],
    Status.CONFIRMED: [],
}

VALID_TRANSITIONS = {
    Family.INFORMATIONAL: _INFORMATIONAL_TRANSITIONS,
    Family.NEGOTIATION: _NEGOTIATION_TRANSITIONS,
}

TERMINAL_STATUSES = {Status.CLOSED, Status.CONFIRMED}


def get_thread(thread_id: str) -> Optional[dict]:
    return store.load_threads().get(thread_id)


def create_thread(thread_id: str, family: Family, *, contact: str = "",
                  summary: str = "", risk_tier: Optional[int] = None,
                  draft: Optional[dict] = None, instruction: str = "") -> dict:
    """Initialize a new thread in DRAFT — the only status both families
    share as a starting point. `draft` (to/subject/body) is carried on the
    record so eliana_email_send.py has something to review/send once it's
    wired — the state machine doesn't otherwise care about content.
    `instruction` (the original "what needs to be communicated" text) is
    stored so a later revision (eliana_email_calibration.py) can re-run
    drafting with the SAME original intent plus new feedback, rather than
    needing the caller to re-supply it. `draft_version` starts at 1;
    `draft_history` holds every SUPERSEDED version (current draft is never
    in this list) — see `new_draft_version()`."""
    family = Family(family)
    record = {
        "thread_id": thread_id,
        "family": family,
        "contact": contact,
        "summary": summary,
        "status": Status.DRAFT,
        "risk_tier": risk_tier,
        "draft": draft,
        "draft_version": 1,
        "draft_history": [],
        "instruction": instruction,
        "created_at": store._now_iso(),
        "updated_at": store._now_iso(),
        "history": [{"status": Status.DRAFT, "timestamp": store._now_iso(), "note": "Thread created"}],
    }
    threads = store.load_threads()
    if thread_id in threads:
        raise ValueError(f"Thread {thread_id} already exists")
    threads[thread_id] = record
    store.save_threads(threads)
    print(f"[email_state] Created thread {thread_id} ({family}) -> {Status.DRAFT}")
    return record


def new_draft_version(thread_id: str, new_draft: dict, *, risk_tier: Optional[int] = None,
                      note: str = "") -> dict:
    """Supersede the current draft with a revised one. The OLD draft is
    archived into `draft_history` (never discarded — every version stays
    inspectable), `draft_version` increments. Does NOT touch approval or
    satisfaction state itself — eliana_email_send.py / eliana_email_
    calibration.py are responsible for invalidating those on a content
    change (their own guards check the CURRENT draft/version, so a stale
    approval/satisfaction naturally stops matching once this runs)."""
    threads = store.load_threads()
    record = threads.get(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")
    old_version = int(record.get("draft_version", 1))
    if record.get("draft"):
        record.setdefault("draft_history", []).append(
            {"version": old_version, "draft": record["draft"], "superseded_at": store._now_iso(),
             "note": note})
    record["draft"] = new_draft
    record["draft_version"] = old_version + 1
    if risk_tier is not None:
        record["risk_tier"] = risk_tier
    record["updated_at"] = store._now_iso()
    threads[thread_id] = record
    store.save_threads(threads)
    print(f"[email_state] {thread_id}: draft v{old_version} -> v{record['draft_version']}" +
         (f" ({note})" if note else ""))
    return record


def transition(thread_id: str, to_status: Status, note: str = "") -> dict:
    """Raises ValueError on any move not valid for the thread's family —
    same enforcement shape as Scheduler's state.transition()."""
    threads = store.load_threads()
    record = threads.get(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")

    family = Family(record["family"])
    from_status = Status(record["status"])
    to_status = Status(to_status)

    allowed = VALID_TRANSITIONS[family].get(from_status, [])
    if to_status not in allowed:
        raise ValueError(
            f"Invalid transition for {family} thread {thread_id}: "
            f"{from_status} -> {to_status}. Allowed: {allowed}")

    record["status"] = to_status
    record["updated_at"] = store._now_iso()
    record["history"].append({"status": to_status, "timestamp": store._now_iso(), "note": note})
    threads[thread_id] = record
    store.save_threads(threads)
    print(f"[email_state] {thread_id}: {from_status} -> {to_status}" + (f" ({note})" if note else ""))
    return record


def set_counter_proposal(thread_id: str, counter_text: str) -> dict:
    """Negotiation-family only. Freeze IS the state, same as the scheduler:
    VALID_TRANSITIONS[COUNTER_PROPOSED] has no path back to autonomous
    further outreach without a human decision."""
    threads = store.load_threads()
    record = threads.get(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")
    if Family(record["family"]) != Family.NEGOTIATION:
        raise ValueError(f"set_counter_proposal only applies to NEGOTIATION threads (thread {thread_id} is {record['family']})")

    record["counter_proposal"] = {
        "text": counter_text, "received_at": store._now_iso(), "resolved": False,
    }
    threads[thread_id] = record
    store.save_threads(threads)
    return transition(thread_id, Status.COUNTER_PROPOSED, note=f"Counter-proposal received: {counter_text[:80]}")


def resolve_counter_proposal(thread_id: str, accept: bool) -> dict:
    threads = store.load_threads()
    record = threads.get(thread_id)
    if not record:
        raise ValueError(f"Thread {thread_id} not found")
    if "counter_proposal" in record:
        record["counter_proposal"]["resolved"] = True
        record["counter_proposal"]["accepted"] = accept
        threads[thread_id] = record
        store.save_threads(threads)
    if accept:
        return transition(thread_id, Status.DRAFT, note="Counter-proposal accepted — redrafting")
    return transition(thread_id, Status.PROPOSED, note="Counter-proposal rejected — re-sending original")


def is_terminal(thread_id: str) -> bool:
    record = get_thread(thread_id)
    return bool(record) and Status(record["status"]) in TERMINAL_STATUSES


def print_thread(thread_id: str) -> None:
    record = get_thread(thread_id)
    if not record:
        print(f"No thread found for {thread_id}")
        return
    print(f"\n  +- Thread ---------------------------------------")
    print(f"  |  thread_id: {record['thread_id']}")
    print(f"  |  family:    {record['family']}")
    print(f"  |  status:    {record['status']}")
    print(f"  |  contact:   {record.get('contact')}")
    print(f"  |  risk_tier: {record.get('risk_tier')}")
    if record.get("counter_proposal"):
        cp = record["counter_proposal"]
        print(f"  |  counter:   {cp['text'][:60]}...  resolved={cp['resolved']}")
    print(f"  |  history:")
    for entry in record["history"]:
        note = f" -- {entry['note']}" if entry.get("note") else ""
        print(f"  |      {entry['timestamp']}  {entry['status']}{note}")
    print(f"  +--------------------------------------------------\n")
