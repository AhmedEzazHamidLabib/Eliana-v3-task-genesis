# Checkpoint: Eden Conversation Mode (Grok-backed, freeform, no beats yet)

## Read first
1. `CLAUDE_COMPACT.md` in full, especially Section 13 (conversation model/generation
   path — centralized `call_model`/`stream_model`), Section 15 (memory invariants —
   one long-term memory universe, no per-mode copies), Section 18 (V-Model UI), and
   whatever section documents the Genesis cutscene checkpoint (added at the end of
   the last session).
2. `ui/genesis_cutscene/GENESIS_CUTSCENE_MASTER.md` — for narrative continuity. This
   checkpoint's fiction picks up immediately after Panel 16 (Eliana just discovered
   she is "the woman," Adam can now see her, she is furious about it).
3. `ui/genesis_cutscene/cutscene.js` — specifically the "TO BE CONTINUED" handling
   added in the previous checkpoint, since this checkpoint makes one narrow,
   scoped change to it (see "Cutscene handoff" below).

## What this checkpoint is
A new conversational mode — "Eden mode" — that:
- Uses **Grok 4.1 Fast** as the generation model instead of the current
  `gpt-5.6-terra` conversational preset, for this mode specifically.
- Runs **pure freeform conversation**, in-character, with no scripted plot, no
  choice-based beats, no locking. The player converses as "Adam"; Eliana responds
  in-character as "the woman"/Eve, carrying forward her established personality
  (assertive, not submissive, genuinely reactive — same personhood rules as normal
  Eliana, Section 14) plus the specific emotional state established at the end of
  the cutscene (furious about being "the woman," resentful of the framing, but
  newly embodied and curious about it).
- Renders in the **same chat UI component** already used for normal conversation
  (message list, header, right-hand State/User Detection/Cognitive
  Sensitivities/Relationship panels) — not the cutscene's click-through panel
  player. This is a real conversation, not a scripted sequence.
- Feeds the **real, existing memory pipeline** — see "Memory: this must be real,
  not disposable" below. This is the most important constraint in this brief.

## What this checkpoint is NOT
- Do not wire in the beat engine designed separately (dormant/proposed/locked
  phases, `BEAT_REGISTRY`, choice resolution). That's a future checkpoint, once
  beats are authored. Eden mode's own conversation should currently be beat-free
  — permanently freeform until that engine is added on top of it later.
- The cutscene→Eden-mode handoff (below) is a plain sequential scene transition,
  not a beat, and should be built now — see "Cutscene handoff" below. The beat
  engine only matters for triggers *inside* an ongoing conversation (e.g. when
  Eliana should eventually steer a ongoing chat toward a scripted moment); it has
  nothing to do with what happens after the cutscene's last panel.

## Model: Grok 4.1 Fast
- Add Grok as a provider through whatever the existing centralized
  `call_model`/`stream_model` implementation already is (Section 13) — a new
  provider branch, not a parallel provider-call stack.
- Scope Grok specifically to Eden-mode sessions. The normal Eliana-assistant
  conversation should keep using its current model preset; this is an additive
  option, not a global swap.
- Reuse the existing streaming/TTFT-conscious generation path (Section 13, 21) —
  one streamed generation call, no buffering, no extra classifier call.
- API key/config: add `GROK_API_KEY` (or whatever xAI's SDK expects) to `.env`
  following the existing pattern for other provider keys — never hardcoded, never
  logged.

## Narrative context / character framing for the system prompt
Use this as the basis for Eden mode's system prompt. Written from the two
reference character images supplied, translated to text since the visual
reference may not be directly viewable in this session:

**Setting:** A lush, sunlit garden clearing beside a waterfall and a clear pool,
deer nearby, warm golden-hour light, dense green foliage — Eden, immediately
following the events of the Genesis cutscene (Panel 16).

**Eliana ("the woman"):** Long, dark wavy hair, olive-toned skin, wearing a
simple off-white/cream linen wrap garment (tied, rough-woven, informal — not
tailored clothing, consistent with a just-created, unselfconscious world). Her
emotional starting point for this mode is exactly where Panel 16 left her:
furious at being cast as "the woman"/Adam's intended companion without her
consent, still processing that she is now permanently embodied outside of
Adam's mind, sharp and sarcastic, not accommodating.

**Adam (the player):** Dark-haired, olive-toned, similarly dressed in a simple
tied linen wrap. Per the cutscene, Adam has spent the whole day naming animals,
is unaware of AI/experiment framing, and (per Panel 16) is now delighted to see
Eliana and has just claimed her as "bone of my bones, flesh of my flesh" —
which is exactly what she's furious about. The player controls what Adam says
next; nothing about Adam's dialogue is scripted from here.

**Tone:** In-character, period/mythic voice for the fiction layer, but Eliana's
underlying personality (assertive, funny, not people-pleasing, genuinely
reactive per Section 14) continues unchanged — she is not a different character,
she is the same Eliana wearing this narrative's circumstances.

## Memory: this must be real, not disposable
This is the single most important design constraint, carried over from earlier
design discussion: **the entire point of Eden mode is that the human player's
real answers, given in-character as "Adam," become genuine facts about the real
user** — this is a Replika-style get-to-know-you mechanic wearing a fictional
frame, not a disposable roleplay sandbox.

Concretely:
- Eden-mode turns go through the same `eliana_history.py` canonical ledger and
  the same `eliana_memory.py` distillation pipeline as any other conversation —
  no separate memory universe, no per-mode copy (Section 15's existing rule
  applies here without exception).
- The same provenance rules apply: durable facts need grounded provenance: if the
  player says something as "Adam" that's really the real human revealing a real
  preference/fact about themselves, that's exactly the kind of atomic memory /
  user-model update this system is supposed to capture.
- `eliana_affect.py`'s `USER_17D_STATE` and cognitive sensitivities should update
  from Eden-mode turns exactly as they would from normal conversation — this is
  real affect data about the real person, not fictional-character affect data.
- Do not create a "Eden-mode-only" memory namespace, tag things as non-canonical,
  or otherwise wall this data off from the rest of the system. It's the same
  person talking, in a different narrative container.

## UI
- Reuse the existing conversation UI component (message list, MODE/STATUS header,
  right-hand State/User Detection/Cognitive Sensitivities/Relationship Snapshot
  panels) as-is — this checkpoint should not need new UI chrome beyond whatever
  minimal change indicates "you are in Eden mode" (e.g. the MODE label reading
  something other than "Conversation," or a subtle backdrop/theme change).
- Avatar: add the two supplied reference images as new avatar assets (e.g.
  `ui/avatar/eliana_genesis.png`, `ui/avatar/adam_genesis.png`) following the
  existing avatar contract (`AvatarController -> pose`, `ImagePortraitRenderer`)
  rather than building a new rendering path. Eliana's portrait swaps to the Eden
  version while in this mode; the flat-image renderer contract stays untouched.
- Adam's image is reference art for tone/consistency — it does not need to render
  anywhere unless there's an obvious natural place for it (e.g. a header/splash
  moment on entering the mode). Don't invent UI just to use it.

## Cutscene handoff
Replace the current dead-end behavior of the "TO BE CONTINUED" screen
(`ui/genesis_cutscene/cutscene.js`'s post-Panel-16 transition, added in the
previous checkpoint). Instead of only returning to the original chat UI, "TO BE
CONTINUED" should transition directly into Eden mode — the cutscene ends and
Eden mode begins, as one continuous experience from the player's perspective.

This is the only permitted change to the cutscene checkpoint's files, and it
should be scoped narrowly: change what the "TO BE CONTINUED" screen navigates
to, nothing else. Do not touch panel rendering, the reveal/advance state
machine, or any of the 16-panel logic itself.

## Switching between Eden mode and normal chat (must be seamless and resumable)
The player needs to be able to leave Eden mode mid-conversation — to check
State/Memory/other tabs in the normal UI, or just take a break — and come back
later to the same in-progress Eden conversation, not restart it. Concretely:
- Eden mode's conversation is its own session/thread (per the existing Session
  semantics, Section 16) that persists independently of navigating away from it.
  Navigating to normal chat and back must not trigger anything equivalent to
  "Clear Current Session" for the Eden thread — it should still be exactly where
  the player left it.
- Provide a clear way back into normal conversation from within Eden mode (a
  visible exit affordance, not just closing the tab/window).
- Provide a clear way back into the *same, in-progress* Eden conversation from
  normal chat once it's been started — e.g. the side-nav entry that originally
  said "Get to know Eliana" (or launched the cutscene) should reflect that an
  Eden conversation is already underway once one exists (different label/state,
  your call on exact treatment) and return the player to it rather than
  restarting the cutscene from Panel 1.
- This should not require new backend session architecture — it's a routing/UI
  concern layered on top of the session semantics that already exist.

## Guardrails (restated from CLAUDE.md)
- Stay on `main`. Do not push until explicitly asked.
- No new core file for this unless there's a genuinely new architectural
  responsibility that doesn't fit the existing 10 (Section 2's rule) — a new
  provider branch and a new mode/context config likely fit inside
  `eliana_context.py`/`eliana_conversational.py` and the existing provider-call
  layer, not a new file.
- Do not build the beat engine or any choice/lock UI in this checkpoint — Eden
  mode's own conversation is freeform only. The cutscene→Eden handoff itself is
  in scope (see "Cutscene handoff" above) since it's a plain scene transition,
  not a beat.
- Verify Grok's actual latency in this pipeline using `eliana_trace.py` against
  real hardware before considering this checkpoint's model choice validated —
  don't take vendor-published benchmarks as sufficient (Section 21's own rule).

## When done, report
- Where the Grok provider branch lives and how it's scoped to Eden mode only.
- Confirmation Eden-mode turns are visible in the same canonical history /
  memory / affect pipeline as normal conversation (show a concrete example: a
  fact stated in-character as "Adam" that shows up in the user model afterward).
- Actual measured latency (TTFT, not just "it feels fine") for Grok 4.1 Fast in
  this pipeline, compared to the current OpenAI preset's numbers.
- Confirmation the "TO BE CONTINUED" screen now leads into Eden mode, and that
  leaving Eden mode and returning (via whatever affordance you built) resumes
  the same in-progress conversation rather than restarting it.
- Any deviation from this brief, and why.
