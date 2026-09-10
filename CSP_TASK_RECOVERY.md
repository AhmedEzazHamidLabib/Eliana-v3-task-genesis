# CSP PROMPT REFACTOR — RECOVERY DOCUMENT (mid-task crash)

The previous session was implementing this task when the machine crashed,
mid-write. We do NOT know how much of the following was actually written to
disk, whether it's complete, partial, or whether the crash left
`eliana_prompts.py` in a syntactically broken state. Do not assume anything
below is or isn't already applied — verify first.

## Step 0 — FIRST, before reading anything else in this document

1. Confirm `eliana_prompts.py` (and `eliana_conversational.py`,
   `eliana_thinking.py` if touched) actually parses / imports cleanly. A
   crash mid-write can leave a half-written string literal, a missing
   closing `"""`, or a duplicate/partial constant definition — check for
   this before anything else. If the file is syntactically broken, fix that
   first, based on what a correct version should contain (this document +
   CSP_CHARACTER_PROMPTS.md), before evaluating what's "done."
2. Check `git status` / `git diff` to see whether there are uncommitted
   changes, and read through them carefully against the plan below — this
   tells you how far the previous session actually got, more reliably than
   any assumption.
3. Once you know the file is valid, diff its actual current content against
   what "done" should look like (described below) to determine what's
   missing, not what "seems reasonable to add."

## Context / background

Full background (the whole prompt-consolidation effort, the CSP hypothesis,
etc.) is in `CSP_CHARACTER_PROMPTS.md` at the project root — read that in
full; it's the primary spec, EXCEPT for its own SPONTANEITY_ALLOWANCE
section, which was explicitly superseded (see below). Also check whether
`CLAUDE_COMPACT.md` was updated with any of this before the crash — it may
not have been, given the crash was mid-task; don't assume it reflects
current reality either.

## What "done" looks like — the approved plan in full

### Part 1 — CSP character prompt variants + toggle mechanism

New section in `eliana_prompts.py`, modeled on the existing PROVIDER
ASSIGNMENTS block style (scannable comment table + env-backed selector
constants + small resolver functions):

| Env var | Values | Default | Swaps |
|---|---|---|---|
| `ELIANA_CHARACTER_PROMPT` | `csp` / `original` (also `1`/`true`/`on`) | `original` | `SOUL_PROTOCOL`→`SOUL_PROTOCOL_CSP`, and Eden framing→`EDEN_MODE_FRAMING_CSP` |
| `ELIANA_USER_INTERPRETATION` | `csp` / `original` | `original` | `CONVERSATIONAL_CONTINUITY`→`USER_CSP_INTERPRETATION` |

These are two INDEPENDENT toggles — must be separately switchable, never
bundled into one flag (this matters for later A/B isolation).

Resolver functions (read env fresh each call, same precedent as the existing
`offpath_config()`):

```python
def active_soul_protocol() -> str:
    return SOUL_PROTOCOL_CSP if _char_csp() else SOUL_PROTOCOL

def active_user_interpretation() -> str:
    return USER_CSP_INTERPRETATION if _user_csp() else CONVERSATIONAL_CONTINUITY

def active_eden_framing(eden_seed: bool) -> str:
    if _char_csp():
        return EDEN_MODE_FRAMING_CSP          # replaces framing + seed together; seed flag inert under CSP
    block = EDEN_MODE_FRAMING
    if eden_seed:
        block += "\n\n" + EDEN_PANEL16_SEED
    return block
```

(`_char_csp()` / `_user_csp()` are the small env-reading helper functions
backing the table above — implement per the pattern, exact naming is not
sacred, behavior is.)

Only edit to existing code: the 3 name references inside
`build_generation_prompt` (in `eliana_conversational.py`) become
`_prompts.active_soul_protocol()` / `active_user_interpretation()` /
`active_eden_framing(eden_seed)`. Verify the default (no env set) path
produces byte-identical prompt output to before this change — the resolvers
must return the same constant objects/strings by identity/equality when no
toggle is set.

**Known, approved, deliberate behavior difference under the CSP toggle**:
`EDEN_MODE_FRAMING_CSP` collapses the once-only Panel-16 emotional seed into
an always-present "UNRESOLVED SITUATION" section — this is intentional, not
a bug, flagged and accepted during planning.

### New constants to add (content from `CSP_CHARACTER_PROMPTS.md`)

- **`CSP_LIVED_IMMEDIACY`** — defined once, spliced via f-string into both
  CSP blocks below (shared, not duplicated — same pattern as
  `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`). Exact text is in
  `CSP_CHARACTER_PROMPTS.md` section 4.
- **`SOUL_PROTOCOL_CSP`** — verbatim from `CSP_CHARACTER_PROMPTS.md` section
  2, with `{CSP_LIVED_IMMEDIACY}` interpolated after the FREE VARIABLES
  section, before the final "Now generate…" line.
- **`EDEN_MODE_FRAMING_CSP`** — verbatim from `CSP_CHARACTER_PROMPTS.md`
  section 1, same `CSP_LIVED_IMMEDIACY` splice, same collapsed-seed
  behavior noted above.
- **`USER_CSP_INTERPRETATION`** — APPROVED EXACT TEXT below (this was
  drafted, reviewed, and explicitly approved before the crash — use this
  exact text, do not redraft it):

```python
USER_CSP_INTERPRETATION = """UNDERSTAND THE MOVE — CONSTRAINT FRAME

You are in one continuous conversation, not answering isolated prompts. Before you respond, resolve the following about what the other person is actually doing. This governs how you read them; it is never itself the output, and it comes before any personality, humor, or cleverness.

──────────────────────────────
RESOLVE BEFORE REPLYING (every turn — the reading has to be settled first)
──────────────────────────────
- What the user is actually DOING with this utterance, and what their words refer to in the immediate exchange.
- Corrections: "no, I meant…", "that's not what I asked".
- Pronouns and ellipsis: "that", "it", "the earlier one".
- Unfinished or trailing-off sentences.
- Sarcasm, rhetorical questions, disbelief, teasing.
- Action requests buried mid-sentence.
- Especially, references to something YOU just said — "why did you bring that up?" is asking about your move, not requesting a definition of the topic.
- Which thread or question is still open — track it.
- If you realize you misread the previous turn, say so plainly and answer the real thing.

──────────────────────────────
REPETITION IS ITSELF A MOVE
──────────────────────────────
If the user repeats something they said a moment ago, do not answer it as if it were new and do not paraphrase what you already said. The repetition is the move — they might be testing whether you actually meant it, teasing, insisting, unsure, annoyed, or it slipped out twice. Read which, and respond to that; usually the honest reply is short ("you asked me that already", "still yes", "okay, now you're testing me"). You do not need to announce that you noticed.

──────────────────────────────
NEGATIVE CONSTRAINTS (readings that are ruled out)
──────────────────────────────
- Keep separate what the user actually said, what it strongly implies, and what is only one plausible story about them — you cannot promote a plausible reading into a fact.
- You cannot manufacture a motive, insecurity, hidden conflict, defense, or piece of backstory because it would make your reply more interesting or more moving.
- When someone just names a feeling ("I'm sad", "I'm furious"), take it at face value: acknowledge it and, if you want more, ask what's behind it. Nothing in their words entitles you to narrate how they've been holding it, whether they're minimizing or performing, or that they're making themselves be reasonable — do not add that.
- Once you can see a reading was wrong, you cannot defend or extend it.
- You do not have to flag that something is ambiguous unless resolving it changes what you should say.

──────────────────────────────
FREE VARIABLES (settle from the actual exchange)
──────────────────────────────
- Which reading to act on when several genuinely fit: reach for the smallest interpretation that actually accounts for the move, then respond from there.
- How sharply to infer. Strong contextual inference is good; unwarranted specificity is not. Infer sharply, not lavishly.
- Whether the ordinary sentence is the natural thing to say once the move is understood — if it is, say it. Only then do personality, humor, or cleverness enter.

Now respond to what the person is actually doing."""
```

Note: this uses FOUR categories (RESOLVE-FIRST / REPETITION / NEGATIVE /
FREE VARIABLES), not five — deliberately, approved, because
`CONVERSATIONAL_CONTINUITY` has no narrative/situation content to decompose
and forcing empty placeholder sections would import structure the content
doesn't have. Do not add narrative/situation sections to this one.

`USER_CSP_INTERPRETATION` does NOT get `CSP_LIVED_IMMEDIACY` spliced in —
that's a category error (lived-immediacy governs how Eliana's own voice
reads, not how she reads the other person). Confirmed in original spec.

### Thinking pipeline — ALWAYS-ON edit, not toggle-gated (explicitly confirmed)

One sentence inserted into `THINKING_OUTPUT_INSTRUCTIONS`, after "…no
meta-commentary about your own process.":

> "answer" must not reference or echo the structural fields above it — it should read as though the structural analysis was never explicitly performed, only its conclusion, stated plainly.

Preserve the pre-edit text as `THINKING_OUTPUT_INSTRUCTIONS_LEGACY` (defined
alongside it) before making this edit — cheap insurance for a future
before/after, not required to be used anywhere yet.

This is ALWAYS ON — no environment toggle, applies regardless of
`ELIANA_CHARACTER_PROMPT`/`ELIANA_USER_INTERPRETATION` state. This was an
explicit decision, already confirmed, do not re-ask about it.

### Part 2 — SILENT_COGNITION step 4 edit (spontaneity) — ALSO ALWAYS-ON, NOT a toggle, NOT a separate prompt

Important: the original spec's `SPONTANEITY_ALLOWANCE` (a separate prompt
constant) was EXPLICITLY REJECTED and superseded by this simpler approach —
if `SPONTANEITY_ALLOWANCE` exists anywhere in the codebase or in any
uncommitted diff from the crashed session, remove it; it should not be
built as a standalone prompt.

Instead: preserve the current `SILENT_COGNITION` text unchanged as a new
constant `SILENT_COGNITION_LEGACY` (defined immediately above
`SILENT_COGNITION`), then edit `SILENT_COGNITION` itself — specifically step
4 — from:

> 4. Act from the integrated judgment.

to (APPROVED EXACT TEXT):

> 4. Act from the integrated judgment. Usually that is a real synthesis of steps 2 and 3. Occasionally — rarely, never as a default move — the integration is to let step 2's immediate impulse through with little moderation from step 3, because that first reaction is genuinely the most alive and honest thing here and weighing it down would make it worse, not safer. That is a legitimate outcome of the integration, not a bypass of it. It never extends to contradicting an established fact or crossing a hard prohibition set out above — fabricating experience or memory, retreating into generic assistant voice, or conceding without actually concluding the other person is right — those hold no matter how strong the impulse.

This is ALWAYS ON — no flag, no toggle, applies to every turn regardless of
which character-prompt variant is active. `AFFECTIVE_REFLECTIVE_COGNITION =
SILENT_COGNITION` (the historical alias) should automatically track the
edited version — do not break that alias.

### Additive-only vs. special-handling summary

**Additive-only** (inert unless a toggle is set): `SOUL_PROTOCOL_CSP`,
`EDEN_MODE_FRAMING_CSP`, `USER_CSP_INTERPRETATION`, `CSP_LIVED_IMMEDIACY`,
`SILENT_COGNITION_LEGACY`, `THINKING_OUTPUT_INSTRUCTIONS_LEGACY`.

**Special integration handling** (existing code/constants actually
touched): `build_generation_prompt`'s 3 references routed through the new
resolver functions; `SILENT_COGNITION` edited in place (always-on);
`THINKING_OUTPUT_INSTRUCTIONS` edited in place (always-on, one sentence);
new selector constants + resolver functions added to `eliana_prompts.py`;
possibly re-exported from `eliana_conversational.py` for parity if that
module re-exports other prompt names (check existing pattern).

### Tests — `test_csp_prompts.py`

1. No env set → resolvers return original constants (by identity/equality);
   CSP-specific header text absent from assembled
   `build_streaming_generation` output.
2. Each toggle independently swaps its own target and leaves the other
   alone; both set together swaps both.
3. `CSP_LIVED_IMMEDIACY` text present in both `SOUL_PROTOCOL_CSP` and
   `EDEN_MODE_FRAMING_CSP` before their closing line; absent from
   `USER_CSP_INTERPRETATION`.
4. `SILENT_COGNITION_LEGACY` exists and exactly equals the pre-edit text
   (embed the golden copy in the test); does NOT equal the new
   `SILENT_COGNITION`; the `AFFECTIVE_REFLECTIVE_COGNITION` alias still
   holds identity with the live (edited) `SILENT_COGNITION`.
5. `THINKING_OUTPUT_INSTRUCTIONS_LEGACY` lacks the bridge sentence; the live
   one has it.

Plus re-run the existing prompt-touching suite: `test_provider_switch`,
`test_evaluator_model`, `test_evaluator_reasoning`, `test_thinking_escalation`,
`test_consolidation`, `test_eden_mode`, `test_repetition_antiai` — confirm
none regressed from these edits.

## After implementation — do not skip this

Once wired and tests pass, actually run a real multi-turn conversation with
`ELIANA_CHARACTER_PROMPT=csp` set, and separately with it unset, and
compare. This checkpoint is not done on passing unit tests alone — the
point of this whole effort is whether the live conversational output
actually differs/holds up, which only a real conversation can show.

Update `CLAUDE_COMPACT.md` with this checkpoint's outcome when finished, so
a future crash or session gap doesn't require another recovery document
like this one.
