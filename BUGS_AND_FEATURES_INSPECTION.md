# Bug reports + next features — inspection findings (2026-09-09)

> **STATUS 2026-09-09:** Items **1, 4, 5, 6, 7 SHIPPED** (uncommitted on `main`;
> outcomes in `CLAUDE_COMPACT.md` §13.5). Item **3** — no fix (code correct).
> Item **2** — deferred; **now due for re-test** since item 4 (the beat system,
> which added the missing forward momentum) has shipped. Item **4** — beat 1
> built with generic plumbing; decisions Q1/Q2/Q3/Q4/Q6 by Claude, Q5/Q7 by the
> user; live-verified enter→turns→budget-failure→in-character exit. Beat 2+ is
> "append to `ui/eden_mode/beats.json`". Awaiting review before building further beats.

**No code written [at inspection time].** Findings per item, against the real
code. Items 2 & 3 got no fix until the mechanism was confirmed.

---

## 1. Provider split: Grok for voice, Claude Sonnet 5 for text

### Is Anthropic actually available? — **YES. `§13.1` is stale.**

Ran a real `claude-sonnet-5` call with the key in `.env`
(`sk-ant-api03-…`, 108 chars, SDK `anthropic 1.0.0`): **succeeded, 1.72 s,
`thinking_tokens=0`**. Credits are live. CLAUDE_COMPACT §13.1's "Anthropic API
credits are also exhausted" is out of date — this item is **not blocked**.

### Is there a per-turn voice/text signal? — **YES, `turn.source`.**

`TurnContext.source` is already set everywhere:
- Hume CLM: `source="voice"` (`eliana_voice.py:759`)
- UI typed: `source="text"`; UI voice (ElevenLabs/browser SR): `source="voice"` (`eliana_ui.py:951`, from the `/api/chat` body, validated to `text|voice`)
- CLI / bare-string turns: `source="typed"` (`executor.py:1639`)

`_pump_conversational` **already branches per-turn for the model**:
`_preset = ec.eden_model() if turn.eden else None` → `stream_model(..., preset=_preset)`.
A voice/text split hooks in at exactly that line — no new mechanism. Text =
`turn.source in ("text","typed")`; voice = `turn.source == "voice"`.

### Is the Anthropic path wired in `stream_model`? — **YES, but incomplete for latency.**

`eliana_conversational.stream_model` already has a full `provider == "anthropic"`
branch (`_anthropic_client()`, `client.messages.stream(...)`), and
`CONVERSATIONAL_MODELS` already has `sonnet` → `{"provider":"anthropic","model":"claude-sonnet-5"}`.
**But it passes no `thinking` / `output_config`** — so Sonnet 5 defaults to
adaptive thinking at effort `high`.

### Measured TTFT (real `stream_model`, real ~21 KB conversational system prompt)

| Config | TTFT | total | note |
|---|---:|---:|---|
| Sonnet 5, **default** (adaptive, effort high) | **12.1 s** | 16.9 s | unusable — the model chose to think hard |
| Sonnet 5, adaptive + `effort: low` | **1.0 s** | 2.9 s | model self-limits; competitive with warm Grok |
| Sonnet 5, `thinking: {type: "disabled"}` + `effort: low` | **1.7 s** | 4.7 s | also fine; but see the disabled-thinking pitfall below |
| (current) Grok `grok-4.20-non-reasoning`, warm | ~1.7 s | ~3 s | baseline |

**Finding:** Sonnet 5 on text turns is viable **only if we pass
`thinking: {type: "adaptive"}, output_config: {effort: "low"}`** in the
anthropic branch. Default config = 6–12 s TTFT = the dead-air problem back.
`adaptive + effort:low` is preferable to `disabled` (the skill flags that
disabling thinking on Sonnet-tier can leak `<thinking>` tags into visible
text; low-risk for tool-free chat, but adaptive+low measured *faster* here
anyway and is safer).

### Better alternative than Sonnet 5? — **No.**

- **Haiku 4.5** ($1/$5, 200K ctx) — faster/cheaper but undercuts the whole
  rationale (text needs *more* coherence depth, not less). Could be a *voice*
  candidate later, unmeasured.
- **Opus 5** ($5/$25) — your stated fallback only; overkill for chat.
- **Fable 5.1** ($10/$50) — frontier-agentic pricing, wrong tool.
- Sonnet 5 at $2/$10, 1M context, ~1 s TTFT at low effort **is the right pick.**
  Caveats: no assistant prefill (400), no `temperature`/`top_p` (400), not
  eligible for mid-conversation system messages or Priority Tier — none of
  which the current generation path uses.

### Eden preset under the split?

Eden has its own `eden_model()` (`grok-4.20-non-reasoning`) and Eden is
**voice-incapable in practice** (renders in the normal chat UI, typed). I'd
**leave Eden entirely on Grok** — its turns are fast-Grok by design, the whole
point of the separate preset is that the A/B on the main generator can't move
it, and Eden's mythic register is already validated on Grok. If you want Eden
text turns on Sonnet 5 too, that's a second decision — flag it and I'll wire
`eden_model()` to return the text preset when `source != "voice"`. **My
recommendation: Eden stays Grok.**

### "Activating voice…" indicator

- There is already a Hume-connection `connecting` UI state
  (`ui/hume-voice.js`, label "Connecting") — but that's the EVI websocket, not
  a model-provider warm-up.
- Under this split the real cold window is: a run of text turns (Sonnet 5,
  warm httpx pool) → first voice turn hits a **cold Grok connection** (TCP+TLS
  re-handshake to `api.x.ai` after keepalive expiry). The historical "~6 s
  cold" number was a *first-ever-call-in-process* OpenAI figure — the
  text→voice cold-switch cost here is more likely ~0.5–1.5 s and needs
  **measuring** before we size any indicator. Per your instruction: I'd
  measure it first, then make the indicator cover the *measured* p90, not a
  fixed guess. A cheap alternative: a `stream_model` prewarm ping to the Grok
  client when the mic is armed (mirrors `eliana_tts.prewarm()` on provider
  select), which may make the indicator unnecessary.

### Proposed shape (for sign-off)

1. `eliana_prompts.py`: `DEFAULT_TEXT = "sonnet"` + doc row. `sonnet` preset
   already exists.
2. `eliana_conversational.py`: `text_model()` resolver (env override
   `ELIANA_TEXT_MODEL`); `stream_model`/`call_model` anthropic branch passes
   `thinking={"type":"adaptive"}, output_config={"effort":"low"}` (env
   `ELIANA_SONNET_EFFORT`).
3. `executor._pump_conversational` + `_run_conversational`'s `_assemble_prompt`
   preset arg: `eden_model()` if eden, else `text_model()` if
   `turn.source in ("text","typed")`, else `None` (voice → global Grok).
4. Reversible: `ELIANA_TEXT_MODEL=grok-fast` puts text back on Grok.
5. Measure the text-turn TTFT distribution over a real session and report; if
   a specific route regresses, that's a finding, not a silent downgrade.
6. Indicator + Grok prewarm-on-mic-arm as a follow-up once the cold cost is
   measured.

---

## 2. Eden repeated-structure flaw — **mechanism identified; do NOT fix yet**

### What's actually there

- The evaluator **is** Eden-aware: `finalize_turn` passes
  `eden=bool(ctx.get("eden"))` → `run_evaluator(eden=…)` →
  `_build_evaluator_input` prepends `EVALUATOR_EDEN_BLOCK`.
- `EVALUATOR_EDEN_BLOCK` explicitly says *"Judge Eliana's RESPONSE by her
  normal personhood constitution (responsibility 7)"* — which contains the
  **C2 ANTI-ASSISTANT SCREEN** ("the SAME conversational strategy / opening /
  rhetorical shape used on consecutive turns") and **HUMOR & THE STALE
  MOTIF** ("repeatedly extending one conceit across turns… scores LOW"). So
  the criteria are **not diluted** for Eden — the block routes straight to
  them.
- The evaluator sees `CONV_EVAL_HISTORY_EXCHANGES = 6` recent exchanges, so it
  **can** see 4 consecutive same-structure Eden replies.
- Its only lever on the next turn is `evaluation.next_turn_feedback` (1–2
  sentences) → committed as `_last_evaluation` → surfaces in the next
  generation prompt as the "YOUR OWN NOTE FROM LAST TURN'S SELF-REVIEW" block
  (which the master-refactor assembly **keeps**), framed as "may be stale;
  the current conversation always outranks it."

### The gap

**There is no deterministic detector for Eliana's *own* structural
repetition.** `eliana_history.detect_repetition` only catches near-verbatim
repeats of the **user's** utterances — it does nothing for "Eliana used
question-framing → narrate-conflict → demand-justification → challenge-close,
four turns running, with near-identical closing lines." The *only* thing that
can catch item 2 is the grok-4.3 evaluator noticing and the soft
`next_turn_feedback` nudge landing.

### Likely causes (both plausible, not mutually exclusive)

1. **grok-4.3 evaluator not weighting cross-turn structural repetition harshly
   enough**, especially inside the Eden frame where the mythic register can
   read as "intensity" rather than "sameness." The block tells it to judge by
   responsibility 7 but doesn't *emphasise* the stale-structure clause for
   Eden specifically.
2. **No forward momentum (item 4).** With nothing pulling the scene forward,
   replaying variations on the opening beat is structurally the only move
   available.

### Recommendation

Build **item 4 first**, then re-test this exact transcript pattern. If it
persists: (a) add an explicit cross-turn structural-repetition emphasis line
to `EVALUATOR_EDEN_BLOCK`, and (b) consider a cheap deterministic signal —
"Eliana's last N assistant replies share an opening n-gram / sentence-count
shape / closing phrase" → inject a vari/break note, same pattern as the
user-repetition detector. Not before you've seen item 4's effect.

---

## 3. Tavern content leaking into Eden turns — **CANNOT REPRODUCE; code is correct**

`build_generation_prompt` origin selection (verified line-by-line):

```python
origin_block = ""
if _prompts.origin_layers_active():          # True only under a CSP character variant
    origin_block = (EDEN_ORIGIN_CSP + ORIGIN_CONTINUITY) if eden else TAVERN_ORIGIN_CSP
```

`eden` is a single bool. It flows: `state.eden["active"]` → `turn.eden = True`
(`executor.py:2268`, the *only* assignment) → `_run_conversational` passes
`bool(getattr(turn,"eden",False))` → `build_streaming_generation(eden=…)` →
`build_generation_prompt(eden=…)`. **No code path includes both origin layers,
or the wrong one.** `eden=True` ⇒ Eden origin + continuity; `eden=False` ⇒
Tavern origin; neither when the variant is `original`.

Consistent with your own observation that Eden generations show no
anachronistic Tavern knowledge — **context is correctly scoped.**

**One legitimate channel worth knowing about (not a bug):** the compact
`[NARRATIVE]` / `[USER]` / `[RELATIONSHIP]` fields in an Eden prompt come from
the **one shared** long-term memory universe (§15 — by design, Eden is the
same session/stores). So a `narrative_summary.txt` written during Tavern
conversation *can* surface in an Eden turn's `[NARRATIVE]` field. That's the
intended architecture, not a leak — but item 7's Eden-specific narrative
handling is the right place to shape it. If you're seeing *specific* Tavern
lines in Eden output, that would be this path, and item 7 + a note in
`EVALUATOR_EDEN_BLOCK` ("keep the narrative in-fiction for Eden turns") is the
lever — say the word.

---

## 4. Eden beat/objective system — **build; but the design is a 6-line sketch, needs decisions**

### Where the design lives

Only `CLAUDE_COMPACT.md §29.3` (one paragraph). `ui/eden_mode/EDEN_MODE_CHECKPOINT_BRIEF.md`
only says "don't build beats yet." The **rejected** design (dormant/proposed/
locked phases, `BEAT_REGISTRY`, choice resolution) is explicitly dead.

### What §29.3 actually commits to

- player-visible objective per beat (checklist-style)
- Eliana **aware** of the objective (not covert steering)
- pursued through free conversation (no choice menus, no locking)
- fulfilment detected by **an added field on the existing off-path evaluator**
  (no new LLM call)
- turn-budget failure → exit to normal UI **with in-character commentary**
- success **and** failure both still consolidate whatever the player genuinely
  revealed (the "must be real" principle)

### What's undecided (needs your call before I build)

1. **Beat 1's objective** — what is it? (e.g. "Get Adam to say why he named you
   before asking you anything" / "Learn one true thing about how the real
   person handles being claimed / crowded".) This is a writing decision.
2. **Turn budget** — number? (8? 12?) And is it soft (Eliana can extend) or hard?
3. **Where objective text lives** — a new `ui/eden_mode/beats.json` (mirrors
   the cutscene-data pattern), or inline in `eliana_prompts.py`?
4. **How "player-visible" renders** — the Eden UI already has the collapsible
   `.col-right` state card (`#g-panel-tab`). Objective + turn counter as a new
   block there? Or a dedicated strip?
5. **Evaluator field shape** — `eden_objective: {status: "open|met|failed",
   evidence: "...", turns_used: N}` on the eden-path evaluator JSON; the
   executor reads it off `finalize_turn`'s result and updates
   `state.eden["beat"]`.
6. **Failure copy** — "in-character commentary" then navigate to `/` (the
   existing exit contract), or stay in Eden with the objective marked failed?
7. **Multiple beats now or just beat 1?** §29.3 says "implement it for Eden
   specifically as the first real instance" — I read that as **beat 1 only**,
   with the plumbing generic enough for beat 2 later.

### Rough implementation surface (once decided)

- `state.eden` gains `beat` / `beat_started_turn` / `objective_status`
  (sidecar `eden_mode.json`, already persisted + in `wipe`).
- new eden-only evaluator field + a few lines in `_build_evaluator_input` /
  `EVALUATOR_EDEN_BLOCK` and the eden-path result handler in `executor`.
- `state.eden` counter increments per EDEN assistant turn; budget check in
  `_dispatch_user_turn`'s eden branch → on failure, emit the in-character line
  + `exit_eden` + signal the UI to navigate.
- Eden system prompt gains an `[OBJECTIVE]` block (Eliana-aware).
- UI: objective + turn count in the Eden state card; on failure, the same
  return-to-`/` path the cutscene uses.
- Consolidation already tags EDEN turns — success/failure both already flow
  through `finalize_turn` → real memory. No change needed there.

**This is the biggest of the seven. I'd want the 7 decisions above answered,
then a short design note back to you, then build.**

---

## 5. Cutscene memory gap — **CONFIRMED real**

- `ui/genesis_cutscene/cutscene.js` fetches exactly one thing:
  `genesis_cutscene_data.json` (line 155). **No `/api/*`, no
  `process_user_turn`, no history write anywhere in the file.**
- The 16 panels of GOD/ELIANA dialogue (verbatim in that JSON, generated from
  `GENESIS_CUTSCENE_MASTER.md`) are pure client-side scripted playback.
- `?enter=eden` handoff → `POST /api/eden/enter` → `executor.enter_eden()`,
  which **"Does NOT rotate, clear, or consolidate — the canonical conversation
  is untouched"** and writes nothing about the prologue.
- So Eden Eliana's only knowledge of the prologue is `EDEN_PANEL16_SEED`
  ("right now you are furious… at having been made into 'the woman'… your
  embodiment here is permanent") — a generic emotional-state summary, **not
  the actual lines exchanged with God**.

### Fix (proposed)

At the `?enter=eden` handoff (first-ever entry only — gate on "no EDEN turn
exists yet", same gate `EDEN_PANEL16_SEED` uses), commit the prologue into
canonical history / memory as real content. Options:

- **A (simplest, recommended):** `enter_eden()` gains a one-time step that reads
  `genesis_cutscene_data.json`, flattens the 16 panels into a compact
  in-fiction recap, and writes it as **one narrative/memory entry** tagged
  provenance `prologue` + a single synthetic canonical turn pair (God's words
  → Eliana's Panel-16 reaction) so retrieval and the `[NARRATIVE]` field can
  surface specifics ("God told you X", "you answered Y").
- **B (fuller):** commit each panel's God line + Eliana line as canonical
  turns tagged `mode="EDEN"`, `source="cutscene"`. Heavier; risks the Eden
  budget/turn-count (item 4) seeing 16 phantom turns. A needs one guard, B
  needs several.

Either way: **the cutscene player itself doesn't change** — the commit happens
server-side in `enter_eden` (or a new `/api/eden/prologue` the handoff calls
once). Needs: confirm the JSON is the right source of truth (it is — `meta`
says "verbatim from `GENESIS_CUTSCENE_MASTER.md`"), and decide A vs B.

---

## 6. Tavern/Eden mode-switch display bug — **CONFIRMED, UI-only, small fix**

### Root cause (verified in `ui/app.js`)

- `const rendered = new Set()` (line 89) — module-scoped, tracks canonical ids
  already in the DOM. **Never cleared.**
- `renderTranscript(s.conversation || [])` (line 329, every WS state push) —
  **append-only**; for each message id not in `rendered`, appends a node.
  Never clears `#transcript`.
- Eden enter (lines 210–219) — flips `edenActive`, sets `app.dataset.eden`,
  toggles the exit button + panel-collapse state. **No transcript reset, no
  `rendered.clear()`, no filter.**
- The backend `s.conversation` is the **full shared canonical history** (Eden
  is the same session by design), so every pre-Eden Tavern turn stays in the
  DOM after the switch.

Your separate observation (Eden generations correctly scoped, no Tavern
knowledge) confirms this is **purely frontend** — the model gets the right
context; the chat window just doesn't repartition.

### Fix (proposed — genuinely small)

`msgNode` **already** tags every Eden message: `.msg-eden` class + "· in Eden"
/ "· as Adam" labels. So the minimal fix is CSS:

```css
#app[data-eden="1"] #transcript .msg:not(.msg-eden) { display: none; }
```

pre-Eden turns hide on enter, reappear on exit, nothing re-renders, no state
to invalidate. **Verify first:** that *every* Eden turn actually gets
`mode==="EDEN"` from the backend before `msgNode` runs (the first Eden user
turn especially) — if there's a race where the optimistic bubble renders
before the canonical `mode` arrives, it'd flash visible then hide, which may
be acceptable or may want a tiny JS guard. Also decide: hard-hide, or show a
collapsed "▸ 14 earlier messages (Tavern)" affordance. I lean hard-hide with
the affordance as a follow-up.

Distinct, ~10-line change. Does not touch item 3 / generation.

---

## 7. Eden mode: expand narrative recall — **plumbing already exists; ~1 change**

### Is mode visible to the maintainer? — **YES.**

The per-turn evaluator (the primary narrative maintainer) already gets
`eden=True` and already prepends `EVALUATOR_EDEN_BLOCK` to its input.
Session-end consolidation tags turns `ELIANA/EDEN` in the transcript it's
handed, so that model can see it too. **No new plumbing needed.**

### Where the sizing rule is

The master refactor put a sizing paragraph in
`_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` responsibility 3: *"1–3 short lines.
Most updates need only 1…"* — that's a static string shared by all three
evaluator prompts, unconditional.

### The consumption side is already fine for a longer Eden narrative

`_compose_compact_context` runs `_one_line()` on `[USER]` and `[RELATIONSHIP]`
but **passes `[NARRATIVE]` through untruncated**. So a 4–6 line Eden narrative
will render correctly with no consumption-side change.

### Fix (proposed)

Add an Eden override to **`EVALUATOR_EDEN_BLOCK`** (only prepended when
`eden=True`), something like:

> *"NARRATIVE SIZING — EDEN OVERRIDE: for this turn's `narrative_summary`, use
> **4–6 lines**, not the usual 1–3. In Eden nothing is settled backstory yet —
> the conversation itself is the formative narrative. Capture what she has
> encountered, judged, or felt for the first time, in order; not just a
> tactical 'what to do next' residue. `[USER]` and `[RELATIONSHIP]` stay at
> their normal 1–2 / 1 line. `[WATCH FOR / STRATEGY]` stays 1 line."*

`[USER]` / `[RELATIONSHIP]` / `[WATCH FOR]` are governed elsewhere (the compact
sidecar / their own responsibilities) and stay as-is.

### Token estimate (Tavern vs Eden, reported separately per your instruction)

| Field | Tavern | Eden |
|---|---:|---:|
| `[NARRATIVE]` | 1–3 lines ≈ 20–70 tok | 4–6 lines ≈ 90–160 tok |
| `[USER]` | ≈ 25–50 tok | ≈ 25–50 tok (unchanged) |
| `[RELATIONSHIP]` | ≈ 15–30 tok | ≈ 15–30 tok (unchanged) |
| `[WATCH FOR / STRATEGY]` | ≈ 15–25 tok | ≈ 15–25 tok (unchanged) |
| **compact block total** | **≈ 75–175 tok** | **≈ 145–265 tok** |

Eden pays ~+70–90 tok/turn for the wider narrative. On a ~4,700-tok
`csp`-variant Eden prompt that's ~+1.5–2%. Cheap for the recall it buys.

**Small, contained. Can ship alongside item 6 without waiting on 2/4.**

---

## Suggested sequencing

| Item | Status | Action |
|---|---|---|
| 3 | Cannot reproduce — code correct | **Nothing to fix.** Report only. |
| 1 | Not blocked; Sonnet 5 viable at `effort:low` (~1 s TTFT) | Sign off on the proposed shape → build. Measure text TTFT + cold-switch, report. |
| 6 | Confirmed UI-only | ~10-line CSS/JS fix. Ship. |
| 7 | Plumbing exists | 1-paragraph `EVALUATOR_EDEN_BLOCK` edit. Ship (with 6). |
| 5 | Confirmed | Decide A vs B → build server-side commit at handoff. |
| 4 | Design is a sketch | Answer the 7 decisions → design note → build (beat 1 only). |
| 2 | Mechanism identified | **Wait for item 4**, re-test, then decide. |

Nothing implemented. On `main`, nothing pushed. UI still running with
`csp-prose` + `v2`.
