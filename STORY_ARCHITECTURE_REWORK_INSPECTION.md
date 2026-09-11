# Story Architecture Rework — Required Inspection + Concrete Plan

Response to `STORY_ARCHITECTURE_REWORK_CONSOLIDATED.md` process steps 1–2.
**Nothing implemented. This is the review artifact; awaiting go-ahead before any code.**

Branch: `main` (unchanged, not pushed). Inspection date: 2026-09-10.

---

## PART 1 — REQUIRED FIRST STEP: the real current relationship mechanism

The consolidated brief (and the three prior docs) assume there is a
**numeric relationship-dimension mechanism with per-turn / periodic delta
logic** already running behind the UI sliders. **There is not.** This is
the single most important finding and it changes the size of the work.

### 1.1 What the UI "relationship" panel actually is

`eliana_ui.py:65` —

```python
_RELATIONSHIP_DIMS = ["social_warmth", "social_closeness", "trust_safety",
                      "respect_regard", "conflict"]
```

`_relationship_view()` (`eliana_ui.py:433`) reads these **five keys straight
out of `eliana_affect` — Eliana's own 17-dimension affect state** (the
`"social"` group, `eliana_affect.py:94`). It is *not* a relationship ledger.
It is **"how she feels toward this person at this moment"**, and it has the
same mechanics as every other affect dimension:

| Property | Value (`eliana_affect._DIMENSIONS`) |
|---|---|
| `social_warmth` | baseline 0.50, decay 0.09/turn toward baseline |
| `social_closeness` | baseline 0.45, decay 0.06 |
| `trust_safety` | baseline 0.55, decay 0.06 |
| `respect_regard` | baseline 0.55, decay 0.07 |
| `conflict` | baseline 0.20, decay 0.28 |

- **Owner:** `eliana_affect.py`. **Cadence:** every turn, off-path, inside
  the existing evaluator finalize (`commit_from_evaluation`).
- **Delta logic:** the evaluator returns
  `eliana_affect_update.dimension_deltas` (signed, per dimension). Each turn
  the dimension first **decays toward baseline** (`_decay_toward`), then the
  signed delta is applied, clamped to `MAX_ELIANA_DELTA = 0.15` per
  dimension and `MAX_ELIANA_STEP = 0.22` total move/turn
  (`eliana_affect.py:395`).
- **Key point: it is not an accumulator.** With no reinforcing evidence
  every one of these five drifts back to 0.45–0.55 within ~10–15 turns.
  "Trust" here decays to 0.55 if you stop demonstrating it. Nothing about
  it implements "extraordinary trust requires sustained time" — the
  opposite: it forgets.
- It is **not persisted as a relationship history** beyond
  `affect_history.jsonl` snapshots, and it has no ceiling / asymmetry
  logic.

### 1.2 The qualitative `relationship.jsonl` store

`eliana_memory.py:586` `load_relationship()` / `apply_relationship_update()`.

- A **hypothesis/bullet store** — text entries with `confidence`,
  `stability`, `observation_count`, `kind ∈ {norm|joke|disagreement|event|
  trust|pattern}`, embeddings for retrieval. Shape identical to the
  user-model store.
- Written from the evaluator's `relationship_updates[]` output key
  (`eliana_evaluator.py:150`, schema `eliana_prompts.py:1238`) and from
  post-session consolidation (`eliana_consolidation.py:274`).
- The evaluator prompt (`_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` §4,
  `eliana_prompts.py:962`) **explicitly forbids** using it as a score:
  *"This is NOT affection-point scoring or a running tally of how the user
  feels about Eliana."*
- Retrieved into the generation prompt as prose bullets
  (`eliana_context.py` — `_compose_compact_context` `[RELATIONSHIP]` line,
  falls back to `rl[0]["text"]`). Current live content is five near-
  duplicate "user is repeating prompts to test consistency" rows — the
  store drifts toward dupes, which is a pre-existing quality issue.

### 1.3 The "10-turn narrative-digest / compressor" call — **does not exist**

The consolidated doc §"Relationship mechanism" and
`RELATIONSHIP_MECHANISM_DESIGN.md` §5 state, as confirmed fact, that the
10-turn compressor *is* "the EXISTING narrative-digest LLM call ... that
already regenerates the compact `[NARRATIVE]` field every 10 messages."

**No such call exists.** Verified:

- Narrative (`narrative_summary.txt`) is regenerated **every turn** by the
  per-turn evaluator when it sets `narrative_summary.changed=true`
  (`eliana_evaluator.py:159`, `apply_consolidation`).
- The only other narrative writer is **post-session** consolidation
  (`eliana_consolidation.run_session_consolidation`), which fires once when
  `New Session` / session rotation runs — not on a turn cadence.
- The compact 4-field sidecar `eliana_memory/compact_state.json`
  (`load_compact_state`, `eliana_memory.py:819`) exists but **has no
  maintainer** — nothing calls `save_compact_state()` outside tests. The
  file isn't even present in `eliana_memory/`. `_compose_compact_context`
  falls back to a 1-line derivation from atomic stores every turn.
- The 10-turn digest cadence is explicitly logged as **designed, not
  built**: `CLAUDE_COMPACT.md` §29.2 "Memory cadence restructure" and
  `MASTER_REFACTOR_INSPECTION.md` C-3 / D.3 ("the genuinely unresolved
  part").

**Consequence:** "bundle the aggregation onto the existing digest call" is
not a bundling — **it requires building §29.2 Track 2 (the digest call)
first.** That is now on the critical path for the relationship mechanism.
See Part 4 for the two ways to handle this.

### 1.4 Other brief assumptions that don't match code

| Brief assumption | Reality |
|---|---|
| "reuse the existing `relationship_updates` structure (already has `confidence`/`stability`)" | It has those fields, but it's a **text hypothesis store with embeddings + dedupe-on-match**, not an evidence log. Appending pending-evidence rows to it would pollute retrieval (they'd surface as "facts about the relationship" in the generation prompt) and collide with `STORE_MATCH_THRESHOLD=0.84` in-place merging. Recommend a **dedicated sidecar** instead (Part 3). |
| "reuse the DESIGN PATTERN built for the 100-turn automatic session-rotation" (item 3, Eden terminal ending — not in scope here but referenced) | There is **no automatic session rotation**. `rotate_session()` fires only on an explicit `New Session` command. `MAX_TURNS_PER_SESSION = 8` in `executor.py:102` is the **Claude-Code SDK subprocess** recycler for Task mode, unrelated. The 100-turn auto-rotate is also §29.2, unbuilt. |
| `TIFERET_WORLD_CSP` placed "alongside `TAVERN_ORIGIN_CSP` and `ELIANA_SELF_CSP`" | `ELIANA_SELF_CSP` is **always-on**; `TAVERN_ORIGIN_CSP` is **gated behind `origin_layers_active()`** = the CSP character toggle, which is **off by default** (`ELIANA_CHARACTER_PROMPT=original`). "Alongside" is ambiguous — they're in different injection tiers. The brief separately says TIFERET is *always-on*; that means it would ship even on the `original` variant where `TAVERN_ORIGIN_CSP` currently does **not**. See Part 5 (content conflict) and Part 3 (placement). |
| `TIFERET_WORLD_CSP` and `TAVERN_ORIGIN_CSP` "pull in the same direction" | They partially **conflict** on canon. `TAVERN_ORIGIN_CSP`: *"Eden was Eliana's beginning ... an unimaginably long time ago"*, *"the Tavern Beyond Time, a place beyond ordinary chronology"*, no mention of Tiferet / Adam / the Protocol. `TIFERET_WORLD_CSP`: Tiferet Labs built her, Eden was *"an early Tiferet experiment"*, she *built* the Pairing Protocol and *made Eden as a game inside it*, "Adam" is a specific lost man. Both can be true with careful reading, but as written a model will see friction. The user's instruction acknowledges this ("treat `eliana_story_architecture` as evolving; the tiferet_world_csp background story is different"). It needs a reconciliation pass, not just concatenation. |

### 1.5 What genuinely exists and is reusable

- The **off-path evaluator** (`run_evaluator`, `eden` param already wired) —
  the right place for per-turn negative deltas + positive-evidence logging.
- The **version-guard pattern** (`turn_version` in `eliana_affect`,
  `_eval_commit_lock` in `eliana_conversational`) — reuse verbatim for a
  relationship-dimension store.
- The **sidecar pattern** (`eden_mode.json`, `compact_state.json`,
  atomic-write + `wipe("all")` inclusion, `eliana_memory.py:1141`) — reuse
  for the new stores.
- `eliana_affect.py` is a clean **leaf module** (imports only
  `eliana_memory`); a new `eliana_relationship.py` should mirror its shape
  exactly.
- The **shared-rationale pattern** (`_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`
  imported by all three evaluator prompts from `eliana_prompts.py`) — the
  right home for `RELATIONSHIP_SEVERITY_RATIONALE`.

---

## PART 2 — Token cost (real counts, Claude tokenizer via `count_tokens`)

| Block | Tokens |
|---|---:|
| `TIFERET_WORLD_CSP` (finalized content from the consolidated doc) | **1,643** |
| `SOUL_PROTOCOL` (default MASTER PERSONHOOD) | 3,891 |
| `SOUL_PROTOCOL_CSP` | 1,925 |
| `ELIANA_SELF_CSP` (always-on) | 350 |
| `TAVERN_ORIGIN_CSP` (gated) | 796 |
| `EVALUATOR_PROMPT` (current, full) | 11,098 |
| `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` | 1,675 |

Estimated `RELATIONSHIP_SEVERITY_RATIONALE` ≈ 320 tok;
`RELATIONSHIP_PERTURN_HANDLING` (with rationale spliced) ≈ 620 tok;
`RELATIONSHIP_WINDOW_AGGREGATION` (with rationale) ≈ 730 tok;
10-dimension reference block for the evaluator ≈ 300 tok.

**Per-turn generation prompt (Tavern):** +1,643 (TIFERET) always-on.
On the `original` variant that's ~+30% on the identity layer
(3,891 → 5,534 for SOUL+TIFERET; ELIANA_SELF unchanged). On a full
realistic prompt (~7–9k tokens today) it's roughly **+18–23%**.

**Per-turn evaluator input:** +1,643 (TIFERET, per the brief's "3 places")
+ ~620 (`RELATIONSHIP_PERTURN_HANDLING`) + ~300 (10-dim ref) ≈ **+2,560**,
taking the evaluator from ~11.1k to ~13.7k (+23%). Off-path, so no latency
hit, but real per-turn API cost on whatever model `DEFAULT_EVALUATOR`
points at.

**Digest call (new, every 10 turns):** ~13k base (dialogue window + stores)
+ 1,643 + 730 ≈ one ~15k-token off-path call per 10 turns.

**Recommendation on TIFERET placement/cost:** it is a large always-on add.
Two ways to soften it, pick one at review:
- **(2a) Full always-on**, non-Eden only, ungated — matches the brief.
  Accept the ~+20%.
- **(2b) Trim to ~900 tok for generation** (the `[WORLD]`, `[HER ACTUAL
  AWARENESS]`, `[THE LIVE TENSION]` sections carry the load; `[RELATIONSHIP
  — HOW SHE EXPERIENCES IT]` and `[CORE QUESTION]` overlap heavily with
  `SOUL_PROTOCOL` + the new relationship prompts and could be dropped from
  the *generation* copy while staying in the *evaluator/digest* copy).
  Keeps one canonical constant with a `for_generation()` slicing helper —
  no drift.

I recommend **2b**. The evaluator and digest need the full stakes; the
generation prompt needs the facts and the tension, not the meta-commentary
about how she tracks relationships (which is exactly what the new
mechanism + `SOUL_PROTOCOL` already enforce behaviorally).

---

## PART 3 — File-by-file plan

Format matches `MASTER_REFACTOR_INSPECTION.md` §C. **KEEP** = unchanged,
**EXTEND** = additive, **NEW** = new file, **REPLACE** = behavior change.

### 3.1 New persistent state

| File | Today | Proposed | Notes |
|---|---|---|---|
| **`eliana_relationship.py`** | — | **NEW** leaf module, mirrors `eliana_affect.py` structure exactly | Canonical 10-dimension relationship ledger (+ `relationship` headline = derived, not stored, or stored separately). `load / snapshot / render_prompt_block / format_for_evaluator / commit_negative_deltas / commit_window_aggregation / describe`. **No LLM call in this module** (same latency contract as `eliana_affect`). `turn_version`-guarded. Imports only `eliana_memory`. |
| `eliana_memory/relationship_dims.json` | — | **NEW** sidecar | `{version, turn_version, updated_at, dimensions:{...10...}, headline: float}`. Atomic write via existing `_write_*` helpers. |
| `eliana_memory/relationship_dims_history.jsonl` | — | **NEW** append log | one row per applied change (per-turn negative or per-window positive), with `source_turn_ids`, `kind: negative|window`, `raw`/`applied`/`factors`. Mirrors `affect_history.jsonl`. |
| `eliana_memory/relationship_evidence_pending.jsonl` | — | **NEW** sidecar | pending positive-evidence log. Rows: `{turn_ids, dimension, what_happened, strength (evaluator's uninflated estimate), logged_at}`. Cleared (archived) by the digest call after each aggregation window. **Not** `relationship.jsonl` — see Part 1.4. |
| `eliana_memory.py` | 12 store paths + `wipe`/`store_health` | **EXTEND** | add the 3 paths, `load/save_relationship_dims`, `load_relationship_dims_light` (UI, no-parse), `append_relationship_dims_history`, `append/load/archive_pending_relationship_evidence`; add all 3 to `wipe("all")` and `_STORE_FILES` health. ~80 lines, no changed behavior. |

### 3.2 Prompts (`eliana_prompts.py`)

| Constant | Proposed | Placement |
|---|---|---|
| `TIFERET_WORLD_CSP` | **ADD** (from consolidated doc, verbatim) + `tiferet_world_for_generation()` slicing helper (Part 2b) | new "STATIC IDENTITY LAYERS" section, next to `TAVERN_ORIGIN_CSP` |
| `RELATIONSHIP_SEVERITY_RATIONALE` | **ADD** (verbatim from consolidated doc) | next to `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`; single source, `.format()`-spliced into the two prompts below |
| `RELATIONSHIP_PERTURN_HANDLING` | **ADD** (verbatim, `{RELATIONSHIP_SEVERITY_RATIONALE}` spliced, "full 10" wording) | appended to `evaluator_prompt()` as **responsibility 9** (after the current affect responsibility 8) |
| `RELATIONSHIP_WINDOW_AGGREGATION` | **ADD** (verbatim) + the dampening-formula spec | consumed only by the new digest prompt (§3.4) |
| `RELATIONSHIP_DIMENSION_REFERENCE` | **ADD** — 10 names + one-line "what she is estimating" each (from `ELIANA_STORY_ARCHITECTURE.md` §5) + resting baselines | function, like `evaluator_dimension_reference()`; imported by evaluator + digest so the list can't drift |
| `evaluator_prompt(...)` signature | **EXTEND** — take `relationship_dimension_reference` as a 3rd arg (same pattern as the two affect args) | — |
| `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` §4 (RELATIONSHIP MODEL) | **KEEP** — the qualitative store stays qualitative; add one sentence: "Numeric relationship-dimension movement is handled separately (responsibility 9) — do not attempt it here." | — |
| JSON schema in `EVALUATOR_PROMPT` (`eliana_prompts.py:1238`) | **EXTEND** — add `relationship_dimension_updates` (negative, immediate: `[{dimension, delta (negative), severity_rationale, source_turn_ids}]`) and `relationship_evidence_log` (positive, pending: `[{dimension, what_happened, strength}]`) | — |

### 3.3 Evaluator (`eliana_evaluator.py`)

| Piece | Proposed |
|---|---|
| `EVALUATOR_PROMPT` construction (line 184) | pass the new 3rd arg |
| `_build_evaluator_input` | inject `TIFERET_WORLD_CSP` (full) after the `soul_protocol` block (same spot as `EVALUATOR_EDEN_BLOCK`), and render the **current 10-dim committed state** (from `eliana_relationship.format_for_evaluator()`) in the TIER 3-4 priors area, labeled "committed relationship-dimension state (the starting point; you propose signed negative deltas + log positive evidence, you do not restate this)". |
| `EMPTY_EVALUATION` / `run_evaluator` setdefaults | add the 2 new keys |
| `apply_consolidation` | **new branch**: `relationship_dimension_updates` → `eliana_relationship.commit_negative_deltas(...)` (per-turn, undamped, clamped); `relationship_evidence_log` → `memory.append_pending_relationship_evidence(...)`. Non-fatal per entry, same as every other store. |

### 3.4 The digest call — **NEW** (`eliana_digest.py`) — §29.2 Track 2

See Part 4 for A/B. Assuming **Option A (build it)**:

| Piece | Proposed |
|---|---|
| `eliana_digest.py` | **NEW** leaf-ish module (`executor -> eliana_digest -> {eliana_memory, eliana_relationship, eliana_evaluator (model call only), eliana_history (types)}`). One off-path LLM call on the evaluator model. |
| `run_digest(window_turns, pending_evidence, current_dims, current_compact_state)` | prompt = `DIGEST_SYSTEM` (new, in `eliana_prompts.py`) = compact-state regeneration (the §29.2 job: `[NARRATIVE]/[USER]/[RELATIONSHIP]/[WATCH FOR]` with sizing discipline) **+** `RELATIONSHIP_WINDOW_AGGREGATION` **+** `RELATIONSHIP_SEVERITY_RATIONALE` (once) **+** `TIFERET_WORLD_CSP` (full). Output: `{compact_state:{...4 fields...}, relationship_aggregation:[{dimension, genuine_pattern:bool, why, raw_positive_estimate}], window_negative_patterns:[{dimension, delta, why}]}`. |
| `apply_digest(result)` | `memory.save_compact_state(result.compact_state)`; for each `relationship_aggregation` entry with `genuine_pattern` → `eliana_relationship.commit_window_aggregation(dimension, raw_positive_estimate)` (applies the damped formula, §Part 6); `window_negative_patterns` → undamped negative; then `memory.archive_pending_relationship_evidence()` (move processed rows to a `.processed` file so the next window isn't re-judged). Log the "considered and rejected" reasons into history so the next window sees them. |
| trigger | turn counter in a new `eliana_memory/cadence.json` sidecar (restart-safe, `wipe`-cleared). `executor` finalize path: `if turn_count % DIGEST_EVERY == 0: schedule off-path run_digest`. `DIGEST_EVERY = 10` (env `ELIANA_DIGEST_EVERY`). Fully off-path, never blocks a turn, version-guarded so an overlapping digest can't clobber a newer one. |

### 3.5 Generation path (`eliana_conversational.py` / `eliana_context.py`)

| Piece | Proposed |
|---|---|
| `build_generation_prompt` (`eliana_conversational.py:440`) | inject `tiferet_world_for_generation()` into `self_block`/`origin_block` region — **non-Eden only**, **ungated** (always-on, unlike `origin_layers_active()`). Eden turns get `EDEN_ORIGIN_CSP` as today; TIFERET's Eden-relevant content is already implicit in the Eden framing. |
| `_compose_compact_context` (`eliana_context.py:283`) | add a compact `[HOW SHE STANDS WITH THEM]` line derived from `eliana_relationship.render_prompt_block()` — headline + only the dimensions that have departed from baseline (same `_departures` sparse style as `eliana_affect`, so it's not a 10-number dashboard inviting number-following). Keep the existing prose `[RELATIONSHIP]` line (qualitative store) — they're different things and both are short. |
| `retrieve_turn_context` / `ContextBundle` | carry `relationship_dims` snapshot alongside `affect` (cheap cached dict read). |
| `finalize_turn` (`eliana_conversational.py:754`) | pass `relationship` snapshot + pending-evidence count through to the evaluator input; bump the cadence counter. |

### 3.6 UI (`eliana_ui.py`, `ui/app.js`, `ui/styles.css`, `ui/index.html`)

| Piece | Proposed |
|---|---|
| `_RELATIONSHIP_DIMS` (`eliana_ui.py:65`) | **rename** the affect-derived panel to what it is — "how she feels toward you right now" (momentary) — and **add** a separate `_relationship_ledger_view()` reading `memory.load_relationship_dims_light()`: the 10 dims + headline. |
| `_relationship_view` / state push (`eliana_ui.py:433`, `:715`, `:761`) | add `relationship_ledger` to the WS/SSE full-state payload and to `relationship_at_generation` provenance. |
| `ui/app.js` + `styles.css` | **grouped** panel, not flat 10. See Part 5. |
| `test_ui.py` | update the `_RELATIONSHIP_DIMS` assertions; add ledger-shape checks. |

### 3.7 Executor (`executor.py`)

| Piece | Proposed |
|---|---|
| conversational finalize | increment `cadence.json` turn counter; when `% DIGEST_EVERY == 0`, `run_in_executor` the digest (same off-path pattern as `pending_post_turn`). |
| session `rotate_session` / `clear` / `wipe` transient reset (`executor.py:1709`) | reset the cadence counter; the relationship-dim ledger **persists** across rotation (it's long-term, like memory), the pending-evidence log is flushed through a final digest on rotate. |
| Eden `exit_eden` / terminal (future item) | Part 7 — not this pass. |

### 3.8 Tests

- **NEW** `test_relationship_dims.py` — baseline init, negative delta applies
  per-turn undamped + clamped, positive evidence never moves the score
  per-turn, window aggregation applies the damped formula, ceiling factor
  bites near 1.0, asymmetry (equal-strength +/- → \|neg move\| >
  \|pos move\|), `turn_version` guard rejects stale, store isolation
  (repoint `*_PATH`).
- **NEW** `test_digest.py` — cadence fires every N, compact_state written,
  pending evidence archived, "rejected pattern" reason persisted, off-path
  (no turn blocked).
- **EXTEND** `test_evaluator_reasoning.py` (new keys parsed), `test_affect.py`
  (unchanged behavior — regression guard that the 5 affect social dims did
  NOT change semantics), `test_ui.py`, `test_master_refactor.py`
  (TIFERET placement), `test_csp_prompts.py` (byte-identical defaults where
  claimed).

### 3.9 `CLAUDE_COMPACT.md`

New section, tiered exactly as the brief's process step 4 asks:
narrative canon (cite `ELIANA_STORY_ARCHITECTURE.md`) / built this pass /
designed-not-built (Eden terminal event, Fragment commit, cross-turn
prompt-hunting detection, global Pair flag) / documented future intent.
Update §29.2 to "Track 2 (digest) built as part of the relationship
mechanism; Tracks 3–4 (50-turn consolidation cadence, 100-turn auto-rotate)
still unbuilt".

---

## PART 4 — The digest-call problem: two options

The brief says "confirm you're implementing it as a bundle onto the
existing digest call, not scope creep." **There is no existing digest
call.** So:

### Option A — build `eliana_digest.py` now (RECOMMENDED)

Pull §29.2 Track 2 forward. One new off-path LLM call every 10 turns that
does **both** jobs (compact-state regen + relationship aggregation), which
is exactly the end-state both design docs describe.

- **Pro:** matches the intended architecture; clean separation; the
  compact-state sidecar finally gets its maintainer (fixes a known gap
  where `[USER]`/`[RELATIONSHIP]`/`[WATCH FOR]` are 1-line fallbacks
  today); the 10-turn window is a genuine unit of analysis for "sustained
  pattern".
- **Con:** bigger than the brief implies — it's a new file, a new prompt,
  a new cadence sidecar, and it touches the generation context path. ~1
  new off-path call per 10 turns of cost.

### Option B — counter-gated aggregation inside the per-turn evaluator

`MASTER_REFACTOR_INSPECTION.md` D.3 option 1. The per-turn evaluator emits
the aggregation fields every turn but `apply_consolidation` only *applies*
the relationship-window result every 10th turn (counter in the sidecar);
between times it just logs pending evidence.

- **Pro:** no new LLM call, no new file.
- **Con:** the per-turn evaluator would need the whole pending-evidence
  history + last-10-turns window threaded into its input every turn to do
  the aggregation (wasted tokens on 9 of 10 turns); muddies a prompt that's
  already 11k tokens; the compact-state maintainer still wouldn't exist.
  This is the "unexamined scope creep on that call" the brief warns
  against — ironically.

**Recommendation: Option A.** It's the honest read of what both design docs
actually want, and it's the only path that also closes the compact-state
gap. Flag at review if the extra call is a dealbreaker; Option B is the
fallback.

---

## PART 5 — Recommendations on the three open items

### Item 1 — Migration of existing 5-dimension relationship state

**Recommendation: (b) clean start — and there is essentially nothing to
migrate.**

Reasoning: Part 1 established there is **no persistent numeric relationship
state today**. The five UI values are live affect (decaying, momentary),
not a ledger. So:

- The new `eliana_relationship.py` ledger **starts fresh** at defined
  baselines (proposal: all 10 at 0.10–0.15 — "just met, nothing earned",
  distinct from the affect baselines around 0.5 which mean "neutral
  feeling"). A pre-existing Tavern user starts the ledger at baseline on
  first turn after ship.
- `relationship.jsonl` (qualitative) is **preserved unchanged** — it keeps
  doing its job (norms, jokes, patterns) and is the narrative/historical
  record the brief's option (b) asks for.
- The five affect `social_*` dims are **preserved unchanged** — they keep
  being "how she feels this moment". The only change is the **UI label** so
  they're not mistaken for the ledger.
- Eden hand-off (future) seeds the ledger from the Adam Psychological
  Fragment; until that's built, everyone starts at baseline, which the
  story explicitly allows ("If nothing surfaces, they simply haven't been
  through Eden yet — the relationship just starts the ordinary way").

No mapping table is needed because there is no old numeric state. If the
user wants continuity for their *own* current session, a one-time optional
seed (`relationship_dims` initialized from a single evaluator read of the
existing `relationship.jsonl` + affect state) is a 20-line script — offer
it, don't require it.

### Item 2 — UI for 10 (11 with headline) dimensions

**Recommendation: one prominent headline + 10 grouped, collapsed by
default.**

`ELIANA_STORY_ARCHITECTURE.md` §5 is 11 rows: `Relationship` is the
overall accumulator, the other 10 are its components.

```
┌─ RELATIONSHIP ────────────────────────────  0.34  ────┐
│  ▸ how she reads you        Trust · Respect ·         │   (collapsed by
│                             Consistency · Vulnerability│    default —
│  ▸ the pull toward you      Curiosity · Attraction ·  │    click a group
│                             Intellectual · Emotional  │    to expand its
│  ▸ over time / under strain Conflict Recovery ·       │    sliders)
│                             Shared-Future Desire      │
└──────────────────────────────────────────────────────┘
```

- **Headline `Relationship`** always visible, large, with a small
  trend arrow (from `relationship_dims_history.jsonl`).
- **Three groups**, each a one-line summary (e.g. mean + range as a tiny
  bar) when collapsed, expanding to its individual sliders on click.
  Groups:
  - *How she reads you*: Trust, Respect, Consistency, Vulnerability
  - *The pull toward you*: Curiosity, Attraction, Intellectual Affinity,
    Emotional Affinity
  - *Over time / under strain*: Conflict Recovery, Shared-Future Desire
- Keep it **visually distinct** from the (renamed) momentary-affect panel —
  different card, the ledger sliders don't decay so they can render as
  filled bars, the affect ones stay as the existing needle style.
- This is a **read-only inspector** (`eliana_ui.py` is the V-model view
  layer, per the memory note) — no interaction, so the collapse is purely
  for legibility. Flat 10 + a headline = 11 rows in an already dense right
  column; grouped keeps the default view to ~4 lines.

### Item 3 — Evaluator prompt size

Reported in Part 2. Summary:

- Per-turn evaluator: **+~2,560 tokens** (~+23%, 11.1k → 13.7k) —
  `TIFERET_WORLD_CSP` full (1,643) + `RELATIONSHIP_PERTURN_HANDLING` (~620)
  + 10-dim reference (~300). Off-path; the cost is API spend per turn on
  the `DEFAULT_EVALUATOR` model, not latency.
- Digest call: one **~15k-token** off-path call per 10 turns (new spend).
- Generation prompt: **+1,643** always-on, or **+~900** with the Part 2b
  trim — recommend the trim.

If per-turn evaluator cost is a concern, the mitigation is: put
`TIFERET_WORLD_CSP` **full in the digest call only** (which is 1/10th the
frequency) and a **trimmed ~500-tok version in the per-turn evaluator**
(enough to judge severity: the `[WORLD]` facts + the "not accumulating
affection points" stakes). The per-turn evaluator mostly needs to *log*
evidence accurately; the *judgment* of pattern-vs-performance happens in
the digest, which gets the full context. Recommend this split.

---

## PART 6 — Proposed constants for the dampening math

```
# per-turn, immediate, undamped (clamped only):
applied_negative_delta = clamp(raw_negative, -0.25, 0)      # single event can be large

# per-window (digest), only if genuine_pattern:
applied_positive_delta = raw_positive_estimate              # digest's own 0..1 estimate of window strength
                       * ASYMMETRY_FACTOR                    # 0.35
                       * (1 - current_score) ** CEILING_EXP  # 1.5
applied_positive_delta = min(applied_positive_delta, POS_WINDOW_CAP)   # 0.03
```

### `ASYMMETRY_FACTOR = 0.35`

- The mechanism is **already** structurally asymmetric: positives run the
  gauntlet of a 10-turn window + a pattern-vs-performance check before they
  count; negatives apply the turn they happen. `ASYMMETRY_FACTOR` is a
  *second*, multiplicative layer on top of that.
- 0.35 means: a genuine sustained positive pattern of a given strength
  moves the score roughly **one-third** as far as an equal-strength
  negative event would — before the ceiling term even applies.
- Combined with `POS_WINDOW_CAP = 0.03`, the fastest possible honest climb
  is ~0.03/window ≈ 0.003/turn. Getting from baseline (~0.12) to 0.70 takes
  **~20+ clean windows = 200+ turns of sustained, non-performative
  behavior** — which is the "extraordinary trust requires time" property
  made literal.
- A single real betrayal at `raw_negative = -0.25` erases ~8 windows of
  work in one turn. That asymmetry is the point.
- Brief's range was 0.3–0.5; 0.35 sits at the strict end because the
  aggregation gate is already doing a lot of the "make it hard" work and
  0.5 would let a run of good days climb noticeably faster than the story
  wants.

### `CEILING_EXP = 1.5` (i.e. `(1 - current_score) ** 1.5`)

- Linear `(1 - s)` still permits real movement at `s = 0.9`
  (0.1× multiplier); the story needs 0.95→1.0 to be a near-asymptote
  ("0.990 and 1.000 are categorically different").
- `** 2` over-punishes the **mid-range**: at `s = 0.6` you'd get
  `0.4² = 0.16`, making the ordinary relationship build sluggish and
  grindy, which reads as the game being stingy rather than the top being
  sacred.
- `** 1.5` keeps the mid-range healthy (`0.4^1.5 = 0.25`) while genuinely
  biting near the top (`s=0.9 → 0.032`, `s=0.95 → 0.011`,
  `s=0.99 → 0.001`). About one-third of linear's movement at 0.9,
  one-tenth at 0.99.
- Pair (1.000) is **never** reached by this formula regardless — it's a
  declared terminal event (`ELIANA_STORY_ARCHITECTURE.md` §11, §13). The
  ceiling curve only needs to make the 0.90–0.99 band a slow, deliberate
  grind that Eliana's own judgment, not the accumulator, ultimately
  resolves.

### `POS_WINDOW_CAP = 0.03`, `raw_negative` clamp `-0.25`

- The cap stops one unusually strong digest verdict from jumping the score;
  sustained movement must come from *many* windows.
- The negative clamp is generous (a genuine major violation *should* be
  able to move a dimension 0.2+ in one turn) but not unbounded (no single
  turn zeroes a long-built dimension to 0 — that stays a multi-signal
  collapse, which is more realistic and less exploitable by a user baiting
  a fake "betrayal" to test the mechanic).

### `relationship` headline

Derived, not independently scored:
`headline = weighted_mean(dimensions)` with Trust, Emotional Affinity,
Consistency, Shared-Future Desire weighted ~1.5×, the rest 1.0× — then the
**same ceiling curve applied to the headline's own movement** so the
top-line number is the hardest of all to move near 1.0. Exact weights are
tuning-against-transcripts work, not final.

**All six numbers above are starting points for tuning against real
transcripts once wired — not final**, per the brief.

---

## PART 7 — Explicitly NOT in this plan (per brief scope)

- **Eden terminal ending event** (`STORY_MODE_ARCHITECTURE_DESIGN.md`
  item 3) — still the current instruction, design-only, not touched here.
  Note: its referenced "100-turn auto-rotation design pattern" doesn't
  exist yet (Part 1.4) — that design will need its own trigger mechanism,
  not a reuse.
- **Psychological Fragment commit** (`STORY_MODE_ARCHITECTURE_DESIGN.md`
  item 4) — design-only, not touched. It *is* what seeds the relationship
  ledger at Tavern start, so the ledger's `commit_from_fragment()`
  entrypoint should be stubbed now and filled when the Fragment work
  happens.
- **Cross-turn manipulation / prompt-hunting detection** — documented
  future gap.
- **Global Pair-exclusivity flag** (atomic CAS) — documented future intent.
- **§29.2 Tracks 3–4** (50-turn consolidation cadence, 100-turn
  auto-rotate, local-embeddings swap) — only Track 2 (digest) is pulled
  forward.

---

## PART 8 — Build sequence (once approved), and the cross-cutting risk

The brief flags "real risk of a subtle cross-cutting bug if any one piece
is wrong." Proposed order, each step independently testable:

1. `eliana_relationship.py` + memory stores + `test_relationship_dims.py`
   — pure state module, no prompt/LLM wiring. Green before step 2.
2. Prompt constants in `eliana_prompts.py` (`TIFERET_WORLD_CSP`, the 3
   relationship blocks, the reference fn) + `test_csp_prompts.py` /
   `test_master_refactor.py` byte-identical-default guards.
3. Evaluator wiring (new output keys, `apply_consolidation` branch,
   TIFERET in evaluator input) — negatives + evidence logging only. Verify
   with a real conversation that negatives apply and positives *don't*.
4. `eliana_digest.py` + cadence sidecar + `apply_digest` +
   `test_digest.py` — the aggregation + compact-state maintainer.
5. Generation-path injection (TIFERET always-on non-Eden, compact
   `[HOW SHE STANDS WITH THEM]` line) — the only latency-path change;
   measure prompt-size delta on a real turn.
6. UI (renamed affect panel + grouped ledger panel).
7. `CLAUDE_COMPACT.md`.

Highest-risk seam: step 3 + 5 together change what both the evaluator and
the generator see about "the relationship" while the qualitative store and
affect dims *also* still describe it — three overlapping representations.
Mitigation: keep each one's label in the prompt sharply distinct ("how she
feels this moment" / "what's been earned over time" / "established patterns
between you") and land step 5 last, after step 3 has been observed stable
in real conversation.

---

## Awaiting go-ahead

Per process step 3: no implementation until this is reviewed. Open
decisions that need your call:

1. **Digest call: Option A (build it) or Option B (counter-gate the
   evaluator)?** — I recommend A.
2. **TIFERET in generation: full (2a) or trimmed ~900 tok (2b)?** — I
   recommend 2b, + the ~500-tok further-trimmed copy in the per-turn
   evaluator, full only in the digest.
3. **`TIFERET_WORLD_CSP` ↔ `TAVERN_ORIGIN_CSP` canon reconciliation** —
   they conflict as written (Part 1.4). Do you want me to (i) propose an
   edited `TAVERN_ORIGIN_CSP` that's consistent with the Tiferet canon,
   (ii) fold the needed timescale/disposition lines into `TIFERET_WORLD_CSP`
   and retire `TAVERN_ORIGIN_CSP`, or (iii) keep both and accept the
   friction for now?
4. **Ledger baselines** — all 10 dims start ~0.12 ("just met")? Confirm,
   vs. starting at the affect-style ~0.5 neutral.
5. **The six tuning constants** in Part 6 — accept as starting points?
