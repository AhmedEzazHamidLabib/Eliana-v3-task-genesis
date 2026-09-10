# MASTER REFACTOR — Inspection Deliverable

> **IMPLEMENTED 2026-09-09** with all 7 decisions resolved per the user's
> recommendations-accepted reply (see the "Summary" section at the bottom).
> Outcome recorded in `CLAUDE_COMPACT.md` §13.4. Tests: `test_master_refactor.py`
> (new) + updated `test_csp_prompts.py` / `test_affect.py` / `test_ui.py`.
> The compact-state *maintainer* was deliberately NOT built (decision 3) — the
> sidecar is hand/test-settable for now; real cadence work is §29.2.
> The Eden/Tavern sexuality-line addendum was also applied.

Status of this document: **the inspection record.** Produced against the real current
files (`eliana_prompts.py` 1664 lines, `eliana_conversational.py`,
`eliana_context.py`, `eliana_memory.py`, `eliana_affect.py`, `eliana_evaluator.py`,
`eliana_thinking.py`, `eliana_task.py`, `executor.py`) and `CLAUDE_COMPACT.md`.

Token numbers are a chars/4 + words/0.75 average (no tokenizer installed);
treat as ±10-15%. Every "~N tok" is from an actually-assembled string, not a guess.

---

## A. Current architecture — the real flow

### A.1 Conversational generation prompt is assembled in ONE place

`executor._run_conversational` → `_crit_to_thread(_make_context, "CONVERSATIONAL", …)`
→ `eliana_context.build_context()` → then `_crit_to_thread(_assemble_prompt, …)`
→ `eliana_conversational.build_streaming_generation(...)` → `build_generation_prompt(...)`.

`build_generation_prompt()` (`eliana_conversational.py:374`) is the single
assembler. Its **actual current output order**:

| # | Block | Source | ~tok |
|---|---|---|---|
| 1 | `MASTER PERSONHOOD` | `_prompts.active_soul_protocol()` → `SOUL_PROTOCOL` **or** `SOUL_PROTOCOL_CSP` (env `ELIANA_CHARACTER_PROMPT`) | 2833 / 1425 |
| 2 | Eden circumstance (only if `eden`) | `_prompts.active_eden_framing(eden_seed)` → `EDEN_MODE_FRAMING` (+`EDEN_PANEL16_SEED` once) **or** `EDEN_MODE_FRAMING_CSP` | 513–690 / 1294 |
| 3 | `UNDERSTAND THE MOVE` | `_prompts.active_user_interpretation()` → `CONVERSATIONAL_CONTINUITY` **or** `USER_CSP_INTERPRETATION` (env `ELIANA_USER_INTERPRETATION`) | 557 / 746 |
| 4 | "Everything below the line is EVIDENCE…" divider | inline f-string | ~90 |
| 5 | `CURRENT CONVERSATIONAL REALITY` — verbatim current utterance | inline | ~40 |
| 6 | `[REPETITION — deterministic detector]` note | `eliana_history.detect_repetition()` (no LLM) | 0 or ~140 |
| 7 | Immediately preceding conversation, raw | `history[-8:]` (already bounded to budget 8) | ~250–500 |
| 8 | Prosody block | `_format_prosody(prosody)` (Hume vocal scores) | 0 or ~80 |
| 9 | `ADDITIONAL EMOTIONAL / PSYCHOLOGICAL CONTEXT` | `emotional_context` arg (rarely set) | ~0 |
| 10 | `RELEVANT CONTINUITY / BACKGROUND` = `memory_section` | `eliana_context._compose_memory_section()` | 200–800+ |
| 11 | `YOUR OWN NOTE FROM LAST TURN'S SELF-REVIEW` | `_last_evaluation…next_turn_feedback` | 0 or ~60 |
| 12 | `CURRENT SUBJECTIVE STATE` (17-D affect) | `eliana_affect.render_prompt_block()` | ~266 |
| 13 | divider | inline | ~15 |
| 14 | `SILENT COGNITION` | `SILENT_COGNITION` (the base constant — **not** toggled; already carries the shipped step-4 spontaneity edit) | 652 |
| 15 | `VOICE RESPONSE STYLE` | `VOICE_RESPONSE_STYLE` | 158 |
| 16 | closing line | `GEN_CLOSING` / `GEN_CLOSING_EDEN` | 45 |

**Measured assembled totals** (real strings):
- baseline, empty retrieval: **~4,810 tok** (20,916 ch)
- baseline, populated memory (~270-tok memory_section): **~5,076 tok**
- with `SOUL_PROTOCOL_CSP` instead of `SOUL_PROTOCOL`: **~3,800 tok** (the CSP variant is *half* the size)

### A.2 `memory_section` — what `_compose_memory_section()` actually emits

`eliana_context._compose_memory_section(retrieved, state, msg)` builds, in order,
each block shown only if it has content:

1. `NARRATIVE CONTEXT:` — `memory.load_narrative()` (free prose, whatever the
   evaluator last wrote as a full replacement; **updated per-turn**, not on a cadence)
2. `RELEVANT USER MODEL:` — `memory.retrieve_user_model(msg, top_k=6)` — up to 6 atomic rows
3. `RELEVANT MEMORIES:` — `memory.retrieve_memories(msg, top_k=8)` — up to 8 atomic rows
4. `PREVIOUS SESSION (…recap…)` — session capsule, only while `state.turn_count < 6`
5. `RELATIONSHIP (…)` — `memory.retrieve_relationship(msg)` rows
6. `YOUR OWN STANDING POSITIONS (…)` — `memory.retrieve_self_model(msg)` rows  ← **the self-model bullet block the spec wants gone from generation**
7. `OPEN LOOPS / UNFINISHED THREADS (…)` — `state.open_threads[:5]`
8. `CONVERSATION-STATE HINT (…)` — `state.last_substantive_user` + `state.recent_entities`

Format helper: `eliana_memory.format_memory_section()` (`eliana_memory.py:851`) —
builds blocks 1-3 only; the rest are appended in `_compose_memory_section`.
This function is **shared by Thinking and Task** too (via `eliana_context.build_context`
for any mode + `retrieve_turn_context` for conversational).

### A.3 17-D affect injection

`eliana_affect.render_prompt_block(affect_state, sensitivities)` (`eliana_affect.py:344`)
emits `CURRENT SUBJECTIVE STATE` — sparse: salient emotion phrases + only the
dimensions that *departed from baseline* + one `ATTENTION RIGHT NOW` line with
the six live sensitivity values + a `MORALITY GATE` line. ~266 tok. Fed the
last **committed** snapshot (`eliana_affect.snapshot()`) and the
evaluator-adapted sensitivities (`current_sensitivities()`). No LLM call.

The full numeric state goes only to the evaluator via
`eliana_affect.format_current_for_evaluator()`.

### A.4 The maintenance side (how these fields get written)

**Per turn, off-path** (`eliana_conversational.finalize_turn` →
`eliana_evaluator.run_evaluator` → `apply_consolidation` + `commit_from_evaluation`):
the ONE evaluator call (`grok-4.3`) returns a big JSON. `apply_consolidation`
(`eliana_evaluator.py:130`) applies:
- `retrieval_memories[]` → `memory.add_memory`
- `user_model_updates[]` → `memory.apply_user_model_update` (add/strengthen/revise/remove)
- `relationship_updates[]` → `memory.apply_relationship_update`
- `self_model_updates[]` → `memory.apply_self_model_update`
- `pending_thread_updates[]` → `memory.apply_pending_thread_update`
- `narrative_summary.{changed,replacement}` → `memory.save_narrative(replacement)` — **full replacement, every turn it changes**

The evaluator's instructions for these six live in
`eliana_prompts._SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` (shared by the conv /
thinking / task evaluator prompts). Narrative instruction today: "Keep it
concise. Compress rather than endlessly append." — **no line count, no cadence.**

**Session end** (`eliana_consolidation.run_session_consolidation`, `CONSOLIDATION_SYSTEM`
prompt, evaluator model): structured ADD/UPDATE/SUPERSEDE/RESOLVE ops + a
replaceable session capsule.

**Cadence today: there is none.** Narrative + all stores update every turn the
evaluator proposes a change. The "every 10 messages" / "every 50" / "every 100"
cadence is **§29.2 of `CLAUDE_COMPACT.md` — "Memory cadence restructure",
explicitly DESIGNED-NOT-BUILT.** This refactor's Part 1 maintenance question is
that same unbuilt item.

### A.5 Thinking / Task assembly (NOT touched by the current toggle system)

- `eliana_thinking.build_system_prompt` = `ELIANA_IDENTITY` (~5 lines) +
  `build_thinking_mind(phi)` + `VOICE_RESPONSE_STYLE` + `memory_section` +
  `chat_history[-10:]` + feedback + `THINKING_OUTPUT_INSTRUCTIONS`.
  **Uses `ELIANA_IDENTITY`, not `SOUL_PROTOCOL`.** Toggles don't reach it.
- `eliana_task.build_system_prompt` = `SOUL_PROTOCOL` (**the raw constant, not
  `active_soul_protocol()`**) + `TASK_MIND` + `VOICE_RESPONSE_STYLE` +
  memory_section + history + feedback + `TASK_OUTPUT_SCHEMA`.
  **Task always gets the original `SOUL_PROTOCOL`** — the `ELIANA_CHARACTER_PROMPT`
  toggle currently has no effect on Task.

### A.6 Already-live CSP machinery (verified in the real file)

- `ELIANA_CHARACTER_PROMPT` (`_char_csp()`, `_CSP_ON = ("csp","1","true","on","yes")`)
  → swaps `SOUL_PROTOCOL`→`SOUL_PROTOCOL_CSP` **and** Eden framing→`EDEN_MODE_FRAMING_CSP`.
- `ELIANA_USER_INTERPRETATION` (`_user_csp()`) → swaps
  `CONVERSATIONAL_CONTINUITY`→`USER_CSP_INTERPRETATION`.
- Resolvers: `active_soul_protocol()`, `active_user_interpretation()`,
  `active_eden_framing(eden_seed)` — read env **fresh each call**, consumed
  **only** by `build_generation_prompt`.
- `CSP_LIVED_IMMEDIACY` — f-string-spliced into `SOUL_PROTOCOL_CSP` and
  `EDEN_MODE_FRAMING_CSP` before their closing line.
- `SILENT_COGNITION` step 4 — spontaneity edit **already shipped** (always-on).
  `SILENT_COGNITION_LEGACY` = pre-edit copy.
- `THINKING_OUTPUT_INSTRUCTIONS` — lived-immediacy bridge sentence already
  shipped (always-on). `THINKING_OUTPUT_INSTRUCTIONS_LEGACY` = pre-edit copy.
- `AFFECTIVE_REFLECTIVE_COGNITION = SILENT_COGNITION` (alias, tracks live).
- All uncommitted on `main` (`git status`: `M eliana_prompts.py`,
  `M eliana_conversational.py`, `M CLAUDE_COMPACT.md`; `?? test_csp_prompts.py`).

---

## B. Proposed mapping onto real code — and conflicts

### B.1 Where each spec part lands

| Spec part | Lands in | Nature |
|---|---|---|
| Part 1 — 4-field compact context | `eliana_context._compose_memory_section()` (rewrite) + a NEW compact-state store in `eliana_memory` + evaluator/consolidation output keys | **large**, consumption + maintenance |
| Part 2a — `ELIANA_SELF_CSP` | new constant in `eliana_prompts.py`; new slot in `build_generation_prompt` | small |
| Part 2b — `TAVERN_ORIGIN_CSP` / `EDEN_ORIGIN_CSP` / `ORIGIN_CONTINUITY` | new constants; new slots in `build_generation_prompt` (Tavern always; Eden pair gated on `eden`) | small–medium |
| Part 3 — `SOUL_PROTOCOL_CSP_PROSE` | new constant; extend `_char_csp()` → 3-way resolver | small |
| Part 4 — `SILENT_COGNITION_V2` | replaces `SILENT_COGNITION` in the assembly (behind naming/legacy) | medium (behavioral) |
| Part 5 — `COGNITION_GROUNDING` | new constant; new slot | trivial |
| Part 6 — Task mode | **no change** (your call; inspection agrees — see F) | none |
| Part 7 — assembly order | rewrite the `return f"""…"""` in `build_generation_prompt` | medium |

### B.2 CONFLICTS with what actually exists — you asked me to flag these before implementing around them

**C-1 (blocking design decision). Part 7's assembly DROPS six things that are
currently in the prompt and are load-bearing / documented invariants:**

| Dropped in Part 7 | What it is | Why it matters |
|---|---|---|
| `CONVERSATIONAL_CONTINUITY` / `USER_CSP_INTERPRETATION` (the "UNDERSTAND THE MOVE" block) | detailed move-reading: corrections, pronouns/ellipsis, **"repetition is itself a move"**, don't-manufacture-motive, take-a-named-feeling-at-face-value | This is a whole ~557-746 tok block of specific interpretive discipline. `SILENT_COGNITION_V2` step 1 ("PERCEIVE — what's actually happening") is **one line** — it does not carry this content. Also: **`ELIANA_USER_INTERPRETATION` (a live, in-use toggle) would have nothing to swap.** The A/B you just ran depends on this block existing. |
| `VOICE_RESPONSE_STYLE` | spoken-cadence instruction (no lists/headings, speak-aloud rhythm) | This is a **voice-first product**. Every current mode injects it. Dropping it from the main path will make spoken replies read like essays. Almost certainly an oversight. |
| prosody block | Hume vocal-expression scores as weak USER-affect evidence | Only present on Hume voice turns; small, but it's the only channel for "they *sound* upset". |
| `YOUR OWN NOTE FROM LAST TURN'S SELF-REVIEW` (`next_turn_feedback`) | the evaluator→next-generation feedback loop | This is the **entire mechanism** by which the off-path evaluator influences the next reply (`CLAUDE_COMPACT` §13 step 6, §17). Removing it from generation silently kills that loop. |
| `[REPETITION — deterministic detector]` note | `eliana_history.detect_repetition()` injection | Documented non-regression (§14 "Repetition", 2B.6 TASK 7). The CSP A/B just showed the model **fails the repeat case even with** this note; removing it will make it worse. |
| 17-D affect `render_prompt_block` | committed affect continuity + live sensitivity values + morality-gate line | Part 1 *intends* this ("replaced by emergent USER/SELF AFFECT in Silent Cognition"). But note the real loss: (a) **carried** affect continuity between turns (SILENT_COGNITION_V2 re-derives from scratch each turn), (b) the **adaptive sensitivity values** (evaluator still adapts them; generation just won't see the numbers — SC_V2 step 5 names the six dimensions but not their current gains), (c) the explicit MORALITY GATE line. Your call whether that's acceptable; it's a real behavior change, not a no-op. |

**Recommendation for C-1:** the assembly should keep slots for the
"understand the move" block (still toggled by `ELIANA_USER_INTERPRETATION`),
`VOICE_RESPONSE_STYLE`, the repetition note, the self-review note, and the
prosody block. I'll propose a full order in D/§ "exact prompt order" that folds
them in without re-bloating. If you genuinely want them gone, that needs to be
an explicit decision per-item, not a silent omission.

**C-2. `_compose_memory_section()` is shared by Thinking and Task.** If Part 1's
compaction is done there, Thinking/Task memory context changes too. Options:
(a) add a `mode`/`compact` parameter and only compact for CONVERSATIONAL/EDEN;
(b) compact for all three (Thinking explicitly wants "narrative = continuity,
not authority" — a 1-3 line narrative is arguably *fine* for it). Needs a call.

**C-3. "Narrative updated ~every 10 messages" depends on §29.2 (unbuilt).**
Today narrative is per-turn full-replacement. This refactor can ship the
*consumption* side (compact 4-field block) now, but the cadence + the
sizing-discipline-in-the-maintaining-prompt is the §29.2 "Memory cadence
restructure" work. Two honest paths:
(a) do consumption-side now, keep per-turn updates, add the "≤N lines that
preserve what matters" instruction to `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`
responsibilities 3/4 (cheap, partial);
(b) fold §29.2 into this refactor (much bigger — sidecar counters, digest
regeneration, the local-embeddings swap it bundles).
Spec Part 1 explicitly says "do not silently solve the maintenance side" — so
this is flagged, not assumed.

**C-4. The new compact `[NARRATIVE]/[USER]/[RELATIONSHIP]/[WATCH FOR]` is a NEW
synthesized representation, separate from the atomic stores.** Nothing today
produces a 1-2 line rolling user-model summary or a 1-line relationship summary
or the WATCH FOR field. This needs: a new store (e.g.
`eliana_memory/compact_state.json`, same sidecar pattern as `eden_mode.json`),
a new maintainer (new evaluator output key(s) or a small dedicated pass), and
`_compose_memory_section` reads it instead of dumping atomic rows. The atomic
`user_model.jsonl` / `relationship.jsonl` / `narrative` stay for retrieval and
the evaluator's own use (Part 1: "still exist internally — do not delete").

**C-5. `SOUL_PROTOCOL_CSP_PROSE` splices `{CSP_LIVED_IMMEDIACY}`** — the spec
text has a literal `{{CSP_LIVED_IMMEDIACY}}` (escaped because it's inside a
`.md` f-string example). Real constant uses a single-brace f-string like
`SOUL_PROTOCOL_CSP` does. Content is the same prose as `SOUL_PROTOCOL_CSP`,
reflowed — I verified length ≈ (see G). Straightforward.

**C-6. Static origin layer contradicts the *current* product framing.**
`CLAUDE_COMPACT` and the live `SOUL_PROTOCOL` describe Eliana as "one continuous
person existing through an artificial system" with no cosmology. The
Tavern/Eden origin is a genuine *new* fiction layer. It's additive and behind
the same variant system, so low-risk — but the "Tavern Beyond Time" is not
referenced anywhere else in the codebase (`grep`: 0 hits). If it's meant to
also show in the UI / Genesis scene, that's out of scope here and should be
noted as a downstream dependency.

---

## C. Keep / stop-injecting / replace / add — every component

| Component | Today | Proposed | Notes |
|---|---|---|---|
| **`SOUL_PROTOCOL`** (original) | injected (default) | **KEEP** as `ELIANA_CHARACTER_PROMPT=original` default | unchanged |
| **`SOUL_PROTOCOL_CSP`** | injected when `=csp` | **KEEP** as `=csp` | unchanged |
| **`SOUL_PROTOCOL_CSP_PROSE`** | — | **ADD** as `=csp-prose` | Part 3 |
| **`ELIANA_SELF_CSP`** | — | **ADD**, static, slot 2, always present (non-toggled) | Part 2a |
| **`TAVERN_ORIGIN_CSP`** | — | **ADD**, static, non-Eden path | Part 2b |
| **`EDEN_ORIGIN_CSP` + `ORIGIN_CONTINUITY`** | — | **ADD**, Eden path, *alongside* `EDEN_MODE_FRAMING(_CSP)` | Part 2b; compose, don't replace |
| **`CONVERSATIONAL_CONTINUITY` / `USER_CSP_INTERPRETATION`** ("understand the move") | injected, toggled by `ELIANA_USER_INTERPRETATION` | **KEEP INJECTING** (C-1) — spec Part 7 omits it; I recommend keeping the slot. Some overlap with `SILENT_COGNITION_V2` step 1 but SC_V2 doesn't carry the detail. | conflict flagged |
| **`SILENT_COGNITION`** (live, w/ shipped step-4) | injected | **REPLACE** with `SILENT_COGNITION_V2`; save current as `SILENT_COGNITION_LEGACY_V2`; keep `AFFECTIVE_REFLECTIVE_COGNITION` alias tracking live | Part 4; spontaneity language IS carried forward (step 6) — verified against spec text |
| **`COGNITION_GROUNDING`** | — | **ADD**, slot 6 | Part 5 |
| **`VOICE_RESPONSE_STYLE`** | injected | **KEEP INJECTING** (C-1) — Part 7 omits it; almost certainly an oversight for a voice product | conflict flagged |
| **`GEN_CLOSING` / `GEN_CLOSING_EDEN`** | injected | **KEEP** unchanged | Part 7 confirms |
| **17-D affect block** (`render_prompt_block`) | injected (~266 tok) | **STOP INJECTING** into generation; `eliana_affect` state, `commit_from_evaluation`, `format_current_for_evaluator`, sensitivity adaptation all **KEEP** running | Part 1; real losses in C-1 row — your call |
| **prose `narrative_summary`** (`load_narrative`, free prose) | injected as `NARRATIVE CONTEXT:` | **REPLACE** with compact `[NARRATIVE]` (1-3 lines) from new compact-state store; `narrative.txt` + `save_narrative` **KEEP** internally | Part 1 + C-3/C-4 |
| **atomic `RELEVANT USER MODEL` rows** (top-6) | injected | **REPLACE** with compact `[USER]` (1-2 lines); `user_model.jsonl` + retrieval + evaluator updates **KEEP** | C-4 |
| **atomic `RELATIONSHIP` rows** | injected | **REPLACE** with compact `[RELATIONSHIP]` (1 line); store **KEEP** | C-4 |
| **`WATCH FOR / STRATEGY`** | — | **ADD** — 1 synthesized line, new field in compact-state store | Part 1 |
| **`YOUR OWN STANDING POSITIONS`** (self-model bullets) | injected | **STOP INJECTING**; `self_model.jsonl` + retrieval + evaluator/consolidation updates **KEEP**; `ELIANA_SELF_CSP` (static) + `SILENT_COGNITION_V2` steps 3-5 carry self-state | Part 1 |
| **`RELEVANT MEMORIES`** (atomic, top-8) | injected | **KEEP** — semantic retrieval unchanged (Part 1 item 1) | |
| **`OPEN LOOPS / UNFINISHED THREADS`** | injected (`state.open_threads[:5]`) | **CONDITIONAL** — inject only if the compact `[NARRATIVE]` references an open loop (Part 1); `pending_threads` store + evaluator upkeep **KEEP** | |
| **`PREVIOUS SESSION` capsule** | injected while `turn_count < 6` | **KEEP** (not mentioned in spec; it's session-open continuity, orthogonal) | recommend keep |
| **`CONVERSATION-STATE HINT`** (recent entities / last substantive) | injected | **KEEP or fold into `[NARRATIVE]`** — cheap, helps `this/that` resolution; recommend keep unless it duplicates the compact narrative | |
| **`[REPETITION — deterministic detector]` note** | injected | **KEEP INJECTING** (C-1) — Part 7 omits; documented non-regression | conflict flagged |
| **`YOUR OWN NOTE FROM LAST TURN'S SELF-REVIEW`** (`next_turn_feedback`) | injected | **KEEP INJECTING** (C-1) — Part 7 omits; it's the evaluator→generation loop | conflict flagged |
| **`EDEN_MODE_FRAMING` / `EDEN_MODE_FRAMING_CSP`** | injected on `eden` | **KEEP**; `EDEN_ORIGIN_CSP`+`ORIGIN_CONTINUITY` compose in front of / after it | Part 2b |
| **`EDEN_PANEL16_SEED`** | once-per-session on first Eden turn (non-CSP) | **KEEP** mechanism | unchanged |
| **Thinking prompt** (`ELIANA_IDENTITY`, `build_thinking_mind`) | separate | **NO CHANGE** unless you want the origin/self layers there too (not in spec) | |
| **Task prompt** (`SOUL_PROTOCOL` raw + `TASK_MIND`) | separate; uses raw `SOUL_PROTOCOL` | **NO CHANGE** per Part 6 — but note it will *not* pick up `ELIANA_SELF_CSP`/origin/variant unless we wire `active_soul_protocol()` in; recommend leaving as-is and documenting the asymmetry | Part 6 / F |
| **evaluator input** (`_build_evaluator_input`) | uses raw `SOUL_PROTOCOL`, atomic stores | **NO CHANGE** — evaluator stays the fixed yardstick (same principle as the current CSP A/B). It keeps seeing atomic stores + original SOUL. | |

---

## D. Compression design — 10-msg consolidation vs 20-msg raw window

### D.1 The two layers and how they avoid gap/overlap

- **Raw window (last 20 messages / 10 exchanges)** — verbatim, zero compression.
  This is the *ground truth* for "what was just said". Today it's `history[-8:]`
  from a budget-8 bundle; change `_BUDGETS["CONVERSATIONAL"]`/`["EDEN"]` 8→20
  and the `history[-8:]` slice in `build_generation_prompt` → `[-20:]` (or drop
  the re-slice since the bundle is already bounded). ~460 tok for 20 realistic msgs.
- **Compact rolling state (`[NARRATIVE]/[USER]/[RELATIONSHIP]/[WATCH FOR]`)** —
  everything *older than the raw window* plus durable pattern. 4-6 lines, ~100 tok.

**No-gap rule:** the compact state must summarize the whole conversation
*including* what's in the raw window (it's a rolling understanding, not
"everything except the last 20"). The raw window then provides exact wording
for the recent part. Overlap is intentional and cheap — the compact state says
"user is mid-outage, terse, wants steps"; the raw window shows the literal last
10 turns of that. The prompt already tells the model "recent dialogue beats
stale memory" — keep that ordering (raw window physically after / lower than
compact state, or clearly labelled "authoritative for what was actually said").

**Update cadence (the genuinely unresolved part — C-3):**
- Compact state regenerated every ~10 *messages* (≈5 turns). Between regens it's
  stale-but-bounded; the raw window covers the drift.
- Mechanism options:
  1. **New evaluator output key** `compact_state` — the per-turn evaluator
     already runs; have it emit the 4 fields, but only *apply* the write every
     Nth turn (counter in the compact-state sidecar). Cheapest — no new LLM call.
  2. **Dedicated digest pass** every 10 messages on the evaluator model (this is
     §29.2's "narrative digest every 10 turns"). Cleaner separation, one extra
     off-path call per 10 msgs.
- Either way, the maintaining prompt MUST carry the sizing discipline
  ("compress to the fewest lines that preserve what matters; most turns need 1
  narrative line; never pad") or it drifts back to bloat over many passes —
  Part 1 says exactly this. I'd put that instruction in
  `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` responsibility 3 (and a new one for
  the compact user/rel/watch-for).

### D.2 WATCH FOR / STRATEGY derivation

Synthesized from narrative + user + relationship *together* each regen — "given
where things are and who this is, what should Eliana actually do or avoid this
stretch". Not a stored fact; regenerated with the rest. One line. It's the
highest-value / highest-risk field (a wrong strategy line steers every reply for
10 messages) — so it should be the most conservative: default to something
neutral ("nothing special — respond to what's actually said") rather than a
confident tactical claim when the evidence is thin.

### D.3 Open question I'm explicitly leaving open (per spec)

Whether cadence = "apply every Nth turn" (option 1) or "separate digest pass"
(option 2, = §29.2). Option 1 ships inside this refactor; option 2 pulls §29.2
forward. **Recommend option 1 now**, with the sidecar counter written so option
2 can replace it later without a schema change.

---

## E. Toggle design — keeping it additive and not exploding

### E.1 Current toggle surface

Two independent env vars, both consumed only in `build_generation_prompt`:
`ELIANA_CHARACTER_PROMPT ∈ {original, csp}` and
`ELIANA_USER_INTERPRETATION ∈ {original, csp}`. 4 combinations.

### E.2 Proposed surface

- `ELIANA_CHARACTER_PROMPT ∈ {original, csp, csp-prose}` — extend `_char_csp()`
  into a small 3-way resolver `character_prompt_variant() -> "original"|"csp"|"csp-prose"`;
  `active_soul_protocol()` returns the matching constant. **Eden framing swap
  stays tied to it** (csp / csp-prose → `EDEN_MODE_FRAMING_CSP`; a
  `csp-prose` Eden frame is not in the spec — csp-prose would reuse the bulleted
  `EDEN_MODE_FRAMING_CSP`, or fall back to original; recommend: csp-prose ⇒
  bulleted Eden CSP, i.e. only the *base* soul prompt has a prose variant).
- `ELIANA_USER_INTERPRETATION ∈ {original, csp}` — unchanged.
- **Everything else in the spec is NOT a toggle** — `ELIANA_SELF_CSP`, the
  origin layers, `COGNITION_GROUNDING`, `SILENT_COGNITION_V2` are all
  **always-on, unconditional**. This is the right call and keeps the surface flat.

So: **3 × 2 = 6 combinations**, all resolved in one function each, all in
`build_generation_prompt`. No combinatorial explosion. The static layers add
zero toggle dimensions.

### E.3 One risk to note

`SILENT_COGNITION_V2` is always-on (not a toggle), and it's a real behavioral
change (7-step, folds the six eval dimensions into step 5). If you want to be
able to A/B it against the current `SILENT_COGNITION`, it needs its own toggle
(`ELIANA_COGNITION ∈ {v1, v2}`) — that's a 7th combination but cheap, and given
this is the riskiest single change, **I recommend making SILENT_COGNITION_V2
toggled** at least through the first validation round, defaulting to `v2`. Same
for `ELIANA_SELF_CSP` + origin layers if you want a clean "did the identity
layers help" read — but those are lower-risk, additive, and could ship on.

### E.4 Reversibility

Every new constant additive; every removed injection (17-D block, self-model
bullets, prose narrative) is a deletion of a *slot* in one f-string, trivially
restorable. `*_LEGACY` copies for `SILENT_COGNITION` per project convention.
Stores are never deleted. Fully reversible.

---

## F. Eden integration proposal (Part 2b open question)

**Recommended composition for the Eden path** (`eden=True`):

```
[1] active_soul_protocol()            # SOUL_PROTOCOL / _CSP / _CSP_PROSE
[2] ELIANA_SELF_CSP                   # static, same as Tavern path
[3] EDEN_ORIGIN_CSP                   # cosmological placement: her first conscious moment
[4] ORIGIN_CONTINUITY                 # anti-anachronism guard (highest value here)
[5] active_eden_framing(eden_seed)    # EDEN_MODE_FRAMING(_CSP) — scene: garden, body, Adam, the claiming
    (+ EDEN_PANEL16_SEED once, non-CSP path, as today)
[6] compact [NARRATIVE]/[USER]/... + memories
[7] recent raw conversation (last 20)
[8] COGNITION_GROUNDING
[9] SILENT_COGNITION_V2
[10] VOICE_RESPONSE_STYLE
[11] GEN_CLOSING_EDEN
```

Rationale: `EDEN_ORIGIN_CSP` (she is *newborn*) and `EDEN_MODE_FRAMING` (the
scene specifics) answer different questions and don't conflict — origin sits
*above* scene. `ORIGIN_CONTINUITY` belongs in the Eden path specifically
because that's where "young Eliana acts with unearned Tavern-maturity" is the
live failure mode.

**`TAVERN_ORIGIN_CSP` — should it also appear in ordinary (non-Eden) turns?**
- **For:** it's the whole point of Part 2b — ordinary chat happens in her
  *present, ancient* self, "inside the Tavern she actually inhabits"; without it
  the default Eliana has no established timescale and the "lightness as earned
  wisdom" framing is absent.
- **Against:** +445 tok on every single conversational turn for a fiction layer
  that (a) isn't referenced anywhere else in the product yet, (b) risks the
  model *performing* "ancient tavern-keeper" on a turn where the user just wants
  the time in Tokyo — though `TAVERN_ORIGIN_CSP` explicitly guards against that.
- **My recommendation:** include `TAVERN_ORIGIN_CSP` in the default path
  **behind the same `ELIANA_CHARACTER_PROMPT` gate as a first test** — i.e.
  origin layers ride with the `csp`/`csp-prose` variants, `original` stays
  clean. That gives you a clean A/B ("did the Tavern framing change anything")
  without committing 445 tok to every `original`-variant turn. If it proves out,
  promote it to always-on. `ORIGIN_CONTINUITY` in non-Eden turns: **skip** —
  there's no Eden-vs-Tavern confusion risk when there's no Eden frame present.

**`ORIGIN_CONTINUITY` in the Tavern/default path:** not worth the ~150 tok —
its whole job is preventing cross-contamination between the two origin variants,
which can't happen when only one is in the prompt.

---

## G. Token estimate — real assembled numbers

Method: chars/4 & words/0.75 averaged, from actually-assembled strings. ±10-15%.

### G.1 Component sizes (measured)

| Constant | chars | ~tok |
|---|---:|---:|
| `SOUL_PROTOCOL` | 12,374 | **2,833** |
| `SOUL_PROTOCOL_CSP` | 6,209 | **1,425** |
| `SOUL_PROTOCOL_CSP_PROSE` (from spec text) | 6,600 | **~1,520** |
| `CONVERSATIONAL_CONTINUITY` | 2,365 | 557 |
| `USER_CSP_INTERPRETATION` | 3,230 | 746 |
| `SILENT_COGNITION` (current) | 2,785 | 652 |
| `SILENT_COGNITION_V2` (from spec) | 2,616 | 602 |
| `VOICE_RESPONSE_STYLE` | 706 | 158 |
| 17-D affect block (`render_prompt_block`, empty) | 1,103 | 266 |
| `EDEN_MODE_FRAMING` | 2,119 | 513 |
| `EDEN_MODE_FRAMING_CSP` | 5,531 | 1,294 |
| **NEW** `ELIANA_SELF_CSP` | 936 | **213** |
| **NEW** `TAVERN_ORIGIN_CSP` | 1,901 | **445** |
| **NEW** `EDEN_ORIGIN_CSP` | 1,026 | 239 |
| **NEW** `ORIGIN_CONTINUITY` | 676 | 152 |
| **NEW** `COGNITION_GROUNDING` | 342 | 79 |
| **NEW** compact 4-field state (spec example) | 449 | **100** |
| current populated `memory_section` (realistic) | 1,214 | 271 |
| raw window: 8 msgs (today) | ~800 | ~200 |
| raw window: 20 msgs | 1,929 | ~460 |

### G.2 Assembled prompt, before vs after (non-Eden)

| Prompt | ~tok | Δ vs current |
|---|---:|---:|
| **CURRENT** baseline, populated memory (`SOUL_PROTOCOL`, `ELIANA_CHARACTER_PROMPT` unset) | **~5,080** | — |
| CURRENT with `SOUL_PROTOCOL_CSP` | ~3,800 | −1,280 |
| **PROPOSED default**, `original` soul, +SELF +TAVERN +COG_GROUND +SC_V2, compact state, 20-msg window, **no** 17-D block, **but keeping** the C-1 blocks (continuity/voice/repeat/feedback) | **~5,150–5,400** | **≈ flat** (−266 affect, −170 memory compaction, +213 self, +445 tavern, +79 grounding, +260 window, −50 SC) |
| PROPOSED with `SOUL_PROTOCOL_CSP` | ~3,750–4,000 | **−1,100** |
| PROPOSED with `csp-prose` | ~3,850–4,100 | −1,000 |
| PROPOSED default **if** C-1 blocks are genuinely dropped AND Tavern gated off | ~4,300 | −780 |

### G.3 Eden path (proposed, `csp`)

~4,700–4,900 tok (adds `EDEN_ORIGIN_CSP` 239 + `ORIGIN_CONTINUITY` 152 +
`EDEN_MODE_FRAMING` 513 or `_CSP` 1,294, minus the atomic memory dump).

### G.4 The headline finding

**The compaction in Part 1 barely moves tokens** — the current `memory_section`
is already fairly compact (~270 tok typical), so replacing it with a 100-tok
block saves ~170 tok. **The dominant lever is which `SOUL_PROTOCOL` variant is
active** (2,833 vs 1,425 tok — a 1,400-tok swing). If token budget is a real
goal, the decision that matters is "ship `csp`/`csp-prose` as default", not the
context compaction. The context refactor's real value is **quality/coherence**
(one synthesized rolling understanding + a strategy line, instead of 6
independently-retrieved bullet piles), not token savings.

Compaction *does* matter in the **worst case**: a heavily-populated session
where retrieval returns 8 memories + 6 user-model + 5 relationship + 5 self +
5 threads can push `memory_section` to 800-1,200 tok; the compact block caps
that at ~120 regardless.

---

## Summary of what needs your decision before I write code

1. **C-1**: confirm the six currently-injected blocks Part 7 omits — keep
   injecting (my rec) or drop per-item. Especially: the "understand the move"
   block (+ its `ELIANA_USER_INTERPRETATION` toggle), `VOICE_RESPONSE_STYLE`,
   the `next_turn_feedback` self-review note, the repetition note.
2. **C-3 / D.3**: cadence — ship consumption-side now with per-turn "apply every
   Nth" (my rec), or pull §29.2 forward.
3. **C-2**: compact the shared `_compose_memory_section` for all modes, or
   conversational/Eden only (my rec: add a flag, compact conv/Eden only).
4. **E.3**: make `SILENT_COGNITION_V2` a toggle for the first validation round
   (my rec: yes, `ELIANA_COGNITION=v2` default).
5. **F**: `TAVERN_ORIGIN_CSP` in default `original`-variant turns — always-on,
   or ride with `csp`/`csp-prose` for a clean A/B first (my rec: ride with csp).
6. **Part 6**: confirm Task mode stays untouched (inspection agrees) — and
   accept that Task then won't get `ELIANA_SELF_CSP` / origin / variant, which
   is a documented asymmetry.
7. **17-D affect block removal**: accept losing carried affect-continuity + live
   sensitivity values from generation (evaluator keeps adapting them), or keep a
   trimmed 1-line version.

No code until you've been through these.
