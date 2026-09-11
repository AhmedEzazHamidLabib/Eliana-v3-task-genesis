# Scheduler Inspection + General JARVIS Email HITL Design

Response to your task: full inspection of `C:\AIProjects\Scheduler`, reported
before any design; then a design (not build) for replicating its HITL
architecture for general JARVIS email sending, plus the new writing-style CSP
extraction feature. **Nothing implemented. Design only, awaiting review.**

**REVISION 2026-09-11 — five decisions confirmed, refined into Part 2 below**
(2.3, 2.5, 2.6, 2.7, 2.8, 2.9 updated; 1.x inspection findings and 2.1/2.2/2.4
unchanged from the first pass):
1. Lives inside Eliana-JARVIS as new `eliana_*` modules — reusing the
   existing CSP-authoring, sidecar-persistence, off-path-evaluator, and
   (newly identified this pass) **the existing tool-permission system**
   conventions rather than reimplementing any of them. See 2.8.
2. Tier 0 is **built but dormant** — classified and logged in shadow mode,
   every email operationally treated as Tier 1 until a category is
   explicitly graduated on observed track record. See 2.5.
3. Negative-constraint threshold is now a **hard 0-of-last-50-relevant**
   rule, with a minimum-sample gate (no promotion without 50 real samples
   in that context). See 2.6.
4. Re-extraction is **volume-triggered** (a restart-safe sent-email counter,
   same mechanism as `eliana_digest.py`'s turn-cadence counter), not
   calendar-based. See 2.6.
5. Tier boundaries/examples (2.5's table) — unchanged, as confirmed.

**Guardrails reaffirmed:** still design-only, nothing built this pass either.
Stay on `main` in both `Eliana-JARVIS` and `Scheduler`, no pushes. Per your
explicit instruction: **`gmail.send` is not to be requested at all yet** —
the plan is `gmail.readonly` only, for the CSP style-extraction pipeline,
until the extracted profile has been shown to and approved by you (2.6's
transparency requirement, 2.7's staged-consent plan).

Repos touched: read-only inspection of `C:\AIProjects\Scheduler`; this
document lives in `C:\AIProjects\Eliana-JARVIS` (now confirmed as the actual
home per decision 1, not just this session's working directory).

---

# PART 1 — INSPECTION: exactly how Scheduler works

## 1.1 The 5-state machine (`state.py`)

```
DRAFT ──────────► PROPOSED
                     │  ├──► CONFIRMED         (terminal)
                     │  ├──► COUNTER_PROPOSED
                     │  └──► ESCALATED
COUNTER_PROPOSED ────┤  ├──► PROPOSED   (reject → re-send original)
                     │  ├──► DRAFT      (accept → regenerate schedule)
                     │  └──► ESCALATED  (human chose Escalate)
ESCALATED ───────────┤  ├──► PROPOSED   (coordinator resolves, re-propose)
                        └──► CONFIRMED  (coordinator resolves, confirm)
```

`VALID_TRANSITIONS` is a hard-coded adjacency dict; `transition()` raises
`ValueError` on any attempted move not in the table — this is the ONE piece
of real enforcement in the whole system (no other file can silently skip a
state). Every transition appends a timestamped `history` entry with a free-
text `note`; nothing is ever overwritten, so the full lifecycle of a request
is reconstructable from `state.json` alone. State is per-`request_id`, flat
JSON file (`state.json`), one record per scheduling request, `current_
party_index` tracks progress through the hierarchy (though in practice the
code drives progression off each party's own `status` field, not this index
— `current_party_index` is written by `advance_party()` but nothing reads it
back; a small dead-code seam worth knowing about, not touching).

## 1.2 The "authority hierarchy"

Not a separate mechanism file — it's data + two behavioral rules spread
across `scheduler.py`, `coordinator.py`, and `reply_interpreter.py`:

- **Extraction** (`scheduler.py` `SYSTEM_PROMPT`): the LLM reads the human's
  free-text constraints and produces an ordered `hierarchy` list, each party
  carrying: `party`, `contact_name`/`contact_email`/`contact_via`
  (assistant|direct), `sessions` (what they're responsible for), `status`
  (PENDING|WAITING|CONFIRMED), `can_counter_propose` (bool), `colocation_
  group` (string|null). Ordering rule: "seniority: dept chair first, then
  professors via assistants, then professors directly, then facilities
  last" — an LLM judgment call, not a hard rule engine.
- **Sequencing gate**: if the constraints state an explicit contact order,
  only the first party starts `PENDING` (gets outreach now) and the rest
  start `WAITING`; `promote_next_waiting()` advances one party from WAITING
  → PENDING only after the current one reaches CONFIRMED. If no order is
  stated, everyone starts PENDING (contacted simultaneously). This is the
  actual "hierarchy" enforcement — a party literally cannot be emailed until
  the party ahead of them in line has confirmed.
- **Authority to negotiate**: `can_counter_propose` is set from the human's
  own constraints (`scheduler.py` post-processes an LLM-detected
  `counter_propose` block: "Prof. X — allowed", "Kate — not allowed"). It
  is enforced in `reply_interpreter.py`'s classification prompt: if a party
  without this flag proposes an alternative anyway, the reply is
  **reclassified as DECLINED, not COUNTER_PROPOSED** — i.e. their attempted
  negotiation is not honored as one; it just escalates.
  - Since DECLINED unconditionally escalates (`coordinator.py`), a party
    without counter-propose authority literally cannot reach `COUNTER_
    PROPOSED` state — the state machine enforces the hierarchy, not just
    the prompt wording.
- **Interdependency**: `colocation_group` links parties who must share a
  room/time. If a counter-proposal from one member of a group is accepted,
  every other CONFIRMED member of that group is reset to PENDING and
  re-contacted automatically (`reset_colocation_members`) — this is the
  one piece of "cascading" logic in the system.

## 1.3 Counter-proposal handling — the freeze + decision

`state.set_counter_proposal()` stores the raw counter text and immediately
calls `transition(..., COUNTER_PROPOSED)`. There is no separate "freeze"
flag — **the freeze IS the state**: `VALID_TRANSITIONS[COUNTER_PROPOSED]`
does not include any path that sends new outreach without a human decision
first, so the state machine itself blocks further autonomous sending for
that request until resolved. (Other requests / other parties in the SAME
schedule can still be independently PENDING/WAITING — the freeze is scoped
to the request's overall status, not literally to the one countering party;
in practice a request only has one live negotiation at a time in this
codebase, so the distinction doesn't currently bite.)

The human decision is **exactly three options, both in the CLI
(`coordinator.py`, blocking `input()`) and the Streamlit UI (`app.py`,
three buttons)** — genuinely identical logic duplicated in two front ends:

| Choice | What happens |
|---|---|
| **Accept** | Reset counter-proposer (+ any colocation-group members) to PENDING → merge their new constraints into `constraints.json` → regenerate the whole schedule (`scheduler.run_scheduler_langchain`) → generate new outreach emails → **still requires the universal send-confirm gate (1.5) before anything goes out** |
| **Reject** | Reset counter-proposer to PENDING → regenerate emails re-presenting the *original* options → **same universal send-confirm gate** |
| **Escalate** | `transition(..., ESCALATED)` → prints/shows an escalation brief (contact info, sessions, "recommended action: call directly") → **the autonomous polling loop stops** (`run_polling_loop` breaks on `ESCALATED`) |

`merge_constraints()` (`reply_interpreter.py`) does the actual constraint
merge on Accept: it strips any existing time-related clause (by keyword
match against a hardcoded list of time words) and replaces it with the
counter-proposer's new clause, appends a note to `summary`, and logs a
`_merge_log`. This is a narrow, deterministic merge — it works because the
whole negotiable surface is "when", one axis.

## 1.4 "Observe / intervene / manual override" — what's actually there

**This is not implemented as a named 3-mode system anywhere in the code.**
I searched for mode/observe/intervene/override literals — none exist. There
is no config flag, no toggle, no selector that switches the system between
these behaviors. What genuinely exists, and maps reasonably (not perfectly)
onto those three words:

| Your framing | What's actually in the code |
|---|---|
| **Observe** (autonomous) | Gmail polling (`run_polling_loop`, every N seconds), reply classification (`reply_interpreter`), auto-advance on CONFIRMED (mark party confirmed, promote next waiting party, trigger next outreach *generation*), auto-follow-up on NO_RESPONSE. All of this runs with **zero human input**. |
| **Intervene** | Two hard-coded checkpoints, not a toggleable mode: **(a)** a universal pre-send confirmation on every batch of drafted emails (1.5) — no code path skips it; **(b)** the mandatory Accept/Reject/Escalate decision on every COUNTER_PROPOSED reply (1.3). |
| **Manual override** | The `ESCALATED` status. Reached by: a party declining outright, a human choosing "Escalate" on a counter-proposal, or a 48-hour timeout with no confirmation. It hard-stops the polling loop and hands the request to a human with a printed brief — no automation resumes without a human re-driving it back to PROPOSED/CONFIRMED. |

So the *shape* you described is a fair and useful abstraction over the real
behavior, but it was never built as a literal mode selector — it's two fixed
gates plus one terminal escalation state. Worth knowing precisely because
"replicate the mode system" would be building something new, not copying
something that exists.

## 1.5 The universal send-confirm gate — the important correction

**Sending is never autonomous in this codebase, for any email, at any
point.** `run_outreach()` always ends with:

```python
confirm = input("  Type CONFIRM to send all emails, or anything else to abort: ")
if confirm != "CONFIRM":
    return []
service = get_gmail_service()      # only reached after explicit confirm
```

The Streamlit UI mirrors this exactly with a `st.button("✓ CONFIRM — Send
All Faculty Emails", ...)` that must be clicked before `send_via_gmail()` is
ever called. This applies identically to: first-contact outreach, follow-
ups, re-contacts after a rejected counter-proposal, and re-contacts after an
accepted counter-proposal. **There is no code path, flag, or condition
anywhere that sends a Gmail message without a human explicitly triggering
that specific send.** This directly contradicts a "fully autonomous
sending" characterization of the current system — autonomous *drafting,
classification, and state-management*, yes; autonomous *sending*, no. I'm
flagging this because it changes the honest baseline for Part 2's design:
today's system, taken as literally built, is closer to "decision-support
with one-click batch send" than "sends on its own." Your framing that it's
architected *for* autonomous sending (the state machine, the freeze
semantics, the escalation path) is accurate — it's the mechanics for it —
but the send action itself was, as shipped, kept behind a human click. I'm
not proposing that as a design constraint — Part 2 addresses it directly —
just reporting it as what's actually there.

## 1.6 Gmail API integration

- **Auth**: Google OAuth "installed application" (Desktop) client
  (`credentials.json`, `client type: installed`, `redirect_uris:
  ["http://localhost"]`). `google_auth_oauthlib.flow.InstalledAppFlow.
  from_client_secrets_file(...).run_local_server(port=0)` — opens a local
  HTTP server on a random port and drives the user through a browser
  consent screen on first run. Resulting credentials cached to `token.json`
  (`Credentials.to_json()`); on every subsequent call, `get_gmail_service()`
  loads the cached token and calls `creds.refresh(Request())` if expired
  (using the refresh token) rather than re-prompting. Both `outreach.py`
  and `reply_interpreter.py` duplicate this exact function verbatim (no
  shared auth module) — this and the CLI/UI counter-proposal duplication
  (1.3) are the two clearest "factor this out" seams if this gets rebuilt.
- **Scopes**: `outreach.py` requests `gmail.send` + `gmail.readonly`
  (readonly is used there only to re-fetch the sent message's `Message-ID`
  header right after sending, for later reply-matching). `reply_
  interpreter.py` requests `gmail.readonly` alone. Both scope sets are
  requested together in practice since they share one `token.json` — Gmail
  OAuth tokens carry the union of scopes ever granted under that consent.
- **Send mechanism**: build a `email.mime.text.MIMEText` from the LLM-
  drafted `{to, subject, body}`, base64url-encode the raw RFC-2822 bytes,
  `service.users().messages().send(userId="me", body={"raw": ...})`. Plain
  text only — no HTML, no attachments, no CC/BCC in the current code.
  Immediately after sending, a second API call re-fetches the sent
  message's `Message-ID` header (Gmail doesn't return it in the send
  response) and stores it in `emails_options.json` — this is the join key
  for reply matching.
- **Reply detection**: `reply_interpreter.poll_for_replies()` lists the last
  50 INBOX messages, fetches each one's `In-Reply-To` header, and matches it
  against the stored `Message-ID`s of previously sent mail. This is
  standards-based (RFC 2822 threading headers) and doesn't depend on
  subject-line matching or Gmail's own thread grouping — robust, but bounded
  by the `maxResults=50` inbox scan (would miss a reply if 50+ newer
  unrelated messages arrived first; fine for a low-volume scheduling inbox,
  a real risk for a general personal inbox — flagged for Part 2).
- **Idempotency**: `processed_replies.json` is a de-dup set of already-
  handled `reply_msg_id`s; `run_coordinator` additionally filters to only
  replies received *after* the most recent send to that specific party, so
  a stale reply from a previous round can't be misapplied to a new round.

## 1.7 What's genuinely autonomous vs. gated, end to end

| Step | Autonomous? |
|---|---|
| Extract constraints from human's free text | Autonomous (conversational, multi-turn) |
| Generate schedule options + hierarchy | Autonomous |
| Draft outreach email content | Autonomous |
| **Send the drafted email** | **Gated — explicit human CONFIRM, every time** |
| Poll Gmail for replies | Autonomous (on a timer) |
| Classify a reply (confirmed/counter/declined/no-response) | Autonomous |
| Advance state on CONFIRMED / promote next party | Autonomous |
| Draft a follow-up on NO_RESPONSE | Autonomous |
| **Send that follow-up** | **Gated — same universal CONFIRM** |
| Decide what a COUNTER_PROPOSED reply means for the schedule | **Gated — mandatory A/R/E** |
| Regenerate schedule after an accepted counter | Autonomous |
| **Send the regenerated outreach** | **Gated — same universal CONFIRM** |
| Escalate on decline/timeout/human choice | Autonomous (the escalation itself; resolution is manual) |

---

# PART 2 — DESIGN: general JARVIS email HITL (not built)

## 2.1 What generalizes directly, what doesn't

| Scheduler mechanism | Generalizes? | How |
|---|---|---|
| 5-state machine | **Partially** — see 2.2. Scheduling has exactly one negotiable axis (when); general email negotiates anything or nothing. | Keep the *shape* for outcome-pursuing threads; add a lighter path for everything else. |
| Ordered/authority hierarchy | **Yes, cleanly** | Becomes a per-contact policy profile (2.3). |
| `can_counter_propose` | **Yes** | Becomes one field in that profile; generalizes to "can this recipient's reply redirect what I do next" rather than a scheduling-specific flag. |
| `colocation_group` | **Yes, as a pattern** | Becomes "linked commitments" — any time JARVIS tells two+ people the same thing, a change from one needs propagation to the others. Genuinely useful outside scheduling (e.g. told three people the same deadline; one asks to move it). |
| Counter-proposal freeze = state machine | **Yes** | Directly reusable for negotiation-shaped threads. |
| Universal pre-send confirm | **Yes, as the FLOOR, not the ceiling** | Every category gets at least this. Part 2.5 addresses whether some categories get *less* friction (batched) and some get *more* (mandatory full-content review). |
| Reply matching via `In-Reply-To` | **Yes** | Same mechanism, needs a bigger/smarter poll window than 50 messages for a real inbox (2.7). |
| Escalation-on-decline/timeout | **Yes, generalizes to "escalate on anything genuinely stuck."** | |
| Fixed formal-register `SYSTEM_PROMPT` per email type | **No — this is exactly what the CSP writing-style feature replaces** (2.6). | |

## 2.2 Two-layer state design

General email isn't uniformly a negotiation. Most email is one-shot: answer
a question, forward something, acknowledge, introduce two people. Forcing
every email through a 5-state negotiation machine would be the "silently
force-fit" failure mode. Proposed:

**An intent classifier runs before state assignment** (cheap, one LLM call
or even a rule pass), sorting a drafted or reactive email into:

- **INFORMATIONAL** — no outcome is being pursued; nothing to negotiate.
  State path: `DRAFT → SENT → CLOSED`. If a reply arrives, it's read and
  (if it needs a response) spawns a *new* informational or negotiation
  email — it doesn't loop the same state object.
- **PROPOSAL** — JARVIS is asking for or offering something a recipient
  could accept, decline, or counter (a meeting time, yes, but also: a
  price, a deadline, a favor, a change of plan, a request for access). This
  is exactly the scheduler's shape and reuses its state machine verbatim:
  `DRAFT → PROPOSED → {CONFIRMED, COUNTER_PROPOSED, ESCALATED}`, etc.
- **REPLY** — responding to something the recipient initiated. Usually
  informational (`DRAFT → SENT → CLOSED`) unless the reply itself contains
  a proposal (e.g. answering "are you free Tuesday?" with "let's do
  Wednesday instead" is a proposal wearing reply clothing) — the classifier
  checks the outgoing content, not just the trigger, so this collapses into
  one of the other two paths rather than being a third state machine.

This keeps the scheduler's real, tested state machine intact for the case
it's actually built for (negotiated outcomes) instead of awkwardly
overloading COUNTER_PROPOSED to mean "the recipient asked a clarifying
question," which it was never designed to represent.

## 2.3 Authority hierarchy → per-contact policy profile

A persistent, low-frequency-updated record per contact (or per contact
*type* when no specific record exists yet):

```
{
  "contact": "jane@company.com",
  "relationship": "colleague" | "manager" | "vendor" | "family" | "stranger" | ...,
  "can_redirect_outcome": true|false,   # generalizes can_counter_propose —
                                          # can this person's reply change what
                                          # JARVIS does next without escalating?
  "linked_commitments_group": "Q3-vendor-renewal" | null,  # generalizes colocation_group
  "contact_order_priority": 2,           # generalizes hierarchy ordering, when
                                          # a thread has multiple recipients that
                                          # must be sequenced (e.g. tell the
                                          # manager before the team)
  "trust_tier": "established" | "new" | "first_contact",
  "sensitivity_flags": ["financial_discussions", "hr_adjacent"]
}
```

`trust_tier` and `sensitivity_flags` are new — the scheduler didn't need
them because every party was a known HBS faculty/staff contact in a fixed
low-stakes domain. General email needs them because *who* you're writing to
changes the risk of the same content (a casual joke to a close friend vs. a
first-time recipient). This profile feeds both the negotiation-authority
question (2.2/1.2 generalized) and the risk tier (2.5) and the CSP
contextual-variance lookup (2.6) — one profile, three consumers, not three
separate stores.

**Convention reuse (decision 1):** the *structure* of this store is a direct
copy of `eliana_relationship.py`'s shape — a canonical list of typed keys
with defined defaults, a `*_light()` loader for UI/counting that never
parses the heavy fields, version-guarded writes, and a reference function
(`contact_policy_reference()`, mirroring `evaluator_dimension_reference()`)
so any prompt that needs to describe the taxonomy pulls from one source of
truth instead of a second hardcoded copy. **Only the structural pattern
transfers — the actual values don't.** `eliana_relationship.py`'s ten
dimensions (trust, curiosity, attraction, shared_future_desire…) belong to
the fictional Pairing-Protocol relationship and have no bearing on a real
contact's email profile; `contact_policy.py` gets its own, unrelated
taxonomy (`relationship` ∈ colleague/manager/vendor/family/stranger/…,
`trust_tier`, `sensitivity_flags`). Two genuinely different vocabularies,
one genuinely shared engineering pattern — worth being explicit about so a
future session doesn't try to literally merge them.

## 2.4 Observe / intervene / manual-override, made concrete

Given 1.4's finding (not a real mode system, but a fair abstraction), the
design should build it as a real, explicit mechanism this time rather than
two hardcoded gates — but the GATE BEHAVIOR should still be the scheduler's
proven shape, extended by risk tier:

- **Observe** — drafting, reply classification, thread-state advancement,
  matching replies to sent threads. Always autonomous, same as today.
- **Intervene** — the send gate. NOT a single universal `input()` — its
  *strictness* is set by risk tier (2.5): from a low-friction batched
  "sending these in 10 minutes unless you stop me" digest, up to a
  mandatory full-content read-and-approve for anything high-risk. Also
  covers negotiation-thread decisions (Accept/Reject/Escalate), unchanged
  from the scheduler.
- **Manual override** — ESCALATED, same semantics: a human takes the
  thread over completely, autonomy stops for that thread specifically
  (other threads keep running), triggered by decline/timeout/explicit
  human choice, OR (new) by a risk-tier-2 item that a human declines to
  approve.

## 2.5 Risk categorization — the one place this doesn't copy-paste

**You're right that this is the load-bearing design decision, and the
answer is not "treat every email like a meeting-time negotiation."**

**Recommendation: yes, categorize risk first, and give only the lower tiers
the scheduler's light-touch autonomous-with-freeze-window treatment.
Higher tiers get a stricter, mandatory content-review gate that never
auto-sends on a timer.** Reasoning:

1. **The scheduler's own action space is a closed, recoverable set.** The
   worst outcome of a mistaken autonomous move is a wrong meeting slot —
   annoying, but a follow-up email fixes it with no lasting cost. General
   email's action space includes moves with *no cheap undo*: a promise made
   to a client, a number quoted, a commitment implied, a reply sent to the
   wrong emotional register on a sensitive topic. Uniform treatment ignores
   that these aren't the same kind of mistake.
2. **The scheduler already doesn't uniformly auto-send — it gates
   everything the same amount** (1.5). So "uniform treatment" as actually
   built is already maximally cautious (every send needs a click); the
   *design opportunity* isn't to loosen that floor, it's to decide where
   it's safe to loosen it (routine, low-stakes mail) and where it needs to
   get *stricter* than the scheduler ever needed to be (financial/legal/
   sensitive/first-contact mail). A single uniform tier can't do both.
3. **The CSP negative-constraints mechanism (2.6) gives risk categorization
   a second, content-based signal beyond topic** — a technically
   "low-risk" logistics email that happens to violate a known negative
   constraint (e.g. it hedges a date as certain when the user's real
   pattern never commits without a hedge) is itself a risk signal
   independent of subject matter, and should be able to force a tier
   upgrade.

**Concrete three-tier design:**

| Tier | Examples | Gate behavior |
|---|---|---|
| **0 — Routine** | Acknowledgment, logistics/scheduling among established contacts, forwarding with no added commentary, answering a factual question already answered before | Draft autonomously. **Batched, deadline-freeze send** — the scheduler's *freeze* concept generalized: JARVIS shows a digest ("sending these N emails in 10 minutes") and sends automatically unless the human intervenes in that window. This is the one place general email gets treatment *lighter* than the scheduler's baseline (which required a per-batch click every time) — justified because Tier 0 by definition has no consequential content. |
| **1 — Ordinary** | Normal correspondence requiring some discretion: declining an invitation, negotiating logistics with a newer contact, a reply needing judgment about tone (not commitment) | Draft autonomously. **Per-email explicit confirm before send** — no freeze window, no batching; matches the scheduler's actual baseline exactly (1.5). |
| **2 — High-risk** | Financial commitments/numbers, promises or contractual-sounding language, first-time recipients, sensitive topics (legal, HR, health, conflict, apology/damage-control), any negative-constraint violation from 2.6 | Draft autonomously, **but mandatory full-content human review pre-send, no timer, no batching, no auto-send ever.** Consider requiring the human to edit-and-approve rather than one-click approve. No autonomous follow-up drafting without re-review, even for the same thread. |

**Tier assignment = `max(topic_based_tier, contact_policy_tier,
negative_constraint_forced_tier)`** — never averaged, never let a
low-topic-risk email slip through because the recipient or the content
pattern independently says otherwise. Default UP a tier on classifier
uncertainty, never down.

Negotiation-shaped threads (2.2's PROPOSAL path) keep the scheduler's
Accept/Reject/Escalate mechanism regardless of tier — that mechanism is
about *what to do with a counter-offer*, orthogonal to *how carefully to
review the resulting email*, which is still tier-gated.

### 2.5.1 Tier 0 is built but dormant (decision 2)

The tier table above is unchanged, but **Tier 0's lighter gate behavior is
not switched on when this is built.** Concretely:

- The risk classifier always runs and always assigns the real tier
  (0/1/2) to every drafted email — classification is never skipped.
- A separate **activation store** (`email_tier0_activation.json`, same
  tunable-constant-with-env-override convention as `eliana_relationship.
  py`'s `ASYMMETRY_FACTOR`/`CEILING_EXP`) holds a per-*category* on/off
  switch, e.g. `{"acknowledgment": false, "logistics_established_contact":
  false, ...}` — **every category starts `false`.** Categories are the
  same labels the topic classifier already produces for Tier 0 (not a
  second taxonomy).
- **Gate behavior actually applied = `Tier 1` whenever the assigned tier is
  0 and that category's activation flag is `false`.** So today, and until
  you explicitly flip a flag, every email — including everything that
  would classify as Tier 0 — gets the scheduler's real baseline: an
  explicit per-email confirm, no batching, no timer. Tier 2's stricter
  mandatory-review gate is unaffected by this (it only ever gets stricter,
  never needs a dormancy switch).
- Every Tier-0-classified email is logged to the audit trail (2.8) with a
  `shadow: true` marker and, critically, **what the human actually did at
  the Tier-1 review it was really given** — approved unmodified, edited,
  or rejected. This is the track record decision 2 asks for: a category's
  behavior is observable before it can ever run with less oversight.
- **Graduation criterion (proposed default, explicitly tentative — same
  status as the relationship-ledger constants: a starting point to tune
  against real data, not a permanent rule):** a category may be flipped to
  `true` only after N consecutive shadow-classified emails in that
  category were approved unmodified at review, with zero edits and zero
  rejections. Proposing **N = 25** as the starting bar — deliberately
  strict (one edited-away email during shadow review resets the streak to
  0) since this is the one place autonomy actually gets *added* rather
  than an existing gate getting *stricter*. Flipping a flag is a manual
  action (you review the track record and decide), not an automatic
  graduation — the counter informs the decision, it doesn't make it.

## 2.6 Writing-style CSP extraction (new feature, scheduler has none)

The scheduler uses one static, formal, third-person `SYSTEM_PROMPT` per
email type — appropriate because it's writing as "HBS Executive Education
Scheduling Coordinator," an institutional voice, not a person. General
JARVIS email needs to sound like the actual user. Proposed pipeline
(offline/batch extraction, not per-send):

**Source**: the user's Gmail Sent folder (`gmail.readonly`, already the
scope the scheduler uses for a different purpose — same grant, reused for
observation). Pull a representative sample across time and recipients, not
just the most recent N (style drifts, and recency-only sampling would miss
established patterns with less-active contacts).

**Extraction, three layers — mirrors the CSP-block pattern already used
elsewhere in this ecosystem** (Eliana's character-prompt CSP files):

1. **Fixed patterns** — near-universal across the whole sample regardless
   of recipient: baseline sentence length/formality, characteristic
   openers/closers, punctuation habits (em dash use, Oxford comma,
   exclamation frequency), how they sign off by default, how they handle
   greetings when there's an existing relationship.
2. **Contextual variance by recipient/relationship** — a compact table
   keyed by the same `relationship`/`trust_tier` fields as the contact
   policy profile (2.3), so extraction and application share one taxonomy:
   e.g. "with close colleagues: no greeting line, sentence fragments okay,
   sign-off dropped"; "with first-time/external contacts: full greeting +
   sign-off, more hedging language, no in-jokes." Built by clustering the
   sent sample by recipient-relationship (inferred from reply frequency/
   familiarity signals, or a one-time small labeling pass by the user) and
   diffing style features across clusters.
3. **Negative constraints** — the genuinely new, highest-value piece: things
   that are *statistically absent* from the user's real corpus despite
   being common in generic LLM output — "never signs off with 'Best,'",
   "never uses exclamation points in work email", "never over-apologizes",
   "never commits to a specific date without a hedge word", "never opens
   with 'I hope this email finds you well'". Mined by generating a
   baseline draft for a sample of the user's real prompts/contexts with a
   *generic* assistant voice, diffing against what the user actually sent,
   and keeping only patterns that are genuinely absent.

   **Threshold (decision 3, hard rule, not a percentage): a candidate
   pattern is promoted to a NEGATIVE CONSTRAINT only if it appears in 0 of
   the last 50 *relevant* sent emails.** "Relevant" = scoped to the same
   contextual-variance bucket (2.6 layer 2) the pattern was observed in —
   checked within-context, not globally, so a pattern that's genuinely
   universal within "email to strangers" but common in "email to close
   colleagues" is correctly captured as a *contextual* variance rule, not
   forced into a blanket negative constraint that would misfire in the
   other context.
   - **Minimum-sample gate:** if a context bucket doesn't yet have 50
     relevant sent emails, NO pattern in that bucket can be promoted to a
     hard negative constraint yet — insufficient data. It's tracked as a
     soft, non-gating style observation (folded into layer 1/2 prompt
     content, informational only) until the sample exists. This is the
     direct consequence of "a hard gate should mean never" — a rule
     enforced on 12 data points isn't "never," it's premature, and this
     design should never let a thin sample masquerade as a hard gate.
   - Once promoted, a single counter-example in *new* sent mail (post-
     extraction) should demote the constraint back to a soft observation
     rather than silently keep gating on stale evidence — re-extraction
     (below) is what re-evaluates this.

**Where it plugs in:**
- Injected as a CSP-style prompt block into every JARVIS-composed email
  draft call (fixed patterns + the contextual-variance row matched to this
  recipient's `relationship`).
- Negative constraints are checked as a **separate validation pass on the
  finished draft**, not just prose in the prompt — if a draft trips one,
  it's flagged visibly in whatever review surface the tier (2.5) already
  requires, and **a negative-constraint violation forces at minimum a Tier
  1→2 upgrade** regardless of topic, per 2.5's `max()` rule. This is the
  concrete mechanism connecting the two new features you asked for.

**Transparency**: the extracted profile should be shown to the user once
for confirmation/edit before it's trusted — don't silently assume the
model's inference of "how you write" is correct. This is also the current
hard stop on scope (guardrails, header): the pipeline runs on
`gmail.readonly` only and produces a profile for your approval; nothing
requests `gmail.send` until that approval happens.

**Re-extraction cadence (decision 4): volume-triggered, not calendar.**
Reuses `eliana_digest.py`'s exact cadence-counter mechanism — a restart-
safe counter in `eliana_memory/cadence.json` (same file, new key:
`sent_emails_since_style_extraction`), incremented once per newly-observed
sent email (the same Gmail-Sent poll that feeds the negative-constraint
recheck above), firing the full re-extraction pipeline when it crosses
**N = 100** (proposed starting default, tunable, same "not a permanent
default" status as everything else numeric in this design) and resetting
to 0. Volume-triggered rather than calendar-based because style drift
tracks *how much you've written*, not elapsed time — a quiet month
shouldn't trigger a pointless re-extraction on a stale sample, and a
high-volume week shouldn't wait for a calendar boundary while the profile
goes stale. Each re-extraction is versioned (`style_profile_history.
jsonl`, one row per version — same append-log shape as `relationship_dims_
history.jsonl`) so a draft can always be traced to the exact profile
version that produced it.

## 2.7 Gmail integration plan

**Current status, confirmed: `gmail.readonly` only, and only for the CSP
extraction pipeline. `gmail.send` is explicitly not to be requested yet** —
this holds even once implementation starts, until you've reviewed and
approved an extracted style profile. Nothing in this design should be read
as authorizing a send-scope request before that happens.

- **Reuse the scheduler's auth pattern** (OAuth installed-app flow, cached
  `token.json`, refresh-before-reprompt) — it's correct and simple for a
  single-user desktop tool. Factor the duplicated `get_gmail_service()`
  into one shared module this time (1.6 flagged the scheduler's own
  duplication as a seam worth fixing, not repeating).
- **Scope staging, not one big grant upfront**: start with `gmail.readonly`
  alone to run the CSP style-extraction pipeline (2.6) and let the user see
  and approve the extracted profile *before* ever requesting `gmail.send`.
  This is a meaningfully bigger trust ask than the scheduler's narrow
  faculty-scheduling mailbox — JARVIS reading a real personal Sent folder —
  so staging consent (read first, prove the profile is right, then ask for
  send) is worth the extra step the scheduler didn't need.
- **Credential isolation**: separate `credentials.json`/`token.json` (or
  whatever this ecosystem's secret-storage convention is) from any other
  integration's secrets, gitignored, same as the scheduler already does.
- **Reply detection at scale**: the scheduler's `maxResults=50` inbox scan
  is fine for a low-volume scheduling mailbox; a real personal inbox needs
  either a proper Gmail `history.list` incremental sync (Gmail's changelog
  API, avoids re-scanning) or at minimum a `q=` search scoped to open
  thread IDs rather than a flat recent-50 list.
- **Content format**: the scheduler sends plain-text only. General email
  should probably support reply-in-thread (Gmail `threadId` / proper
  `References` header chaining) so JARVIS's replies land in the same Gmail
  conversation view rather than as a new top-level thread — the scheduler
  doesn't need this because it's always sending first-contact-shaped
  messages, general email frequently won't be.

## 2.8 Module shape — mapped onto Eliana-JARVIS's real conventions (decision 1)

Not the scheduler's flat file-per-concern layout — Eliana-JARVIS's actual
conventions, reused directly rather than reinvented:

| Module | Role | Reused convention |
|---|---|---|
| `eliana_email_state.py` | Two-layer state machine (2.2): `Status` enum (informational: DRAFT/SENT/CLOSED; negotiation: the scheduler's 5, borrowed verbatim), `VALID_TRANSITIONS`, `transition()`. | The scheduler's `state.py` validation logic is genuinely good and has no Eliana equivalent to reuse — kept as designed. Persistence moves from Scheduler's unlocked flat `state.json` to `eliana_memory`'s `_read_jsonl`/`_write_jsonl` + `_WRITE_LOCK` + atomic-tmp-replace pattern — a real robustness upgrade Eliana already has and Scheduler doesn't. |
| `eliana_contact_policy.py` | Per-contact profile (2.3). | Structural shape of `eliana_relationship.py` (canonical typed keys, defaults, `*_light()` loader, version-guarded, reference function) — see 2.3's note on what transfers and what doesn't. |
| `eliana_style_profile.py` | CSP extraction pipeline (2.6): sampling, 3-layer extraction, the 0-of-50 negative-constraint validation, volume-triggered re-extraction. | Renders its output as **actual CSP-format prompt blocks** — bracketed sections (`[FIXED PATTERNS]`, `[CONTEXTUAL VARIANCE — colleague]`, `[NEVER]`) in the same authoring style as `TIFERET_WORLD_CSP`/`ELIANA_SELF_CSP` in `eliana_prompts.py`, not a bespoke format. The 3 layers are DATA (per-user extracted, versioned), but the renderer that turns them into prompt text lives in `eliana_prompts.py` alongside the other CSP constants, following the same `xxx_full()` / `xxx_for_generation()` split this session already used for `TIFERET_WORLD_CSP` (full profile for the risk classifier's judgment calls, a trimmed render for the drafting call itself). |
| `eliana_email_risk.py` | Tier assignment (2.5): topic classification, the `max()` combination, the Tier-0 shadow/activation mechanism (2.5.1). | Off-path judgment call — reuses `eliana_evaluator.py`'s `_call_model`/`_extract_json` + "never raises, safe conservative fallback" philosophy verbatim. On ANY classifier failure, the safe fallback is **Tier 2** (most caution), the mirror image of `EMPTY_EVALUATION`'s safe-no-op default (there, doing nothing is safe; here, assuming the least autonomy is safe). |
| `eliana_email_draft.py` | Composition: intent classification (2.2), drafts using the style profile, tags with intent + tier. | Same off-path/model-call conventions as `eliana_conversational.py`'s generation path; provider/model selection goes through `eliana_prompts.py`'s centralized PROVIDER ASSIGNMENTS block (one place, `DEFAULT_EMAIL_DRAFT = "..."`) rather than a hardcoded `MODEL = "claude-sonnet-4-5"` literal duplicated per file — Part 1 flagged that literal duplication (1.6) as a Scheduler seam specifically worth not repeating. |
| `eliana_email_send.py` | The gate + actual Gmail send. | **The gate itself is the existing tool-permission system, not a bespoke confirm dialog** — see below. Send mechanics (MIMEText → base64 → `messages().send()`, then the Message-ID re-fetch for reply-matching) are reused from `outreach.py` largely as-is; that part of the scheduler's design is sound. |
| `eliana_gmail_client.py` | Shared OAuth + send + poll. | Fixes the scheduler's own duplication (1.6: `get_gmail_service()` copy-pasted in two files) — one client module, following the `eliana_memory.py`-as-leaf pattern (imports nothing else in the project). |
| `eliana_email_reply_watch.py` | Poll/match replies via `In-Reply-To`, classify, drive state transitions. | Descendant of `reply_interpreter.py` + `coordinator.py`'s reply half; classification is off-path per the same convention as `eliana_email_risk.py`. |

**The permission-system reuse (the one genuinely new insight from this
refinement pass):** Eliana-JARVIS already has a capability-level allow/ask
permission system (`.claude/settings.local.json` — routine ops auto-approved,
destructive ops gated, no deny array) and `executor.py`'s `can_use_tool`
callback + `action_log.jsonl` audit trail for TASK-mode tool calls. **Tier
1 and Tier 2's "ask before proceeding" gate should be implemented AS a
gated tool call through this existing system** — registering email-send as
a capability whose permission tier maps directly onto the settings file's
allow/ask granularity — rather than building a second, parallel
confirm-dialog mechanism the way the scheduler's `input()`/button pattern
is bespoke to it. Two things this existing system doesn't natively give
tier 0's *dormant* design, though, so those stay custom: (1) it's binary
(auto/ask), not tri-state with a timer, so the freeze-window behavior
(when eventually activated) is still bespoke logic layered on top of an
"auto" grant, not a permission-system primitive itself; (2) it's not
per-category out of the box — the category-level activation store (2.5.1)
is the piece that decides which capability grant a given drafted email
routes through. Net effect: less new surface to build than a from-scratch
approval UI, and the audit trail (action_log.jsonl-equivalent) comes for
free instead of being reinvented.

## 2.9 Remaining open items

Decisions 1-4 from your last message are now specified above (2.3/2.5.1/2.6/2.8) rather than open. What's left:

1. **Tier-0 graduation criterion (2.5.1)** — proposed N=25 consecutive
   unmodified-approvals per category. Confirm, or set your own bar.
2. **Re-extraction volume trigger (2.6)** — proposed N=100 new sent emails.
   Confirm, or set your own number.
3. **The permission-system-reuse plan (2.8)** — confirm this is the right
   integration point before any implementation targets it, since it's new
   since the first pass and touches an existing, working mechanism
   (`.claude/settings.local.json` + `can_use_tool`) rather than purely
   additive code.
4. Tier boundaries/examples (2.5's table) — confirmed unchanged, nothing
   further needed here.
