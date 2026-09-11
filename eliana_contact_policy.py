"""
eliana_contact_policy.py — per-contact policy profile for the general JARVIS
email subsystem (JARVIS_EMAIL_HITL_DESIGN.md 2.3).

Generalizes Scheduler's authority-hierarchy fields (can_counter_propose,
colocation_group, hierarchy ordering) into a per-real-world-contact record.

STRUCTURAL convention reused from `eliana_relationship.py` (canonical typed
keys + defaults, a light loader, a reference function so no prompt ever
hardcodes a second copy of the taxonomy) — the VALUES are unrelated to that
module's fictional relationship dimensions; see JARVIS_EMAIL_HITL_DESIGN.md
2.3's explicit note that only the pattern transfers, not the vocabulary.

Leaf module: only imports eliana_email_memory.
"""

from __future__ import annotations

import copy
from typing import Optional

import eliana_email_memory as store

RELATIONSHIP_TYPES = ["colleague", "manager", "vendor", "family", "friend", "stranger", "unknown"]
TRUST_TIERS = ["established", "new", "first_contact"]

_FIELDS = [
    # (key, default, short label for the reference function)
    ("relationship", "unknown", "how this contact relates to the user"),
    ("can_redirect_outcome", False, "can this person's reply change what JARVIS does next without escalating (generalizes can_counter_propose)"),
    ("linked_commitments_group", None, "other contacts who were told the same thing and need re-contact if this changes (generalizes colocation_group)"),
    ("contact_order_priority", None, "sequencing priority when a thread has multiple recipients that must be told in order"),
    ("trust_tier", "new", "established | new | first_contact — how much history exists with this contact"),
    ("sensitivity_flags", [], "topics that are sensitive specifically with this contact, e.g. financial_discussions, hr_adjacent"),
]
FIELD_KEYS = [f[0] for f in _FIELDS]
FIELD_DEFAULT = {f[0]: f[1] for f in _FIELDS}
FIELD_LABEL = {f[0]: f[2] for f in _FIELDS}

# Defaults applied when a contact has no specific record yet — conservative:
# unknown relationship + first_contact trust, so an unrecognized contact
# never silently inherits an established contact's looser treatment.
DEFAULT_BY_RELATIONSHIP = {
    "colleague": {"trust_tier": "established"},
    "manager": {"trust_tier": "established", "sensitivity_flags": []},
    "vendor": {"trust_tier": "new", "sensitivity_flags": ["financial_discussions"]},
    "family": {"trust_tier": "established"},
    "friend": {"trust_tier": "established"},
    "stranger": {"trust_tier": "first_contact"},
    "unknown": {"trust_tier": "first_contact"},
}


def _default_record(relationship: str = "unknown") -> dict:
    rec = {k: copy.deepcopy(v) for k, v in FIELD_DEFAULT.items()}
    rec["relationship"] = relationship if relationship in RELATIONSHIP_TYPES else "unknown"
    rec.update(DEFAULT_BY_RELATIONSHIP.get(rec["relationship"], {}))
    rec["observation_count"] = 0
    rec["updated_at"] = None
    return rec


def load_all() -> dict:
    return store.load_contact_policy()


def get_contact(email: str) -> dict:
    """A specific record if one exists, else the relationship-type default,
    else the conservative unknown/first_contact default. Never raises."""
    email = (email or "").strip().lower()
    try:
        all_contacts = store.load_contact_policy()
    except Exception:
        all_contacts = {}
    if email in all_contacts:
        rec = _default_record()
        rec.update(all_contacts[email])
        return rec
    return _default_record()


def upsert_contact(email: str, **fields) -> dict:
    """Merge-update a contact's profile. Unknown keys are ignored (guards
    against a stray field silently polluting the store)."""
    email = (email or "").strip().lower()
    if not email:
        raise ValueError("upsert_contact requires a non-empty email")
    all_contacts = store.load_contact_policy()
    rec = all_contacts.get(email) or _default_record(fields.get("relationship", "unknown"))
    for k, v in fields.items():
        if k in FIELD_KEYS:
            rec[k] = v
    rec["observation_count"] = int(rec.get("observation_count", 0)) + 1
    rec["updated_at"] = store._now_iso()
    all_contacts[email] = rec
    store.save_contact_policy(all_contacts)
    return rec


def contact_policy_reference() -> str:
    """Renders the taxonomy for any prompt that needs to describe it — the
    one source of truth, mirroring eliana_relationship.evaluator_dimension_
    reference() / eliana_affect.evaluator_dimension_reference()."""
    lines = [f"  - {k}: {FIELD_LABEL[k]}  (default {FIELD_DEFAULT[k]!r})" for k in FIELD_KEYS]
    lines.append(f"  relationship types: {', '.join(RELATIONSHIP_TYPES)}")
    lines.append(f"  trust tiers: {', '.join(TRUST_TIERS)}")
    return "\n".join(lines)


def describe() -> str:
    all_contacts = load_all()
    lines = [f"contact_policy: {len(all_contacts)} contact(s) on file"]
    for email, rec in sorted(all_contacts.items()):
        lines.append(f"  {email:32} {rec.get('relationship','?'):10} "
                     f"trust={rec.get('trust_tier','?'):13} "
                     f"redirect={rec.get('can_redirect_outcome')} "
                     f"flags={rec.get('sensitivity_flags') or []}")
    return "\n".join(lines)
