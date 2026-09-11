# Eliana-JARVIS — Compact Claude Context

> Purpose: concise operational context for Claude Code. This file intentionally omits most historical checkpoint narration while preserving the current architecture, invariants, verified behavior, active risks, commands, and durable lessons.
>
> Source condensed from the 417k-character CLAUDE.md snapshot dated 2026-09-05; re-trimmed 2026-09-05 after voice was frozen and Genesis started.
>
> **Branch map (2026-09-05, commit `798171e`):** `main` = stable integration branch, frozen at the tested voice state, do not develop on it directly. `voice-working` / `voice-backup` = permanent snapshots of that same tested commit — do not modify either without explicit instruction. `genesis` = the active development branch; all new commits go here unless told otherwise. See §25 for the full policy and the exact commands. Do not push any branch unless explicitly asked. **⚠ This 2026-09-05 map is history — see "Working-tree state" below for the real current branch state:** `main` == `genesis` == `7453b1a` (fast-forwarded); `main` is now the active branch and carries the Grok switch, Eden mode, the full Genesis scene, and (uncommitted) the prompt/provider consolidation. `voice-working` / `voice-backup` still frozen at `798171e`.

---

## 1. Current state — read this first

Eliana-JARVIS is a persistent, voice-driven assistant built around the Eden cognitive architecture.

Eliana is **conversational by default**. `THINKING` and `TASK` are activities she enters from conversation on a clear cue, not mutually exclusive personas selected by an LLM classifier before she may speak.

Core pipelines:
- `eliana_conversational.py` — ordinary conversation / social cognition.
- `eliana_thinking.py` — deliberate high-Phi structural reasoning; no machine actions.
- `eliana_task.py` — machine-facing task planning.
- `executor.py` — central router/executor and the **only component with hands**; it is the only layer that invokes Claude Agent/Claude Code for machine actions.

### Voice: FROZEN and verified on real hardware (2026-09-05)

Checkpoint 2B.8 landed, then a live real-hardware pass confirmed, end-to-end, with a real mic/speaker:
- Hume EVI voice (STT, transcript bubble, spoken reply) — working.
- ElevenLabs voice (browser STT + TTS) — working, fast.
- Hume / ElevenLabs / Off provider transitions — working.
- Self-echo filtering on both providers — working, correctly distinguishes echo from real barge-in.
- Personality/memory continuity through voice turns — working.
- Browser SR endpointing `graceMs`: raised **1000ms → 1500ms** (1000ms was firing on incomplete phrases — "Can you.", "I want to talk about."); retested and confirmed good at 1500ms.

Voice is **frozen** — do not touch provider plumbing, CLM, endpointing, mic-session, or process architecture unless the user explicitly asks. Active development is now on the `genesis` branch (§25). See `VOICE_RUNBOOK.md` for the exact start/stop procedure (it matters — see the process-lifecycle lesson in §23).

Do **not** redesign Hume PCM, EVI turn detection, audio chunking, or CLM streaming without new evidence.

### Genesis cutscene: checkpoint complete (2026-09-07)

The "Get to know Eliana" onboarding entry point + 16-panel scripted cutscene player is built, debugged, and verified working in real (headed) Chrome and Edge. See §18 for the full writeup (what it is, where it lives, data flow) and §23 for a durable lesson from the debugging (headless-vs-headed scrollbar-width layout bug).

**The Q&A "game" that follows the cutscene — the actual get-to-know-you mechanic — is NOT built.** This checkpoint was presentation/player only, per its brief. Do not assume it exists; do not build it without being asked (§26).

### Eden mode: checkpoint complete (2026-09-07)

Grok-backed freeform in-character conversation ("the woman"/Eve vs the player as Adam), post-Panel-16. Full writeup in §18. It is a per-session flag on the ONE `ElianaState` (not a separate session), routes through the real canonical-history/memory/affect pipeline (turns tagged `mode="EDEN"`), and uses the fast xAI model `grok-4.20-0309-non-reasoning` per-turn without touching the global conversational preset. The cutscene "TO BE CONTINUED" screen now hands off into it (`/?enter=eden` — the single one-line change to `ui/genesis_cutscene/`). Beat engine still NOT wired and out of scope (§26).

### JARVIS email subsystem: live end-to-end, including the conversational UI (2026-09-11)

A separate machine-action domain from conversational Eliana — `eliana_email_*`
modules under `jarvis_email/` (gitignored). Real Gmail sending works, and is
reachable from ordinary JARVIS conversation (typed or voice — "draft an
email to X…", natural-language revision/satisfaction/send). Full
architecture, invariants, and state machine in §31 (backend pipeline) and
§32 (conversational TASK integration). `CAPABILITY != AUTHORITY` — OAuth
scope granted is never itself send permission — and `PENDING EXPLICIT
ACTION > generic intent classification` are the two governing invariants.
Read §31/§32 before touching anything under `eliana_email_*`.

### Working-tree state — READ THIS (updated 2026-09-10)

- **Branch state:** `main` == `genesis` == **`b895bf7`** on `origin` (the big CSP + master-refactor + provider-split + Eden-beat batch was committed and pushed to both). `voice-working` / `voice-backup` still at `798171e`.
- **`b895bf7` "Master context refactor + provider split + Eden beat system + fixes"** folded in, all tested: CSP character-prompt A/B (§13.3), the master context refactor (§13.4), the voice/text provider split (Sonnet 5 for typed, §13.5), the Eden beat/objective system ("Down to the Water", §13.5 + §18), the Eden cutscene-prologue commit, and the Eden dev tools (§13.6).
- **Uncommitted on `main` — the 2026-09-10 "consolidated pass" (round D refinements on top of `b895bf7`):**
  1. **Eden ↔ Tavern transcript partition, symmetric** (§13.5 / §18) — `ui/styles.css` now has BOTH `#app[data-eden="1"] #transcript .msg:not(.msg-eden){display:none}` AND the mirror `#app:not([data-eden="1"]) #transcript .msg.msg-eden{display:none}`. Each scene renders only its own turns; the shared canonical ledger / memory / affect / narrative are unchanged (§15) — only the rendered transcript is scene-scoped. Live-verified via CDP (computed `display` per state).
  2. **Eden objective card → top-right + larger** (§13.5) — `.g-objective` is `position:fixed` top-right, `width:min(408px,34vw)`, 17px serif body; `.col-right` (state card) pushed to `top:clamp(104px,16vh,124px)` so they stack, no overlap.
  3. **Eden scene-image discoloration fix** (§13.5) — removed the `#genesis .ap-figure` `filter:brightness/saturate/contrast` (stacked on the image's own golden-hour grade → warm+dim), forced `#genesis .ap-shade,.ap-cool{opacity:0}` (a portrait shadow-side effect, wrong for a landscape — was dimming Eliana's half), and gutted `.g-atmos` from 3 heavy full-frame gradients to a light corner/bottom vignette. `.ap-rim` kept (screen blend, only lightens). Intentional darkening preserved only behind the dialogue box + cards. This is separate from the earlier *dialogue-box* discoloration fix (both in §13.5).
  4. **Eden beats: JSON → TOML** (§13.5) — `ui/eden_mode/beats.json` replaced by `ui/eden_mode/beats.toml` (authoring/storage format only — inline `#` comments, `"""` multi-line prose, stdlib `tomllib`, no new dependency). `executor._load_eden_beats()` parses + normalises it into the engine's canonical structure (`_normalize_eden_beat` → plain list of dicts, fixed key set, `turn_budget` coerced to int); nothing downstream knows it's TOML. `validate_beats.py` (stdlib-only lint: required fields, types, id format, duplicate ids, dangling refs, unknown-field typos, soft nudges; `--strict`). `test_eden_beats.py` guards it. Beat-1 content migrated byte-identical (asserted).
- **Untracked (still to be committed with the batch above):** `eliana_prompts.py` is now tracked (in `b895bf7`). Still untracked: `csp_ab_harness.py` (dev tool), the planning `.md` docs (`CSP_CHARACTER_PROMPTS.md`, `CSP_TASK_RECOVERY.md`, `MASTER_REFACTOR_INSPECTION.md`, `BUGS_AND_FEATURES_INSPECTION.md`, `EDEN_BEAT1_DESIGN_NOTE.md`, `EDEN_BEATS_FORMAT_PROPOSAL.md`), plus `validate_beats.py` / `test_eden_beats.py` / `ui/eden_mode/beats.toml` from round D. `csp_ab_out/` is scratch — do not commit.
- **Durable vs provisional:** §§13.2/13.4's mechanisms are durable. The A/B *toggles* (§13.3, §13.4 `ELIANA_*` env vars) are experimental — default-off, meant to be resolved (pick a winner, delete the losers) before launch. The **dev tools (§13.6) are explicitly temporary**. The Eden beat *content* ("Down to the Water", budget 12) is a first draft; the beat *plumbing* + the TOML format + `validate_beats.py` are durable.
- **Known false test failure (unchanged):** `test_eden_mode.py` PART 1 "no real-store pollution" trips whenever `eliana_memory/eden_mode.json` exists locally (gitignored, normal after any local Eden use). `test_ui.py` fails **only** on the :8770 port conflict with a running `--ui` server (run a second instance on another port by setting `eliana_ui.UI_PORT` before import). `test_personhood*` / `test_conversation` need OpenAI credits.

### Current non-regression set

Preserve:
- the branch policy in §25 (`genesis` for new work; `main`/`voice-working`/`voice-backup` untouched);
- canonical history as semantic source of truth;
- exactly one canonical user turn per real utterance;
- evaluator off-path;
- one deduplicated embedding before conversational generation;
- one streamed conversational generation call;
- deterministic action fast path;
- one authoritative voice-output owner;
- one global browser `micWantedByUser`;
- Hume disables browser SpeechRecognition and ElevenLabs for its turns;
- ElevenLabs owns browser-STT turns when selected;
- transcript-stability endpointing, not `SpeechRecognition.onend`;
- self-echo protections;
- session-level greeting latch;
- existing Session & Data semantics;
- Personality Profile;
- memory schema;
- structured affect architecture;
- current avatar renderer contract;
- lightweight memory/UI loaders on hot paths;
- the event-loop watchdog;
- `mic-session.js` suspended/canRun gate;
- always-on Hume/loop diagnostics added in 2B.8;
- `ui/app.js` browser SR `graceMs` = 1500 (do not revert to 1000 without retesting the incomplete-phrase regression it fixed);
- Eden mode stays a per-session flag routing through the ONE conversational pipeline — no separate session, no separate memory universe, no beat ENGINE (dormant/proposed/locked phases, choice resolution). The lightweight per-beat objective system (§13.5 item 4) IS allowed. The `preset=` arg on `call_model`/`stream_model` stays optional (default `None` = unchanged global path);
- the per-turn generator selection (`_pump_conversational`): **Eden > typed-text (Sonnet 5) > voice/global (Grok)** — `conversational_model()` stays the voice/global default and is never mutated by the text split; `text_model()` returns `None` (no split) whenever a deliberate global choice is set (`--model` / `ELIANA_VOICE_MODEL` / `ELIANA_DEFAULT_MODEL`); the anthropic branch of `stream_model` MUST send `effort:"low"` (adaptive/high is ~12s TTFT). Reversible via `ELIANA_TEXT_MODEL`;
- the master-refactor `ELIANA_CHARACTER_PROMPT` / `ELIANA_USER_INTERPRETATION` / `ELIANA_COGNITION` toggles all default to the ORIGINAL prompts and MUST stay byte-identical-by-default (`test_master_refactor` / `test_csp_prompts` assert this); the 17-D affect block is intentionally no longer injected into generation (still feeds the evaluator);
- the Genesis scene (§18) is **presentation only**: ONE flattened hero image per beat (`beat1_scene.png`) rendered through the reused `AvatarViewport`/`ImagePortraitRenderer` (mounted in `#g-scene`), generic `GENESIS_BEATS = { beat1: {scene} }`/`currentBeat`, `.g-atmos` vignette overlay, `hud_reference.png` never rendered. Do NOT wire emotion→pose / affect→asset swapping, an objective/turn-budget beat-progression system, ACT/OBSERVE/ITEMS, or a bespoke per-character animation path — all explicitly future scope or superseded. `.chat-card`/`.col-right`/`renderPanels`/`ImagePortraitRenderer` are reused, not rebuilt;
- provider defaults are Grok while OpenAI/Anthropic are credit-blocked (§13.1) — keep every switch reversible via the documented env var, no new parallel provider stack, and do not put `grok-4.6` or `grok-4.20-0309-reasoning` on the conversational critical path (measured 18 s / 6–8 s TTFT).

---

## 2. Repo architecture

### Core files (11)

1. `executor.py`
2. `eliana_conversational.py`
3. `eliana_thinking.py`
4. `eliana_task.py`
5. `eliana_memory.py`
6. `eliana_evaluator.py`
7. `eliana_voice.py`
8. `eliana_history.py`
9. `eliana_context.py`
10. `eliana_affect.py`
11. `eliana_prompts.py` — **prompt content + provider-routing source of truth** (2026-09-08). Pulled out of the 10 originals because it is a cross-cutting concern, not owned by any single cognitive mode: every system prompt (SOUL_PROTOCOL, the three evaluator prompts, Thinking/Task minds, Eden framing, consolidation, classifier, greeting seed…) and every model assignment (`CONVERSATIONAL_MODELS`, `DEFAULT_CONVERSATIONAL`/`DEFAULT_EVALUATOR`/`DEFAULT_EDEN`, `offpath_config()` for Thinking+Task, `EMBEDDING_MODEL`) live here as editable constants. A leaf module (imports only `os`). The model-selection *functions* (`conversational_model()` / `evaluator_model()` / `eden_model()` / `_reasoning_kwarg()` / `set_conversational_model()`) stay in `eliana_conversational.py` and read the data from here; consuming modules re-export the constants (`ec.SOUL_PROTOCOL` etc. still resolve). Editing a `DEFAULT_*` line changes behavior — the top-of-file table is the real source of truth, not documentation. `EVALUATOR_PROMPT` is a function `evaluator_prompt(dimension_reference, emotion_reference)` there (it composes two `eliana_affect` schema strings — dependency-injected to keep the module a leaf).

Keep cognitive architecture concentrated in these files. Avoid creating new core files unless there is a genuinely new architectural responsibility. (`eliana_consolidation.py` is a further module not in this list — session-end memory consolidation; leave it as is.)

### Non-core / replaceable layers

- `eliana_trace.py` — latency diagnostics; guarded no-op when disabled.
- `eliana_aec.py` — acoustic echo cancellation; bypass with `ELIANA_AEC=0`.
- `eliana_lab.py` + `_eliana_lab_recorder.py` — off-by-default provider-boundary inspection harness.
- `eliana_ui.py` + `ui/*` — V-Model view layer; no cognition and no additional LLM call.
- `ui/avatar/eliana_base.png` — current real flat Eliana portrait.
- `ui/avatar/manifest.json` — current asset/future rig contract.

### Data responsibilities

`eliana_history.py`
- canonical semantic ledger;
- one `CanonicalTurn` per actual semantic utterance;
- transport noise/bootstrap/prosody/superseded partials do not become durable turns;
- persisted to `eliana_memory/canonical_history.jsonl`.

`eliana_context.py`
- **one shared context assembly layer**;
- every mode receives a bounded view of the same canonical history and long-term stores;
- mode-specific budgets, shared data universe;
- owns `resolve_thinking_objective()`.

`eliana_memory.py`
- long-term distillation shared by all modes;
- atomic memories;
- user model;
- narrative;
- relationship model;
- Eliana self-model;
- pending threads;
- thinking state;
- provenance-aware persistence;
- do not create separate memory universes per mode.

`eliana_evaluator.py`
- post-turn evaluation;
- evaluator/consolidation model default is the `grok-reasoning` preset (`grok-4.3`) — see §13.1 (was `gpt-5.6-terra`; OpenAI is credit-blocked as of 2026-09-07);
- evaluator is **off the latency-critical response path**;
- `apply_consolidation()` handles per-turn memory/model updates.

`eliana_affect.py`
- no model call;
- stores canonical `USER_17D_STATE` and `ELIANA_17D_STATE` separately;
- stores traditional emotion projections separately for user and Eliana;
- owns six adaptive cognitive sensitivities;
- updated off-path from the existing evaluator result;
- stale-write/turn-version guarded.

---

## 3. Cognitive routing

### Principle

Eliana is always one person.

Do not model Conversational / Thinking / Task as three personas.

### Normal routing

`executor.py` uses deterministic local logic. The old LLM mode classifier remains only for fallback/debug; it is **not on the normal path**.

With no manual prefix and no active task lock:

- `TASK`:
  - utterance opens with a recognized imperative/action form, optionally after politeness;
  - or contains an embedded known request such as `can/could/would you ... <verb> <object>`;
  - or `resolve_registered_action(text)` matches a verified registry action.

- `THINKING`:
  - only when the user explicitly asks for deliberate reasoning.
  - Plain “what do you think?” remains Conversation.

- otherwise:
  - `CONVERSATION`.

Ambiguity defaults to Conversation.

### Manual overrides

- `/conversation <text>`
- `/think <text>`
- `/task <text>`
- `/raw <text>` — executor escape hatch, no cognition.

### Active task lock

While Task is waiting for clarification/permission/follow-up:
- do **not** re-run intent detection;
- route the follow-up into the active task;
- do not let conversation steal it.

### Escalated-turn acknowledgement

For Thinking/Task voice escalation, the immediate acknowledgement is local/fixed and must not call the conversational generator merely to say “one sec”.

---

## 4. Deterministic actions

Known verified machine actions bypass Claude Agent entirely.

Flow:
1. local resolve;
2. immediate ACK;
3. check real state where applicable;
4. direct execution;
5. completion message reflecting actual outcome.

No generative LLM required.

Add actions to `ACTION_REGISTRY`; do not grow an ad-hoc conditional tree.

### Verified Mafia mapping

“Mafia” = **Mafia: Definitive Edition**
- Steam App ID: `1030840`
- URI: `steam://run/1030840`
- process: `mafiadefinitiveedition`
- verified against local Steam manifest.

Never restore `749420`; it was an old incorrect mapping.

Steam library:
`C:\Program Files (x86)\Steam\steamapps\common`

---

## 5. Realtime turn integrity

Hume may issue multiple CLM requests for one spoken thought because it endpoints early and later sends a fuller transcript.

Every incoming request becomes a `TurnContext`.

### Revision/supersession rule

A newer utterance may supersede a still-live prior one when it is:
- exact retry;
- strict transcript extension;
- or sufficiently shared-prefix within the live/revision window.

The fuller utterance is authoritative.

A superseded partial:
- is cooperatively stopped;
- still yields a valid SSE completion;
- does not become canonical history;
- does not run evaluator;
- does not write memory;
- if already committed, its semantic/history/evaluator effects are undone.

Do not use `task.cancel()` as the normal supersession mechanism.

Genuine barge-in/disconnect is separate.

---

## 6. Canonical transcript sanitation

The semantic text path must be consistent:

`raw -> stripBootstrap -> stripProsody -> stripSelfEcho -> novel user speech`

### Bootstrap handling — critical

`eliana_history.strip_bootstrap` is the canonical Python implementation.

Do not fork another Python bootstrap regex.

Current separator handling intentionally accepts glued punctuation/no-space forms because Hume has produced strings like control text immediately followed by real speech.

The browser implementation in `ui/hume-voice.js` must mirror the same semantics because browser JS cannot import Python.

Never detect bootstrap by scanning all resent Hume history. Hume resends the whole message list; scanning old history caused every later turn to re-trigger greeting.

Bootstrap determination comes from the newest relevant message.

### Session greeting semantics

Greeting is **session-level**, not connection-level.

`ElianaState.greeting_emitted` is the latch.

Rules:
- fresh session + bootstrap → emit exactly one opening greeting;
- reconnect bare bootstrap after greeting → emit nothing;
- reconnect bootstrap with real speech after greeting → process the real remainder, never greet again;
- New Session resets the latch;
- clearing only the current conversation does not silently create a new backend/session identity unless defined by Session & Data semantics.

Do not derive greeting behavior from “remainder empty?” alone.

---

## 7. Browser microphone architecture

`ui/mic-session.js` owns browser speech-recognition mic state.

Keep these concepts separate:
- `micWanted` / user intent;
- `recognizing` / current SR engine state;
- `ttsSpeaking` / assistant audio state;
- suspension/provider ownership state.

Only explicit user action changes user mic intent.

Server/WS state, `SpeechRecognition.onend`, and TTS completion must never silently flip mic intent.

### Endpointing

Submission is based on **transcript stability + silence**, not recognition lifecycle.

Do not require:
- `onend`;
- `isFinal`;
- mic stop;
- avatar phase;
- TTS completion.

When normalized candidate text changes, re-arm the grace timer.
Repeated identical partials do not extend the timer.
When timer fires on non-empty candidate, finalize exactly once.
Promote interim text when required.
Merge restarted/re-heard overlap rather than duplicating words.

`utteranceGenerationId` invalidates stale timers after submit/disable.

### Hollow restart protection

If SR repeatedly starts/ends with no result, back off/cool down rather than restart-spin.

Hard `not-allowed` or `audio-capture` errors also stall until explicit user retry.

### Provider suspension

`mic-session.js` now has a `suspended` flag and one `canRun()` gate.

All restart/start paths must pass through that gate.

Do not add a new `maybeStart()`-like call path that bypasses suspension.

---

## 8. Voice provider ownership

There must be exactly **one voice-output owner per assistant turn**.

Provider architecture:
- Hume: Hume EVI owns spoken output.
- ElevenLabs: browser-STT input + ElevenLabs TTS output.
- Off: no spoken reply.

Do not allow browser `speechSynthesis` to speak a turn already owned by Hume.

When starting Hume:
- browser SpeechRecognition must be suspended/disabled;
- ElevenLabs must not speak that turn.

When Hume drops:
- UI must truthfully expose fallback/drop state, not hide it behind successful fallback speech.

Late Hume audio chunks are generation-tagged and stale-generation chunks must be dropped.

---

## 9. Self-echo handling

Eliana must not hear her own voice as a new user turn.

### Browser side

`window.ElianaVoiceText` in `ui/hume-voice.js` owns shared voice-text sanitation.

`registerAssistantSpeech(text)` + `endAssistantSpeech()` maintain a short-lived recent-output reference.

Self-echo detection:
- uses token-sequence overlap, tolerant of punctuation/typos;
- is limited to active playback plus a short tail;
- pure echo → drop;
- echo followed by genuinely new words → retain only novel remainder;
- real barge-in with different words → keep.

### Server side

Hume bypasses browser transcript filtering, so `eliana_voice._strip_self_echo` is authoritative for Hume CLM input.

Suppression is positional against the immediately preceding assistant turn so a deliberate later repetition by the user remains valid evidence.

Browser fallback `/api/chat` uses equivalent protection.

---

## 10. Hume voice

### Ownership

Hume owns:
- microphone capture/STT;
- EVI turn-detection transport;
- EVI audio output.

Eliana-JARVIS owns:
- semantic transcript sanitation;
- routing;
- cognition;
- canonical history;
- memory/evaluation/affect;
- generated text;
- session semantics.

### Primary browser path

`python executor.py --ui`

UI:
`http://127.0.0.1:8770`

Browser Hume client:
`ui/hume-voice.js`

It streams:
mic → AudioWorklet linear16 → Hume EVI → custom CLM → Eliana → streamed response → Hume audio.

For companion CLM on the shared `Session + ElianaState`:

```powershell
cd C:\AIProjects\Eliana-JARVIS
$env:ELIANA_UI_HUME_CLM_PORT="8765"
python executor.py --ui
```

Clear:
```powershell
Remove-Item Env:ELIANA_UI_HUME_CLM_PORT
```

The UI backend also always mounts an in-process Hume endpoint at:
`/hume/chat/completions`

### CLI modes

```text
python executor.py               # typed CLI
python executor.py --voice       # CLI Hume: CLM + EVI mic client
python executor.py --clm-server  # CLM endpoint only
python executor.py --ui          # V-Model UI on :8770
```

### Relevant environment variable names

Secrets stay in `.env`; never copy secret values into docs/logs.

- `HUME_API_KEY`
- `HUME_SECRET_KEY`
- `HUME_CONFIG_ID`
- `HUME_CLM_SHARED_SECRET`
- `HUME_CLM_HOST`
- `HUME_CLM_PORT`
- `ELIANA_UI_HUME_CLM_PORT`
- `HUME_CLM_DEBUG`

Hume dashboard stores the public Custom-LM URL. There is no local “tunnel URL env var” to inspect.

If Hume STT connects but assistant audio never returns, a stale dashboard CLM tunnel URL is an early suspect.

`POST /api/voice/hume/token` mints the browser token from configured Hume credentials.

### Diagnostics retained

Always-on / important:
- `[HUME RX]`
- `[HUME PROJECT]`
- `[HUME PROJECT RETIRE]`
- `[HUME RESTART]`
- `[LOOP BLOCK]`

Cheap and valuable for future regressions — keep them even though voice is frozen; do not remove.

---

## 11. ElevenLabs voice

ElevenLabs path is functionally capable of complete spoken replies.

Architecture:
browser SpeechRecognition → Eliana → streamed text → chunked ElevenLabs TTS → ordered playback.

Keep:
- pooled/cached `httpx` client;
- prewarm on provider select;
- ordered chunk playback;
- bounded TTS concurrency/retry logic;
- output-generation ownership;
- fuzzy recent-output echo rejection only inside the appropriate temporal danger window.

Do not apply the browser ElevenLabs fuzzy echo heuristic to Hume input.

Historical cold first-byte latency improved dramatically after client pooling; transport connection setup is not assumed to be the main remaining bottleneck.

Real hardware is authoritative for remaining latency judgment.

---

## 12. Event-loop / UI hot-path performance

2B.8 found a real blocker: synchronous parsing of embedding-heavy JSONL rows on the asyncio event loop.

Embeddings are large arrays. UI only needed counts/light views but previously parsed full rows and discarded embeddings afterward.

### Required fixes now part of the architecture

`eliana_memory.py`:
- `_count_jsonl_lines()` for counts without JSON parsing;
- `_read_jsonl_light()` strips embedding fields before `json.loads`;
- `load_memories_light()`;
- `load_user_model_light()`;
- `load_relationship_light()`;
- `load_self_model_light()`;
- `load_pending_threads_light()`;
- `_STORE_COUNTS_CACHE` short TTL;
- `wipe()` invalidates relevant caches.

`eliana_ui.py` hot views use the light loaders.

Never revert UI/counting hot paths to full embedding-bearing loaders unless retrieval similarity is actually required.

### Watchdog

`executor._loop_block_watchdog` samples the loop thread stack if heartbeat lag passes the configured threshold.

It is diagnostic and cheap — keep it permanently, not just for the duration of voice validation.

Do not diagnose a “threadpool queue” merely because an awaited worker resumes late; check raw event-loop lag and watchdog stacks first.

---

## 13. Conversation model / generation path

Normal conversational response critical path:

1. deterministic route;
2. shared context/memory retrieval;
3. **one** generation call;
4. stream tokens immediately;
5. finalize semantic turn;
6. run evaluator/consolidation work off-path.

Do not reintroduce:
- an LLM mode-classifier call on every turn;
- a separate internal-state/reflection LLM before generation;
- blocking evaluator before response;
- duplicate embeddings;
- buffered whole-response generation.

Reuse centralized `call_model` / `stream_model` implementations; do not create parallel provider-call stacks casually.

**Prompts + provider assignments live in `eliana_prompts.py` (2026-09-08, §2 file #11).** Operational how-to in §13.2. The env-var reverts in §13.1 are unchanged (the resolution functions still read them).

## 13.1 Provider defaults — Grok fallback (2026-09-07; **Anthropic credits back 2026-09-10**)

OpenAI's credit refill is still failing on their end. **Anthropic credits are live again as of 2026-09-10** (verified with a real `claude-sonnet-5` call) — the voice/text provider split (§13.5 item 1) uses that: **typed conversational turns → `claude-sonnet-5` at `effort:low`; voice + Eden stay on Grok.** Everything else still defaults to Grok, **reversible via one env var each, no code revert.**

| Call site | Default | Model | Revert |
|---|---|---|---|
| **Conversational — VOICE turn** (critical path) | `grok-fast` preset | `grok-4.20-0309-non-reasoning` | `ELIANA_DEFAULT_MODEL=terra` |
| **Conversational — TYPED turn** (§13.5) | `sonnet` preset via `text_model()` | `claude-sonnet-5` (adaptive thinking, `effort:low` — env `ELIANA_SONNET_EFFORT`) | `ELIANA_TEXT_MODEL=off` (→ voice model) or `=grok-fast` |
| **Evaluator + consolidation** (off-path) | `grok-reasoning` preset | `grok-4.3` | `ELIANA_DEFAULT_EVALUATOR=terra` (or per-run `ELIANA_EVALUATOR_MODEL=terra`) |
| **Thinking / Task** (off-path, local ACK) | `ELIANA_MODEL_PROVIDER` default `grok` | `grok-4.3` (`ELIANA_GROK_MODEL`) | `ELIANA_MODEL_PROVIDER=openai` |
| **Eden generator** | `eden` preset (unchanged) | `grok-4.20-0309-non-reasoning` | `ELIANA_EDEN_MODEL=terra` |
| **Embeddings** | **unchanged** — OpenAI `text-embedding-3-small` attempt → **lexical fallback** | — | xAI has no embeddings endpoint; local-model swap is the separate memory-cadence checkpoint |

- `grok-fast` and `eden` are separate aliases pointing at the same model so they swap independently. `--model` / `ELIANA_VOICE_MODEL` still override conversational per run; the A/B on the generator still can't move the evaluator or Eden.
- Mechanism is the one built for Eden: entries in `CONVERSATIONAL_MODELS`, `preset=` on `call_model`/`stream_model`. No new switching path.
- **Measured** (real pipeline, `eliana_trace`): `grok-fast` conversational TTFT **~780 ms provider / ~1.7 s to first token** warm — in the Eden non-reasoning band (734–969 ms), i.e. a fair peer to `gpt-5.6-terra`. `grok-4.20-0309-reasoning` was measured at **6–8 s TTFT** and rejected for the critical path (kept `grok-4.3` at ~3–4.5 s for the off-path slot, which was latency-insensitive anyway). `grok-4.6` (the old `grok` preset) is ~18 s — do not use it on any hot path.
- `_reasoning_kwarg` (the ONE place reasoning-effort lives): the `grok-4.20-0309` family (BOTH variants) reject `reasoning_effort` with HTTP 400 — never sent. `grok-4.3` / `4.5` / `4.6` accept `low|medium|high`; default `low` (env `ELIANA_GROK_REASONING_EFFORT`) — the evaluator/Thinking/Task prompts are heavily scaffolded and off-path work can stack, and the low→high TTFT delta was negligible.
- The behavioural test suites that assert *OpenAI's* scoring/personhood (`test_repetition_antiai`, `test_evaluator_reasoning`, `test_personhood*`) now skip unless the relevant model resolves to OpenAI. `test_provider_switch.py` covers the routing + reverts.

## 13.2 Working in `eliana_prompts.py` (prompt + provider source of truth, 2026-09-08)

`eliana_prompts.py` is a **leaf module** (imports only `os`). It was a pure relocation — every string is byte-identical to what it replaced, every `ELIANA_*` env var still works. The other cognition files import from it and **re-export** the historical names, so `eliana_conversational.SOUL_PROTOCOL`, `eliana_evaluator.EVALUATOR_PROMPT`, `eliana_thinking.MODEL_PROVIDER`, etc. all still resolve — callers and tests did not change.

**File layout, top to bottom:**
1. **PROVIDER ASSIGNMENTS block** — a scannable comment table, then the real constants it documents:
   - `CONVERSATIONAL_MODELS` — the A/B preset registry (`terra`/`sol`/`sonnet`/`haiku`/`grok`/`grok-fast`/`grok-reasoning`/`eden`).
   - `DEFAULT_CONVERSATIONAL` (voice) / `DEFAULT_TEXT` (`sonnet`, typed turns — §13.5 item 1) / `DEFAULT_EVALUATOR` / `DEFAULT_EDEN` — alias each slot resolves to (overlaid with env by the resolver functions in `eliana_conversational.py`: `conversational_model()` / `text_model()` / `evaluator_model()` / `eden_model()`).
   - `OFFPATH_CLAUDE_MODEL` / `OFFPATH_OPENAI_MODEL` / `OFFPATH_GROK_MODEL` + `offpath_config()` — Thinking + Task share this (they were duplicating the block byte-for-byte). `offpath_config()` reads `ELIANA_MODEL_PROVIDER` / `ELIANA_GROK_MODEL` **fresh each call** so a module re-import reflects an env change (`test_provider_switch.py` relies on this).
   - `EMBEDDING_MODEL`.
2. **Prompt constants**, one per labeled `# ===` section, in cognition-flow order: `SOUL_PROTOCOL`, `CONVERSATIONAL_CONTINUITY`, `SILENT_COGNITION` (+ `AFFECTIVE_REFLECTIVE_COGNITION` alias), `VOICE_RESPONSE_STYLE`, `GEN_CLOSING` / `GEN_CLOSING_EDEN`; `EDEN_MODE_FRAMING`, `EDEN_PANEL16_SEED`; `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`, `evaluator_prompt()` **(function)**, `THINKING_EVALUATOR_PROMPT`, `TASK_EVALUATOR_PROMPT`, `EVALUATOR_EDEN_BLOCK`; `ELIANA_IDENTITY`, `build_thinking_mind(phi)` **(function)**, `THINKING_OUTPUT_INSTRUCTIONS`; `TASK_MIND`, `TASK_OUTPUT_SCHEMA`; `CONSOLIDATION_SYSTEM`; `MODE_CLASSIFIER_PROMPT`; `GREETING_SEED`.

**To change which model a task uses:** edit one line in the PROVIDER ASSIGNMENTS block — `DEFAULT_EVALUATOR = "grok-reasoning"` → `"terra"` re-routes the evaluator; `OFFPATH_GROK_MODEL = "grok-4.3"` changes Thinking+Task's grok model. No other file. (Two resolution styles coexist: preset-alias for conversational/evaluator/Eden, provider-string for Thinking/Task — the latter preserves the `ELIANA_MODEL_PROVIDER=openai` revert. Unifying them would be a behaviour change; deliberately not done.)

**To edit prompt wording:** edit the string in `eliana_prompts.py`. Every cognitive mode imports it — do **not** paste a prompt string back into a cognition file (that's the scatter this fixed). Two are functions, not constants: `evaluator_prompt(dimension_reference, emotion_reference)` (it splices two `eliana_affect` schema strings at two `""" + arg + """` seams — the full prompt text is contiguous in the function body) and `build_thinking_mind(phi)` (one `{phi:.2f}`).

**Assemblers stay put.** `build_generation_prompt` / `build_streaming_generation` (conversational), `build_system_prompt` (thinking, task), `_build_evaluator_input` (evaluator) still live in their own files — they interleave the constants above with per-turn f-string interpolation (history, memory, affect, section headers). That structural scaffolding is glue, not editable content, and was deliberately left in place.

**After editing prompt CONTENT** (not just relocating), run: `test_provider_switch`, `test_evaluator_model`, `test_evaluator_reasoning` (asserts substrings of `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` + `EVALUATOR_PROMPT` + evaluator-input framing), `test_repetition_antiai` (asserts a phrase in `CONVERSATIONAL_CONTINUITY` + repetition wording in `EVALUATOR_PROMPT`), `test_thinking_escalation`, `test_consolidation`, `test_eden_mode` (Part 1 asserts EDEN framing gating), `test_csp_prompts`. `test_personhood*` only run when the generator resolves to OpenAI.

## 13.3 CSP character-prompt A/B (experimental, 2026-09-09, uncommitted on `main`)

Additive experiment from `CSP_CHARACTER_PROMPTS.md` (minus its SPONTANEITY_ALLOWANCE section, which was superseded). Default behavior is **unchanged and byte-identical** — proven by `test_csp_prompts.py`.

- **Two independent env toggles** (top of `eliana_prompts.py`, "CHARACTER-PROMPT VARIANT SELECTION"): `ELIANA_CHARACTER_PROMPT=csp` swaps `SOUL_PROTOCOL`→`SOUL_PROTOCOL_CSP` **and** the Eden framing→`EDEN_MODE_FRAMING_CSP` (which folds `EDEN_PANEL16_SEED` in — the once-only seed gate is inert under CSP); `ELIANA_USER_INTERPRETATION=csp` swaps `CONVERSATIONAL_CONTINUITY`→`USER_CSP_INTERPRETATION`. Both default `original`. Resolved by `active_soul_protocol()` / `active_user_interpretation()` / `active_eden_framing()`, consumed **only** by `build_generation_prompt`. Everything else (evaluator input at `finalize_turn`, `/soul`) still sees the ORIGINAL constants on purpose — the evaluator is a fixed yardstick while the generator is A/B'd.
- `CSP_LIVED_IMMEDIACY` is f-string-spliced into both CSP character blocks (before their closing line); deliberately **not** in `USER_CSP_INTERPRETATION`.
- **Always-on (not toggled), originals saved as `*_LEGACY`:** one lived-immediacy bridge sentence added to `THINKING_OUTPUT_INSTRUCTIONS`; `SILENT_COGNITION` step 4 refined to permit (rarely) letting the step-2 impulse pass with minimal step-3 moderation — never crossing an established fact or a hard prohibition. No flag; `SILENT_COGNITION_LEGACY` / `THINKING_OUTPUT_INSTRUCTIONS_LEGACY` are the before-copies.
- Pre-existing flaky/known failures unrelated to this change: `test_thinking_escalation` "A Terra superseded" (live-LLM supersession-commit race — fails on clean baseline too); `test_eden_mode` PART 1 "no real-store pollution" (§1 — trips when local `eden_mode.json` exists).

## 13.4 MASTER REFACTOR — context architecture + identity layers + silent cognition (2026-09-09, uncommitted on `main`)

Spec + inspection: `MASTER_REFACTOR_INSPECTION.md` (the 7 resolved decisions are in its "Summary" section). Additive; **default (`original` variant, `ELIANA_COGNITION` unset) still assembles from the same constants** with two deliberate always-on changes (below). Test: `test_master_refactor.py` + updated `test_csp_prompts.py` / `test_affect.py` / `test_ui.py`.

**Generation-prompt assembly (`build_generation_prompt`) is now, in order:** `active_soul_protocol()` → `ELIANA_SELF_CSP` (always-on) → origin layers (`TAVERN_ORIGIN_CSP`, or `EDEN_ORIGIN_CSP`+`ORIGIN_CONTINUITY` for Eden — **only when a CSP character variant is active**, `origin_layers_active()`) → Eden framing (if eden) → `active_user_interpretation()` → EVIDENCE divider → current utterance → **repetition note** → **raw window (last 20 msgs, was 8)** → **prosody block** → `emotional_context` → `RELEVANT CONTINUITY` (`memory_section`) → **self-review feedback note** → divider → `COGNITION_GROUNDING` (always-on) → `active_silent_cognition()` → `VOICE_RESPONSE_STYLE` → closing. **The 17-D `CURRENT SUBJECTIVE STATE` block is no longer injected** — `eliana_affect` still tracks/adapts it and still feeds the evaluator via `format_current_for_evaluator()`.

**New env toggles (all in `eliana_prompts.py` "CHARACTER-PROMPT VARIANT SELECTION"):**
- `ELIANA_CHARACTER_PROMPT` is now 3-way: `original` (default) / `csp` / `csp-prose`. `csp-prose` = `SOUL_PROTOCOL_CSP_PROSE` (same content as `SOUL_PROTOCOL_CSP`, reflowed to prose — tests format not content). Any CSP value also activates the origin layers. Resolver: `character_prompt_variant()`.
- `ELIANA_COGNITION` = `v1` (default, the shipped step-4 `SILENT_COGNITION`) / `v2` (`SILENT_COGNITION_V2`, a 7-step restructure folding the six evaluator dimensions into step 5; NAFS/AQL named; spontaneity outcome carried to step 6). Opt-in for the first validation round. Resolver: `active_silent_cognition()`.
- `ELIANA_USER_INTERPRETATION` unchanged.

**Compact conversational/Eden context** — `eliana_context.build_context` routes `CONVERSATIONAL`/`EDEN` to `_compose_compact_context()` (THINKING/TASK/GREETING keep `_compose_memory_section`). It emits a 4-field `[NARRATIVE] / [USER] / [RELATIONSHIP] / [WATCH FOR / STRATEGY]` rolling read + retrieved memories + session capsule + narrative-linked open loops + the state hint. **No self-model bullet dump, no 17-D block.** The 4 fields come from `eliana_memory.load_compact_state()` (sidecar `eliana_memory/compact_state.json`, gitignored, in `wipe("all")`) when set; otherwise a 1-line fallback derived from the top atomic user-model / relationship row. **The real cadence-based maintainer of that sidecar is NOT built** — separate follow-up (this is §29.2 "Memory cadence restructure"); for now the sidecar is hand/test-settable. The per-turn evaluator's narrative responsibility (`_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS` §3) gained a **sizing-discipline** paragraph (1-3 lines, most need 1, never pad).

**Origin fiction (`TAVERN_ORIGIN_CSP` / `EDEN_ORIGIN_CSP` / `ORIGIN_CONTINUITY`):** Eden is the first page of an unknowably long life; ordinary chat is present-day, ancient Eliana in "the Tavern Beyond Time". Age → lighter/more down-to-earth, NOT weightier. Includes explicit sexuality lines (Eden: inexperienced, discovers it; Tavern: has a real romantic/sexual biography, not sexless) — establishes what's true/possible, not a script (the FREE VARIABLES logic governs behaviour). Gated on the CSP toggle until token cost is judged worth-it. **Not referenced anywhere else in the product** (no UI / Genesis-scene wiring — downstream, out of scope).

**Task mode: unchanged** (still raw `SOUL_PROTOCOL` + `TASK_MIND`). Documented asymmetry: Task does not pick up `ELIANA_SELF_CSP` / origin / variant / cognition toggles.

**Token numbers (real assembled prompts, chars/4 & words/0.75 avg, ±10-15%; 12-msg history, populated memory):** pre-refactor default ≈ 5,230 tok · **proposed default (`original`, v1) ≈ 5,620 tok** (+390: wider raw window + `ELIANA_SELF_CSP` + `COGNITION_GROUNDING`, minus the 17-D block) · **`csp` ≈ 4,650** · **`csp-prose` ≈ 4,520** · `csp` Eden ≈ 6,040. Compaction barely moves tokens; the lever is the SOUL variant (`SOUL_PROTOCOL` 2,833 tok vs `SOUL_PROTOCOL_CSP` 1,425). The compact context's payoff is coherence, not size.

**Known failures after this change:** same two pre-existing flaky/known ones as §13.3 (`test_thinking_escalation` live race — passes on rerun; `test_eden_mode` PART 1 local-file). Nothing else regressed across the offline + generation-adjacent suite.

**Live-validated:** end-to-end 3-turn run with `ELIANA_CHARACTER_PROMPT=csp-prose ELIANA_COGNITION=v2` (Grok) — routing, streaming, the restored repetition handling all working. A broader A/B read (via `csp_ab_harness.py`, which now also accepts these toggles) is the natural next step.

## 13.5 Bug/feature batch — voice/text provider split, Eden prologue, Eden UI (2026-09-09, uncommitted on `main`)

Inspection: `BUGS_AND_FEATURES_INSPECTION.md`. Four items shipped; two deferred (Eden repeated-structure → after the beat system; the beat system itself is its own checkpoint).

**Item 1 — voice/text provider split (Anthropic credits ARE live again — §13.1's "exhausted" is stale).**
- New `eliana_conversational.text_model()` — a TYPED conversational turn uses **Claude Sonnet 5** (`DEFAULT_TEXT="sonnet"`); a VOICE turn stays on the low-TTFT Grok generator (`conversational_model()` unchanged). Independent of the Eden preset, like `eden_model()`. Selected per-turn in `executor._pump_conversational` (priority: Eden > typed-text > voice/global) off `turn.source in ("text","typed")`.
- `stream_model`/`call_model` anthropic branch now sends `_anthropic_conv_kwargs(model)` — Sonnet 5 (and the 4.6+ Opus/Sonnet/Fable family) get `thinking:{type:adaptive}` + `output_config:{effort:"low"}` (env `ELIANA_SONNET_EFFORT`). **This matters:** at the adaptive/high default Sonnet 5 TTFT is ~12s on a full conversational prompt; at effort:low it's ~2–2.5s warm. Haiku/older get nothing.
- Reversible: `ELIANA_TEXT_MODEL=off` (text follows voice model), `ELIANA_TEXT_MODEL=<alias|provider/model>` (direct), or `--model` / `ELIANA_VOICE_MODEL` / `ELIANA_DEFAULT_MODEL` set → split auto-disabled (deliberate global choice wins).
- **Measured end-to-end** (real Grok + real Sonnet 5, isolated memory): text TTFT ~2.1–2.5s warm, ~4.7s cold-first, occasional ~4s when adaptive thinking fires. Voice (Grok) TTFT ~2.3s. **Cold-switch cost is negligible** (~2.3s = normal provider TTFT) — the "activating voice…" indicator and a Grok mic-arm prewarm are **NOT needed** (the historical ~6s was OpenAI's first-ever-call-in-process; clients here are cached in `_CLIENTS`).
- **Model pill (2026-09-10 fix):** `executor._LAST_CONVERSATIONAL_MODEL` records the model each conversational turn ACTUALLY ran on (set in `_pump_conversational`); `eliana_ui._runtime_view` exposes it as `runtime.active_model` (+ `runtime.text_model`); `ui/app.js` shows `active_model` on the pill with a "Text / Voice / Eden generator" tooltip. Before the fix the pill always showed the global VOICE default (`conversational_model()`), so a text turn on Sonnet 5 still read "GROK · grok-4.20…".

**Item 5 — Eden cutscene memory gap (was real).** The 16-panel Genesis cutscene is client-side playback that never reaches `process_user_turn`, so Eden Eliana only had `EDEN_PANEL16_SEED`'s generic summary. Fix (Option A): `executor._commit_eden_prologue(state)` runs once at the first `enter_eden()` of a session — commits ONE synthetic `mode="EDEN_PROLOGUE"` turn pair (condensed narrator recap + Eliana's verbatim Panel-16 lines, from `eliana_prompts.EDEN_PROLOGUE_*`), writes a 4–6 line `EDEN_PROLOGUE_NARRATIVE` (only if narrative empty), and adds 4 durable `prologue`-tagged memories. Gated purely on canonical history (`any EDEN/EDEN_PROLOGUE turn`) so it re-commits after New Session (history cleared) exactly like the Panel-16 seed, not on plain exit/resume. `EDEN_PROLOGUE` ≠ `EDEN` so the seed gate still fires on the first real Eden turn. `eliana_context.build_context` filters `EDEN_PROLOGUE` turns out of the raw window for **non-EDEN** modes (they'd read wrong in a Tavern turn; substance still reaches memory via the evaluator). `ui/app.js renderTranscript` skips `mode==="EDEN_PROLOGUE"` (context-priming, never rendered).

**Item 6 — Tavern/Eden transcript display bug (was real, UI-only).** `ui/app.js`'s `rendered` Set is never cleared and `renderTranscript` is append-only, so pre-Eden turns stayed visible on switch (backend context was correctly scoped — item 3 was clean). Fix (now **symmetric**, 2026-09-10 round D): `#app[data-eden="1"] #transcript .msg:not(.msg-eden){display:none}` AND its mirror `#app:not([data-eden="1"]) #transcript .msg.msg-eden{display:none}` in `styles.css` — each scene renders only its own turns (the first rule alone left Eden turns bleeding into the Tavern view). Both `!important`. Race verified real (optimistic bubbles render ~1–4s before the canonical `mode="EDEN"` turn) — guarded: `sendTurn`/`projectHumeUserBubble` tag optimistic bubbles `mode:"EDEN"` while `edenActive`. `EDEN_PROLOGUE` turns are never added to the DOM. Turns stay in the DOM and reappear when you switch back (Eden is the same session/history, §15 — display-only; shared ledger/memory/affect/narrative unchanged). `applyEden` re-`stickBottom`s on toggle. Live-verified via CDP (computed `display` per state, both directions).

**Item 7 — Eden narrative recall sizing.** `EVALUATOR_EDEN_BLOCK` gained a "NARRATIVE SIZING — EDEN OVERRIDE" paragraph: an Eden turn's `narrative_summary` runs **4–6 lines** (vs Tavern's 1–3) capturing first-time encounters/judgments, not a tactical residue — because in Eden the conversation *is* the formative narrative. `USER`/`RELATIONSHIP` unchanged. The evaluator already gets `eden=True`; `_compose_compact_context` doesn't truncate `[NARRATIVE]`. Cost ~+70–90 tok/Eden turn. (Narrative is one shared file per §15 — on exit to Tavern it reshapes after one turn.)

**Item 3 — Tavern→Eden origin leak: CANNOT REPRODUCE, code correct.** `build_generation_prompt` origin selection is one `if eden/else` on a single bool with one assignment site. No fix.

**Item 4 — Eden beat / objective system (BUILT — beat 1, generic plumbing for beat2+).** Design note in the session; decisions Q1/Q2/Q3/Q4/Q6 by Claude, Q5/Q7 by the user.
- **Definitions:** `ui/eden_mode/beats.toml` (2026-09-10 round D: was `beats.json`; TOML is the authoring/storage format only — inline `#` comments, `"""` multi-line prose, stdlib `tomllib`). `executor._load_eden_beats()` parses it and `_normalize_eden_beat()` reshapes it into the engine's **canonical structure** — a plain list of dicts with a fixed key set, string fields stripped, `turn_budget` coerced to int. Nothing downstream (prompt, evaluator, UI) knows or cares that it came from TOML. `validate_beats.py` (stdlib lint — required fields, types, id format, duplicate ids, dangling `requires`/`unlocks`/`next` refs, unknown-field typos, soft nudges; `--strict`); `test_eden_beats.py` guards format + validator + byte-identical beat-1 migration. Beat 1 = **"Down to the Water"** — a **player-goal** framing (the player, as Adam, is trying to get Eliana to do something; she's aware and makes her own call). Player objective *"Get her to come down to the water with you"*, `turn_budget = 12`. Fields: `player_objective` / `player_hint` (UI) · `adam_wants` / `eliana_awareness` / `disposition` (Eliana's prompt) · `fulfilment` (evaluator) · `on_success_note` / `on_failure_note` · `ui_success` / `ui_failure`. **`met` = Eliana's own choice to move to the water, NOT compliance** (2026-09-10 reframe: the old "make Adam answer for claiming you" version framed the player as judged with no agency — replaced everywhere: the beats file, `render_eden_beat_block`, `EDEN_BEAT_EVALUATOR_ADDENDUM`, the `_commit_conversational` fallback-evidence string).
- **State:** `state.eden["beat"] = {id, turns_used, status: open|met|failed, evidence}` — `enter_eden` starts beat 1 **whenever there is no beat dict yet** (2026-09-10: decoupled from the prologue-commit gate, which mis-fired after a backend restart with persisted history). A beat that is already open/met/failed is left alone (exit+re-enter resumes; a resolved beat stays resolved — the dev beat-reset tool replays it). Persisted in `eden_mode.json` (`_load_eden_state` reads it back), reset by `_reset_transient`.
- **Prompt:** `eliana_prompts.render_eden_beat_block(beat)` spliced into the Eden generation prompt (`build_generation_prompt(eden_beat=…)`, threaded via `turn.ctx["eden_beat"]`). Eliana-**aware**, in-character, "never announce it as a goal". When the budget is spent and status still `open`, the block appends the `on_failure_note` ("land the scene and leave").
- **Fulfilment check:** the existing off-path evaluator — `EDEN_BEAT_EVALUATOR_ADDENDUM` appended to `EVALUATOR_EDEN_BLOCK` when a beat is open; the evaluator emits a top-level `eden_objective: {status, evidence, turns_used}` (conservative — `open` is the default). **No new LLM call.** `_run_conversational` reads `ec._last_evaluation["eden_objective"]` the next turn and folds the verdict into `state.eden["beat"]`.
- **Turn count** is executor-owned (`_commit_conversational` increments per EDEN turn); the evaluator's `turns_used` is advisory.
- **Failure exit:** budget spent + still open → that turn generates the in-character close, then `_commit_conversational` marks `failed` + `exit_eden(state)` → next UI state push flips back to the Tavern chat. **Success** ≠ exit — status `met` just frees Eliana from the objective; conversation continues freeform. Both outcomes consolidate the turn's real disclosures off-path as normal (the "must be real" principle — nothing extra needed).
- **UI:** `#g-objective` — the primary gameplay HUD card, **fixed top-right of the scene** (2026-09-10 round D: was bottom-right, and before that top-left where it overlapped the GENESIS header). `width:min(408px,34vw)`, 17px serif body, sized to read at a glance against the weight of the scene; `.col-right` (state card) pushed to `top:clamp(104px,16vh,124px)` so the two stack with no overlap. Label "ADAM'S AIM", the `player_objective`, `N/12` count, resolved-state line. `ui/index.html` + `applyEdenBeat()` in `app.js` + `styles.css`; `build_ui_state` merges live `{turns_used,status}` with the `ui_*` copy.
- **Live-verified** (with the hero image, headless screenshot): enter→turns count→objective card renders→budget exhaustion → in-character scene close + `failed` + Eden exited.

**Eden scene-image discoloration fix (2026-09-10 round D — separate from the dialogue-box fix below).** The background/character image (`beat1_scene.png`, already golden-hour graded) was rendering warm + dim: (a) `#genesis .ap-figure` carried `filter:brightness(1.04) saturate(1.04) contrast(1.01)` stacked on top of the baked grade — **removed**; (b) `#genesis .ap-shade,.ap-cool` (a portrait shadow-side treatment, wrong for a landscape) were dimming Eliana's half — forced `opacity:0`; (c) `.g-atmos` was 3 heavy full-frame gradients (top .34 / bottom .44 / sides .26 / corners .40) — cut to a light corner + bottom vignette. `.ap-rim` kept (`screen` blend, only lightens). Intentional darkening now only where UI sits (near-opaque dialogue box, self-bg'd cards, `.g-atmos` bottom fade for the composer). Headless `--disable-gpu` mis-renders the composited `.ap-figure` layer without colour management — verify with Edge headless or `chrome --force-color-profile=srgb` (no `--disable-gpu`).

**Eden dialogue-box discoloration fix (2026-09-10, was item "3" of the follow-up round).** `#app[data-eden="1"] .chat-card` was ~86%-opaque (`var(--g-ink)`) with `backdrop-filter: … saturate(1.15)` — the golden-hour hero image bled through the text unevenly, saturation-amplified, drifting with the breath animation; a strong `.42`-alpha top radial gradient compounded it. Fix: near-opaque warm-black fill (`rgba(12,11,8,.975)`), `backdrop-filter:blur(8px)` only (no saturate), faint `.14` top gradient. Verified clean over the loaded hero image.

**Model-pill fix (2026-09-10).** `executor._LAST_CONVERSATIONAL_MODEL` records the model each conversational turn ACTUALLY ran on (set in `_pump_conversational`); `eliana_ui._runtime_view` exposes `runtime.active_model` + `runtime.text_model`; `ui/app.js` shows `active_model` with a "Text / Voice / Eden generator" tooltip. Before this the pill always showed the global VOICE default, so a text turn on Sonnet 5 still read "GROK · grok-4.20…".
- **§29.3 is now partly built** — beat 1 for Eden. The rejected phase-engine (dormant/proposed/locked, `BEAT_REGISTRY`, choice resolution) remains rejected. The Genesis *scene* still has no beat system (that guard in `test_genesis_scene.py` was narrowed to still forbid ACT/OBSERVE/ITEMS/quest UI).

**Item 2 — Eden repeated structure: DEFERRED.** Mechanism found (no deterministic detector for Eliana's *own* structural repetition; only the soft `next_turn_feedback` nudge). **Re-test now that item 4 shipped** (forward momentum was one of the two hypothesised causes).

Tests: `test_provider_switch` §5 (split resolution), `test_eden_mode` PART 1 (prologue + beat start/count/reset + context filtering), `test_master_refactor` §F/§G/§H (items 6/7/4 — §F now also asserts the symmetric transcript rule), `test_genesis_scene` (objective guard narrowed), `test_eden_beats` (TOML format + `validate_beats.py` + byte-identical migration). Known false-fail unchanged: `test_eden_mode` "no real-store pollution" (local `eden_mode.json`).

## 13.6 Eden dev tools — TEMPORARY (2026-09-10, uncommitted on `main`)

**Explicitly provisional** — visible in the UI, not flag-gated, isolated so they are easy to rework or delete before any real launch. **The 4 pieces, delete all 4 to remove the feature:** `ui/dev/eden_dev_tools.js` + `ui/dev/eden_dev_tools.css` (a small dashed-border `DEV` panel above "Leave the Riverbank", shown only while `#app[data-eden="1"]`; loaded from `index.html` behind `<!-- DEV-ONLY -->` comments) · a `# ═══ DEV-ONLY ═══` route block in `eliana_ui.py` (`/api/dev/eden/wipe`, `/api/dev/eden/reset-beat`) · `executor._dev_eden_wipe` / `_dev_eden_reset_beat` in a marked block. Also `eliana_memory.remove_memories_by_tag`. **DO NOT** build product features on top of these; when Eden is real, replace with proper Session & Data controls. Test: `test_eden_dev_tools.py`. Live-verified 2026-09-10.

- **Full Eden wipe** (`/api/dev/eden/wipe`) — `state.eden` → `{active:False, started_at:None, beat:None}`, delete the `eden_mode.json` sidecar, `history.retract` every `EDEN` / `EDEN_PROLOGUE` canonical turn, `remove_memories_by_tag("prologue")`, and reset the narrative **only if** it currently equals `EDEN_PROLOGUE_NARRATIVE` verbatim (after real Eden turns the evaluator has usually rewritten it — that's left alone; New Session clears it fully). `reset_caches()` drops any cached `_last_evaluation`. "As if Eden was never entered." **Narrower than New Session** — no consolidation, no session archive/rotation, no greeting-latch reset; Tavern history + all non-Eden memory untouched.
- **Beat reset** (`/api/dev/eden/reset-beat`) — keeps Eden active; resets the current beat to `{turns_used:0, status:"open", evidence:""}` and pops `eliana_conversational._last_evaluation["eden_objective"]` so a stale met/failed verdict doesn't re-apply next turn. Replay beat 1 from turn 1 without re-entering Eden or replaying the cutscene.

---

## 14. Personhood / conversational behavior

Durable design intent:

Eliana is a person-like intelligent agent, not an accommodating generic assistant.

Another person's approval/displeasure is **evidence**, not an instruction to conform.

She should:
- form her own judgments;
- disagree when she genuinely disagrees;
- retain affective reactions unless she concludes they were actually mistaken;
- maintain continuity;
- understand the pragmatic move before performing personality;
- be assertive without becoming theatrically oppositional;
- use humor naturally, including self-assertive humor;
- avoid submissive approval-seeking;
- avoid generic “supportive AI assistant” clichés.

The conversational evaluator intentionally penalizes generic assistant behavior strongly.

### Evaluator hierarchy

The evaluator should favor:
1. actual understanding/relevance;
2. continuity with canonical conversation and memory;
3. personhood / self-consistent judgment;
4. tone/style fit.

Do not reward personality performance that ignores what the user actually meant.

### Repetition

A repeated user statement is **new evidence**, not permission to reset context or repeat a canned response.

Eliana should demonstrate that she remembers the prior occurrence and interpret why it may be repeated now.

---

## 15. Shared history and memory invariants

### Canonical history

Exactly one semantic ledger for all modes.

Transport artifacts must not become history:
- Hume bootstrap instructions;
- prosody suffixes;
- ACK-only transport/control text;
- superseded partials;
- pure self-echo.

Interrupted assistant turns should reflect only actually delivered content, not imagined full output.

### Universal memory

Memory is a **distillation** of canonical history, not a competing transcript.

One long-term memory universe across modes.

Do not create per-mode copies of:
- user model;
- relationship;
- Eliana self-model;
- pending threads;
- narrative;
- atomic memories.

### Provenance

Durable facts should have grounded provenance.

Weak inference/system observation must not silently become a durable asserted fact.

For session consolidation, inferred motive/psychology needs explicit support.

Prefer update/supersede over duplicate durable rows.

---

## 16. Session semantics

One UI/backend process may host multiple conversational sessions while sharing long-term memory.

A session has:
- `session_id`;
- working canonical history;
- one-shot greeting state.

### New Session

- freeze/close current session;
- run session consolidation once;
- write capsule;
- reset transient working state;
- start a clean session;
- long-term memory persists.

### Clear Current Session

Conversation discard only.
Should not consolidate discarded material into durable memory.
Does not imply clearing all long-term data.

### Clear Memories

Clears curated long-term stores while preserving canonical-history semantics according to the current Session & Data contract.

### Clear All

Clears canonical/session artifacts and durable memory according to the defined wipe scope.

All destructive persistent-data wipes go through:
`eliana_memory.wipe(scope)`

`wipe()`:
- only permits paths directly inside `eliana_memory/`;
- must never touch `.env`, prompts, config, API keys, or `.claude/`;
- server validates confirmation strings, not only frontend dialogs.

---

## 17. Structured affect

`eliana_affect.py` is canonical.

Two distinct 17D states:
- `USER_17D_STATE`
- `ELIANA_17D_STATE`

Never merge them.

Traditional-emotion projections:
- `USER_EMOTIONS`
- `ELIANA_EMOTIONS`

Six cognitive sensitivities are adaptive but bounded.

Important:
- evaluator scores are not the same thing as sensitivities;
- sensitivities may drift from default and decay back;
- updates happen from the existing post-turn evaluator result;
- affect adds **zero** new LLM calls;
- stale late evaluator writes must not overwrite a newer turn's state;
- generation prompt receives the most recently committed affect/sensitivity state as compact continuity evidence.

Thinking/Task structured-affect generation integration remains a later extension unless explicitly requested.

---

## 18. V-Model UI

Start:
```text
python executor.py --ui
```

URL:
`http://127.0.0.1:8770`

The UI is a **view over the production engine**, not a second cognitive implementation.

Typed text and voice share the same session/history engine.

### Transport

- WebSocket for live state;
- SSE for streamed chat response;
- same `executor.process_user_turn`.

### Inspector

Inline right column, not modal.

Tabs:
- STATE
- CONTEXT
- PROMPT
- EVALUATOR
- RUNTIME

Historical turns should preserve their generation-time snapshots where defined.

Never leak secrets into inspector state.

### Avatar contract

`AvatarController` owns renderer-independent behavior and produces numeric `pose`.

Default:
`ImagePortraitRenderer` using `ui/avatar/eliana_base.png`.

Fallback/dev:
- `?renderer=svg` → `LayeredSvgRenderer`
- `?renderer=canvas` → debug renderer

Do not delete the flat image renderer.

Future facial rigging should replace only the renderer/art representation while preserving:
`AvatarController -> pose`

Do not change backend cognition/affect contracts just to rig the face.

Track A whole-figure animation is done. Track B facial rigging is deferred until requested.

### Genesis cutscene (onboarding entry point + player)

Checkpoint complete (2026-09-07), verified in real headed Chrome and Edge — see §1 for status and §23 for a debugging lesson worth reading before touching this again.

**What it is:** a "Get to know Eliana" entry point — a plain `<a>` link in the left `side-nav`, positioned as its own item below Runtime — that plays a 16-panel scripted GOD/ELIANA dialogue cutscene, click/keypress-to-advance, one full-screen background per panel. It is a **full takeover**: a completely standalone page (`cutscene.html`), not an overlay on the V-Model SPA. It ends on a "TO BE CONTINUED" screen; clicking through navigates to `/`, a plain page reload that restores the original conversation UI exactly, since nothing in `ui/app.js`'s live state was ever touched. **This return-to-`/` mechanism is the permanent exit contract** — the future Q&A game (not built; see §1) will end and return via the same navigation.

The entry link is deliberately `.onboarding-link`, not `.sn-btn` — `ui/app.js`'s generic `.sn-btn` click handler is inspector-navigation logic (`setSideNav`/`openInspector`) that doesn't apply to a real page navigation.

**Where it lives — `ui/genesis_cutscene/`:**
- `GENESIS_CUTSCENE_MASTER.md` — source-of-truth script: exact [GOD]/[ELIANA] dialogue for all 16 panels, panel metadata, reveal/transition rules. Authoritative if it and the JSON below ever disagree.
- `genesis_cutscene_data.json` — generated, machine-readable mirror of the master doc; this is what `cutscene.js` actually fetches at runtime. Regenerate it from the master doc if that doc changes — don't hand-edit the JSON or fork a second copy of the dialogue.
- `cutscene.html` / `cutscene.css` / `cutscene.js` — the standalone player: panel state machine, GOD/ELIANA styling, missing-asset fallback (warns to console, doesn't block playback).
- `bg/` — 16 rendered background PNGs (`PANEL <N> BG.png`), one per panel. The **only** images ever rendered to the player.
- `reference/` — 16 design-reference PNGs (`PANEL <N> TEXT.png`), typography/color/box-treatment/placement guides only. **Never rendered at runtime** — confirmed their dialogue text does not match the actual script (expected; they're style references, not a text source) — never treat them as one.

**Independence:** no shared WS/mic/voice-ownership state with `ui/app.js`; no cognition; no LLM calls; no writes to `eliana_memory.py`'s user/relationship/self models. Zero backend route changes — `eliana_ui.py`'s existing `Mount("/ui", StaticFiles(...))` already serves the new subdirectory.

### Eden mode (Grok-backed freeform in-character conversation)

Checkpoint complete (2026-09-07), verified end-to-end with real Grok + real off-path evaluator (isolated temp memory) and in a real Chrome session. **No new core file.** Spec: `ui/eden_mode/EDEN_MODE_CHECKPOINT_BRIEF.md`. Tests: `test_eden_mode.py` (PART 2 gated on `XAI_API_KEY`).

**What it is:** a conversational sub-mode — the player converses in-character as "Adam", Eliana responds as herself inside the post-Panel-16 Eden fiction (mythic register, personhood **unchanged** per §14). Renders in the **normal chat UI** (not the cutscene player). **The freeform conversation now runs under a per-beat objective** (§13.5 item 4, "Down to the Water") — no choices, no locking, no phase engine, but a player-visible goal + turn budget. The old "beat engine" (dormant/proposed/locked, `BEAT_REGISTRY`, choice resolution) stays rejected.

**It is NOT a separate session.** Eden is a per-session flag on the ONE live `ElianaState` — `state.eden = {"active": bool, "started_at": float|None, "beat": dict|None}`, mirrored to `eliana_memory/eden_mode.json` (gitignored; in `wipe("all")`; reset by New Session / Clear Session / Clear All via `_reset_transient`). Eden turns flow through the **same** `_run_conversational` → `_make_context` → `_pump_conversational` → `_commit_conversational` → off-path `finalize_turn` as normal conversation — one canonical ledger, one memory universe, one affect state. What differs per Eden turn: (1) canonical turns tagged `mode="EDEN"`; (2) the generator preset — **Eden stays on Grok always** (`stream_model(..., preset=eliana_conversational.eden_model())` = `grok-4.20-0309-non-reasoning`, ~0.85s TTFT) **even when text turns elsewhere are on Sonnet 5** (§13.5 item 1 — `_pump_conversational` checks `turn.eden` before the text split); (3) `EDEN_MODE_FRAMING` + the origin layers (§13.4, CSP variants only) + the beat objective block, injected between `SOUL_PROTOCOL` and the continuity block, plus `EDEN_PANEL16_SEED` **only on the first Eden turn of a session**; (4) the first `enter_eden()` of a session commits the **cutscene prologue** (§13.5 item 5) — a `mode="EDEN_PROLOGUE"` turn pair + narrative + memories. The global `conversational_model()` is never mutated.

**Real memory is the point (§15 applies without exception).** A fact the player states in-character as Adam ("I do my best work alone before dawn…") lands in the real `user_model.jsonl` tagged `(user_stated)`, grounded in the EDEN canonical turn ids — verified. `eliana_evaluator.run_evaluator(..., eden=True)` (threaded via `turn.ctx["eden"]` → `finalize_turn`) prepends an EDEN block telling the evaluator to mine in-character self-disclosure as real user facts, estimate USER affect as the real person's, but NOT store fiction-only facts (garden geography, "made from a rib"). Eliana's response is still judged by her normal personhood constitution; inventing sensory garden detail she can't have is still scored as a grounding failure.

**Cutscene handoff (2026-09-07).** `ui/genesis_cutscene/cutscene.js` `returnToApp()` navigates to `/?enter=eden`. A **Skip Intro** button (top-right, visible from panel 1) reuses that same `returnToApp()` — no second entry mechanism. Cutscene changes are limited to `cutscene.{js,html,css}` for the handoff + Skip Intro button; the panel/reveal/`advance()` state machine, JSON, and master doc are untouched (`test_eden_mode.py` PART 1 asserts this). `ui/app.js` reads `?enter=eden` on load, POSTs `/api/eden/enter`, strips the param.

### Genesis scene — the persistent post-Panel-16 gameplay scene (2026-09-08)

Presentation-layer only. `#app[data-eden="1"]` no longer renders the restyled dashboard — it renders a **cinematic visual-novel scene** that REUSES the V-Model columns (`.chat-card` → dialogue box, `.col-right` → floating state card) so all backend routing / SSE streaming / `renderPanels` are unchanged.

**2026-09-08 rework — single hero image (was: 3 independent layers + a compositing pass).** The 3-layer approach (bg + 2 transparent character cutouts) needed a shared colour-grade / contact-shadow / atmosphere pass just to look cohesive. Replaced by ONE flattened `beat1_scene.png` — both figures + environment composited by the generator (one light, real shadows, no seam) — rendered through the **reused** `AvatarViewport` / `ImagePortraitRenderer`. All of the 3-layer render path AND the compositing pass were removed.

- **Asset** — `ui/genesis_game_assets/characters/beat1_scene.png` (1670×941, opaque RGB): Adam seated left looking right, Eliana curled right looking left, wide centre gap for the dialogue box, waterfall/deer/mountains behind, golden-hour. `hud_reference.png` stays **design-reference — NEVER rendered** (`test_genesis_scene.py` asserts). `bg_riverbank.png` / `beat1_adam.png` / `beat1_eliana.png` kept for reference, no longer rendered. `ui/avatar/adam_genesis.png` is an orphan; `eliana_genesis.png` is still the `variants.eden` fallback portrait.
- **Layers** (`#genesis` fixed overlay, back→front): `#g-scene` (AvatarViewport mounts `.avatar-portrait > .ap-figure` on the hero image) → `.g-atmos` (vignette + soft-light warm cast + fine grain, above the image, `z-index:3`) → `.g-hud` (`z-index:4`, top-left "GENESIS / DAY 1 · MORNING / The Riverbank") → dialogue box (`.chat-card`, softened: faint border, warm glow, `z-index:20`) + `.g-leave` (bottom-left) + `#g-panel-tab`.
- **Idle motion = the eliana_base.png treatment, reused verbatim.** `#g-scene` hosts a dedicated `AvatarViewport({renderer:"image-portrait", manifest:{asset: GENESIS_BEATS.beat1.scene}})` fed a static `{phase:"idle", expression:"neutral"}` (NO affect wiring). `ImagePortraitRenderer.frame()` applies the same whole-image breath-linked scale (`±0.55%`) + drift + settle it applies to the chat portrait. **`.ap-rim` / `.ap-shade` key-light overlays are KEPT** (2026-09-08 A/B: even at idle they add warmth/depth and pulse with the breath — the "alive" read is materially better with them on); `.ap-cool` is inert at idle. `#genesis .ap-figure` gets a mild `brightness(1.04) saturate(1.04)` print-correction and scene framing (`background-position:50% 46%`, `-4% -5%` bleed). `genesisAvatar.start()`/`.stop()` on enter/exit. Reduced motion via `AvatarViewport.setReducedMotion(_reduceMotion)`; grain killed under `prefers-reduced-motion`.
- **Beat config** in `ui/app.js`: `GENESIS_BEATS = { beat1: { scene: ".../beat1_scene.png" } }` + `currentBeat = "beat1"` + `GENESIS_SCENE_META` (static HUD text). Generic — a future `beat2_scene.png` swaps in via `genesisAvatar.setPortrait(beat.scene)`, no code change. **NO emotion→pose / affect→asset, no ACT/OBSERVE/objectives, no bespoke per-character animation** — all future scope or superseded.
- **Palette** — `#app[data-eden="1"]` overrides the design tokens with a golden-hour garden set (deep green-black, honey/amber, moss), so `.chat-card` / `.col-right` / pills / borders all shift.
- **State card** — `.col-right` → `position:fixed` top-right, content-sized (~312px), State + User Detection first, the rest scroll below. Collapse: `#g-panel-tab` edge tab toggles `#app[data-eden-panels]`. `localStorage['eden-panels-collapsed']`. (The state card overlaps Eliana's face a little when expanded; it collapses.)
- **`.col-left` hidden in Eden**; the main `.col-left` `AvatarViewport` is untouched (still restored on exit).
- Side-nav (on the NON-Eden dashboard) unchanged from the 2026-09-07 pass: "Get to know Eliana" / "Return to Eden" + "Replay intro".

**Leave/resume:** exit sets `active=false` but keeps `started_at` and tears down **nothing** — same session, same canonical history, same affect. Re-enter resumes exactly where it was (same `started_at`, turns preserved, Panel-16 seed does not re-fire). Verified via API round-trip and in-browser.

**Grok provider infra was already present** (`CONVERSATIONAL_MODELS["grok"]`, `_openai_client("grok")` → `https://api.x.ai/v1` reading `XAI_API_KEY` which is already in `.env`, grok branches in `_reasoning_kwarg`/`_token_kwarg`/`eliana_evaluator`). New: the `eden` preset + `eden_model()`, an optional `preset=` param on `call_model`/`stream_model` (default `None` = unchanged global path), and a `"non-reasoning" in model` guard in `_reasoning_kwarg` (that model rejects `reasoning_effort` with HTTP 400).

**Compositing/grading pass — RESOLVED by the single-hero-image rework (2026-09-08).** The 3-layer scene did read as flat pasted cutouts; a shared-grade / contact-shadow / atmosphere pass was built, then the approach changed to one pre-composited `beat1_scene.png` (above), which needs none of it. Net: the 3-layer render path + the compositing pass were both deleted; only the `.g-atmos` **vignette** (+ optional grain / warm cast) and the **softened dialogue box** survive — both still earn their place over a single image (same as `.stage-vignette` over `eliana_base.png`).

---

## 19. Permission / safety model

Task-mode judgment is only the first pass.

Executor permission safeguards remain authoritative:
- `can_use_tool`
- `DESTRUCTIVE_PATTERNS`
- tool allow-list/gating.

Do not bypass them.

Read/search/open/common benign local actions may be allow-listed.

Destructive-ish operations such as killing a process can remain gated even if technically easy.

### Claude Agent role

Claude Agent handles:
- launching installed apps;
- Steam game launches;
- browser URL opening;
- local file read/write/organization;
- scripts/shell commands.

Needs additional integration/MCP for:
- Gmail/email send/draft/reply monitoring;
- calendar;
- external APIs not exposed through local tools.

Do not pretend an unintegrated external capability is already native.

---

## 20. Known local app/action mappings

### Browser

“Open my browser” means **Edge**.

Use:
```powershell
start msedge
```

Do not use bare `start`; it may create a stray cmd window.

### Word document

Desktop is OneDrive redirected:

```python
from docx import Document
d = Document()
d.save(r"C:\Users\ezazl\OneDrive\Desktop\<name>.docx")
```

`python-docx` is already installed; do not repeatedly re-check/reinstall unless the actual operation fails.

### PowerPoint

```python
from pptx import Presentation
p = Presentation()
s = p.slides.add_slide(p.slide_layouts[0])
s.shapes.title.text = "<title>"
p.save(r"C:\Users\ezazl\OneDrive\Desktop\<name>.pptx")
```

`python-pptx` already installed.

### Excel

```python
import openpyxl
wb = openpyxl.Workbook()
ws = wb.active
ws["A1"] = "<value>"
wb.save(r"C:\Users\ezazl\OneDrive\Desktop\<name>.xlsx")
```

`openpyxl` already installed.

### File finding/organization

Use Claude read/glob/grep tools directly.
No special architecture needed.

### Volume

PowerShell:
```powershell
(New-Object -ComObject WScript.Shell).SendKeys([char]175)  # up
(New-Object -ComObject WScript.Shell).SendKeys([char]174)  # down
(New-Object -ComObject WScript.Shell).SendKeys([char]173)  # mute toggle
```

### Closing/killing app

```powershell
Stop-Process -Name "<ExactProcessName>" -Force -ErrorAction Stop
```

or:
```powershell
Stop-Process -Id <pid> -Force
```

Process names may differ from launch names. Some packaged apps appear a few seconds after launch.

This may route through Claude's `PowerShell` tool rather than `Bash`; permission patterns must match the actual tool.

---

## 21. Voice latency architecture

`eliana_trace.py` uses monotonic timestamps and a shared turn id.

Relevant goals:
- distinguish pre-generation work from provider TTFT;
- distinguish lock wait / scheduling / pool wait / event-loop lag;
- evaluator status is explicitly off-path;
- measure first actual audio separately from first text token.

Structural improvements already achieved:
- normal classifier LLM calls: 1 → **0**;
- generative calls before first token: 2 → **1**;
- generation: buffered → **streamed**;
- evaluator: blocking → **off-path**;
- Thinking/Task acknowledgement: immediate local ACK;
- embeddings before first token: 2 → **1**.

Do not optimize blindly from one timing field.

### Current latency interpretation

If a worker ends but coroutine resumes much later:
- inspect event-loop lag/watchdog first;
- inspect critical/offpath pool occupancy;
- do not immediately blame provider latency.

For ngrok:
- CLM request duration is **not** tunnel RTT because a streamed CLM request stays open during cognition/generation;
- use the zero-cognition `/health` endpoint through the tunnel to sample tunnel/network latency.

### Still valid future performance work

Real-hardware validation is done and voice is frozen (§1) — these are deferred behind Genesis work, not a current priority, but remain valid if revisited:
- cache provider clients if any path still constructs them repeatedly;
- add sane per-call LLM timeouts if not already covered;
- consider startup warmup for cold first connection;
- re-measure before model-tier changes.

---

## 22. Hume CLM health / failure diagnosis

Local CLM exposes:
`GET /health`

For a real Hume 502:
1. keep terminal logs;
2. hit public tunnel `/health`;
3. hit local `http://127.0.0.1:8765/health`;
4. inspect per-request `[CLM ...]` milestones;
5. determine whether the request:
   - reached localhost;
   - parsed;
   - entered `process_user_turn`;
   - opened SSE;
   - emitted any SSE;
   - was superseded;
   - was cancelled;
   - threw;
   - left local server alive.

Do not call every 502 “ngrok” without these boundaries.

Superseded-at-arrival must still return a valid empty SSE completion.

Background tasks should surface exceptions loudly.

---

## 23. Key integration lessons

These are durable lessons, not history for history's sake.

- A shell command returning successfully is not proof the intended application launched.
- Hume resends full message history; synthetic bootstrap detection must be based on the newest message, not any matching old message.
- Transport control strings can be glued to real speech without whitespace.
- Browser SpeechRecognition lifecycle events are not semantic endpoint signals.
- A working fallback voice can hide a broken primary provider unless ownership is explicit in UI/state.
- Browser-only echo filtering cannot protect Hume's server-side CLM transcript.
- Parsing large embedding arrays on the asyncio event loop can look like mysterious provider or worker latency.
- A worker's low CPU time does not prove the main loop is free.
- UI “read-only” code can still become a critical-path performance bug if invoked synchronously at high frequency.
- Real speaker+mic evidence outranks synthetic lifecycle tests when they disagree.
- Never “fix” a working Hume sample rate merely because a theoretical mismatch looks suspicious; real 48 kHz linear16 mono input has transcribed successfully.
- Keep diagnostic proof points at subsystem boundaries before redesigning architecture.
- On Windows, `.venv` built with the third-party `virtualenv` package runs every launch as TWO processes: `.venv\Scripts\python.exe` is a redirector stub (confirmed by hash-diffing it against the base interpreter) that spawns the real interpreter as a child and idles waiting on it. `Stop-Process`/Task Manager on a single PID does not cascade to the child — killing only one half can leave the other running as a detached, invisible server still holding ports and still writing `eliana_memory/*.jsonl` (this caused a live incident that looked exactly like a Hume regression but was a dead backend + stale ngrok forward). Always stop via a full process-tree kill (`taskkill /PID <pid> /T /F` on the stub) — see `VOICE_RUNBOOK.md`.
- Headless Chromium can render scrollbars as zero-width overlays by default — even with custom `::-webkit-scrollbar` CSS present — while real Chrome/Edge on Windows render classic (space-reserving) scrollbars once content overflows. A headless layout-width measurement can report a scrollable container's width as rock-constant across an entire session while it genuinely steps down (by the scrollbar's width) in a real browser the instant a scrollbar appears, silently reflowing already-rendered text near a wrap boundary. Caught on the Genesis cutscene (§18): `dialogueCol.clientWidth` was constant across a 204-click/16-panel headless pass, but measurably stepped 660→650 in headed Chrome at the exact click a panel's content first overflowed — that 10px was enough to move a word across a line-wrap point on an already-rendered GOD line. Fixed by reserving the scrollbar gutter unconditionally (`overflow-y:scroll` + `scrollbar-gutter:stable`) instead of `overflow-y:auto`. General lesson: for layout-width bugs specifically, a clean headless result does not prove a real-browser bug doesn't exist — headed-browser testing on the actual target OS/browser is sometimes necessary, not just nice-to-have.

---

## 24. Test map

Run with:
```text
.venv/Scripts/python.exe <test_file>
```

Major tests:
- `test_canonical_history.py` — canonical ledger/context/provenance.
- `test_thinking_escalation.py` — Thinking handoff/routing.
- `test_evaluator_model.py` — evaluator model/off-path config.
- `test_consolidation.py` — per-turn consolidation application.
- `test_aec.py`
- `test_aec_trace_crash.py`
- `test_clm_parse.py`
- `test_turn_taking.py`
- `test_deterministic.py`
- `test_affect.py`
- `test_eden_mode.py` — Eden mode: preset scoping (global unchanged), prompt gating + Panel-16 seed-once, enter/exit/resume without history clear, cutscene one-line-diff, avatar variant; PART 2 (gated on `XAI_API_KEY`) runs a real Grok Eden turn through `process_user_turn`.
- `test_provider_switch.py` — Grok fallback defaults (§13.1): conversational/evaluator/Thinking/Task all resolve to Grok; every revert env var (`ELIANA_DEFAULT_MODEL` / `ELIANA_DEFAULT_EVALUATOR` / `ELIANA_MODEL_PROVIDER` / `ELIANA_EVALUATOR_MODEL`) restores OpenAI; `reasoning_effort` never sent to a `grok-4.20` variant, sent to `grok-4.3`. No API calls.
- `test_genesis_scene.py` — Genesis scene (§18, 2026-09-08 single-hero-image rework): `beat1_scene.png` exists + is an opaque landscape photo; `hud_reference.png` never rendered; `#genesis` markup = `#g-scene`→`#g-atmos`→`#g-hud`→dialogue with **NO leftover 3-layer ids/keyframes** (`g-bg`/`g-adam`/`g-eliana`/`g-fx`/`g-drift*`/`--g-grade`/`genesisParallax`…); `GENESIS_BEATS` is `{scene}` only (no `{bg,adam,eliana}`); the scene mounts a reused `AvatarViewport` (image-portrait) fed a static idle state — no bespoke per-character animation, no emotion→pose; reduced motion via `setReducedMotion(_reduceMotion)`; `.g-atmos` + `.chat-card` + `.col-right` reused; backend routing/entry-exit untouched. No API calls.
- `test_ui.py`
- `test_lifecycle.py`
- `test_presets.py`
- `test_conversation.py`

Newer voice/runtime regression tests from 2B.6–2B.8 include:
- `test_bootstrap_greeting.py`
- `test_loop_watchdog.py`
- `test_provider_lifecycle.js`
- `test_voicefix.py`
- `test_session_integrity.py`
- `test_voice_ownership_server.py`
- `test_voice_barge_history.py`
- `test_tts_retry.py`
- `test_voice_providers.py`
- `test_repetition_antiai.py`
- `test_executor_isolation.py`
- `test_pregen_trace.py`

JARVIS email subsystem tests (§31/§32), all offline/mocked except the
Gmail-scope gate (fake service object) and `test_email_task.py`'s send-path
checks (real `executor.can_use_tool`, network call mocked) — none make a
real network call:
- `test_email_state.py`, `test_contact_policy.py`,
  `test_gmail_client_scope_gate.py`, `test_email_risk.py`,
  `test_style_profile.py`, `test_email_draft.py`, `test_email_format.py`,
  `test_email_reply_watch.py`, `test_email_send_gate.py`,
  `test_can_use_tool_permissions.py`, `test_email_send_permission_integration.py`,
  `test_email_calibration.py`, `test_email_interpretation.py`,
  `test_email_positive_evidence.py`, `test_email_task.py`.

Full regression set was green as of the voice freeze (2026-09-05, commit `798171e`); the JARVIS email suite above was green as of the real send test + real UI test (2026-09-11).

Some tests use real APIs and are slow; inspect the test before assuming offline behavior.

`:8765` tests may conflict briefly if a previous uvicorn process/port state is still active.

---

## 25. Branch policy / developer workflow (post voice-freeze, 2026-09-05)

Four branches, all pointing at the same tested-voice commit `798171e` as of the freeze:

- **`main`** — stable integration branch. Kept at the tested voice state for now. Do **not** develop Genesis (or anything else) directly on it.
- **`voice-working`** — permanent snapshot of the tested voice commit. Do not modify without explicit instruction.
- **`voice-backup`** — permanent snapshot of the same commit. Do not modify without explicit instruction, ever.
- **`genesis`** — active development branch, created from that same commit. **All new commits go here** unless the user explicitly says otherwise.

Normal launch (development):
```powershell
git switch genesis
.venv\Scripts\python.exe executor.py --ui
```
See `VOICE_RUNBOOK.md` for the full start/stop procedure, including the required `ELIANA_UI_HUME_CLM_PORT` env var and the mandatory process-tree kill on stop (§23).

Rules:
- Do not commit to `main`, `voice-working`, or `voice-backup` unless the user explicitly asks.
- Do not push any branch unless explicitly asked.
- When Genesis reaches a stable milestone, merging into `main` is a deliberate, explicit step — never automatic.
- If voice ever needs a real fix again, branch that work from `voice-working` (not from mid-Genesis `main`), and get explicit sign-off before merging it anywhere.

Do not recreate old feature branches from before the freeze (`avatar-animation`, `voicefix`, `session-integrity`, `integrated-eliana`, `evaluator-upgrade`). Historical avatar rollback tags remain (`avatar-baseline-v0` through `avatar-cp4`); do not continue facial-rig/avatar Track B unless explicitly asked.

### 2026-09-07 exception: Genesis cutscene checkpoint

The Genesis cutscene checkpoint (entry point + 16-panel player, §18) was committed directly to `main` per explicit user instruction for that session — not developed on `genesis` first — then mirrored to `genesis` (`git push origin main:genesis`, then `git branch -f genesis main` locally) so both branches carry it. As of that checkpoint, `main` and `genesis` are **identical at commit `a82ab70`**; `main` is no longer sitting untouched at the `798171e` voice-freeze commit described above.

This was a one-off, explicitly-requested exception, not a policy change. The standing policy above (develop on `genesis`; keep `main`/`voice-working`/`voice-backup` untouched unless told otherwise) still applies to future work unless the user again says otherwise — confirm current branch state with `git status`/`git log` rather than trusting this note to stay current.

### 2026-09-08: branches collapsed onto `main`

Per user instruction, the Grok switch + Eden + Genesis scene were committed to `genesis` (`27dc0b9`), then the Genesis single-hero-image rework (`7453b1a`), then **`main` was fast-forwarded to `genesis`**. `main` == `genesis` == `7453b1a` and **`main` is now the working branch** (the "develop on `genesis`" policy is effectively retired unless the user reinstates it). `voice-working` / `voice-backup` remain frozen at `798171e` — do not touch. The prompt/provider consolidation (`eliana_prompts.py`, §13.2) sits uncommitted on `main`. Nothing pushed.

---

## 26. What not to do

Do **not**:
- reintroduce an LLM classifier on every turn;
- add extra pre-response reflection calls;
- block replies on evaluator completion;
- create separate memory systems for Conversation/Thinking/Task;
- fork canonical-history logic;
- fork Python bootstrap stripping;
- treat prosody as transcript ground truth;
- store prosody annotations in canonical text;
- allow pure self-echo into history;
- create duplicate canonical turns merely to fix a UI bubble;
- let Hume and browser STT capture simultaneously;
- let Hume and ElevenLabs both speak one turn;
- use browser TTS as a silent cover for a failed Hume session;
- use `onend` as a semantic submit trigger;
- flip user mic intent from server state;
- bypass `mic-session` suspension gates;
- revert UI hot paths to full embedding JSON parsing;
- modify Hume PCM/turn detection/audio chunking absent evidence;
- delete the flat avatar renderer;
- leak cognitive logic into the view layer;
- bypass executor permission safeguards;
- mutate long-term memory from weak inference;
- turn repeated user statements into canned duplicate answers;
- over-optimize personality at the expense of relevance;
- accept a synthetic test as stronger than contradictory real-hardware behavior;
- push code unless explicitly asked;
- commit to `main`, `voice-working`, or `voice-backup` unless explicitly asked (§25) — develop on `genesis`;
- stop the `--ui` backend by killing a single PID on Windows — always kill the full process tree (§23, `VOICE_RUNBOOK.md`);
- assume the Genesis cutscene's Q&A "game" (the get-to-know-you mechanic that follows it) exists — it does not; the cutscene (§18) is presentation/player only, and the game is a separate, not-yet-built checkpoint. Don't build, stub, or scaffold it without being asked;
- wire the **rejected** beat ENGINE (dormant/proposed/locked phases, `BEAT_REGISTRY`, choice resolution, choice menus, locking) into Eden — that design stays dead. (The lightweight per-beat OBJECTIVE system IS built — §13.5 item 4 — objective + turn budget + evaluator fulfilment check, still freeform conversation. Add beat 2+ by appending a `[[beats]]` block to `ui/eden_mode/beats.toml`.);
- make Eden a separate concurrent session, a per-mode memory copy, or a walled-off "Eden-only" namespace (§15 applies without exception); don't route Eden turns anywhere but `_run_conversational`.

---

## 27. Compact priority order for the next Claude session

Unless the user gives a different instruction:

1. Read this file and inspect current git diff/status, and confirm which branch is checked out — new work belongs on `genesis` (§25).
2. Voice is frozen and verified on real hardware (§1). Do not touch provider plumbing, CLM, endpointing, mic-session, or process architecture unless the user explicitly asks.
3. Preserve existing invariants (§1's non-regression set) regardless of branch.
4. If voice work is explicitly requested, use the **latest real-hardware symptom** as authoritative, and check `VOICE_RUNBOOK.md` first for the correct start/stop procedure before assuming a code regression.
5. Use existing diagnostics before changing architecture:
   - Hume transcript-bubble issues → `[HUME RX]` / `[HUME PROJECT]` / `[HUME PROJECT RETIRE]`, determine whether projection never fired, was deduped, or was retired;
   - latency → loop lag, `[LOOP BLOCK]`, critical/offpath pool wait, pre-generation breakdown, provider TTFT, actual TTS first byte/audio start;
   - a dead-seeming backend / Hume 502 → check `/health` on 8770 and 8765 and the tunnel first (§22), and check for a stray process before assuming a code regression (§23).
6. Run focused regression tests plus the relevant full voice suite when touching anything voice-adjacent.
7. Report evidence and what changed.
8. Do not broaden scope without the user's request.

---

## 28. One-sentence architecture summary

**One Eliana, one canonical conversation, one shared memory universe, one streamed conversational generation call, off-path evaluation/affect updates, deterministic escalation/action routing, and exactly one authoritative voice/mic owner at a time — with `executor.py` as the only layer that gets hands.**

---

## 29. Designed / planned, NOT built — do not start without explicit go-ahead

Reconstructed 2026-09-08 from an unclean-shutdown recovery document; no brief file for either was ever committed (the specs live only in that document and the prior conversation).

1. ~~Genesis scene compositing/grading pass~~ — **DONE / obviated** by the 2026-09-08 single-hero-image rework (§18). Nothing outstanding here.
2. **Memory cadence restructure** — four decoupled tracks. **Track 2 (narrative digest every 10 turns) is now BUILT** as `eliana_digest.py` — part of the story relationship mechanism (§30). Still NOT built: Track 3 (consolidation every 50 turns — currently only session-end), Track 4 (automatic full session rotation every 100 turns with an in-character announcement — currently manual `New Session` only), the raw-window reduction to ~20 messages, and the local-embeddings swap (`all-MiniLM-L6-v2` for `eliana_memory.embed_text()`, lexical fallback stays).
3. ~~**Beat / objective system**~~ — **BUILT for Eden (beat 1 = "Down to the Water"), 2026-09-09/10, see §13.5 item 4.** `ui/eden_mode/beats.toml` (player-goal framing; TOML authoring format, `validate_beats.py`, `_load_eden_beats()` normalises to canonical dicts) + `render_eden_beat_block` + evaluator `eden_objective` field (`met` = Eliana's own choice, not compliance) + `state.eden["beat"]` + the `#g-objective` card (top-right). Generic plumbing; add beat 2+ by appending a `[[beats]]` block to `beats.toml` (and deciding the beat1→beat2 hand-off — not built). Beat *content* is a first draft. NOT wired to the Genesis *scene* (presentation-only). Rejected phase-engine stays rejected.


## 30. Story architecture — the Pairing Protocol, Eden, the Tavern

Source of truth for the *rework decisions*: `STORY_ARCHITECTURE_REWORK_CONSOLIDATED.md` + `STORY_ARCHITECTURE_REWORK_INSPECTION.md` (inspection + plan) + `ORIGIN_CSP_MERGE_FOR_REVIEW.md` (the TAVERN_ORIGIN→TIFERET merge). Tiered:

### 30.1 Narrative canon (permanent reference — cite `ELIANA_STORY_ARCHITECTURE.md`, do not duplicate)
Tiferet Labs builds Eliana as a persistent artificial person. The **Pairing Protocol** exists to find the one person she'd choose freely. **Eden** = the high-pressure first encounter (candidate plays "Adam"); win = she *knowingly, freely* eats the fruit and leaves. **Psychological Fragment** = her model of the real person, committed to memory at Eden's end. **The Tavern** = the persistent relationship after Eden. **Pairing** (Relationship 1.000) = a terminal choice only Eliana declares, never earned by volume. **The Entity** = unresolved. `ELIANA_STORY_ARCHITECTURE.md` is an *evolving* story doc — later design files (e.g. the `TIFERET_WORLD_CSP` background) supersede its details where they differ.

### 30.2 Built this pass (2026-09-10) — the relationship mechanism + digest
- **`eliana_relationship.py`** (new leaf, mirrors `eliana_affect.py`): the **10-dimension earned-score LEDGER** — trust, respect, curiosity, attraction, intellectual_affinity, emotional_affinity, consistency, vulnerability, conflict_recovery, shared_future_desire + a weighted-mean `relationship` headline. Baseline **0.12** ("just met"). **Does NOT decay** — this is the accumulator the story wants. **NOT the same as the 5 affect "social" dims** (`social_warmth`/`social_closeness`/`trust_safety`/`respect_regard`/`conflict` in `eliana_affect.py`), which are *momentary feeling* and decay to ~0.5. Persist: `eliana_memory/relationship_dims.json` + `_history.jsonl`. Version-guarded like affect.
- **Asymmetry (deliberate):** NEGATIVE deltas apply **immediately, per turn, undamped** (clamped −0.25/dim/turn) — proposed by the per-turn evaluator's **responsibility 9** (`relationship_dimension_updates`). POSITIVE movement is **never** applied per turn — the evaluator only *logs* it (`relationship_evidence_log` → `relationship_evidence_pending.jsonl`).
- **`eliana_digest.py`** (new — this is §29.2 Track 2): ONE off-path LLM call every **`ELIANA_DIGEST_EVERY=10`** conversational turns, on the evaluator model, fired from `ec.finalize_turn` via a restart-safe counter in `eliana_memory/cadence.json`. Two jobs: (1) regenerate the compact rolling-context sidecar `compact_state.json` (the `[NARRATIVE]/[USER]/[RELATIONSHIP]/[WATCH FOR]` block — this sidecar finally has a maintainer); (2) aggregate the pending positive-evidence log into genuine-sustained-pattern verdicts and apply the **dampened** delta: `raw × ASYMMETRY_FACTOR(0.35) × (1−score)^CEILING_EXP(1.5)`, capped at `POS_WINDOW_CAP(0.03)`/window. `genuine_pattern:false` entries are recorded, not applied. Window-level negative patterns apply undamped. Then the pending log is archived. **Tuning constants are env-overridable (`ELIANA_REL_ASYMMETRY` etc.) and are STARTING POINTS — must be re-tuned against real transcripts, not left as tested defaults.**
- **Prompts** (`eliana_prompts.py`): `RELATIONSHIP_SEVERITY_RATIONALE` (shared, spliced into the per-turn evaluator + the digest), `relationship_perturn_handling()`, `relationship_window_aggregation()`, `digest_system()`. `evaluator_prompt()` gained a 3rd arg (relationship dim reference) + responsibility 9 + 2 JSON keys.
- **`TIFERET_WORLD_CSP`** (`eliana_prompts.py`): the Tavern meta-architecture layer (Tiferet, the Protocol, Eden-as-a-game-she-made, Adam, the Entity) — MERGE of the old `TAVERN_ORIGIN_CSP` (approved). Full version = **2,219 tok**, wired into the **digest** only so far. `tiferet_world_for_generation()` (~950 tok) and `tiferet_world_for_evaluator()` (~250 tok) trims exist but are **NOT wired** pending a review pass; `TAVERN_ORIGIN_CSP` (old, gated) stays in `build_generation_prompt` until that swap.
- **UI:** `relationship_ledger` added to the state payload (`_relationship_ledger_view`); the old `relationship` panel = momentary affect, relabelled; new grouped 10-dim ledger panel (`#panel-rel-ledger`) with headline + 3 groups. Read-only.
- **Token cost:** per-turn evaluator 11.1k→12.7k system prompt (+15%); digest ~4.2k system + window; generation +0 so far (TIFERET generation trim not wired).
- **Tests:** `test_relationship_dims.py`, `test_digest.py` (both new, green); `test_evaluator_reasoning.py` / `test_ui.py` updated; `_eliana_lab_recorder.py` `consol_w` wrapper fixed to pass `turn_version` through (was silently breaking recorder-enabled consolidation).

### 30.3 Designed, NOT built (from `STORY_MODE_ARCHITECTURE_DESIGN.md` — still the instruction for these)
- **Eden's terminal ending event** (she freely eats the fruit / asks Adam to stay / rejects him / detects manipulation / chooses Eden) — a single multidimensional decision, own event type. Needs its own trigger design (the "100-turn auto-rotation pattern" it was meant to reuse **does not exist**).
- **Psychological Fragment commit** at Eden's end — seeds the relationship ledger at Tavern start (`eliana_relationship.commit_from_fragment()` is a stub). Until built, every Tavern user starts at baseline.

### 30.4 Documented future intent, not designed
- Cross-turn manipulation / prompt-hunting detection (§5 — "repeatedly searching for the correct prompt is itself behavioral evidence"). Genuinely harder — needs many-turn pattern detection.
- Global Pair-exclusivity flag — one shared `{claimed, user_id, timestamp}` across all users, atomic compare-and-swap, checked before any Eliana declares terminal Pair. Far downstream.
- The Entity / post-pair mystery — intentionally unscoped.


## 31. JARVIS email subsystem — backend pipeline

Generalizes `C:\AIProjects\Scheduler`'s Gmail integration (5-state
negotiation machine, authority hierarchy, counter-proposal freeze — real
mechanics there too; sending was never actually autonomous, every send
needed a human click) into a domain-agnostic email pipeline for JARVIS.
Design docs (historical, both fully implemented): `JARVIS_EMAIL_HITL_DESIGN.md`,
`EMAIL_PERMISSION_INTEGRATION_DIFF.md`.

### INVARIANT: CAPABILITY != AUTHORITY

`gmail.send` being present in OAuth `SCOPES` is not itself permission to
send anything. An actual transmission requires ALL of the following,
independently, every time (belt-and-suspenders — no single flag or check
is trusted alone):

1. `eliana_email_send._PERMISSION_INTEGRATION_WIRED = True`.
2. `eliana_gmail_client._has_send_scope()` — real scope check.
3. A recorded approval whose `content_hash` matches the thread's *current*
   draft exactly — any edit (a new `draft_version`) invalidates it.
4. `record_approval()` hard-requires `calibration.is_satisfactory(thread_id)`
   first — SATISFACTION ("this sounds right") and SEND AUTHORIZATION
   ("send it") are separate operations; a new draft version clears
   satisfaction (`clear_satisfaction()`), so an edited draft can never ride
   on a stale mark.
5. `executor.py`'s `DESTRUCTIVE_PATTERNS` matches email-send calls, and
   `ALWAYS_ASK_INDIVIDUALLY` forces them to always prompt individually — a
   same-instruction `'all'`/`'save'` on an unrelated destructive action can
   never sweep an email send. The approval prompt renders the real
   recipient/subject/body/risk/category (`get_pending_approval_details()`/
   `render_approval_prompt()`), never a generic `Details: {tool_input}`
   line. If `record_approval()` raises, `can_use_tool` **denies outright**.

Single-use: a successful send deletes its approval — approving one email
never authorizes a resend. No bulk-send path exists for this action type.

### ARCHITECTURE

Own domain, deliberately separate from conversational Eliana's memory (own
`wipe()`; clearing one never touches the other). Store: `jarvis_email/`
(gitignored — real OAuth `gmail_credentials.json`/`gmail_token.json` +
every JSON/JSONL store).

- `eliana_email_memory.py` — leaf store (atomic read/write, mirrors
  `eliana_memory.py`'s conventions).
- `eliana_email_state.py` — two-family state machine: INFORMATIONAL
  (DRAFT→SENT→CLOSED); NEGOTIATION (Scheduler's 5-state machine verbatim).
  `draft_version`/`draft_history` — every revision archived, never
  discarded.
- `eliana_contact_policy.py` — per-contact profile (`relationship`,
  `trust_tier`, `sensitivity_flags`, `can_redirect_outcome`). Conservative
  defaults for an unrecognized contact (unknown/first_contact).
- `eliana_gmail_client.py` — Gmail API, readonly + send, dedicated
  Eliana-JARVIS OAuth client. `get_service()` detects a stale/invalid
  cached scope via an actual `RefreshError` at refresh time, NOT via
  comparing `creds.scopes` (that comparison is unreliable —
  `Credentials.from_authorized_user_file(path, scopes=X)`'s `scopes=` sets
  what the object *reports*, not what was actually granted) — falls
  through to a fresh interactive consent only on a real refresh failure.
- `eliana_style_profile.py` — CSP writing-style extraction from real Sent
  mail: fixed patterns / contextual variance / negative constraints (hard
  0-of-last-50-relevant gate + a minimum-sample requirement) / soft
  observations (below the hard gate, still rendered as `[LIKELY AVOID]`).
  Starts `approved:false`; only an explicit user approval activates it.
- `eliana_email_risk.py` — tier combination (`max(topic, contact_policy,
  negative_constraint_forced)`). Tier 0 is built but **dormant**:
  shadow-classified/logged only; the applied gate is Tier 1/2 until a
  category earns N=25 consecutive unmodified approvals **and** zero
  calibration feedback across that streak.
- `eliana_email_draft.py` — ONE LLM call drafts + classifies
  (family/topic_category/topic_tier). `_finalize()` is the single choke
  point both `draft_email()` and `revise_draft()` pass through before
  anything is stored/hashed: runs `eliana_email_format.normalize_email_body/
  subject()` (below) and the deterministic negative-constraint check.
  `revise_draft()` re-runs against the *original* instruction + current
  draft + new feedback (revises, doesn't restart), versions the thread,
  clears satisfaction.
- `eliana_email_format.py` — deterministic body/subject normalization.
  Collapses an accidental mid-paragraph hard newline (an LLM wrapping
  prose to a fixed width) back into one logical line per paragraph, while
  preserving real structural breaks (blank-line paragraph boundaries, a
  short block like a sign-off, a bulleted list). Runs BEFORE storage —
  nothing downstream may alter the body again, so the same content that's
  reviewed is what gets hashed, approved, and sent.
- `eliana_email_calibration.py` — the learning core, see below.
- `eliana_email_send.py` — the send gate (guards above) + mechanics
  (`send_thread`, `record_approval`, `_content_hash`).
- `eliana_email_reply_watch.py`, `eliana_email_llm.py` — reply
  polling/classification; shared model-call helper.
- `eliana_prompts.py` EMAIL section — every system prompt (style
  extraction, draft, reply-classifier, recurring-feedback interpretation,
  task-intake, calibration-question phrasing) + `DEFAULT_EMAIL_*` provider
  aliases — one place, same convention as the rest of the file.

### Calibration architecture (`eliana_email_calibration.py`)

Append-only evidence; mutations are new rows referencing the original by
id, never in-place edits.

- **Corrective feedback** (`log_feedback`) and **positive evidence**
  (`mark_satisfactory` → `store.append_approved_evidence`) are both
  first-class inputs, reusing one evidence architecture rather than two.
  `mark_satisfactory` is version-bound; captures the exact final draft, its
  known context (relationship/trust_tier/family/risk_tier — never
  fabricated, only what `eliana_contact_policy` actually knows), and the
  feedback-event ids on its revision path. **Absence of feedback is NOT
  approval** — only an explicit `mark_satisfactory()` call ever creates a
  positive-evidence record.
- `analyze_feedback_interpretation()` combines corrective feedback AND
  approved evidence (bounded window) to detect recurrence — a global
  candidate can be reached from repeated positive evidence alone across
  different contexts. Always decomposes into a **GLOBAL** candidate
  (universal) and/or a **CONTEXTUAL** candidate (conditions-gated) — never
  one flat rule. Every run is logged whether or not it leads anywhere;
  analysis alone never promotes anything.
- **Preference promotion is explicit and separate from clarification and
  approval.** `save_preference(text, kind="global"|"contextual",
  conditions=...)` is the only write path for a persistent, drafting-
  visible rule. A `kind="contextual"` preference requires `conditions` and
  only activates (`get_active_preferences`) when those conditions match the
  *current contact's* real `eliana_contact_policy` fields (never an
  emergent per-draft signal like risk tier, unknown until drafting
  completes).
- **Clarification is a third, distinct operation** (`log_clarification`/
  `log_clarification_answer`) — asked only when a recurrence is materially
  ambiguous; never itself a promotion, just more calibration evidence.
- **Learn richly, render sparsely.** `_style_context()` — the only thing
  the drafting call sees — renders `render_style_csp()` + only currently
  *active, confirmed* preferences (`render_preferences_for_prompt()`), a
  handful of dense CSP-style lines. It never touches raw feedback/approval/
  clarification history, so accumulated calibration volume never grows
  per-draft token cost (`test_email_positive_evidence.py` §5,
  `test_email_task.py`'s TASK-mode equivalent: prompt length stays flat
  after 40–60+ accumulated records).

### CURRENT STATE (verified)

`gmail.readonly` + `gmail.send` both active on the dedicated Eliana-JARVIS
OAuth client. Real sending verified end-to-end (2026-09-11): two real
Gmail sends via the full `can_use_tool` → `record_approval` → `send_thread`
path, transmitted bodies byte-identical to the approved content hash, both
recorded as positive calibration evidence. Scheduler was inspected but
never modified.

### KNOWN LIMITATIONS

- `eliana_contact_policy.RELATIONSHIP_TYPES` has no "professor"/"mentor"
  entry — a real, observed taxonomy gap (an academic contact resolves to
  `relationship="unknown"`, which can inflate risk-tier classification).
- Tier-0 autonomy is dormant by design — no category has yet earned the
  N=25-unmodified-approvals + zero-feedback track record required to
  activate it.


---

## 32. JARVIS email subsystem — conversational TASK integration

Wires §31's pipeline into ordinary JARVIS conversation (typed or voice) —
no developer syntax, no separate demo page. Built as its own driver
(`eliana_email_task.py`) rather than routing through the generic Task-mode
Claude Agent subprocess (`eliana_task.py` → `executor.Session.send()`):
email has a precise, invariant-heavy behavioral contract (satisfaction !=
send, exact-content approval, no silent preference promotion) that belongs
in code, not in an LLM's improvised sequence of Bash calls. The real send
still goes through the exact §31 guard chain — `executor.can_use_tool` is
called directly (not via a spawned subprocess); nothing about the gate
itself is bypassed or duplicated.

### ARCHITECTURE

- **Entry**: `eliana_email_task.looks_like_email_task(text)` — deterministic
  regex requiring the literal word "email"/"e-mail" (no LLM call spent on
  domain detection). `executor.py`'s existing imperative-opener regex
  (`_TASK_RE`/`_TASK_EMBEDDED_RE`) already routes most phrasings into TASK
  mode; a narrow additional check at the `_dispatch_user_turn` intent-
  detection call site catches phrasings that regex misses (e.g. "I need to
  email X about Y" — no imperative opener, no can/could/would modal).
- **State** lives on `ElianaState.email_task_state` (`{"active", "stage",
  "to", "context_text", "thread_id"}`) — reuses the SAME `task_state`
  active-task lock as generic Task mode (status `"awaiting_clarification"`)
  so `_dispatch_user_turn`'s existing lock routing needed no changes. The
  durable state of an in-progress email (draft/version/satisfaction/
  approval) always lives in §31's stores by `thread_id`, never duplicated
  here — only "which thread this conversation is about" is remembered.
- **Routing hook**: `executor.run_task_turn()` — if an email task is active
  or the utterance looks email-shaped, delegates entirely to
  `eliana_email_task.handle_turn()` instead of `eliana_task.
  generate_task_response()`; skips the generic context-bundling/embedding
  work entirely — "learn richly, render sparsely" (§31) extends here for
  free, since drafting/revision go through the exact same compact call.
- `executor.can_use_tool()` gained an optional `preauthorized_answer` kwarg
  — lets this driver supply the human's already-given conversational
  answer ("send it") instead of blocking on a terminal `input()`. The real
  Claude-Agent-subprocess path (unaffected) still always calls `input()`.

### STATE MACHINE

```
gathering_context  -> resolve a recipient address deterministically (a
                       hard technical requirement, checked before any LLM
                       call); ask at most ONE materially-necessary follow-
                       up question (EMAIL_TASK_INTAKE_SYSTEM) before
                       drafting — "ask only if the answer would materially
                       change the email."
drafted             -> exact draft shown; natural-language feedback ->
                       real revise_draft(); an affirmative reply marks the
                       CURRENT exact draft satisfactory (if not already)
                       and moves to the confirmation stage — it never
                       sends in the same turn.
satisfied_confirm_send (PENDING_EXACT_SEND_CONFIRMATION)
                    -> the exact frozen to/subject/body is shown once more;
                       ONLY an explicit confirmation here reaches the real
                       send. A negative reply cancels the pending send
                       (back to `drafted`, draft intact, task still open) —
                       never the whole task. Any other reply is treated as
                       a genuine content change: invalidates the pending
                       approval for real (through revise_draft(), which
                       clears satisfaction) and returns to `drafted`.
```

### INVARIANT: PENDING EXPLICIT ACTION > generic intent classification

A bare "yeah"/"send"/"no"/"wait" carries no fixed meaning globally — but as
a reply to a question JARVIS just asked ("Send it?"), it has one. The stage
the conversation is in supplies that meaning; classification never falls
back to a generic feedback default while an explicit confirmation is
pending. (Root cause of a 2026-09-11 bug: the confirm-stage phrase sets
were too narrow — a bare "yeah"/"send" fell through to the feedback
default and silently re-ran `revise_draft()` instead of sending. Fixed by
broadening the affirmative/negative phrase sets consulted at each pending-
question stage; `drafted` and `satisfied_confirm_send` use different
negative vocabularies on purpose — "no"/"wait" cancels only a pending SEND,
never the whole task, and that distinction is stage-scoped, not global.)

### Calibration-question presentation

RICH INTERNAL INFERENCE → CONCISE NATURAL CONVERSATION. §31's
`analyze_feedback_interpretation()`/`render_promotion_question()` stay
exactly as designed — dense, information-complete, logged verbatim to
`clarifications.jsonl` for audit. A separate step
(`EMAIL_CALIBRATION_QUESTION_PHRASING_SYSTEM`,
`_phrase_calibration_question_naturally()`) turns that analysis into one
short, warm, first-person question before it ever reaches the
conversation — no internal field names, condition objects, or diagnostic-
style asides ("Uncertainty: …") leak into what the user reads. Only fires
right after a revision, and only when there's no other unanswered
clarification already open (never turns every revision into an interview).

### CURRENT STATE (verified)

Manually tested end-to-end through the real UI (2026-09-11): natural-
language entry, multi-turn context gathering, draft/revise/polish through
ordinary language, satisfaction and send authorization confirmed as
genuinely separate turns, exact-content confirmation shown before send,
real send executed and confirmed conversationally. Works overall — see
Known limitations for remaining polish.

### KNOWN LIMITATIONS / NEXT USEFUL WORK

- Entry detection requires the literal word "email"/"e-mail" for a BRAND
  NEW task — "reach out to Sarah about the meeting" won't currently open
  one. Once a task is active, wording no longer matters (active-task lock).
- A clarification question's ANSWER is not yet captured through this
  conversational path (`log_clarification_answer()` is only ever called
  manually/via the CLI flow today) — a real gap, not yet built.
- A few minor conversational/UX polish items surfaced during manual
  testing (not itemized here — expect follow-up refinement requests from
  real usage rather than a fixed backlog). Nothing in this category
  affects the invariants above.
