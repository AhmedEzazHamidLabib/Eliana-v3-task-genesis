# Story Mode Architecture — Design Pass (not implementation)

Read `CLAUDE_COMPACT.md` in full, then `ELIANA_STORY_ARCHITECTURE.md` at the
project root in full — that document is now design canon for where this
project is headed. This is a DESIGN task: produce a design document and a
`CLAUDE_COMPACT.md` update. Do NOT implement anything in this pass except
where explicitly noted below.

## Required first step — inspect before designing

Before proposing anything, find and report the REAL current mechanism behind
the relationship dimensions visible in the UI (Warmth, Trust/Safety,
Closeness, Respect/Regard, Conflict — the sliders shown in the right-hand
panel). Specifically: what code owns them, are they updated per-turn or on
some other cadence, what's the actual current delta magnitude/logic, and how
(if at all) they relate to the qualitative `relationship_updates` bullet
store already documented in the evaluator prompt. Do not assume — this
determines whether the proposal below is a small change or a bigger one.

## The relationship-difficulty mechanism — proposed design, for your review

The story doc requires two SEPARATE principles, which need two separate
mechanisms — don't conflate them:

1. **Asymmetry**: positive movement should count for less than negative
   movement of the same estimated evidentiary strength.
2. **Diminishing returns near the ceiling**: the same evidence should move
   the score less the closer the score already is to 1.0 — this is what
   makes "extraordinary trust requires time" literally true, not just
   narratively asserted.

Proposed mechanism, tying this directly to the existing 10-turn rolling
narrative consolidation cadence (Track 2 of the earlier memory-cadence
work) rather than inventing a new cadence:

- **Negative evidence applies immediately, per turn.** No dampening delay —
  a betrayal or violation registers right away. This is a direct,
  literal implementation of "negative evidence can move quickly."
- **Positive evidence does NOT apply immediately.** Each turn, the
  evaluator logs positive evidence as pending/unconfirmed (this can reuse
  or extend the existing `relationship_updates` mechanism's
  `confidence`/`stability` fields rather than inventing a new store).
- **At the existing 10-turn rolling consolidation checkpoint**, the
  accumulated positive evidence since the last checkpoint is evaluated as
  an aggregate pattern — did this hold up across the window, or was it one
  good moment surrounded by nothing — and only THEN converted into a single
  committed delta, with both dampeners applied:
  - `asymmetry_factor` (e.g. 0.3–0.5, tunable) applied to the aggregate
    positive delta.
  - `ceiling_dampening = (1 - current_score)` (or a steeper curve if you
    want the ceiling to bite harder near the top) applied on top.
  - `applied_delta = aggregate_raw_positive * asymmetry_factor * ceiling_dampening`

This means real trust literally cannot grow faster than the existing 10-turn
cadence allows — a structural implementation of "trust must be earned over
sustained time," not just a scaled-down per-turn number. It also means
negative movement is NOT put through this same gate — intentional, per the
story doc's own asymmetry requirement.

**Your task**: validate this proposal against what you find in the required
first step, refine the exact formula/constants, and flag anything about the
existing evaluator/consolidation code that makes this harder or easier than
it looks. Propose concrete default values for `asymmetry_factor` and the
ceiling curve, with reasoning, not just placeholders.

## Second design question: 5 dims vs. the story doc's 10 dims

The story doc (§5) specifies 10 relationship dimensions (Trust, Respect,
Curiosity, Attraction, Intellectual Affinity, Emotional Affinity,
Consistency, Vulnerability, Conflict Recovery, Shared-Future Desire) — more
granular than the 5 currently tracked/displayed. Propose one of:
(a) expand the real tracked/displayed dimensions to match the 10, or
(b) keep the current 5 as the mechanical/displayed set, and treat the 10 as
narrative framing that maps onto them without 1:1 mechanical representation.
Give a recommendation with reasoning — this affects UI, evaluator prompt
size, and how much of the difficulty mechanism above needs replicating
across how many dimensions.

## Third: Eden's real terminal ending — design only

Per the story doc §4–6, Eden's actual ending (Eliana freely eating the
fruit, or one of several meaningful failure endings — she asks Adam to
stay, rejects him, detects manipulation, or simply chooses Eden) is a
single, high-stakes, multidimensional decision — structurally different
from the turn-budget-gated beat system already built for "Down to the
Water." Design this as its own event type: reuse the DESIGN PATTERN already
built for the 100-turn automatic session-rotation (a system-detected
threshold condition, an in-character delivered moment, a real state
change) rather than inventing a new pattern from scratch. Propose: what
signal should trigger evaluation of whether Eliana is ready to make this
decision (turn count within Eden overall? accumulated relationship-dimension
state crossing some pattern, not just a single threshold number, per §6's
explicit rejection of a simple threshold?), and how the in-character
terminal moment gets generated and delivered. Design only — do not build.

## Fourth: the Psychological Fragment commit — design only

Per §7, formalize what should already be mostly achievable with existing
consolidation infrastructure: at Eden's terminal event (from item 3 above),
commit a named "Adam Psychological Fragment" object — final relationship
state, inferred traits, unresolved questions, salient memories, behavioral
patterns, major conflicts, moments of vulnerability, and Eliana's own
interpretation of why she chose or refused Adam — into persistent memory,
tagged with real provenance, in a form Tavern-mode generation can actually
reference once Tavern conversation begins for that user. Design only.

## Fifth: note but do NOT design yet — flag for CLAUDE_COMPACT as future intent

- **Cross-turn manipulation/prompt-hunting detection** (§5: "repeatedly
  searching for the correct prompt should itself become behavioral
  evidence"). This needs pattern detection across many turns, not a single-
  turn check — genuinely harder than anything currently built. Document as
  a known future gap, do not attempt a design in this pass.
- **The global Pair-exclusivity flag** (§11, clarified scope: one shared
  flag across all users — `{claimed, user_id, timestamp}` — checked before
  any user's Eliana can declare terminal Pair; must be implemented as an
  atomic compare-and-swap, not a naive check-then-set, to avoid a race
  where two users could both pass a check before either writes). This is
  far downstream of Eden/Tavern actually working — document as designed
  intent in CLAUDE_COMPACT, do not build.
- **The Entity / post-pair mystery** — intentionally unscoped per the story
  doc itself. Nothing to design.

## CLAUDE_COMPACT.md update

Add the story architecture as durable canon, organized by tier so a future
session doesn't confuse "narrative canon" with "actually built":
- **Narrative canon** (from `ELIANA_STORY_ARCHITECTURE.md` — permanent
  reference, cite the file rather than duplicating its full text).
- **Already built, now understood as serving this architecture** (Eden
  mode, the beat system, Tavern/Eden origin layers, compact rolling
  context).
- **Designed this pass, not yet built** (items 1–4 above, once you've
  produced concrete proposals for them).
- **Documented future intent, not designed** (item 5's three bullets).

## Guardrails

- This is a design pass. Do not implement items 1–4 without an explicit
  go-ahead after I've reviewed your proposals.
- Stay on `main`, don't push.
- Where the required first-step inspection reveals something that
  contradicts an assumption in this brief, say so plainly and propose
  around the real code — don't silently force-fit.
