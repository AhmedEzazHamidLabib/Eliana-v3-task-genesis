"""
eliana_history.py — canonical semantic conversation history + live conversation state.

WHY THIS FILE EXISTS
--------------------
The Hume / CLM message array is a TRANSPORT stream, not Eliana's memory of the
conversation. It carries artifacts that must never become permanent dialogue
turns:

    - streamed assistant chunks
    - transcript revisions ("I have a project where..." -> "...where I have to
      work on waste management...")  -> ONE semantic user turn
    - premature-endpoint fragments ("Um.", "In my.")
    - synthetic bootstrap / greeting control prompts
    - superseded generations (never delivered)
    - transition acknowledgements ("Yeah - let me think that through.")
    - ordinary-overlap pushbacks

This module keeps the CANONICAL record: one stable turn per real thing said,
plus the delivered text for anything that was interrupted, plus a small live
`ConversationState` derived from it. It is a leaf module (stdlib only) and is
persisted to `eliana_memory/canonical_history.jsonl` so identity continuity
survives a process restart and is provider-independent.

Long-term memory (memories.jsonl / user_model.jsonl / narrative / relationship
/ self-model / pending threads) is a DISTILLATION of this record — see
eliana_memory.py. This file never writes those.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

_DIR = Path(__file__).resolve().parent / "eliana_memory"
_HISTORY_PATH = _DIR / "canonical_history.jsonl"

_LOCK = threading.RLock()


def _gen_session_id() -> str:
    return "sess_" + uuid.uuid4().hex[:12]


# A trailing vocal-affect / prosody annotation Hume can append to a spoken
# transcript, e.g. "It's random. {very slightly bored, calm}" or
# "...random. [Concentration: 0.19]". It is TRANSPORT METADATA, never literal
# user speech — a last-line-of-defense strip at the canonical boundary
# (eliana_voice._split_transcript_and_prosody strips it first for the CLM path;
# this catches anything that still reaches commit_user, e.g. via a future path).
_PROSODY_TAIL_RE = re.compile(r"\s*[\{\[]([^{}\[\]\n]{1,220})[\}\]]\s*[.!?…]*\s*$")
_PROSODY_HINT_RE = re.compile(
    r":\s*\d|=\s*\d|\b(?:calm|bored|focus\w*|concentrat\w*|interest\w*|excit\w*|"
    r"anxi\w*|tired|amus\w*|confus\w*|content\w*|determin\w*|distress\w*|surprise\w*|"
    r"joy|anger|angry|sad\w*|fear\w*|afraid|disgust\w*|nervous|awkward|doubt\w*|"
    r"realization|contempt|pride|proud|relief|relieved|satisf\w*|desire|love|"
    r"admiration|disappoint\w*|annoy\w*|irritat\w*|curious|curiosity|enthusias\w*|"
    r"neutral|very slightly|slightly|somewhat|quite|extremely)\b",
    re.IGNORECASE)


# ─────────────────────────────────────────────────────────────────────────
# Bootstrap control-string stripping (2B.8 — CENTRALIZED single source of
# truth). Hume EVI injects a synthetic user turn to prompt the CLM greeting on
# connect ("Speak your greeting to the user."). It is PROTOCOL METADATA, never
# real user speech, and must never reach: the Hume UI transcript projection,
# CLM extraction, canonical history, memory, the evaluator, affect, or the
# repetition detector. `eliana_voice._extract_user_turn` calls `strip_bootstrap`
# directly; `ui/hume-voice.js` `stripBootstrap`/`BOOTSTRAP_PREFIX_RE` mirror this
# exact pattern (a browser file can't import this module — keep them in sync).
#
# 2B.8 root-cause fix: the previous pattern required a LITERAL `\s*[.!]?\s+`
# separator between the control phrase and any glued-on real speech — real
# Hume output sometimes glues them with NO space ("...the user.Hello.") or a
# comma ("...the user, Hello."), which silently failed the whole regex and let
# the ENTIRE string (control text + real speech) through as if it were all
# real speech. The separator is now `[\s.,;:!?-]*` (zero or more of any mix of
# whitespace/punctuation) so ANY gluing — or none — still isolates the real
# remainder. The phrase end is anchored by a lookahead for a separator OR
# end-of-string (NOT `\b` — `\b` silently fails right after a phrase ending in
# punctuation like "[session started]", since neither side of that boundary is
# a word character; found via test_canonical_history.py 2B.8 regression).
_BOOTSTRAP_PHRASES = (
    r"speak your greeting to the user|generate (?:a|your) greeting|"
    r"greet the user|begin the conversation|start the conversation|"
    r"say hello to the user|introduce yourself to the user|\[session started\]"
)
_BOOTSTRAP_PREFIX_RE = re.compile(
    rf"^\s*(?:please\s+)?(?:{_BOOTSTRAP_PHRASES})(?:(?=[\s.,;:!?\-])|$)[\s.,;:!?\-]*",
    re.IGNORECASE)


def strip_bootstrap(text: str) -> "tuple[str, bool]":
    """(remainder, matched). matched=True iff `text` IS the synthetic Hume
    greeting-bootstrap control string — alone, or glued as a PREFIX onto real
    speech with any (or no) punctuation/whitespace between them. remainder=""
    for a pure bootstrap; remainder=the real speech that followed for a glued
    one. Never strips genuine user text that merely contains the words
    "greeting"/"user" — the phrase must match verbatim at the very start."""
    t = (text or "").strip()
    m = _BOOTSTRAP_PREFIX_RE.match(t)
    if m:
        return t[m.end():].strip(), True
    return t, False


def is_bootstrap_only(text: str) -> bool:
    """True iff `text` is ENTIRELY the bootstrap control string (no real
    speech attached)."""
    remainder, matched = strip_bootstrap(text)
    return matched and not remainder


def strip_prosody_tail(text: str) -> str:
    """Remove up to 3 trailing {...}/[...] annotation blocks — but ONLY when the
    bracketed block actually looks like a Hume prosody annotation (a `Name: 0.x`
    score, or affect / intensity vocabulary). A stray bracketed phrase in real
    speech ("the set is {a, b, c}") is left alone."""
    t = (text or "").rstrip()
    for _ in range(3):
        m = _PROSODY_TAIL_RE.search(t)
        if not m or not _PROSODY_HINT_RE.search(m.group(1)):
            break
        t = t[:m.start()].rstrip()
    return t


# ─────────────────────────────────────────────────────────────────────────
# Text normalisation + revision detection (single source of truth — executor
# re-exports these so its TurnContext-level revision handling and this
# canonical layer agree on what "the same utterance, more complete" means).
# ─────────────────────────────────────────────────────────────────────────
_TAIL_FILLER_RE = re.compile(
    r"\b(but|and|so|because|or|then|also|actually|okay|ok|um|uh|like|i mean|you know)\W*$",
    re.IGNORECASE)


def normalize_turn_text(s: str) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    prev = None
    while prev != s:  # strip trailing filler / conjunctions
        prev = s
        s = _TAIL_FILLER_RE.sub("", s).strip()
    return s


def is_revision(prev_norm: str, new_norm: str) -> bool:
    """Is `new` a revised / fuller version of `prev` (the same semantic turn
    continuing), rather than a genuinely new turn? Deterministic — no LLM."""
    if not prev_norm or not new_norm:
        return False
    if prev_norm == new_norm:
        return True
    if new_norm.startswith(prev_norm):
        return True
    if prev_norm.startswith(new_norm):
        return False   # new is a truncation -> keep the fuller prev
    common = os.path.commonprefix([prev_norm, new_norm])
    shorter = min(len(prev_norm), len(new_norm))
    return shorter >= 8 and len(common) >= 0.72 * shorter


def _token_set_ratio(a: str, b: str) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def detect_repetition(current_text: str, prior_user_texts: list[str],
                      *, window: int = 4, threshold: float = 0.86) -> "Optional[dict]":
    """Deterministic (no LLM): is `current_text` a substantial repeat of a
    recent USER utterance? `prior_user_texts` is oldest->newest, NOT including
    the current one. Returns None, or:
        {"count": <how many of the last `window` user turns match, incl. this>,
         "gap":   <turns since the nearest matching one, 1 = immediately prior>,
         "prior": <the nearest matching prior text>}
    Used by BOTH the generation prompt (react to the repeat) and the evaluator
    (penalise a paraphrased-same answer). A near-duplicate that is really a
    transcript revision is caught by is_revision and excluded."""
    cur = normalize_turn_text(current_text)
    if len(cur) < 4:
        return None
    recent = [t for t in (prior_user_texts or []) if t][-window:]
    matches, nearest_gap, nearest_prior = 0, None, None
    for i, raw in enumerate(reversed(recent)):  # i = 0 -> immediately prior
        pn = normalize_turn_text(raw)
        if not pn or is_revision(pn, cur) and pn != cur and cur.startswith(pn):
            continue  # a fuller continuation, not a repeat
        same = pn == cur
        ratio = 1.0 if same else _token_set_ratio(cur, pn)
        near_prefix = (len(cur) >= 8 and len(pn) >= 8
                       and len(os.path.commonprefix([cur, pn])) >= 0.8 * min(len(cur), len(pn)))
        if same or ratio >= threshold or near_prefix:
            matches += 1
            if nearest_gap is None:
                nearest_gap, nearest_prior = i + 1, raw
    if not matches:
        return None
    return {"count": matches + 1, "gap": nearest_gap, "prior": nearest_prior}


# ─────────────────────────────────────────────────────────────────────────
# "Is this a substantive semantic turn?" — used to keep fillers /
# premature-endpoint fragments / bare acks out of continuity views and out
# of the THINKING objective-recovery fallback. NOT used for reference
# resolution ("this"/"that") — the model does that from real dialogue.
# ─────────────────────────────────────────────────────────────────────────
_FILLER_RE = re.compile(
    r"^(?:um+|uh+|erm|hmm+|mm+|huh|so|well|like|okay|ok|kk|k|right|anyway|anyways|"
    r"i mean|you know|let me see|let'?s see|wait|hold on|one sec|one second|"
    r"actually|yeah|yep|yup|nope|no|hey|hi|hello|sorry|oops)[\s,.!?-]*$",
    re.IGNORECASE)
_BARE_ACK_RE = re.compile(
    r"^\s*(?:yeah|yes|no|nope|ok|okay|kk|k|sure|right|got it|thanks?|ty|cool|nice|"
    r"mhm|uh huh|yep|yup|fine|alright)\s*[.!]*\s*$",
    re.IGNORECASE)
# a short utterance that trails off mid-clause ("In my.", "I have a.", "so the")
_DANGLING_TAIL_RE = re.compile(
    r"\b(?:in|on|at|to|for|with|of|from|by|about|as|the|a|an|my|your|our|their|his|her|its|"
    r"and|but|or|so|because|that|which|who|when|where|while|if|is|are|was|were|has|have|had|"
    r"i|we|you|they|he|she|it)\s*[.,!?\-–—]*$",
    re.IGNORECASE)
# a bare mode-control utterance carrying no substantive subject of its own
# ("can you use thinking mode for this?", "think deeply about it"). These are
# real user turns but they contribute nothing to resolve — the referent lives
# in the surrounding dialogue.
_MODE_CONTROL_ONLY_RE = re.compile(
    r"^\s*(?:(?:hey|ok|okay|so|and|wait|actually|please|can\s+you|could\s+you|"
    r"would\s+you|will\s+you|i\s+want\s+you\s+to|let'?s)\b[\s,]*)*"
    r"(?:(?:use|using|switch\s+to|go\s+into|enter|activate|turn\s+on)\s+)?"
    r"(?:thinking\s+mode|deep\s+reasoning|deep\s+analysis|a\s+deep\s+dive|deep\s+dive"
    r"|think(?:ing)?(?:\s+(?:really|this|it|that|carefully|hard|deeply|rigorously|properly"
    r"|thoroughly|through|step|by))+"
    r"|reason(?:\s+(?:carefully|deeply|rigorously|thoroughly|through|it|out|about|this|that|it))+)"
    r"(?:\s+(?:please|instead|here|now|for\s+(?:this|that|it)|on\s+(?:this|that|it)"
    r"|about\s+(?:this|that|it)|through\s+(?:this|that|it)))*"
    r"\s*[.?!]*\s*$",
    re.IGNORECASE)


def is_mode_control_only(text: str) -> bool:
    return bool(_MODE_CONTROL_ONLY_RE.match((text or "").strip()))


def is_substantive(text: str) -> bool:
    """True when `text` looks like a real semantic contribution, not a filler
    word, bare acknowledgement, premature-endpoint fragment, or a bare
    mode-control request with no subject of its own."""
    t = (text or "").strip()
    if not t:
        return False
    norm = normalize_turn_text(t)
    if not norm or _FILLER_RE.match(t) or _BARE_ACK_RE.match(t):
        return False
    if is_mode_control_only(t):
        return False
    words = norm.split()
    if len(words) <= 4 and _DANGLING_TAIL_RE.search(t.rstrip()):
        return False
    return True


# ─────────────────────────────────────────────────────────────────────────
# Canonical turn
# ─────────────────────────────────────────────────────────────────────────
class CanonicalTurn:
    """One real thing said. Small schema on purpose."""

    __slots__ = ("id", "role", "text", "t", "ts", "mode", "request_ids",
                 "status", "delivered_text", "meta")

    def __init__(self, role: str, text: str, *, mode: Optional[str] = None,
                 request_ids: Optional[list] = None, status: str = "final",
                 delivered_text: Optional[str] = None, turn_id: Optional[str] = None,
                 t: Optional[float] = None, meta: Optional[dict] = None):
        self.id = turn_id or f"{role[0]}-{uuid.uuid4().hex[:10]}"
        self.role = role                     # "user" | "assistant"
        self.text = (text or "").strip()
        self.t = t if t is not None else time.time()
        self.ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.t))
        self.mode = mode                     # CONVERSATIONAL | THINKING | TASK | TASK_FAST | GREETING
        self.request_ids = list(request_ids or [])
        # user: "final". assistant: "delivered" | "interrupted" | "greeting"
        self.status = status
        self.delivered_text = delivered_text
        self.meta = meta or {}

    # -- serialisation --------------------------------------------------
    def to_dict(self) -> dict:
        d = {"id": self.id, "role": self.role, "text": self.text, "t": self.t,
             "ts": self.ts, "mode": self.mode, "request_ids": self.request_ids,
             "status": self.status}
        if self.delivered_text is not None:
            d["delivered_text"] = self.delivered_text
        if self.meta:
            d["meta"] = self.meta
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CanonicalTurn":
        return cls(d.get("role", "user"), d.get("text", ""),
                   mode=d.get("mode"), request_ids=d.get("request_ids") or [],
                   status=d.get("status", "final"),
                   delivered_text=d.get("delivered_text"),
                   turn_id=d.get("id"), t=d.get("t"), meta=d.get("meta"))

    @property
    def substantive(self) -> bool:
        return self.role == "assistant" or is_substantive(self.text)

    @property
    def visible_text(self) -> str:
        """What the other party actually received — the delivered fragment for
        an interrupted assistant turn, otherwise the full text."""
        if self.role == "assistant" and self.status == "interrupted" and self.delivered_text is not None:
            return self.delivered_text
        return self.text

    def __repr__(self) -> str:
        return f"<CanonicalTurn {self.id} {self.role}/{self.mode or '-'}/{self.status} {self.text[:40]!r}>"


# ─────────────────────────────────────────────────────────────────────────
# Conversation history
# ─────────────────────────────────────────────────────────────────────────
class ConversationHistory:
    """The canonical semantic ledger. Source of truth for 'what conversation
    occurred'. Every cognitive regime gets a bounded VIEW of this — never a
    different version of it."""

    _REVISION_WINDOW_S = float(os.getenv("ELIANA_HISTORY_REVISION_WINDOW", "12"))

    def __init__(self, path: Optional[Path] = None, load: bool = True,
                 session_id: Optional[str] = None):
        self.path = Path(path) if path is not None else _HISTORY_PATH
        self.turns: list[CanonicalTurn] = []
        self.session_id: str = session_id or _gen_session_id()
        self._persist = os.getenv("ELIANA_HISTORY_PERSIST", "1") not in ("0", "false", "False", "")
        if load:
            self._load()

    # -- persistence --------------------------------------------------------
    def _load(self) -> None:
        """Load ONLY the most-recent session's turns as the working history.
        Prior sessions stay in the file as an archive (New Session freezes and
        keeps them; Clear All wipes the file). A restart therefore resumes the
        current session, not the whole lifetime. Legacy rows with no
        meta.session_id are treated as one implicit session."""
        if not self._persist or not self.path.exists():
            return
        rows: list[dict] = []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError as e:
            print(f"[history warning: could not read {self.path.name}: {e}]")
            return
        if not rows:
            return
        last_sid = None
        for d in reversed(rows):
            sid = (d.get("meta") or {}).get("session_id")
            if sid:
                last_sid = sid
                break
        self.session_id = last_sid or self.session_id
        for d in rows:
            sid = (d.get("meta") or {}).get("session_id")
            if last_sid is not None and sid != last_sid:
                continue        # an older, frozen session — archived, not loaded
            try:
                t = CanonicalTurn.from_dict(d)
            except (TypeError, KeyError):
                continue
            # legacy rows (no session_id) belong to the session we just
            # resolved — stamp them so _rewrite / clear treat them as current.
            self._stamp(t)
            self.turns.append(t)

    def _stamp(self, turn: CanonicalTurn) -> CanonicalTurn:
        turn.meta = dict(turn.meta or {})
        turn.meta["session_id"] = turn.meta.get("session_id") or self.session_id
        return turn

    def _archived_rows(self) -> list[dict]:
        """Rows in the file belonging to OTHER (frozen, NAMED) sessions —
        preserved verbatim across a _rewrite / clear of the current session. A
        row with NO session_id is legacy data that belongs to the CURRENT
        working session (see _load), so it is NOT archived — it clears with the
        current session."""
        if not self.path.exists():
            return []
        out = []
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    sid = (d.get("meta") or {}).get("session_id")
                    if sid and sid != self.session_id:
                        out.append(d)
        except OSError:
            pass
        return out

    def _append_line(self, turn: CanonicalTurn) -> None:
        if not self._persist:
            return
        try:
            self.path.parent.mkdir(exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(turn.to_dict()) + "\n")
        except OSError as e:
            print(f"[history warning: could not append {self.path.name}: {e}]")

    def _rewrite(self) -> None:
        if not self._persist:
            return
        try:
            self.path.parent.mkdir(exist_ok=True)
            archived = self._archived_rows()
            tmp = self.path.with_suffix(".jsonl.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                for d in archived:
                    f.write(json.dumps(d) + "\n")
                for t in self.turns:
                    f.write(json.dumps(t.to_dict()) + "\n")
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"[history warning: could not rewrite {self.path.name}: {e}]")

    # -- session lifecycle ----------------------------------------------
    def frozen_snapshot(self) -> list["CanonicalTurn"]:
        """A copy of the current session's turns — the completed session handed
        to post-session consolidation BEFORE it is cleared."""
        with _LOCK:
            return list(self.turns)

    def start_new_session(self, new_id: Optional[str] = None) -> str:
        """Freeze the current session (its rows stay in the file as an archive)
        and begin a clean working history. Long-term memory is untouched."""
        with _LOCK:
            self.session_id = new_id or _gen_session_id()
            self.turns = []
            _log(f"started new session {self.session_id} (previous session archived)")
            return self.session_id

    def clear_current_session(self) -> int:
        """Discard the current session's conversation entirely — in memory AND
        drop its rows from the file (archived sessions + long-term memory are
        NOT touched). No consolidation. Returns rows removed from disk."""
        with _LOCK:
            removed = len(self.turns)
            self.turns = []
            if self._persist and self.path.exists():
                archived = self._archived_rows()
                try:
                    tmp = self.path.with_suffix(".jsonl.tmp")
                    with open(tmp, "w", encoding="utf-8") as f:
                        for d in archived:
                            f.write(json.dumps(d) + "\n")
                    os.replace(tmp, self.path)
                except OSError as e:
                    print(f"[history warning: clear_current_session rewrite failed: {e}]")
            _log(f"cleared current session {self.session_id} ({removed} turn(s) discarded, no consolidation)")
            return removed

    # -- commit / mutate --------------------------------------------------
    def is_bootstrap_text(self, text: str) -> bool:
        return is_bootstrap_only(text)

    def _last(self) -> Optional[CanonicalTurn]:
        return self.turns[-1] if self.turns else None

    def commit_user(self, text: str, *, request_ids: Optional[list] = None,
                    mode: Optional[str] = None, revises: Optional[str] = None) -> Optional[CanonicalTurn]:
        """Record a semantic USER turn. A Hume transcript revision, or a
        premature-endpoint fragment immediately followed by the real thing,
        UPDATES the same turn in place instead of adding a second one. Synthetic
        bootstrap control strings AND trailing prosody annotations are dropped.
        Returns the canonical turn (or None if it was a dropped control string)."""
        text = strip_prosody_tail((text or "").strip()).strip()
        # defense in depth: if a raw glued bootstrap+speech string somehow
        # reaches this far (it shouldn't — eliana_voice._extract_user_turn
        # already isolates the remainder), extract the real remainder rather
        # than either committing the control text or dropping real speech.
        text, _was_bootstrap = strip_bootstrap(text)
        text = text.strip()
        if not text:
            return None
        with _LOCK:
            last = self._last()
            merge = (
                last is not None and last.role == "user"
                and (time.time() - last.t) <= self._REVISION_WINDOW_S
                and (
                    (revises is not None and revises in last.request_ids)
                    or is_revision(normalize_turn_text(last.text), normalize_turn_text(text))
                    or (not is_substantive(last.text) and is_substantive(text))
                    or (not is_substantive(text) and not is_substantive(last.text))
                )
            )
            if merge:
                # keep the fuller text; carry lineage
                if len(text) >= len(last.text) or is_substantive(text):
                    last.text = text
                last.request_ids.extend(r for r in (request_ids or []) if r not in last.request_ids)
                if mode:
                    last.mode = mode
                last.t = time.time()
                last.ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last.t))
                self._rewrite()
                _log(f"revision updated canonical turn {last.id} -> {last.text[:60]!r}")
                return last
            turn = self._stamp(CanonicalTurn("user", text, mode=mode, request_ids=request_ids))
            self.turns.append(turn)
            self._append_line(turn)
            _log(f"committed user turn {turn.id} ({'substantive' if turn.substantive else 'filler'}) "
                 f"{turn.text[:60]!r}")
            return turn

    def commit_assistant(self, text: str, *, mode: str, request_ids: Optional[list] = None,
                         status: str = "delivered", delivered_text: Optional[str] = None,
                         turn_id: Optional[str] = None) -> CanonicalTurn:
        """Record a delivered / interrupted ASSISTANT turn. Never called for a
        turn that was superseded before delivery (those leave no trace). For an
        interrupted turn, `text` is already the delivered fragment only — the
        unspoken remainder is not persisted."""
        with _LOCK:
            turn = self._stamp(CanonicalTurn("assistant", text, mode=mode, request_ids=request_ids,
                                             status=status, delivered_text=delivered_text, turn_id=turn_id))
            self.turns.append(turn)
            self._append_line(turn)
            if status == "interrupted":
                _log(f"assistant interrupted {turn.id} delivered_chars={len(turn.visible_text)}")
            else:
                _log(f"committed assistant turn {turn.id} mode={mode} chars={len(turn.text)}")
            return turn

    def retract(self, turn_ids) -> int:
        """Remove already-committed canonical turns by id — used when a Hume
        transcript revision supersedes a PARTIAL turn that had already committed
        its user+assistant pair before the fuller transcript arrived (the
        cooperative-stop in _supersede only prevents a not-yet-committed one).
        Returns how many turns were removed. Never raises."""
        want = {i for i in (turn_ids or []) if i}
        if not want:
            return 0
        with _LOCK:
            before = len(self.turns)
            self.turns = [t for t in self.turns if t.id not in want]
            removed = before - len(self.turns)
            if removed:
                self._rewrite()
                _log(f"retracted {removed} superseded canonical turn(s): {sorted(want)}")
            return removed

    def seed(self, pairs: list) -> None:
        """Test / warm-start helper: preload [{'input','response'}] pairs as
        canonical user+assistant turns without touching disk semantics beyond a
        rewrite."""
        with _LOCK:
            for p in pairs or []:
                u = (p.get("input") or "").strip()
                a = (p.get("response") or "").strip()
                if u and not self.is_bootstrap_text(u):
                    self.turns.append(self._stamp(CanonicalTurn("user", u, mode=p.get("mode"))))
                if a:
                    self.turns.append(self._stamp(CanonicalTurn("assistant", a, mode=p.get("mode", "CONVERSATIONAL"))))
            self._rewrite()

    # -- views ----------------------------------------------------------
    def recent(self, n: int, *, exclude_pending_user: bool = True,
               substantive_only: bool = False) -> list[CanonicalTurn]:
        """Bounded recent view. `exclude_pending_user` drops a trailing user
        turn that has no assistant reply yet (the current in-flight turn)."""
        turns = list(self.turns)
        if exclude_pending_user and turns and turns[-1].role == "user":
            turns = turns[:-1]
        if substantive_only:
            turns = [t for t in turns if t.substantive]
        return turns[-n:] if n else turns

    def recent_pairs(self, n_turns: int, *, exclude_pending_user: bool = True,
                     mode_filter: Optional[tuple] = None) -> list[dict]:
        """The bounded view as [{'input','response','mode'}] pairs — the shape
        the existing mode prompt builders expect. `n_turns` bounds the number of
        underlying canonical turns considered.

        A run of consecutive user turns (fragment(s) + the real thing, or a
        substantive question followed by a mode-control request) collapses to
        ONE `input`: the substantive user text in that run, joined if there is
        more than one. `mode_filter` (e.g. ("THINKING",)) keeps only assistant
        turns of those modes but still shows their user side."""
        turns = self.recent(n_turns, exclude_pending_user=exclude_pending_user)
        pairs: list[dict] = []
        pending: list[CanonicalTurn] = []

        def _flush(assistant: Optional[CanonicalTurn]):
            subs = [u.text for u in pending if u.substantive] or [u.text for u in pending]
            inp = " ".join(subs) if subs else ""
            if assistant is not None:
                if mode_filter and (assistant.mode or "") not in mode_filter:
                    if inp:
                        pairs.append({"input": inp, "response": "", "mode": assistant.mode})
                else:
                    pairs.append({"input": inp, "response": assistant.visible_text, "mode": assistant.mode})
            elif inp:
                pairs.append({"input": inp, "response": "", "mode": pending[-1].mode if pending else None})

        for t in turns:
            if t.role == "user":
                pending.append(t)
            else:
                _flush(t)
                pending = []
        if pending:
            _flush(None)
        return pairs

    def all_pairs(self) -> list[dict]:
        return self.recent_pairs(len(self.turns) + 4 or 1, exclude_pending_user=False)

    def last_substantive_user(self, *, before: Optional[CanonicalTurn] = None) -> Optional[CanonicalTurn]:
        for t in reversed(self.turns):
            if before is not None and t is before:
                continue
            if before is not None and t.t >= before.t and t is not before:
                continue
            if t.role == "user" and t.substantive:
                return t
        return None

    def last_assistant(self) -> Optional[CanonicalTurn]:
        for t in reversed(self.turns):
            if t.role == "assistant":
                return t
        return None

    def find(self, turn_id: str) -> Optional[CanonicalTurn]:
        for t in self.turns:
            if t.id == turn_id:
                return t
        return None

    def turn_ids_for_request(self, request_id: str) -> list[str]:
        return [t.id for t in self.turns if request_id in t.request_ids]

    # -- live state -----------------------------------------------------
    def snapshot_state(self, pending_threads: Optional[list] = None) -> "ConversationState":
        return ConversationState.build(self, pending_threads or [])


# ─────────────────────────────────────────────────────────────────────────
# Live conversation state — SUPPORTS canonical history, never replaces it as
# the reference-resolution mechanism.
# ─────────────────────────────────────────────────────────────────────────
_ENTITY_RE = re.compile(r"\b([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,}){0,3})\b")
_STOP_ENTITIES = {"I", "I'm", "The", "This", "That", "You", "It", "We", "They", "Eliana",
                  "What", "Why", "How", "When", "Where", "Can", "Could", "Would", "Um"}


class ConversationState:
    __slots__ = ("last_substantive_user", "last_delivered_assistant", "open_threads",
                 "active_objective", "recent_entities", "topic", "turn_count")

    def __init__(self):
        self.last_substantive_user: Optional[CanonicalTurn] = None
        self.last_delivered_assistant: Optional[CanonicalTurn] = None
        self.open_threads: list = []
        self.active_objective: Optional[str] = None
        self.recent_entities: list = []
        self.topic: Optional[str] = None
        self.turn_count = 0

    @classmethod
    def build(cls, history: ConversationHistory, pending_threads: list) -> "ConversationState":
        s = cls()
        s.turn_count = len(history.turns)
        s.last_substantive_user = history.last_substantive_user()
        s.last_delivered_assistant = history.last_assistant()
        s.open_threads = [t for t in pending_threads
                          if (t.get("status") or "active") in ("active", "waiting")]
        # active_objective is a FALLBACK heuristic only (used when canonical
        # history is unavailable / corrupted for a THINKING escalation).
        if s.open_threads:
            s.active_objective = s.open_threads[0].get("topic")
        elif s.last_substantive_user is not None:
            s.active_objective = s.last_substantive_user.text
        # light, no-LLM entity/topic hints from the last few substantive turns
        ents: list[str] = []
        for t in history.recent(6, exclude_pending_user=False, substantive_only=True):
            for m in _ENTITY_RE.findall(t.text):
                m = m.strip()
                if m and m not in _STOP_ENTITIES and m not in ents:
                    ents.append(m)
        s.recent_entities = ents[-8:]
        if s.last_substantive_user is not None:
            s.topic = (s.last_substantive_user.text[:80])
        return s

    def as_dict(self) -> dict:
        return {
            "last_substantive_user": self.last_substantive_user.text if self.last_substantive_user else None,
            "last_delivered_assistant": (self.last_delivered_assistant.visible_text[:80]
                                         if self.last_delivered_assistant else None),
            "open_threads": [t.get("topic") for t in self.open_threads],
            "active_objective": self.active_objective,
            "recent_entities": self.recent_entities,
            "topic": self.topic,
            "turn_count": self.turn_count,
        }


# ─────────────────────────────────────────────────────────────────────────
def _log(msg: str) -> None:
    try:
        print(f"[HISTORY] {msg}", flush=True)
    except Exception:
        pass
