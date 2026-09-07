# Checkpoint: Genesis Cutscene Entry Point + Player

## Read first
1. `CLAUDE.md` (compact context) — the whole file, especially Section 18 (V-Model UI),
   Section 2 (non-core/replaceable layers), Section 26 (what not to do), and Section 27
   (priority order).
2. `GENESIS_CUTSCENE_MASTER.md` — this is the full, exact dialogue/panel script. Treat
   it as the single source of truth for all [GOD]/[ELIANA] lines, panel order, panel
   metadata, and transition/reveal rules. Do not rewrite, paraphrase, reorder, or
   invent any dialogue in it.
3. Current git status/diff, and the existing `ui/*` structure, before writing anything.

## What this checkpoint is
A new, self-contained onboarding flow: a "Get to know Eliana" entry point that plays
the 16-panel Genesis cutscene end to end, click-to-advance, exactly as specified in
`GENESIS_CUTSCENE_MASTER.md`.

## What this checkpoint is NOT
This is presentation only. Do not build, stub, or scaffold the actual "game" (the
question-and-answer flow that follows the cutscene and lets Eliana build a model of
the user). That is a later checkpoint. Do not add any code path that writes to
`eliana_memory.py`'s user model, relationship model, or any other long-term store as
part of this work. Do not add a new cognitive/core file. Do not add any new LLM call.

## Entry point
Add a "Get to know Eliana" (or equivalently named) entry point somewhere in the
existing UI. Use your own judgment on exact placement — follow whatever convention
the current sidebar/top-bar/mode-selector already establishes, so it looks native
rather than bolted on.

## Cutscene screen behavior
- Full takeover: when the cutscene is playing, hide/replace the normal chat view
  entirely (own screen or route). Do not overlay it on top of the conversation UI.
- Implement it as a client-side state machine over the 16 panels, driven entirely by
  `GENESIS_CUTSCENE_MASTER.md`'s Section B. You decide the concrete file format for
  the script data (JSON, JS module, etc.) — generate it from the master doc, don't
  hand-retype it, and keep it easy to diff against the master doc if the master doc
  changes later.
- Respect the master doc's runtime semantics exactly:
  - One [GOD] or [ELIANA] entry = one click/reveal.
  - Previously revealed dialogue in the current panel stays visible.
  - [STAGE], [TRANSITION], and [END PANEL] are never rendered to the player.
  - Only the text payload inside [GOD]/[ELIANA] tags is player-visible.
  - After a panel's final entry, the next click advances to the next panel per that
    panel's [TRANSITION].
  - Apply the GOD vs. ELIANA visual styling described in Section A (typography,
    color, box treatment) as closely as the current UI's design system allows.
- Panel 16 ends the sequence with a "TO BE CONTINUED" state (per its
  [TRANSITION]) — there is no panel 17 yet. On this screen, clicking through returns
  the player to the original UI — the normal Eliana voice/conversation interface —
  exactly as if the cutscene had never been entered. This return-to-original-UI
  behavior is the permanent contract for this exit point, not a temporary stopgap:
  when the Q&A "game" is implemented in a later checkpoint, the game will end and
  return to this same original UI state. For now, since the game doesn't exist yet,
  "TO BE CONTINUED" is the last screen before that return. Don't build anything
  beyond that.

## Assets
Each panel's DEV METADATA lists a BG asset and a TEXT/UI reference asset (the
TEXT.png is a design reference only — never render it at runtime). Some of these
filenames were inferred/normalized during script consolidation and are not yet
confirmed to exist as real files (see the master doc's panel notes for panels 7–11
specifically). If an asset is missing, don't block or fail silently — surface it
clearly (console warning, placeholder, or similar) and continue, so this can be
implemented and tested even before final art lands.

## Guardrails (from CLAUDE.md, restated for this task)
- Stay on `main`. Do not create a new feature branch unless asked.
- Do not push unless explicitly asked.
- This is UI-layer work (`eliana_ui.py` / `ui/*` territory) — no cognition, no
  additional LLM call, no changes to canonical history, memory, evaluator, or affect
  systems.
- Don't broaden scope into the Q&A game, memory writes, or "Checkpoint 3"-style work
  just because it's adjacent — finish and validate this narrow slice first.

## When done, report
- What file(s) hold the cutscene data and player logic.
- Where the entry point was placed and why.
- Confirmation that all 16 panels play in order with dialogue matching
  `GENESIS_CUTSCENE_MASTER.md` verbatim.
- Any asset filenames that don't currently exist on disk.
- Any deviation from this brief, and why.
