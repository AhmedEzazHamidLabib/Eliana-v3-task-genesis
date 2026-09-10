# Eden beat / objective system — beat 1 built (design note)

Item 4 of the bug/feature batch. §29.3's 6-line sketch was the whole spec, so
Q1/Q2/Q3/Q4/Q6 were my calls (Q5/Q7 you approved). Built, live-verified, on
`main`, uncommitted. **Review before I build beat 2+** — the plumbing is
generic so beat 2 is "append to `beats.json`".

---

## The 7 decisions

> **REVISED 2026-09-10** after your live feedback: the objective is now a
> **player-goal** ("get Eliana to do X"), not "the player is being judged."
> Beat 1 is **"Down to the Water."**

| # | Question | Decision |
|---|---|---|
| 1 | Beat 1's objective | **"Down to the Water": get Eliana to come down the slope, out of the treeline, to the pool at the foot of the waterfall — and stand there with you.** Player-visible line: *"Get her to come down to the water with you."* It's Adam's aim; Eliana **knows** that's what he's angling for (never covert) and makes her own call. Concrete, visible, symbolic (she moves *with* him = the standoff breaks), achievable, and the failure is a clean symmetric opposite (she walks back into the trees). **`met` requires her genuine choice** — curiosity, a truce, "lead the way" as if it were her idea — **not compliance** ("fine, whatever", going to end the argument, going because he pushed). The will-vs-compliance distinction from your framing, re-targeted at the new goal. Beat design invites "convince a real furious person" texture: `disposition` in `beats.json` spells out what would let her unclench (treating her as a mind, honesty, dropping the naming, offering not instructing, wit that isn't at her expense) and what wastes turns (naming her, "you're my—", grand declarations, guilt-trips, "God made you for me", repeating the ask louder). |
| 2 | Turn budget | **12 Eliana turns.** A good player wins it around turn 4–6; a bad one drags to the budget. Counted by the executor per committed EDEN turn. |
| 3 | Where objective text lives | **`ui/eden_mode/beats.json`** — data-as-file, same pattern as `genesis_cutscene_data.json`. Not code. `executor._load_eden_beats()` (cached). Fields: `player_objective`/`player_hint` (UI) · `adam_wants`/`eliana_awareness`/`disposition` (Eliana's prompt) · `fulfilment` (evaluator) · `on_success_note`/`on_failure_note` · `ui_success`/`ui_failure`. |
| 4 | How it renders | **`#g-objective` — its own small card, bottom-right of the scene** (mirrors "Leave the Riverbank" bottom-left; clear of the GENESIS header top-left and the state card top-right — the old top-left placement overlapped the header, fixed). Label "ADAM'S AIM", the player_objective, `N/12` count, resolved-state line. |
| 5 | Evaluator field shape | **Approved as proposed:** `eden_objective: {status, evidence, turns_used}` on the eden-path evaluator JSON. `turns_used` advisory — executor's count is authoritative. The evaluator is told `met` = Eliana's own free choice this exchange, not compliance / not "topic came up" / not "softened a little"; **open is the default through most of the scene.** |
| 6 | Failure copy behaviour | **Budget spent + still open** → that turn still generates, the prompt appends `on_failure_note` (turn and walk back into the trees, land it in your own voice, not a tantrum). After it commits: `exit_eden()` → next UI push flips back to the Tavern chat. **Success (`met`) does NOT exit** — she's at the water, standoff over, conversation continues freeform. Both outcomes consolidate the turn's real disclosures. |
| 7 | Scope | **Approved:** beat 1 only, generic plumbing for beat 2+ (append to `beats.json`). |

---

## How it works (the mechanism, end to end)

1. **Start.** First `enter_eden()` of a session (the same one-time gate as the
   prologue and the Panel-16 seed — keyed on canonical history, so it re-arms
   after New Session) sets `state.eden["beat"] = {id:"beat1", turns_used:0,
   status:"open", evidence:""}`. Persisted in `eden_mode.json`;
   `_load_eden_state` reads it back on restart; `_reset_transient` clears it.

2. **Every Eden turn, `_run_conversational`:**
   - folds in the *previous* turn's evaluator verdict:
     `ec._last_evaluation["eden_objective"]` → if `met`/`failed`, update
     `state.eden["beat"]`.
   - if still `open`: `failing = turns_used >= turn_budget`. Builds
     `eden_beat = {…beat def…, turns_used, status, failing}` and threads it into
     the generation prompt (`build_generation_prompt(eden_beat=…)` via
     `turn.ctx["eden_beat"]`) and into `finalize_turn`'s ctx.

3. **The prompt** (`eliana_prompts.render_eden_beat_block`) — spliced between
   the Eden framing and the continuity block, only while `status=="open"`:
   > EDEN — WHAT ADAM IS AFTER, AND WHAT YOU DO WITH THAT
   > {adam_wants} — what he's angling for
   > {eliana_awareness} — you can see it; you're not obligated; compliance ≠ choosing
   > {disposition} — who you are right now; what would/wouldn't land (not a lock)
   > You have been at this ~N exchanges; you can feel yourself running out of road…
   >  *(+ if `failing`: the on_failure_note — turn back into the trees, your call)*
   She is **aware** it's Adam's goal; she decides freely.

4. **Fulfilment check** — the existing off-path evaluator, **no new call**.
   `EDEN_BEAT_EVALUATOR_ADDENDUM` is appended to `EVALUATOR_EDEN_BLOCK` when a
   beat is open; it asks for a top-level `eden_objective` object, conservative:
   `met` **only** when Eliana's own words/actions this exchange show her
   *choosing* to go to the water — not compliance, not the topic coming up, not
   softening a little. `open` is the default and stays it through most of the
   scene. `run_evaluator` normalises it into the result dict; `_commit_evaluation`
   carries it into `_last_evaluation`.

5. **Turn count + failure exit** — `_commit_conversational`: `turns_used += 1`
   for each committed EDEN turn; if `turn.eden_beat_failing` and still open →
   `status="failed"` + `exit_eden(state)`. The scene's last line was already
   generated in-character (step 3's on_failure_note).

6. **UI** — `build_ui_state` merges the live `{turns_used,status}` with the
   `ui_*` copy from `beats.json`; `applyEdenBeat()` in `app.js` renders
   `#g-objective`.

**Live-verified** (the first "make Adam answer" version): enter → beat starts →
turns count → forced budget exhaustion → genuine in-character scene close →
`status=failed`, Eden exited. The "Down to the Water" reframe changed only the
`beats.json` content + the two prompt templates + one fallback string — the
mechanism above is unchanged and re-tested structurally.

---

## What I deliberately did NOT build

- No choice menus / locking / phase engine (`dormant/proposed/locked`,
  `BEAT_REGISTRY`) — that design was explicitly rejected and stays rejected.
- No beat system on the **Genesis scene** — Eden only. (`test_genesis_scene.py`'s
  "no objective UI" guard was narrowed to still forbid ACT/OBSERVE/ITEMS/quest.)
- No auto-advance to a beat 2 — there is no beat 2. `_load_eden_beats()` returns
  the list; only the first is started. Adding beat 2 = append to `beats.json`
  + decide what triggers the hand-off (that's a design call for when you want it).
- No retry / "the objective failed, try again" flow — failure ends the scene,
  per §29.3.

---

## Open questions for your review

1. **"Down to the Water"** — does the reframed beat land for you? It's the
   thing I'd most want a second opinion on: concrete, symbolic, "convince a real
   furious person," clean symmetric failure. The `disposition` field (what
   works / what wastes turns on her) is where the game texture lives — worth a
   read.
2. **Budget = 12** — a good player should win it by ~turn 4–6. Feel right?
3. **Success continues freeform** vs. also ending the scene — I went with
   "continues" (`met` = the wall's down, keep talking). Say if you'd rather it
   also exits to Tavern.
4. **Failure UX** — right now it just flips back to the Tavern chat. No "scene
   ended" divider in the transcript, no navigation. Want either?
5. **`beat2` trigger** — when you author beat 2, how does beat 1 → beat 2 hand
   off (objective met → next auto-starts? a player action?). Not built.
6. **Item 3 (Eden dialogue-box discoloration)** — I couldn't reproduce it
   visually (browser extension not connected) so I've listed candidate CSS
   causes in the chat; need you to confirm which matches before I patch.
