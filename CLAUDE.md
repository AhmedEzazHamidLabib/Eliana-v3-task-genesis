# Eliana-JARVIS

A persistent voice-driven assistant. Eliana (built on the Eden cognitive
architecture) is **conversational by default**; `THINKING` and `TASK` are
activities she steps into from conversation on a clear cue, not modes a
classifier must pick before she is allowed to speak. The three cognitive
pipelines live in `eliana_conversational.py` / `eliana_thinking.py` /
`eliana_task.py`. `executor.py` is the central routing and execution
layer: it applies a fast local intent check, runs the right pipeline,
streams Eliana's reply, and is the only thing that ever calls Claude Code
(the Claude Agent SDK) to perform machine actions — opening apps,
launching games, browsing to URLs, file operations, and (later)
drafting/monitoring email via MCP connectors. See "Cognitive
Architecture" below.

## Current Phase: ONE branch (`main`), voice path WORKS end-to-end on real hardware — CHECKPOINT 2B.8 landed (real event-loop blocker found + fixed, bootstrap regex root-caused + centralized, session-level greeting restored, a real Hume-switch mic race closed). A live speaker+mic acceptance run is still the deciding validation for the Hume transcript bubble, the ElevenLabs latency win, and the ElevenLabs→Hume switch. Do NOT begin CHECKPOINT 3.

A Hume EVI voice interface exists (see "Hume Voice Integration"). Typed
input (`python executor.py`) is fully working. The original prototype goal
— Claude Code reliably executing real actions from a plain instruction —
is done and sits under a working cognitive layer with universal memory.

**As of 2026-09-04 (a live speaker+mic+Hume+ngrok run by the user, after commit
`dd8588e`), the Hume voice path works end to end** — physical speech ->
Hume `user_message` -> companion CLM -> Eliana -> streamed reply -> Hume spoken
output, all confirmed. ElevenLabs also works (complete spoken replies). See the
FIRST section under "## Current Work / Status" — "### REAL-HARDWARE VERIFICATION
after 2B.5" — for the verified results, the remaining issues (Hume `You · voice`
UI projection; ElevenLabs distorted self-echo; pre-generation "unaccounted"
latency; a `relationship.jsonl.tmp` WinError-5 persistence race; a repetition /
anti-AI conversational-behavior pass), and the CHECKPOINT 2B.6 scope. Do NOT
begin broader CHECKPOINT 3 before 2B.6 is stable.

**As of 2026-09-03 there is ONE canonical branch, `main`.** All prior feature
branches (`avatar-animation`, `voicefix`, `session-integrity`,
`integrated-eliana`, `evaluator-upgrade`) were fast-forward-merged into `main`
and deleted; the `avatar-baseline-v0` + `avatar-cp1..cp4` tags are kept for
rollback. Normal launch is `git switch main && python executor.py --ui`. Do NOT
recreate feature branches; work on `main`.

**As of 2026-09-03 the browser voice path had three checkpoints** (all on `main`,
no cognition/evaluator/avatar/prompt/memory-schema change):
1. **Transcript-stability endpointing** (`81b5763`) — browser Web-Speech
   submission is driven by *transcript stability + ~1 s silence*, NEVER by
   `SpeechRecognition.onend` / `isFinal`. Fixes "recognized speech shows as a
   pending preview and never commits".
2. **Self-echo + output ownership + restart backoff** (`05a45db`) — Eliana no
   longer hears her own TTS/EVI output as a user turn; exactly one voice-output
   provider per turn (`voiceOutputMode()`); a mic that can't start backs off
   instead of spinning. See the two 2026-09-03 "Done" entries and
   "Hume Voice Integration § Browser voice path (2026-09-03)".
   **Still needs the user's hardware + a public tunnel:** the §11 physical
   speaker+mic acceptance and the "5 consecutive Hume-spoken turns" proof.

**As of 2026-08-28** the voice path was re-architected for latency (was
~10-15 s to first audio). **As of 2026-08-30** the turn-taking /
explicit-user-override interruption policy + **acoustic echo cancellation**
(`eliana_aec.py`) landed. **As of 2026-08-31** the canonical-history /
shared-context / personalization refactor landed (added `eliana_history` +
`eliana_context`; `eliana_affect` followed 2026-09-01 → **ten core files**),
the AEC trace-crash was fixed,
deterministic THINKING-mode routing was added, and an off-by-default
provider-boundary inspection harness (`eliana_lab.py`) was built and run.
**As of 2026-09-02** the conversational generator + evaluator both run on
**openai / gpt-5.6-terra** (see "Conversational model presets"), the personhood
prompt was rebuilt (MASTER PERSONHOOD / UNDERSTAND THE MOVE / SILENT COGNITION —
see "Personhood philosophy") and shifted toward assertive expressiveness, and
the browser Hume EVI voice path (`ui/hume-voice.js`) is the primary voice
interface. **Still never done: a live speaker+mic + Hume EVI session** (needs a
public tunnel — an outward-facing action left for the user); a spoken-profanity
transcription check also needs that live run.

**On emotional state:** as of **2026-09-01** a real **structured affect layer**
exists — `eliana_affect.py`: two separate canonical 17-dimension states
(`USER_17D_STATE` / `ELIANA_17D_STATE`), human-readable traditional-emotion
projections (`USER_EMOTIONS` / `ELIANA_EMOTIONS`), and the six cognitive
sensitivities are now genuinely evaluator-adapted (bounded). All of it is
inferred/updated inside the **existing off-path evaluator** — no extra LLM call,
no pre-response barrier — persisted to `eliana_memory/affect_state.json` +
`affect_history.jsonl`, and rendered compactly into the ONE generation prompt as
continuity/evidence.

**V-Model web interface** (`eliana_ui.py` + `ui/`, `python executor.py --ui` →
`http://127.0.0.1:8770`) — a read-only serif-noir view over the ONE production
engine: live avatar, state panels, an inline (not-modal)
STATE/CONTEXT/PROMPT/EVALUATOR/RUNTIME turn inspector, WS live state + SSE token
stream, text + browser-voice sharing one session. Built 2026-09-01; refined
across two visual passes (2026-09-01 pass 2 = inline inspector + serif typography
+ voice-bug fixes; pass 3 = floating chat card + segmented controls + a
procedural silhouette avatar + a dev asset no-cache fix + honest voice-backend
endpoints). **As of 2026-09-02 the avatar is the REAL artwork** —
`ui/avatar/eliana_base.png`, a flat photoreal portrait, shown by the default
`ImagePortraitRenderer` (whole-figure breathing/sway/parallax + pose-driven warm
rim light; NO procedural facial features drawn over the photo). The procedural
silhouette (`LayeredSvgRenderer`) is now `?renderer=svg` / crash-fallback only.
**Remaining avatar work: facial rigging** — replacing the one flat image with
independently-controllable layers (or a Live2D / glTF rig) against the SAME
unchanged `AvatarController` → `pose` contract. See "V-Model Web Interface".

**As of 2026-09-02 (later that day)** a dedicated **avatar-animation phase**
began — small, safe, reversible checkpoints that improve the *life / presence*
of the existing flat portrait WITHOUT new art, a rig, or any backend/cognition/
voice change. Track A (A1–A4) is **DONE and merged to `main`** (`ui/avatar.js`
`AvatarController` + `ui/styles.css` only, whole-figure motion only); the pre-work
repo state is the permanent tag **`avatar-baseline-v0`**, each stage tagged
`avatar-cp1..cp4`. Track B (real facial animation) is deferred and starts with an
art/rig-format decision, not code. `ImagePortraitRenderer` is preserved as the
default + crash fallback and must never be deleted. Do NOT continue avatar work
(A5 / Track B) until asked. See "Avatar Animation Phase" below.

## Current Work / Status

### REAL-HARDWARE VERIFICATION after 2B.5 — Hume voice works end-to-end; ElevenLabs works; next is CHECKPOINT 2B.6 (runtime/behavior polish) (2026-09-04)

> This section is the authoritative CURRENT STATE. It records a live
> speaker+mic + Hume + ngrok run done by the user AFTER commit `dd8588e`
> (2B.5). No code changed after `dd8588e` — this is a status/handoff update
> only. It supersedes "### Known open after 2B.3" (kept below for history) and
> the stale "## Session Handoff — state as of 2026-09-02" near the bottom.
> **Nothing here is a fix that has landed** — item list for CHECKPOINT 2B.6 is
> at the end.

#### What the live run PROVED — Hume is no longer fundamentally broken

On the user's real Chrome / Windows / physical microphone, the **complete
functional Hume voice path worked end to end**:

```
physical mic speech
  -> Hume EVI transcription -> user_message
  -> companion CLM (/hume/chat/completions, ngrok -> localhost:8765/8770)
  -> executor.process_user_turn (Eliana cognition, ONE shared Session+State)
  -> streamed Terra response
  -> Hume TTS -> audio_output
  -> audible spoken reply
```

Real spoken/transcribed utterances that reached Eliana and got a correct
**spoken** reply included: `"Hello."`, `"А кто вы кто?"` (Russian, mixed),
`"Do you want to be my friend?"`.

**Record as VERIFIED on real hardware (status change from "not yet verified"):**
- Hume mic input works.
- Hume EVI transcription works.
- Hume `user_message` works (the previously-uncertain boundary from 2B.3/2B.4
  "### Known open" is **crossed**).
- Hume -> companion CLM works.
- companion CLM -> Eliana cognition works.
- streamed Eliana response -> Hume works.
- Hume spoken output works.
- **ngrok / basic CLM reachability is NOT the current Hume blocker.**
- The 2B.4 readiness gate did its job: websocket-open alone is no longer
  mistaken for LISTENING; the deeper boundaries (`chat_metadata` + a real mic
  frame) are what promote the session, and they were reached on real hardware.
- The 2B.5 mic-signal audit / Case-C watchdog / 48 kHz-vs-16 kHz concern
  turned out **not** to be the blocker — real 48 kHz linear16 mono frames
  transcribed fine. (Leave the instrumentation in; it is cheap and correct.
  Do NOT "fix" the sample rate — it works.)

**DO NOT REGRESS the now-working Hume mic/EVI/CLM/audio architecture without
concrete evidence of a NEW failure.** The direction in "### Known open after
2B.3" ("restore the 05a45db lifecycle, bias toward un-layering") is now
**historical** — the layered 2B.1–2B.5 path is what works on hardware. Do not
rip it out.

#### Remaining Hume issues (for 2B.6)

1. **`You · voice` transcript projection.** The user's Hume-transcribed speech
   is NOT rendered as a visible `You · voice` message in the web conversation,
   even though the semantic turn reaches Eliana and she replies by voice. This
   is now a **UI / view projection** problem, NOT input/transcription/CLM.
   `ui/hume-voice.js` `HUME_HANDLERS.onUser` currently only sets a
   `#partial-transcript` hint (`voicePending`) and relies on the canonical WS
   `state` push to render the user bubble; on the Hume path that canonical
   user turn either is not being pushed/rendered, or the hint is being cleared
   without a bubble replacing it. **Fix must NOT create a duplicate canonical
   turn** — canonical history stays the single source of truth; this is a
   render-the-existing-turn fix (see "V-Model Web Interface § Hume voice
   transcript ownership").
2. **Latency / "clunkiness".** Hume is functional but still feels somewhat
   latent/clunky. 2B.6 should MEASURE this (there is no Hume-audio wall-clock
   trace yet — `eliana_trace` has `request_received -> first_hume_audio` but it
   needs a live capture) rather than restructure the working transport.

#### ElevenLabs — functionally working; two real remaining issues

**Verified live (this session, browser automation + the user's run):** browser
speech input -> Eliana -> streamed generation -> chunked ElevenLabs TTS ->
**complete** spoken reply. The 2B.2 incomplete-reply / chunk-queue failures are
fixed. The 2B.4 cached/pooled `httpx` client materially cut TTS transport
latency: **~922 ms cold first-byte -> ~218–230 ms warm** (confirmed live).
Prewarm on provider-select + keep-alive pooling are implemented. **TTS HTTP
connection setup is no longer the primary latency problem.**

**Remaining ElevenLabs issues (for 2B.6):**
1. **First-audio latency is still highly variable** — see the latency section
   below. The variance is upstream (Terra TTFT + the pre-generation query
   embedding), not the TTS transport.
2. **REAL distorted self-echo / barge-in failure.** Live example: Eliana
   actually spoke approximately `"you poke at continuity"`; the browser
   `SpeechRecognition` later produced `"one in poker continuity"` and that
   **distorted fragment of her own output was accepted as a USER utterance**
   and entered the conversation. The 05a45db / 2B.2 self-echo guards
   (`ElianaVoiceText.stripSelfEcho`, `isEchoOf`) are token-overlap based and
   did not catch a heavily ASR-mangled version. **This is an ElevenLabs /
   browser-STT problem ONLY** — the Hume path uses Hume's server-side STT, does
   NOT use browser `SpeechRecognition`, and must NOT inherit this fix. The 2B.6
   fix should conservatively reject **fuzzy/distorted** matches to Eliana's
   recent speech **only inside the active/recent playback echo-danger window**
   (she is speaking, or within the ~1.6 s tail), while preserving a genuine
   user barge-in (materially different words).

#### Live latency measurements (real hardware, keep for 2B.6 attribution)

Two BAD ElevenLabs turns from the user's run (`eliana_trace.render()` +
`window.__voiceTiming()`), approximate:

```
Turn A (bad):                          Turn B (bad):
  context build        1781 ms           query embedding        328 ms
  query embedding       859 ms           prompt assembly       2687 ms
  prompt assembly       922 ms           PRE-GENERATION        5125 ms
  PRE-GENERATION TOTAL 9562 ms           PRE-GEN unaccounted   1235 ms
  PRE-GEN unaccounted  6859 ms           Terra TTFT            6031 ms
  Terra TTFT           6016 ms           total first audio    ~17 s
  total first audio   ~28 s
```

Compare the GOOD browser-automation turns measured earlier the same day
(2B.5 section): best 3.9 s, typical 5.3–5.6 s, warm TTS first-byte ~230 ms.

**Conclusion for 2B.6: do NOT assume ElevenLabs TTS is the main latency
problem.** The next pass MUST attribute the PRE-GENERATION **"unaccounted"**
time (6859 ms / 1235 ms above — currently rendered as "lock wait / scheduling"
but not broken down) and separate:
- local scheduling / `state.turn_lock` / worker-thread / off-path-task
  contention, from
- actual provider Terra TTFT (the ~6 s here is Terra's own, API-variable).

**Preserve the realtime cognition invariant** (already enforced, keep it):
local deterministic intent/escalation -> ONE deduplicated query embedding ->
ONE streamed conversational generation -> deltas immediately to transport;
evaluator / persistence / affect OFF-PATH.

#### Persistence / concurrency issue (for 2B.6 — investigate, do NOT assume a root cause)

The user's run produced a Windows persistence warning, approximately:

```
[WinError 5] Access is denied: 'eliana_memory\relationship.jsonl.tmp'
  -> 'eliana_memory\relationship.jsonl'
```

Record as an **unresolved** concurrency/persistence issue. Areas to AUDIT
(not a diagnosis): shared `.tmp` path names, concurrent `os.replace()`,
`eliana_memory._WRITE_LOCK` scope, overlapping off-path evaluator/finalizer
persistence for consecutive turns, Windows rename-over-open-file semantics,
`asyncio.to_thread` pool contention. The required invariant is unchanged:
**atomic safe persistence WITHOUT making the next conversational turn wait on
the prior turn's evaluator.**

#### Conversational-behavior regression exposed by the live run (for 2B.6)

The voice test surfaced an assistant-like cognition/personhood regression:

> User: "Do you want to be my friend?" -> Eliana answered warmly.
> User (repeats): "Do you want to be my friend?" -> Eliana **substantially
> repeated the same warm relational answer**, instead of treating *the fact
> that the utterance repeated* as new evidence.

The 2B.6 conversational correction should enforce:

`REPEATED INPUT -> the repetition itself is new evidence -> updated
interpretation -> updated response` — NOT `REPEATED INPUT -> paraphrase of the
previous answer`.

Natural trajectory (ILLUSTRATIVE, not hardcoded target strings): first
`"Yeah, I do."`; repeat `"You literally just asked me that."`; again `"Yes.
Answer hasn't changed."`.

Deeper design rule: **Eliana should EMBODY continuity, not narrate it.** Avoid
`"We've already established rapport…"`, `"I'm still here…"`, `"Apparently we're
testing continuity…"`, `"I'm glad you asked…"` when a normal persistent person
would just answer from the remembered state. (This aligns with, and sharpens,
"Personhood philosophy" and the 2026-09-02 evaluator "STALE MOTIF" rule.)

#### DESIGN DECISION for 2B.6 — the evaluator must get substantially harsher about generic AI-assistant behavior

**AI-likeness is a MAJOR failure of AGI / autonomous-personhood, not a minor
style issue.** Principles to encode in `eliana_evaluator.EVALUATOR_PROMPT`
(responsibility 7 constitution) and mirror in scoring semantics:

- Coherence is not personhood. Politeness is not personhood. Generic
  validation is not empathy. Mentioning memory is not continuity. Mentioning
  autonomy is not autonomy. Quirkiness is not autonomy.
- The target is **fresh, situation-specific autonomous judgment from the same
  persistent mind.**
- Heavily penalize: generic validation; automatic reassurance;
  customer-service cadence; therapy cadence outside a fitting context;
  restating the user's message; narrating continuity instead of embodying it;
  over-complete responses to trivial social turns; automatic rapport
  preservation; automatic softening; repetitive rhetorical structures;
  paraphrasing the previous answer after a repeated input; explaining her
  social intelligence instead of exhibiting it; talking about
  personality/personhood instead of behaving from it.
- For obvious generic-assistant behavior, `agi` / personhood scores should be
  able to fall to **~0.2–0.5 even when the reply is coherent, relevant,
  polite, and factually correct.** A repeated utterance answered
  substantially as if new = a **severe** penalty; repeated occurrence can
  justify `agi` **below ~0.30**.
- **Do NOT overcorrect** into rewarding rudeness / disagreement / sarcasm /
  swearing / aggression / artificial brevity / constant sass — those are
  themselves *performed* personality. The goal is NOT "make Eliana edgy"; it
  is natural independent judgment from the same persistent mind.
- **Preserve the honesty constraint:** ordinary response behavior should be
  strongly person-like and avoid assistant habits, but this must NEVER require
  Eliana to falsely claim biological humanity when directly asked what she is.

This is an evaluator (off-path) + generation-prompt change. JSON schema, affect
mechanics, the six sensitivities, Thinking/Task evaluators stay unchanged.

#### CHECKPOINT 2B.6 — scope (where a fresh session resumes; do NOT start broader CHECKPOINT 3 first)

1. Hume visible `You · voice` transcript projection — UI/view only, NO
   duplicate canonical turn.
2. ElevenLabs conservative fuzzy recent-output echo rejection — temporal
   echo-danger window only, preserve genuine barge-in. Browser-STT path ONLY;
   Hume must not inherit it.
3. Attribute the PRE-GENERATION "unaccounted" latency (break down "lock wait /
   scheduling").
4. Audit/fix the `relationship.jsonl.tmp` / `[WinError 5]` persistence race.
5. Separate local generation-dispatch delay from real Terra provider TTFT in
   the trace.
6. Measure Hume "clunkiness" (add a real Hume-audio wall-clock capture) rather
   than restructuring the working Hume transport.
7. Improve repetition handling (repeat = new evidence; embody continuity).
8. Substantially strengthen anti-AI evaluator penalties (design decision
   above).
9. Add focused behavioral-regression / evaluator tests for 7 and 8.

#### DO NOT REGRESS (verified working as of this run)

working real Hume mic input · Hume transcription / `user_message` · Hume
companion CLM path · Hume spoken output · the 2B.4 truthful readiness gate ·
Hume startup + mic-flow + Case-C watchdog diagnostics · one authoritative
voice owner (`ui/voice-owner.js`) · one global `micWantedByUser` · Hume
forbids browser `SpeechRecognition` · Hume forbids ElevenLabs · ElevenLabs
browser-STT ownership · ElevenLabs complete spoken replies · ElevenLabs
chunked ordered playback · ElevenLabs pooled `httpx` client · ElevenLabs
prewarm · existing barge-in architecture · `81b5763` transcript endpointing ·
`05a45db` self-echo / output-ownership protections (where still applicable) ·
canonical history as semantic source of truth · exactly ONE canonical turn per
real utterance · greeting / bootstrap suppression (once per session) · Session
& Data semantics · Personality Profile · existing memory schema · affect
architecture · evaluator OFF-PATH · ONE deduplicated embedding · ONE streamed
conversational generation call · avatar cp4 / renderer · `main` as the only
working branch. **Do not push.**

### Done — CHECKPOINT 2B.8: real event-loop blocker found + fixed, bootstrap regex root-caused, session-level greeting restored, Hume-switch mic race closed (2026-09-05)

**`eliana_memory.py` + `eliana_ui.py` + `eliana_history.py` + `eliana_voice.py` +
`executor.py` + `ui/hume-voice.js` + `ui/app.js` + `ui/mic-session.js`. NO
personality/evaluator/repetition change; NO Hume PCM/turn-detection/CLM-
streaming change. On `main`. Real hardware DISPROVED 2B.7's automated
acceptance for the ElevenLabs→Hume switch and the Hume transcript bubble —
this checkpoint re-audits from that real evidence instead of re-trusting
synthetic tests, per the instruction to treat real hardware as authoritative.**

**1. Hume transcript UI — instrumented, not re-redesigned.** 2B.6/2B.7 already
built (and unit-verified) a VIEW-ONLY projection; the real run still showed no
bubble, so this checkpoint adds the requested proof points instead of a third
projection rewrite: `[HUME RX]` (every inbound EVI event: type/interim/
has_user_text/text/turn_tracker), `[HUME PROJECT]` (onUser →
attempt/result/reason: inserted|deduped|skipped), `[HUME PROJECT RETIRE]`
(every canonical user turn: which projection retired, by exact-text-match or
FIFO, or `no_projection_present` if none existed — the single most diagnostic
line for telling "never fired" from "fired then got replaced"). All ALWAYS
printed (no `?vdebug` needed). `test_hume_transcript_projection.js` still
green (14 checks, real EVI event shapes). **Root cause not yet provable without
the user's next live run** — but item 2 below fixes a mechanism that plausibly
explains it (a bootstrap-glued real utterance silently vanishing).

**2. Bootstrap control-string leak — ROOT CAUSE FOUND: a regex separator that
silently failed on ungapped punctuation.** Live evidence: `hume_raw="Speak your
greeting to the user. Hello. {prosody}"` extracted as the FULL string instead
of `"Hello."`. Root cause: `_BOOTSTRAP_PREFIX_RE` required a LITERAL
`\s*[.!]?\s+` between the control phrase and any glued real speech — Hume can
glue them with **no space** (`"...the user.Hello."`) or a **comma**
(`"...the user, Hello."`), and either one made the WHOLE regex fail to match,
so the ENTIRE glued string (control text + real speech) fell through as
ordinary text — the live "canonical user turn = the full glued string" bug.
Separately, an earlier attempted fix's `\b` end-anchor also silently failed
whenever a phrase ended in punctuation (`"[session started]"` — neither side of
a boundary right after `]` is a word character), caught by
`test_canonical_history.py` during this same pass. **Fixed and CENTRALIZED**
(previously three independent copies — `eliana_voice.py`, `ui/hume-voice.js`,
`eliana_history.py` — each with its own regex): `eliana_history.strip_bootstrap`
/`_BOOTSTRAP_PREFIX_RE` is now the ONE source of truth, separator
`[\s.,;:!?-]*` (any mix, zero or more) with a lookahead-or-end-of-string phrase
boundary (not `\b`); `eliana_voice._strip_bootstrap = eliana_history.
strip_bootstrap` (a direct alias, not a second implementation);
`ui/hume-voice.js` mirrors the identical pattern (a browser file can't import
the Python module). `test_bootstrap_greeting.py` Part 1 — 16 separator/
punctuation/case variants + the negative case (never strips real text merely
containing "greeting"/"user") — all pass, including a live node cross-check
that the JS mirror agrees.

**3. Exactly-once new-session greeting — RESTORED as a session-semantic
decision, not a remainder-emptiness accident.** Root cause of "Hume no longer
greets": `_extract_user_turn`'s 3rd return value used to mean "is_bootstrap
AND the remainder is empty" — so the moment ANY real speech was glued onto the
bootstrap trigger (a real, apparently common EVI shape), `is_bootstrap` came
back `False` and the ENTIRE once-per-session greeting-trigger block in
`chat_completions` was skipped for that request — if it was the session's
first Hume call, the greeting simply never fired. Fixed: `_extract_user_turn`'s
3rd value now means "the newest message OPENED WITH the trigger phrase"
(`cand_is_bootstrap`), independent of whether real speech follows.
`chat_completions` now decides purely from **session state**
(`state.greeting_emitted`): not yet greeted → fire the ONE opening greeting
(any glued speech is logged and dropped from *that* request — Hume resends the
growing transcript on its next call if the user keeps talking, so nothing is
silently lost as a rule, only in the rare single-word-then-silence edge case);
already greeted + nothing attached → suppress exactly as before; already
greeted + real speech attached (a reconnect landing mid-utterance) → **never
re-greet**, process the remainder as an ordinary turn (demote `is_bootstrap` to
`False` for that request). `test_bootstrap_greeting.py` Part 2 (real CLM
server, mocked `stream_model`) proves the full matrix: fresh session with a
GLUED bootstrap trigger → exactly one greeting, zero leaked user turns;
reconnect (bare) → zero new greetings; reconnect mid-utterance (glued) → the
real remainder reaches dispatch AND commits, no re-greet; End Session & Start
New → exactly one new greeting, immediate repeat after it → no double-greet.
`test_voicefix.py`'s existing bootstrap-contract assertion updated to the new
(documented) return-value contract; its full CLM-server greeting-storm
scenarios still pass unchanged.

**4. ElevenLabs event-loop starvation — ROOT CAUSE FOUND: NOT threadpool
queueing (2B.7's fix was real but insufficient) — the shared asyncio event
loop itself was blocked by SYNCHRONOUS full-JSON-parse disk reads.** Live
evidence was unambiguous: worker CPU ~0 ms, but "worker_end → loop resume" and
raw event-loop lag of 1–5 SECONDS on ElevenLabs turns. Audited every candidate
in the task's checklist; found it: every atomic-memory / user-model /
relationship / self-model / pending-thread row stores a full retrieval
**embedding vector** (~1500 floats, ~20–30 KB of JSON per row — confirmed
against this repo's own real stores, e.g. `relationship.jsonl` averaged ~31 KB/
row). `eliana_ui.build_ui_state()` — called **synchronously on the event loop**
(never through a worker pool) by a 0.7 s poller, twice per turn via
`_finalize_turn_view`, and on **every `POST /api/voice/state`** — used
`eliana_memory.store_counts()` (`len(_read_jsonl(path))`, a FULL json.loads of
every row including the embedding array, just to report a row COUNT) plus
`_context_counts()`/`_relationship_view()` calling the full loaders
(`load_relationship()` etc.) and THEN throwing the parsed embeddings away via
`strip_embeddings()`. The ElevenLabs browser player fires `/api/voice/state`
far more often than Hume (every mic/phase transition via `mic-session.js`'s
`onChange`), which is exactly why Hume was clean and ElevenLabs was not.
Measured on this repo's real (bloated) stores: `store_counts()` **119 ms**;
on a synthetic 80-row store built to match the real shape, the full
`load_relationship()` **12 ms** vs the fix **2–3 ms** — and the real effect is
multiplicative: several such calls stacking inside one turn's window is
exactly a multi-second stall with "0 ms worker CPU" (the worker was never the
problem; the *loop* was busy with unrelated synchronous parsing when it should
have resumed the awaiting coroutine).
**Fix, in order of leverage:**
  - `eliana_memory._count_jsonl_lines()` — a plain line count, ZERO json.loads
    — replaces `len(_read_jsonl(path))` inside `store_counts()`. 119 ms → 18 ms
    measured on the real repo data immediately from this change alone.
  - `eliana_memory._read_jsonl_light()` / `_EMBEDDING_FIELD_RE` — strips the
    `"embedding": [...]` field OUT OF THE RAW TEXT with one cheap regex
    substitution (any key position, never leaves a dangling comma) **before**
    `json.loads()`, instead of parsing the array and immediately discarding it.
    New `load_memories_light()` / `load_user_model_light()` /
    `load_relationship_light()` / `load_self_model_light()` /
    `load_pending_threads_light()` — UI display/counting ONLY, never used where
    retrieval similarity is needed (the original full loaders are untouched
    and still used everywhere retrieval actually happens).
  - `eliana_ui._context_counts()` / `_relationship_view()` now use the `_light`
    loaders (was: full parse + `strip_embeddings()` afterward — paying the
    parse cost and throwing it away).
  - `eliana_memory.store_counts()` gains a 0.5 s TTL cache (`_STORE_COUNTS_CACHE`,
    invalidated immediately by `wipe()`) — store rows change at turn
    granularity, not on every `/api/voice/state` POST.
  Net measured effect (synthetic 80-row embedding-bearing store, this
  machine): `store_counts()` first call ~18–21 ms, cache-hit ~0.005 ms;
  `load_relationship_light()` ~2–3 ms vs the old ~12 ms full parse.
**Event-loop block profiler (the requested diagnostic tool, also how this was
confirmed rather than assumed):** `executor._loop_lag_monitor` (2B.7, a 40 ms
heartbeat) is joined by a new **watchdog thread**
(`executor._loop_block_watchdog`) that samples the loop thread's LIVE Python
stack via `sys._current_frames()` — needs no cooperation from the stalled
code — the moment the heartbeat goes stale past `ELIANA_LOOP_BLOCK_MS`
(default 250 ms, env-overridable), and prints `[LOOP BLOCK] lag_ms=… crit_pool=…
offpath_pool=… tts_active=… threads=…` plus the exact blocking stack frame.
Reports once per stall episode, not once per 100 ms poll. `test_loop_watchdog.py`
proves it fires on a deliberately inserted `time.sleep(0.6)` (reporting at the
~250 ms threshold, stack frame captured, zero false positives under 10×50 ms
of normal async operation) and proves the actual store-parsing fix
independently. **Logging-as-blocker hypothesis (TASK 6) — tested, not
assumed: NOT a material contributor.** 100 `print(..., flush=True)` calls
measured at 0.5 ms total (0.005 ms/call) when piped/redirected; this sandbox
cannot fully reproduce a live interactive Windows console specifically (the
one scenario the task flagged as potentially slow), so this is reported
honestly as "tested to the extent possible here, found negligible" rather than
proven for every terminal — no checkpoint diagnostics were removed or gated on
this unconfirmed hypothesis.

**5. TTS local-vs-external attribution added (TASK 7).** `eliana_ui.
api_voice_tts` now logs `loop_lag_at_entry` at request-handler entry and a
`local dispatch delay before HTTP call` line if the gap between handler entry
and the actual `synthesize_stream()` call exceeds 20 ms — directly answers
"is this local scheduling or ElevenLabs itself" per-request, without
redesigning the TTS transport again. Live-verified on a real 3-chunk
ElevenLabs turn (post-fix): `loop_lag_at_entry=0ms` throughout, 3 concurrent
`[TTS req#N]` requests (bounded to `MAX_INFLIGHT=3`, unchanged from 2B.7),
headers back in ~1.1 s, complete ~1.2 s — no `[LOOP BLOCK]` fired during the
whole turn. Per the task's own rule, TTS latency is NOT redesigned again this
pass; a real slow/external number would now show as `loop_lag_at_entry≈0` with
a large `[TTS req#N] first byte @ …ms` gap, cleanly attributable to
ElevenLabs/network.

**6. ElevenLabs → Hume switch — a REAL second race found and closed (TASK 8/9).**
Production-visible stage tracing added first, per the task's instruction not
to add another retry layer blind: `HumeVoice._mark()`/`_fail()` now ALWAYS
print `[HUME RESTART] <stage> @Nms` / `[HUME RESTART] FAILED at stage=… reason=…`
(previously gated behind `?vdebug` — a live production run had **zero**
stage visibility into where Hume actually failed); `ui/app.js` logs `[HUME
RESTART] 03 browser SR onend observed` when the outgoing browser
SpeechRecognition actually releases (proving whether it lags behind our own
stop call — the task's stage 03). **Auditing the "late callback mutates
state" hypothesis (per the task's own conditional — only add epoch-guarding if
the audit shows a real gap) found ElevenLabs' own callbacks were ALREADY
generation-scoped** (`elevenPlayer.cancel()` resets `curGen`; every `synth()`
continuation checks `gen !== curGen`) and the outgoing SpeechRecognition's
handlers are already nulled before `abort()` (a late browser `onend` can't
invoke a dead handler) — **but found a REAL, different race**: `mic-session.js`
`suspendHardware()` (2B.7, added to release the outgoing engine's hardware
without clearing the user's mic *intent*) left `S.micWanted` **true**, and
`recognitionEnded()`'s existing "mic off → don't restart" guard only checked
`micWanted` — so a LATE `onend` (Chrome's SpeechRecognition can fire
`onend` a real, observable amount of time after `abort()`) landing on the
mic-session with intent still true called `maybeStart()`, which creates a
**brand-new SpeechRecognition and requests the microphone again** — directly
competing with Hume's own `getUserMedia()` call for the same device, at
exactly the moment of a switch. This is a concrete, previously-invisible
mechanism matching several of the task's own hypotheses ("Chrome
SpeechRecognition has not actually released the mic", "delayed SR onend
occurs AFTER Hume starts and mutates something"). **Fix:** new `S.suspended`
flag — set by `suspendHardware()`, required (alongside `micWanted`) by the
ONE `canRun()` gate every `maybeStart()` call site already funnels through, so
no caller needed individual patching; cleared by `enableMic()` (the next
engine's own start path) so a switch BACK always re-arms correctly.
`test_provider_lifecycle.js` §4/§5 (new): a late `onend` after
`suspendHardware()` no longer restarts recognition (0 calls, was 1); a full
`hume → elevenlabs → hume` sequence using the ACTUAL production callback
order (mirroring exactly what `ui/app.js setVoiceProvider` does — stop the
outgoing engine explicitly, then let `voiceIntent.onProviderChange` start the
incoming one) with a DELAYED SpeechRecognition `onend` landing after Hume has
already been asked to restart — zero spurious SR restarts, `micWantedByUser`
stays `true` throughout. **This closes a real, previously-undetected
mechanism; whether it was THE cause of every live ElevenLabs→Hume failure is
still unproven without the user's next hardware run** (see Live Acceptance).

**7. ngrok latency — diagnostic guidance only, no code change (TASK 10).** A
zero-cognition `GET /health` already exists on the mounted/companion CLM app
(`eliana_voice.py`, pre-existing) — exactly the "tiny endpoint through the
tunnel with no cognition" the task asks for. Documented: do not read ngrok's
p50/p90 *request duration* as pure tunnel RTT — a CLM request stays open for
the full streamed generation, so its duration is dominated by cognition/Terra
TTFT by design; a clean tunnel-RTT sample means curling `/health` through the
public URL directly, several times, separately from any real conversational
turn.

**8. Hume's own latency — untouched, confirmed not worsened.** No change to
Hume PCM, EVI turn detection, audio chunking, or CLM streaming this
checkpoint. The `_CRIT_EXECUTOR` (2B.7) and the event-loop fix (item 4) apply
identically to Hume's own CLM turns (same `_run_conversational` code path) —
a live re-measurement is worthwhile but not required to land this checkpoint.

**Tests.** New: `test_bootstrap_greeting.py` (Part 1 — 16 centralized
`strip_bootstrap` cases + a live JS cross-check; Part 2 — real CLM server,
the full greeting-semantics matrix, 20+ checks), `test_loop_watchdog.py`
(watchdog fires on a real deliberate block + zero false positives; the actual
store-parsing fix measured directly). Extended: `test_provider_lifecycle.js`
§4 (late-onend-after-suspend) + §5 (full switch sequence with a delayed
onend, production callback order). Fixed by this pass:
`test_canonical_history.py` (a `\b`-anchor regression this same pass
introduced and then caught before commit), `test_voice_providers.py`'s
`_fake_synth` signature (the 2B.7 `tag=` kwarg). All ALL PASS, plus full
regression green: every 2B.6/2B.7 JS suite, `test_voicefix` (js+py),
`test_turn_taking`, `test_thinking_escalation`, `test_session_integrity`,
`test_voice_ownership_server`, `test_voice_barge_history`, `test_tts_retry`,
`test_voice_providers`, `test_repetition_antiai`, `test_executor_isolation`,
`test_pregen_trace`, `test_affect`, `test_ui` (58) — no regressions. Browser
automation: the transcript-projection + bootstrap fixes re-verified live in
the browser; a real 3-chunk ElevenLabs turn showed `event-loop lag=0ms`,
`ctx/pa pool wait=0ms`, `pre_generation_total=109ms`, timing `reconcile.ok:
true`, zero `[LOOP BLOCK]` reports, zero console errors, bounded TTS
concurrency confirmed (`ttsInFlight`/`maxInflight` telemetry).

**Remaining — genuinely needs the user's live hardware (see Live Acceptance
below); nothing here should be re-guessed from automation alone again:**
whether the Hume transcript bubble now actually appears for real spoken
turns (the new `[HUME RX]`/`[HUME PROJECT]`/`[HUME PROJECT RETIRE]` lines will
show EXACTLY which of A–F from the task is happening on the next run, if it
still doesn't); whether the event-loop fix collapses the real multi-turn
ElevenLabs latency to the degree measured here; whether ElevenLabs TTS itself
is now healthy once the loop is (`[TTS req#N] first byte @ …ms` with
`loop_lag_at_entry=0` on a real run is the deciding evidence — do not
redesign TTS again if it is now fast); and — most importantly — whether the
`suspended`-flag fix actually resolves the real ElevenLabs→Hume failure, since
a genuine `getUserMedia` device-busy condition can also have OS/driver-level
causes this fix cannot touch.

**DO NOT REGRESS:** everything in 2B.6/2B.7 DO NOT REGRESS, plus: the fixed
bootstrap-stripping separator/boundary regex (centralized in
`eliana_history.strip_bootstrap` — never re-fork a second copy) · session-level
(not connection-level) greeting semantics · `store_counts()`/`_context_counts()`/
`_relationship_view()` using the `_light` loaders (never revert to the full
loaders on this hot path) · the `_STORE_COUNTS_CACHE` TTL + wipe-invalidation ·
the loop-block watchdog · `mic-session.js`'s `suspended` flag (every
`maybeStart()` call site relies on the single `canRun()` gate — do not add a
call site that bypasses it) · `[HUME RX]`/`[HUME PROJECT]`/`[HUME PROJECT
RETIRE]`/`[HUME RESTART]`/`[LOOP BLOCK]` diagnostics (now always-on, not
`?vdebug`-gated). **Do not push.**

### Done — CHECKPOINT 2B.7: real-live-run fixes — Hume transcript boundary, bounded ElevenLabs TTS concurrency + retry, dedicated critical-path pool, provider-switch mic/restart bug, corrected timing semantics (2026-09-04)

**`ui/hume-voice.js` + `ui/app.js` + `ui/eleven-player.js` + `ui/mic-session.js` +
`eliana_tts.py` + `eliana_ui.py` + `eliana_trace.py` + `executor.py`. NO change
to conversational personality / evaluator / repetition detector / memory /
affect semantics / canonical history / Session & Data / Personality Profile /
avatar / the query-embedding or one-streamed-generation architecture. On
`main`. Driven by a REAL live speaker+mic acceptance run after 2B.6, which
proved initial Hume startup now works very well (context build ~1.5s, provider
connect ~1.3s, request→first-SSE ~4s) and found three concrete remaining bugs.**

**1. Hume `You · voice` transcript — root cause + real fix.** 2B.6 wired
`HUME_HANDLERS.onUser` to fire on a non-interim `user_message`, verified only
via `window.__humeHandlers` direct invocation. The live run never showed a
bubble. Root cause candidates were narrowed by tracing the real EVI event flow
rather than re-guessing at the projection helper: `_onEviMessage`'s
`user_message` branch called `onUser` ONLY on `interim:false`; some EVI
turns/configs can legitimately never send a non-interim `user_message`, so
`onUser` never fired at all. Fix (`ui/hume-voice.js`): a per-turn
`_turnUserContent`/`_turnUserEmitted` tracker now records the LATEST
`user_message` (interim or final) and `_finalizeUserTranscript(via)` emits it
to `onUser` **exactly once per turn** from whichever boundary proves the
utterance is complete first — a non-interim `user_message`, OR (fallback)
`assistant_message`, OR (belt-and-braces) the first `audio_output` chunk —
since Eliana replying unambiguously means the utterance ended. A replayed
identical `user_message` within the same turn is ignored (`_lastEmittedNorm`);
a genuinely new turn (after `assistant_end`/`user_interruption`) always fires
again. New always-on `[HUME UI TRANSCRIPT] event=... raw=... clean=...
projection_called=... note=...` marker at every relevant boundary (never logs
audio). `ui/app.js` `projectHumeUserBubble` dedup bug also fixed: it matched
`cn.startsWith(t)` against ANY existing user bubble, so a later turn sharing an
opening word with an earlier one was wrongly suppressed — replaced with exact
normalized-text dedup. `renderTranscript` retirement is now FIFO-aware
(`data-hume-seq`): the oldest un-retired Hume projection retires on the next
canonical user turn, exact-text match preferred, else FIFO (Hume turns are
strictly sequential, so FIFO is always correct) — a canonical turn whose text
drifted slightly from the browser's own transcript (ASR/prosody variance) no
longer leaves a stale duplicate bubble. **Invariant preserved: VIEW ONLY** —
`onUser`/projection never calls `/api/chat`, never creates a second canonical
turn, never re-runs cognition/evaluator/affect (the mounted CLM already did all
of that). New `test_hume_transcript_projection.js` drives `_onEviMessage` with
the real EVI event shapes (not the debug hook) — final `user_message`,
interim-only finalized by `assistant_message`, interim-only finalized by
`audio_output`, three sequential turns, a replayed final, bootstrap/prosody
text — ALL PASS.

**2. ElevenLabs local cognition latency — root cause found, NOT relabelled.**
Live logs showed `prompt assembly` up to 5781 ms and `ctx.end -> prompt
assembly` up to 1641 ms on ElevenLabs turns immediately after a provider
switch, while the identical code path on a Hume turn was ~0 ms — proving Terra
itself was fast (confirmed: `provider gen -> first token` was 15-93 ms on the
same bad turns) and the stall was 100% local. Root cause: `_make_context` and
`build_streaming_generation` still ran on `asyncio.to_thread`'s **default loop
executor** — the SAME pool Starlette/uvicorn and any other in-process
`run_in_executor(None, …)` share — so when the ElevenLabs path's own work
(now-bounded TTS fan-out, `/api/voice/state` phase POSTs, `prewarm()`) queued
anything onto that pool, the next turn's context/prompt work queued behind it.
2B.6 had already isolated *off-path* work into `_OFFPATH_EXECUTOR`; 2B.7 adds a
**second dedicated pool, `executor._CRIT_EXECUTOR`** (`ELIANA_CRIT_WORKERS`,
default 4), and routes `_make_context` / `build_streaming_generation` for
CONVERSATIONAL, TASK, THINKING and GREETING through it (`_crit_to_thread`) —
now NOTHING else in the process can ever queue behind it. Instrumentation
added the requested granularity: `context_build.worker_begin/end` and
`prompt_assembly.worker_begin/end` marks (with `thread=<pool-thread-name>`)
split **pool queue wait** from **actual worker CPU** from **loop-resume delay**;
a cheap **event-loop lag monitor** (`_loop_lag_monitor`, a 40 ms heartbeat
whose overrun is a direct readout of "the event loop itself was blocked")
reports `event_loop_lag_max_pregen`; `_pool_stats()` snapshots both pools'
queued/active/max at `ctx.dispatch`. `eliana_trace.render()` now prints `ctx
crit-pool queue wait`, `ctx worker CPU`, `ctx worker_end -> loop resume`, the
matching `pa …` rows, the worst pre-gen event-loop lag, and both pools'
snapshot — a multi-second gap now always has a named owner. Live-verified
(browser automation, real Terra + real ElevenLabs, one clean turn):
`ctx_pool_queue_wait=0ms`, `pa_pool_queue_wait=0ms`, `event_loop_lag=0ms`,
`pre_generation_total=719ms` — the isolation holds. The multi-turn contention
the user saw needs a live multi-turn capture to quantify the improvement
(the mechanism removing it is now in place and unit-tested — see TASK 2 in
`test_executor_isolation.py`: a saturated off-path pool no longer delays a
`_crit_to_thread` hop, < 250 ms observed vs. unbounded before).

**3. ElevenLabs TTS transport — unhealthy, now bounded + resilient.**
*Root cause, audited not assumed:* (a) the browser player (`ui/eleven-player.js`
`drain()`) fired a `POST /api/voice/tts` for **every** chunk the instant the
chunker emitted it — a multi-sentence reply could open 8-13 simultaneous
ElevenLabs requests, hitting the account's concurrency limit (the live
`ReadError after ~22s` and `5-9s` first-byte times). (b) `eliana_tts._client()`
disposed the outgoing client via the deprecated, sometimes-no-op
`asyncio.get_event_loop().create_task(...)` and had no `max_connections` cap or
short keepalive expiry, so a stale/half-dead pooled connection could survive
indefinitely and be silently reused. Fixes: **(client)** `httpx.Limits(
max_connections=4, max_keepalive_connections=2, keepalive_expiry=15.0)`,
HTTP/1.1 explicit (a half-dead h2 connection is harder to detect), a proper
`refresh_client()` that retires the old client onto a drain list and closes it
async-safely, `client_gen()` + per-request `[TTS req#N]` logging (created /
headers @Nms / first byte @Nms / complete @Nms, with `client_gen` and
`active` count — TASK 3's requested request-lifecycle instrumentation).
**(retry)** `eliana_ui.api_voice_tts` now makes ONE bounded recovery attempt:
if the FIRST byte fails with a genuine outbound network error (not an API
error, not a client abort, not an empty stream) it calls `refresh_client()` and
retries exactly once before returning a clean 502 — never loops, never retries
after a client disconnect, never double-delivers audio (verified: exactly one
chunk body on the successful retry). **(client concurrency)** `ui/eleven-player.js`
gains a bounded dispatch queue (`MAX_INFLIGHT` = 3, `d.maxInflightTts`): chunk 0
always dispatches immediately (first-audio priority, unchanged latency); every
later chunk queues and only the network-fetch phase counts against the limit —
the slot releases the instant the audio body is downloaded, so a slow local
decode can never starve the queue. `maybeFinish` was extended to also require
`synthQueue.length === 0 && ttsInFlight === 0` so turn-completion still can't
fire early. New `test_tts_retry.py` (real uvicorn, mocked `synthesize_stream`):
a one-shot `ReadError` → refresh + retry → HTTP 200, exactly one chunk, exactly
one `refresh_client()` call; a genuine API error → 502, NO retry; a persistent
network error → exactly 2 attempts then 502 (bounded); no secret in the error
body. `test_eleven_queue.js` re-verified green (13 cases) after decoupling the
concurrency limit from decode.

**4. ElevenLabs → Hume provider switch — root cause + fix.** Two independent
bugs, both found by tracing the exact switch sequence rather than adding
retries blind: **(a)** `ui/mic-session.js` `disableMic()` — called by
`setVoiceProvider`/`startHume` as a "stop the other engine's hardware" step —
also set `S.micWanted = false`, a SECOND, independent mic-intent store from
`ui/voice-intent.js`'s `micWantedByUser`. A switch INTO Hume therefore silently
turned the user's own mic intent off at the mic-session layer even though
`voiceIntent.wanted` (the one the rest of the app reads) stayed true — the
exact live symptom (`mic_wanted=False` in the server's `[VOICE OWNER]` log) was
a real second source of truth, not a logging artifact. Fix: new
`micSession.suspendHardware()` — stops recognition, releases the mic, **never
touches `S.micWanted`** — used everywhere a provider switch needs to stop the
outgoing engine's hardware; `disableMic()` (the real user-off action) is
unchanged. **(b)** `HumeVoice.stop()` → `_teardown()` never reset `this._closing`
back to `false`, and a start failure left `state="error"` permanently (by
design, so the UI shows the failure) but nothing ever attempted a clean
restart. Combined with `getUserMedia` racing the outgoing browser
`SpeechRecognition`'s asynchronous mic release (a real timing race — the
outgoing engine's `stop()` returns before the OS actually frees the device),
Hume's `start()` reliably hit `NotReadableError`/`AbortError` seconds after a
fast ElevenLabs→Hume switch and then stayed wedged. Fixes: `_teardown()` now
resets `_closing=false` (a torn-down session is always fully restartable); new
`HumeVoice.reset()` hard-resets `_starting`/`state`/`_epoch`/diagnostics, called
by `startHume()` before any attempt when the engine is in `state==="error"`;
`getUserMedia` retries ONCE after a 350 ms beat on
`NotReadableError`/`TrackStartError`/`AbortError` before failing; and
`setVoiceProvider` now waits ~250 ms after suspending the outgoing hardware
before starting Hume when the mic intent is on. New `[HUME SWITCH]
prev->next stage=...` marker at every stage (begin / disposed_eleven /
stopped_hume / suspended_sr_and_eleven / mic_release_wait_done /
intent_reapplied, the last carrying live `humeRunning`/`humeState`). Verified
live (browser automation — no real mic, so Hume genuinely fails at
`getusermedia` with the expected `NotAllowedError`, but the LIFECYCLE is fully
exercised): `elevenlabs→hume→elevenlabs→hume→elevenlabs→hume`, 6 switches —
`mic_wanted` stayed `true` in every `[VOICE OWNER]` log across the entire
sequence (previously would have flipped false on the first switch INTO Hume);
`[HUME SWITCH] pre-start reset from state=error` fired and cleanly recovered
every time Hume was re-entered after the (automation-only) permission failure;
0 console errors; 0 leaked resources (`ws`/`micStream`/`audioCtx` all null after
each teardown). New `test_provider_lifecycle.js`: `suspendHardware()` preserves
intent while `disableMic()` still clears it on purpose; a scripted
hume→eleven→hume→eleven→hume round trip on `voice-intent.js` keeps
`micWantedByUser` true throughout and starts the correct engine every time;
`HumeVoice` stop()→start() and a simulated wedge→`reset()` are both provably
restartable with no leaked handles across 5 repeated cycles.

**5. Timing semantics corrected (`window.__voiceTiming()`).** Root cause of the
apparently-contradictory numbers (`submit -> /api/chat response = 2792ms` next
to `/api/chat response -> first Terra delta = 18579ms` while the server
independently measured `req_recv -> first_delta = 18594ms`, i.e. almost the
WHOLE server time was hiding inside the client's second segment): the label
`"/api/chat response"` was fetch()-resolution, i.e. **response HEADERS**, not
the first SSE token — so `chat_response -> first_delta` was correctly measuring
nearly the server's entire pre-gen+TTFT window, just under a misleading name.
Renamed to what each mark actually is:
`utterance_finalized → api_fetch_started → api_response_headers →
first_sse_delta → chunk0_emitted → tts_fetch_started → tts_headers →
tts_body_complete → decode_complete → chunk0_scheduled → playback_started`.
Server-side, `req_recv` is now captured at the TOP of `api_chat` (before
`await request.json()`), the SSE `done` payload adds `req_recv_to_stream_start`
+ the new `ctx_pool_queue_wait` / `pa_pool_queue_wait` /
`event_loop_lag_max_pregen` fields, and the `[UI TIMING]` server log line
prints all of them. `vtBreakdown()` now returns `{abs, intervals, server,
reconcile}` — `abs` = every mark's ms-since-utterance_finalized, `intervals` =
adjacent deltas, and a `reconcile` block that checks client
`api_response_headers → first_sse_delta` against server `req_recv → first
SSE delta` and flags `ok:false` if they diverge by > 800 ms. Live-verified: one
real ElevenLabs turn reconciled to `client=2446ms` vs `server=2469ms`
(`ok:true`), `req_recv → stream handler start = 0ms` (no server-side staging
wait was ever the issue). Instrumentation only — no change to when the first
token is actually sent.

**Optional Hume latency polish — no change made.** The live warm-Hume numbers
in this checkpoint's brief (context build ~1.5s, connect ~1.3s, ~4s to first
SSE) show no reproducible, safely-removable LOCAL gap distinct from the
already-attributed context-build/provider-connect windows; the dominant cost is
upstream (embedding + Terra TTFT), which TASK 3's own rule says to leave alone.
The dedicated `_CRIT_EXECUTOR` (TASK 2) benefits Hume turns identically (same
code path) without any Hume-specific change. **Explicitly: no Hume PCM/turn-
taking/CLM-streaming change was made.**

**Tests.** New: `test_hume_transcript_projection.js` (14 checks — real EVI
event shapes), `test_provider_lifecycle.js` (mic-intent + HumeVoice
restart/reset, 15 checks), `test_tts_retry.py` (bounded retry + no-dup-audio +
bounded-not-infinite, real uvicorn), `test_executor_isolation.py` (pool
identity + saturation-doesn't-stall + source-grep that every off-path call site
uses `_offpath_to_thread` and the conv critical path uses `_crit_to_thread`).
Extended: `test_pregen_trace.py` (pool-queue-wait + worker-CPU + loop-resume
split), `test_eleven_queue.js` (still green after decoupling the concurrency
limit from decode — network-only gating). All ALL PASS, plus full regression
green: `test_selfecho` (+ 2B.6 §N), `test_voicefix` (js+py), `test_voice_owner`,
`test_tts_chunker`, `test_hume_startup`, `test_mic_intent`, `test_voice_status`,
`test_voice_listen_during_tts`, `test_deterministic`, `test_clm_parse`,
`test_canonical_history`, `test_consolidation`, `test_affect`,
`test_repetition_antiai` (real-evaluator scores unchanged from 2B.6),
`test_evaluator_model`, `test_aec_trace_crash`, `test_thinking_escalation`,
`test_turn_taking`, `test_session_integrity`, `test_voice_ownership_server`,
`test_voice_barge_history`, `test_voice_providers`, `test_ui` (58) — no
regressions. Browser automation (no mic): Hume projection + FIFO retirement +
dedup, a real ElevenLabs turn's timing fully reconciled, a 6-switch
ElevenLabs↔Hume cycle with mic intent preserved throughout and clean
error-recovery, 0 console errors.

**Remaining — needs the user's live hardware (see Live Acceptance below):**
whether the Hume transcript now visibly appears for 3 consecutive real spoken
turns; whether the multi-turn ElevenLabs local-latency improvement is
quantitatively confirmed; a real ElevenLabs→Hume switch with actual mic
permission (automation can only prove the lifecycle, not a successful
`getUserMedia`); 3 consecutive clean ElevenLabs turns with the new bounded TTS
concurrency + retry under real network conditions.

**DO NOT REGRESS:** everything listed in 2B.6 DO NOT REGRESS, plus: the
initial Hume startup path verified fast+smooth on real hardware this round
(untouched architecturally) · `_OFFPATH_EXECUTOR` (2B.6) · the new
`_CRIT_EXECUTOR` · bounded ElevenLabs TTS concurrency + the one-shot retry ·
`suspendHardware()` vs `disableMic()` distinction (provider switches must
NEVER call `disableMic()`) · `HumeVoice.reset()` restart path · the
`[HUME SWITCH]` / `[HUME UI TRANSCRIPT]` / `[TTS req#N]` diagnostics. **Do not
push.**

### Done — CHECKPOINT 2B.6: Hume visible transcript projection · ElevenLabs fuzzy self-echo · PRE-GEN latency attributed + off-path thread isolation · relationship.jsonl WinError-5 fix · sharp repetition handling · harsh anti-AI evaluator (2026-09-04)

**`ui/app.js` + `ui/hume-voice.js` + `eliana_memory.py` + `eliana_history.py` +
`eliana_conversational.py` + `eliana_evaluator.py` + `eliana_trace.py` +
`executor.py`. NO change to the CLM / websocket / PCM / ngrok / voice-owner
architecture (all VERIFIED working on real hardware — do not reopen), the JSON
evaluator schema, affect mechanics, the ONE-deduped-embedding /
ONE-streamed-generation / evaluator-OFF-PATH invariants, routing, Hume/ElevenLabs
transport, or the avatar. On `main`. NO new LLM call.**

**1. HUME `You · voice` transcript now appears in the UI (TASK 1 — VIEW ONLY).**
*Root cause:* `ui/app.js` `HUME_HANDLERS.onUser` only set a `#partial-transcript`
hint and relied on the canonical WS `state` push to render the user bubble; on
the Hume path that canonical user bubble was not landing in the visible
transcript, so the utterance reached cognition + canonical history but the user
saw nothing. *Fix:* `onUser` now calls `projectHumeUserBubble(text)` — a
VIEW-ONLY optimistic `.msg.user` node (`data-optimistic="1"`,
`data-hume-proj="1"`, source `voice`). It **never** calls `/api/chat`, runs
cognition, or creates a second canonical turn (the mounted CLM
`/hume/chat/completions` already made the one canonical turn). `renderTranscript`
retires the projection when the matching canonical `You · voice` turn renders
(text-matched so an earlier canonical turn loading in can't wrongly clear the
current one); if that canonical turn never renders, the projection stays so the
user still sees what was heard. Dedup against **replayed** `user_message`
(reconnect / partial→final / full-history replay): a same-text guard (20 s) +
a DOM scan that skips projection when any existing user bubble (projection OR
canonical) already carries the utterance. Bootstrap / prosody-tail text is
re-stripped in `onUser` (`ElianaVoiceText.cleanTranscript`) as defense in depth.
New debug hook `window.__humeHandlers` drives this path without a mic.
*Verified (browser automation, no mic):* `onUser("Testing visible Hume
transcription.")` → exactly ONE `You · voice` bubble, `/api/chat` calls = 0;
replaying it twice + `"Speak your greeting to the user."` + a `{prosody}` tail →
still one "Testing…" bubble + one "that is wild" bubble, greeting text never
projected; near-duplicate (case/punctuation) deduped; a genuinely new utterance
projects. Proof the canonical Hume turn stays exactly once: `_conversation_view`
reads `state.history` (unchanged); the projection has a non-canonical id and is
retired, not added, when the canonical turn renders.

**2. ElevenLabs distorted self-echo / barge-in (TASK 2).** *Root cause:* live
browser STT mangles Eliana's speaker leakage past what the contiguous-run
`isEchoOf` catches — she spoke `"you poke at continuity"`, STT produced
`"one in poker continuity"` (word substitution + filler insertion), and that
distorted fragment was accepted as a USER turn. *Fix:* new
`ElianaVoiceText.isFuzzyEchoOf(text, reference)` — a **length-weighted fuzzy bag
match** (each candidate token fuzzy-equal, `_tokEq` = exact or edit-distance-1,
to some reference token; short STT filler words barely count; requires ≥ 0.62 of
the utterance "weight" to be her words AND ≥ 2 real content words; utterance
capped at 12 tokens). Wired into `ui/app.js` `mic-session.submitTurn` **only
inside the echo-danger window** — `elevenPlayer.isSpeaking()` OR
`ElianaVoiceText.echoWindowActive()` (the ~1.6 s tail after a spoken segment) —
so a deliberate repeat of her words AFTER the window is still real user speech.
Runs BEFORE the visible bubble / `/api/chat` / canonical history / evaluator /
affect. Browser-STT path ONLY; Hume's server-side STT does not inherit it.
*Regression:* `test_selfecho.js` section N reproduces the exact live phrase +
the variants (`"you poker continuity"`, `"poke continuity"`, `"you poke
continuity"`) → all rejected; `"No, stop. That's not what I meant."`,
topical-but-different, and unrelated speech → all accepted; a longer distorted
echo caught. Real barge-in (`elevenPlayer.cancel("barge-in")`) unchanged for
materially different speech.

**3. PRE-GENERATION "unaccounted" latency — ROOT CAUSE FOUND, not relabelled
(TASK 3).** *Root cause:* off-path `finalize_turn` (the evaluator LLM call
blocks ~20-35 s) + consolidation + persistence ran on the **default asyncio loop
executor** — the SAME pool the critical path's `asyncio.to_thread(_make_context
/ build_streaming_generation)` uses. After a few rapid turns the default pool
(`min(32, cpu+4)` workers) had several workers parked in blocked evaluator HTTP
calls, so the next turn's context-build `to_thread` sat in the run-queue for
seconds — invisible inside `PRE-GENERATION TOTAL`. *Fix:* a dedicated bounded
`executor._OFFPATH_EXECUTOR` (`ThreadPoolExecutor(max_workers=4)`,
`ELIANA_OFFPATH_WORKERS`); all three off-path finalizers (conv / thinking / task)
now run via `_offpath_to_thread` (a coroutine wrapping
`loop.run_in_executor(_OFFPATH_EXECUTOR, …)`), so a slow evaluator can never
occupy a critical-path worker. *Attribution:* `_run_conversational` emits
`ctx.dispatch` / `prompt_assembly.dispatch` marks around every critical-path
`to_thread` hop; the pump emits `final_llm.dispatch`. `eliana_trace.render()`
now prints `ctx threadpool queue wait`, `ctx.end -> prompt assembly`,
`prompt assembly -> generation dispatch`, and a separate **FINAL-LLM TTFT
breakdown** (see TASK 5). With the queue wait named, `PRE-GEN unaccounted`
collapses to ~0 (`test_pregen_trace.py` asserts `< 15 ms`). The realtime
cognition invariant is unchanged: local intent → ONE deduped embedding → ONE
streamed generation → deltas straight to transport; evaluator / persistence /
affect OFF-PATH.

**4. `relationship.jsonl.tmp` `[WinError 5]` persistence race (TASK 4).** *Root
cause:* (a) EVERY write to a store used the same `<name>.tmp` path, so two
consecutive off-path finalizers writing the same store could stamp on each
other's temp file; (b) on Windows `os.replace(tmp, dest)` fails with EACCES
while ANOTHER handle to `dest` is open without `FILE_SHARE_DELETE` — and reads
are deliberately unlocked (`_read_jsonl` opens `dest` plain), so an off-path
retrieval reading `relationship.jsonl` at the moment a finalizer replaced it
raced. *Fix (`eliana_memory.py`):* `_unique_tmp(path)` = `.<name>.<pid>.<uuid>.tmp`
(never collides) + `_atomic_replace(tmp, dest)` — bounded retry (8× over ~0.7 s)
over the transient `WinError 5 / 32 / EACCES` window; on final failure the unique
tmp is cleaned up. `_read_jsonl` gets a matching short retry for the symmetric
open-side sharing violation. Applied to `_write_jsonl` + `save_affect_state`;
`wipe()` now globs the unique-tmp pattern. Still fully atomic, still serialized
by `_WRITE_LOCK`, off-path work stays genuinely off-path (no next-turn barrier).
`test_canonical_history.py` still green (its persistence-failure case now shows
the unique-tmp name).

**5. Terra local-dispatch vs UPSTREAM provider TTFT (TASK 5).**
`eliana_conversational.stream_model(system, user, max_tokens, tr=None)` records
`final_llm.provider_dispatch` (just before the HTTP request is issued),
`final_llm.stream_open` (response object returned — headers in), and
`final_llm.first_token`. The pump passes its bound trace (defensively — a
3-arg test double still works). The render splits `local dispatch prep (to
stream_model)` vs `provider connect + headers (UPSTREAM)` vs `provider gen ->
first token (UPSTREAM)`. **Result on the checkpoint's own numbers: the multi-
second TTFT is UPSTREAM** (Terra's own generation latency, API-variable, ~5-6 s
in the bad turns) — local dispatch prep is ~0. Per TASK 5's rule this is
**reported, not fake-fixed**: no extra call, no buffering, the ONE streamed
generation architecture untouched. `summary()["stages_ms"]` exposes
`ttft_local_dispatch_prep` / `ttft_provider_connect` /
`ttft_provider_to_first_token` for `window.__voiceTiming()`.

**6. Hume clunkiness (TASK 6).** The trace changes above give the local
attribution for a Hume turn too (Hume CLM turns go through the identical
`_run_conversational` path); a dedicated `request_received -> first_hume_audio`
wall-clock mark already exists (`hume.audio_first`). **Still needs the user's
live capture** — the local buckets are now all named, so the next real Hume run
will show immediately whether any local gap exists or the "clunkiness" is
entirely upstream Terra TTFT + Hume TTS. The working Hume transport was NOT
restructured.

**7. Repetition changes the conversational move (TASK 7).**
`eliana_history.detect_repetition(current, prior_user_texts)` — deterministic,
no LLM: normalized-text match / high token-set overlap / near-prefix against the
last ~4 user turns, excluding a transcript-revision continuation. Returns
`{count, gap, prior}`. `eliana_conversational.build_generation_prompt` injects a
`[REPETITION — deterministic detector]` block when it fires ("do not answer it
as if new, do not paraphrase your earlier answer; the repeat is itself new
information — work out why and respond to THAT; usually the natural reply is
short"). `CONVERSATIONAL_CONTINUITY` ("UNDERSTAND THE MOVE") gains a matching
one-paragraph clause. The invariant enforced is **repeated input → updated
interpretation → updated response**, never → paraphrased same response.

**8/9. Harsh anti-AI conversational evaluation (TASKS 8 + 9) —
`eliana_evaluator.EVALUATOR_PROMPT`, off-path, JSON schema + affect mechanics
UNCHANGED, NO new evaluator call.**
- New responsibility **7.C2 ANTI-ASSISTANT SCREEN** — a CORE part of the
  `agi` / `response_quality` judgment. Screens for: did she respond to the
  actual MOVE or just the literal words; would a person who lived the prior
  turns say THIS; over-completeness where brevity was natural; EXHIBITING
  personhood vs TALKING ABOUT it. Enumerates the serious defects — narrating
  continuity instead of remembering; reflexive validation/reassurance
  ("I'm glad you asked", "that makes sense", "it's understandable", "I'm here
  for you"); assistant-analysis cadence ("what I'm hearing is", "the key thing
  is"); restating the user; explaining her own social read instead of acting on
  it; automatic warmth / automatic softening / automatic apology;
  customer-service or therapist cadence with no such context; the symmetric
  "acknowledge → explain → reassure" shape; meta-vocabulary ("our conversation",
  "our rapport", "continuity"); the same strategy two turns running.
  "Coherence is not personhood. Politeness is not personhood. Empathy phrases
  are not empathy. Mentioning memory is not continuity." A generic-assistant
  reply does NOT earn `agi >= 0.70` on coherence/kindness/correctness.
- **REPETITION AS EVIDENCE** rule: user repeats + Eliana substantially
  regenerates/paraphrases her prior answer → MAJOR failure, cap `agi` ~0.40-0.50
  (worse the closer the paraphrase); consecutive occurrences → `agi` may fall
  below 0.30; `response_quality` heavily penalised; a short pattern-aware reply
  is the CORRECT move and scores well above the paraphrase. Backed by a
  deterministic `REPEATED-UTTERANCE FLAG:` line in `_build_evaluator_input`
  (from `detect_repetition`).
- **Explicit `agi` bands** added to responsibility 7.F (0.90-1.00 exceptional
  autonomous … 0.40-0.59 strong AI-assistant signature … 0.00-0.19 severe
  template reply). A casual reply carrying several unforced assistantisms is
  "heavily taxed on `agi` even if warm, coherent and correct".
- **DO NOT OVERCORRECT** guard: the fix is fresh situation-specific judgment,
  NOT performed edginess — do not reward disagreement / rudeness / sarcasm /
  swearing / brevity as inherently human; a constant-sass persona is as much a
  performance as constant-helpfulness. "The failure is not kindness; the failure
  is AUTOMATIC kindness." The honesty constraint is preserved (never a demand to
  falsely claim biological humanity).
- `next_turn_feedback` guidance rewritten to demand SPECIFIC, named,
  actionable corrections ("you answered the repeated question as if new and
  reused the warm framing — react to the pattern next turn"), never "be more
  natural".

**10. Tests (TASK 10).** New `test_repetition_antiai.py` — Part 1 (no API):
`detect_repetition` behaviour (immediate / N-turns-back / third occurrence /
non-repeat / continuation-not-a-repeat / near-paraphrase), the `[REPETITION]`
prompt block wiring, and every new evaluator-prompt string (7.C2, the bands,
DO NOT OVERCORRECT, the honesty clause, the `REPEATED-UTTERANCE FLAG`, schema
intact). Part 2 (real `gpt-5.6-terra` evaluator): a repeated-verbatim warm
answer scores `agi 0.42 / rq 0.40`; the pattern-aware `"You literally just
asked me that."` scores `agi 0.90 / rq 0.91`; a third consecutive warm
paraphrase → `agi 0.27`; a therapy-speak stack answering "I'm tired." →
`agi 0.28` vs a plain `"Then why are you still up?"` → `agi 0.78`; a genuinely
fitting warm reply to real grief → `agi 0.72` (NOT punished for kindness).
`test_selfecho.js` +section N (TASK 2). `test_pregen_trace.py` extended with
the threadpool-queue-wait + local-vs-UPSTREAM-TTFT attribution + the
"naming the queue wait collapses PRE-GEN unaccounted" reconciliation.

**11. Response variation (TASK 11) — deferred to a live pass.** No randomness
theatre was added; the evaluator's "same strategy two turns running" penalty
(7.C2) and the repetition rules are the mechanism. Needs several real
conversational runs to inspect; the offline behaviour is covered by TASK 10.

**Before / after (real evaluator, this checkpoint):**

| input (history) | reply | agi | rq |
|---|---|---|---|
| "Do you want to be my friend?" (asked once already) | "Yeah, I really do. We've already got the beginnings of a friendship here, and I value the continuity we've built up." | **0.42** | 0.40 |
| same | "You literally just asked me that." | **0.90** | 0.91 |
| asked 3× | warm paraphrase again | **0.27** | — |
| "I'm tired." | "That sounds really exhausting, and it's completely understandable that you feel that way. I'm here for you. The key thing is to make sure you're getting enough rest." | **0.28** | — |
| "I'm tired." | "Then why are you still up?" | **0.78** | — |
| "My dog died this morning." | "Oh no. I'm sorry — that's a real loss. How old was he?" | **0.72** | — |

**Test results:** JS — `test_selfecho` (incl. N), `test_voicefix`,
`test_voice_owner`, `test_tts_chunker`, `test_eleven_queue`, `test_hume_startup`,
`test_mic_intent`, `test_voice_status`, `test_voice_listen_during_tts` — ALL
PASS. PY — `test_repetition_antiai` (Part 1 + real Part 2), `test_pregen_trace`
(extended), `test_deterministic`, `test_clm_parse`, `test_canonical_history`,
`test_consolidation`, `test_affect`, `test_evaluator_model`,
`test_evaluator_reasoning` (Part 1 + real Part 2), `test_aec_trace_crash`,
`test_thinking_escalation`, `test_turn_taking`, `test_session_integrity`,
`test_voicefix`, `test_voice_barge_history`, `test_voice_ownership_server`,
`test_ui` (58) — ALL PASS. Browser automation (no mic): Hume transcript
projection + replay dedup + bootstrap/prosody strip + `/api/chat`=0; fuzzy echo
accept/reject; a normal typed turn still → exactly one canonical user+assistant
pair with real cognition; 0 console errors.

**Remaining known limitations (need the user's hardware / a live run):**
- The Hume `You · voice` projection was verified via `window.__humeHandlers`,
  not a live EVI mic session — the "3 consecutive real spoken turns, one visible
  bubble each" acceptance still needs the mic + tunnel.
- Whether the canonical Hume turn ALSO renders (retiring the projection) vs the
  projection being the only thing shown depends on the live WS `state` push
  timing — both outcomes are correct (no duplicate either way), but which one
  happens live is unconfirmed.
- The PRE-GEN queue-wait fix is validated in the synthetic trace + by moving
  off-path work to a separate pool; the real multi-turn latency improvement
  needs a live capture to quantify.
- Terra TTFT itself (~5-6 s in the bad turns) is UPSTREAM and unchanged.
- TASK 11 variation inspection needs live runs.
- One-off: this session's browser check ran a real `"pineapple"` turn through
  the live UI (`ELIANA_HISTORY_PERSIST=0` + `ELIANA_CONTEXT_NO_MEMORY=1`), which
  still committed one affect update to `eliana_memory/affect_state.json` +
  `affect_history.jsonl` + `last_evaluation.json` (gitignored; durable
  `memories.jsonl` / `user_model.jsonl` / `relationship.jsonl` untouched).

**DO NOT REGRESS (all preserved):** working Hume mic input / transcription /
`user_message` / CLM / TTS · the 2B.4 readiness gate + watchdogs · one voice
owner · one `micWantedByUser` · Hume forbids browser STT + ElevenLabs ·
ElevenLabs browser-STT ownership · pooled `httpx` + prewarm · ordered/complete
chunk playback · real barge-in · `81b5763` endpointing · `05a45db` self-echo /
output ownership · canonical history as the single semantic source · exactly ONE
canonical turn per utterance · greeting/bootstrap suppression · Session & Data ·
Personality Profile · memory schema · affect architecture · evaluator JSON
schema · evaluator OFF-PATH · ONE deduped embedding · ONE streamed generation
call · avatar cp4 / renderer · `main` only. **Do not push.**

### Done — CHECKPOINT 2B.5: Hume outbound mic-signal audit + Case-C watchdog; ElevenLabs first-audio MEASURED live + conservative chunk-0 tune (2026-09-04)

**`ui/hume-voice.js` + `ui/app.js` + `ui/eleven-player.js` + `ui/tts-chunker.js`
+ `eliana_ui.py` + `test_hume_startup.js` + `test_tts_chunker.js`. NO cognition /
evaluator / affect / memory-schema / routing / CLM / turn-taking / avatar /
`eliana_tts` transport change. On `main`. Preserves every 2B.4 invariant (the
"listening" gate = chat_metadata + first mic frame, the mic-flow watchdog,
`ui/voice-owner.js`, one `micWantedByUser`, Hume forbids browser STT + ElevenLabs,
ElevenLabs leaves Hume at zero, the cached `httpx` client + prewarm, cached
OpenAI/Anthropic + embedding clients, 81b5763 endpointing, 05a45db self-echo,
one output owner/turn, barge-in cancel, canonical history, Session & Data,
Personality Profile, greeting-once, avatar cp4).**

**HUME — "frames sent" ≠ "frames carry speech" (Case C instrumentation).**
2B.4 proved the session is up (`chat_metadata` + a worklet frame) but "a mic
frame fired" does not prove the frame contains audio — a wrong input device, an
OS-muted mic, AGC off, or a broken graph all stream steady ~zero PCM, Hume's VAD
never fires, and there is no `user_message` (the Case-C hang). Added, secret-free,
NEVER logging raw audio:
- **`ui/hume-voice.js` outbound signal audit** — per outbound frame: RMS + peak
  (from the Float32 frame), `_nonZeroMicFrames` (RMS past a ~-50 dBFS floor),
  `_bytesSentToHume`. `diagnostics()` / `window.__voiceDebug().hume` expose
  `micRms / micRmsMax / micPeak / nonZeroMicFrames / bytesSentToHume /
  micLikelySilent / audioContextSampleRate / outboundAudioContract`. A `?vdebug`
  1 Hz `[hume-mic] rms=… peak=… frames=… nonZero=… bytesSent=… ctx=…` line.
- **The outbound payload contract is now visible** (`_diag.sessionSettings`,
  logged once under `?vdebug` as `[hume-out] session_settings -> …`): raw
  little-endian **linear16, mono, at `AudioContext.sampleRate`** (48000 on most
  hardware — Hume's own browser reference uses 16000), **2048 samples/frame**,
  base64 in `{type:"audio_input", data:…}`, `sample_rate == AudioContext.sampleRate`
  (no browser resample). This is the exact thing to audit against Hume EVI's
  expected input if `user_message` never fires.
- **Case-C soft watchdog** — once listening, if the mic has streamed a
  meaningful amount of NON-silent audio (`nonZeroMicFrames ≥ 45` AND
  `micRmsMax > 0.05`) for > 9 s with still NO `user_message`, fire ONE non-fatal
  `onDegraded` note: *"Your microphone is reaching Hume (audio level X) but Hume
  has returned no transcript — almost always an EVI audio-input format mismatch
  (this build sends NNNNN Hz linear16). Check the EVI config's expected input /
  VAD, then reconnect."* The session stays up so a config fix takes effect
  without a reconnect. Conservative thresholds so background noise / not
  speaking never false-fires.
- **Static payload audit findings:** the Float32→int16 scaling, LE byte order
  (all target browsers), frame shape, base64, and graph wiring
  (`MediaStreamSource → worklet → muted gain → destination`) are all correct.
  The one plausible Case-C cause left is **48000 Hz** vs Hume's 16000 Hz
  reference, OR the EVI config's VAD — both now surfaced by the note + the
  contract field for the user's ONE live run.
- **Still needs the user's real microphone.** Automation has no mic permission
  for 127.0.0.1, so Hume STT could not be exercised here. The instrumentation
  makes the user's single run decisive: 0 frames → AudioContext; frames +
  `micRmsMax ~0` / `micLikelySilent` → input device; real levels + no
  `user_message` → the EVI audio-format / VAD (the note says so).
- `test_hume_startup.js` +2 cases (non-silent frames register RMS/peak/nonZero/
  bytes + `micLikelySilent:false` + the contract; all-zero frames →
  `micLikelySilent:true`). ALL PASS.

**ELEVENLABS — first audio MEASURED (browser automation, real gpt-5.6-terra +
real `eleven_flash_v2_5`, 6 voice turns via `window.__sendTurn` + `window.__voiceTiming()`).**

| stage (warm turn) | measured |
|---|---|
| utterance finalized → `/api/chat` response | 11–432 ms (one 2168 ms outlier on a fresh page) |
| `/api/chat` response → first Terra delta | 2196–8172 ms — **server: pre-gen 1000–6922 ms (query embedding 500–6657 ms) + Terra TTFT 1188–1954 ms** |
| first delta → chunk0 emitted (chunker) | 72–170 ms (natural boundary; `FIRST_WAIT_MS` never fired) |
| chunk0 emitted → TTS fetch → **first byte** | **219–279 ms warm** (vs 922 ms cold curl / 1052–2469 ms first-per-connection) |
| response → full chunk-0 mp3 body | **2–133 ms** after the chunk-0 tune (was 132–1304 ms) |
| body → decoded → scheduled → **ACTUAL playback** | ~30–370 ms |
| **TOTAL utterance finalized → first audio** | **best 3.9 s · typical 5.3–5.6 s · worst 9.0 s (6.6 s embedding stall)** |
| generation still running at first audio | **true** on multi-sentence replies |

- **The cold-`httpx`-client fix (2B.4) is confirmed live**: warm TTS first-byte
  is a consistent **~230 ms**. ElevenLabs' *own* first-byte varies 200–2500 ms
  (concurrent-request queueing on the account, model warmup) — that is
  ElevenLabs-side, not our transport.
- **The dominant first-audio cost is the pre-generation query embedding
  (500–6657 ms, OpenAI-endpoint variance — the 2B.3 cached client removed the
  cold-start hit, not the per-call network variance) + Terra TTFT.** ElevenLabs
  now contributes ~230 ms (first byte) + a few–130 ms (chunk-0 body) + ~50 ms
  (decode/schedule). Per TASK 5's own rule ("remaining latency mostly Terra
  TTFT → leave ElevenLabs alone"), the transport is **not** redesigned.
- **Conservative first-audio-only tune (no later-chunk change):**
  `FIRST_WAIT_MS` 1400 → 700 (cuts the run-on-opener worst case; a natural
  boundary landed first in all 6 live turns anyway). `ui/tts-chunker.js` gains
  `firstChunkSoftChars` (45) / `firstChunkHardChars` (130) — chunk 0 breaks at
  an earlier clause so it is a **smaller mp3** (68–127 chars live, body 2–133 ms
  vs up to 1304 ms); chunks 1+ keep the roomy 90 / 220 defaults (test-asserted
  unchanged). The un-tried bigger lever (ElevenLabs WebSocket streaming-input
  API, feeding Terra deltas straight in) stays out of scope, noted in 2B.3.
- `window.__voiceTiming()` now always recomputes the breakdown (server `server_ms`
  lands on `done`, often AFTER `first_audio`); `POST /api/voice/owner` logs a
  `[VOICE TIMING] eleven first-audio (ms): …` server line from the beacon so the
  user's real run is captured without the console open.
- **Barge-in re-verified live**: a second `__sendTurn` mid-reply cancelled the
  9-chunk queue, no stale audio resumed. **0 console errors** across the session.

**Tests.** `test_hume_startup.js` (11 cases, ALL PASS), `test_tts_chunker.js`
(+H first-chunk bounds, +I default-unchanged, ALL PASS), `test_voice_owner.js`,
`test_eleven_queue.js`, `test_mic_intent.js`, `test_selfecho.js`,
`test_voicefix.js`, `test_voice_status.js`, `test_voice_listen_during_tts.js` —
green. `test_ui.py` (58) ALL PASS. `test_voice_providers.py`,
`test_pregen_trace.py`, `test_canonical_history.py`, `test_consolidation.py`,
`test_affect.py`, `test_session_integrity.py`, `test_aec_trace_crash.py`,
`test_clm_parse.py`, `test_deterministic.py`, `test_voicefix.py`,
`test_evaluator_model.py` — green.

### Done — CHECKPOINT 2B.4: Hume "listening" honesty gate + boundary timeline, ElevenLabs cold-TTS-client regression fixed + first-audio wall-clock trace (2026-09-04)

**`ui/hume-voice.js` + `ui/app.js` + `ui/eleven-player.js` + `eliana_tts.py` +
`eliana_ui.py`. NO cognition / evaluator / affect / memory-schema / routing /
CLM / turn-taking / avatar change. On `main`. Preserves `2ec34c7` 2B.3 /
`bbcb041` 2B.2 / `d56431b` 2B.1 / `05a45db` / `81b5763` and every 2B.3
invariant (`ui/voice-owner.js`, one `micWantedByUser`, Hume forbids browser
STT + ElevenLabs, ElevenLabs leaves Hume at zero, Hume the default only when no
valid saved provider exists, cached OpenAI/Anthropic clients).**

**HUME — the first failing boundary + the fix.**
Static trace of `micWantedByUser → startHume → getUserMedia → live track →
AudioContext → worklet → token → ws open → session_settings → user_message`
against current code found the real defect is **the "listening" gate itself**,
not any single stage: `ws.onopen` set `running = true` + stage `listening` +
cleared the startup watchdog **the instant the websocket connected** — before
Hume acknowledged the session and before one mic frame was proven to reach it.
After `onopen` there was then **no watchdog at all**, so if `user_message`
never came the UI sat at `HUME · LISTENING` forever (exactly the reported
symptom). `05a45db`'s `onopen` is byte-for-byte the same — the browser Hume
path has never actually reached a real `user_message`, so "the last simple
version" was never a working version.

- **`_maybeEnterListening()` — `running`/"listening" now require BOTH:** Hume's
  `chat_metadata` (the session-established signal, always Hume's first message)
  AND `_micFramesSent > 0` (the first AudioWorklet frame — genuine proof the
  AudioContext is running and the mic is live, since the worklet only runs on a
  running context). Until both are true the engine stays `state:"connecting"`,
  `_starting` stays true, `_startWatch` stays armed, `isRunning()` is false — so
  `voiceOwner().input`, `inputState()`, the pill, and every gate correctly read
  "starting", never "listening".
- **`_micFlowWatch` (4 s after `chat_metadata`):** 0 mic frames ⇒ one
  `audioCtx.resume()` retry, then `_fail("Hume session opened but microphone
  audio is NOT reaching it — 0 mic frames … (AudioContext is 'suspended'). Click
  anywhere on the page, then toggle the mic again.")`. This converts the
  indefinite `LISTENING` hang into an actionable error within 4–8 s at the exact
  stalled stage. The 12 s `_startWatch` still catches "no `chat_metadata`" (bad
  token / config / route) and now fails at `session_settings_sent`.
- **Boundary timeline.** `_mark()` records `stageTimes` (ms since `start()`);
  new diag fields `wsOpenMs / chatMetadataMs / firstMicFrameMs / micFramesSent /
  firstUserMessageMs / firstAudioOutputMs` + `readyForInput`. `window.__voiceDebug()`
  surfaces all of it under `hume.stageTimes` + `hume.boundaries_ms`, so the
  next live run reports the exact first stage that does not become true.
  `test_hume_startup.js` extended: the fake WS now delivers `chat_metadata`, the
  fake worklet emits frames, + 2 new cases (ws open but no `chat_metadata` →
  watchdog at `session_settings_sent`, never "listening"; `chat_metadata` but no
  mic frames → mic-flow watchdog, never "listening"). ALL PASS.
- **Still needs live hardware.** Automation has no mic permission for
  127.0.0.1. The gate + timeline make the boundary unambiguous on the user's
  machine: if it now fails fast at `chat_metadata` → the token/config/tunnel;
  if it fails at the mic-flow watch → the AudioContext; if it reaches
  `user_message` but no `audio_output` → the dashboard Custom-LM URL (the
  existing `onDegraded` 9 s watchdog + `clm_requests_seen`).

**ELEVENLABS — the 7–8 s, measured, + the regression fix.**
- **ROOT CAUSE (identified, same shape as 2B.3's embedding client): a cold
  per-call httpx client.** `eliana_tts.synthesize_stream` built a fresh
  `httpx.AsyncClient()` on **every** TTS chunk → a full DNS+TLS handshake to
  `api.elevenlabs.io` per chunk, hidden inside "first byte". **Measured on this
  machine (real ElevenLabs `eleven_flash_v2_5`):** cold chunk `first byte @
  922 ms`; warm chunk (cached client + pooled connection) `first byte @ 218 ms`,
  total 297 ms. **~700 ms/chunk** — and before the fix *every* chunk paid it.
  Fix: one cached module-level `httpx.AsyncClient` (`_client()`, keyed by api-key,
  `connect=8s`, keep-alive pool), `aclose_client()` in the UI lifespan, and
  **`eliana_tts.prewarm()`** fired from `POST /api/voice/state` the moment the
  ElevenLabs provider is selected — so chunk 0 of the first reply is warm before
  the user finishes speaking.
- **First-audio wall-clock trace (the deliverable).** `ui/eleven-player.js`
  emits `onMark` at every chunk-0 boundary (`chunk0_emitted` / `_tts_fetch_start`
  / `_tts_response` / `_body_complete` / `_decoded` / `_scheduled` /
  `first_audio` at the real playback moment); `ui/app.js` `vtStart/vtMark`
  records `submit → /api/chat response → first Terra delta → chat_done`; the
  `/api/chat` SSE `done` event now carries `server_ms` (`req_recv_to_first_delta`,
  `pre_generation_total`, `final_llm_ttft`, `query_embedding`). `window.__voiceTiming()`
  prints ONE reconciled ms table from *utterance finalized* to *actual playback
  start*, plus `generation_still_running_at_first_audio`. `[VOICE TIMING]` (browser
  console) + `[UI TIMING]` / `[TTS]` (server) lines. The historical realtime
  architecture is untouched — 1 local intent check, 1 deduped embedding, 1
  streamed generation call, deltas straight to transport, evaluator/persist/affect
  off-path, no classifier, no internal-state call, no buffered reply.
- **Not changed pending the live numbers:** `FIRST_WAIT_MS` (1400), chunk-0
  size, the chunker boundaries. The instrumentation is in place to decide those
  from real data rather than guessing.

**Tests.** `test_hume_startup.js` (extended, ALL PASS), `test_voice_owner.js`,
`test_eleven_queue.js`, `test_tts_chunker.js`, `test_mic_intent.js`,
`test_selfecho.js`, `test_voice_listen_during_tts.js`, `test_voicefix.js`,
`test_voice_status.js` — all green. `test_ui.py` ALL PASS. `test_voice_providers.py`,
`test_voice_ownership_server.py`, `test_voice_barge_history.py`,
`test_pregen_trace.py`, `test_canonical_history.py`, `test_consolidation.py`,
`test_affect.py`, `test_session_integrity.py`, `test_aec_trace_crash.py`,
`test_clm_parse.py`, `test_deterministic.py`, `test_voicefix.py`,
`test_evaluator_model.py` — all green. Live: `python executor.py --ui` boots,
`/`, `/ui/app.js`, `/api/voice/hume/token`, `/api/voice/state` all 200; two
real `/api/voice/tts` calls back-to-back = 922 ms then 218 ms first-byte
(the cache working).

### Done — CHECKPOINT 2B.3: voice regression archaeology — authoritative turn ownership, Hume default, pre-generation latency root cause (2026-09-04)

**`ui/*` + `eliana_ui.py` + latency instrumentation in `executor.py` /
`eliana_context.py` / `eliana_memory.py` / `eliana_conversational.py` /
`eliana_trace.py`. NO cognition / evaluator / memory-schema / session
consolidation / Personality Profile / SOUL_PROTOCOL / avatar-renderer change.
On `main`. Preserves `bbcb041` 2B.2 / `d56431b` 2B.1 / `714397b` 2B / `4c438d2`
2A / `05a45db` / `81b5763`.**

Real-hardware failure: UI showed `HUME · LISTENING` while the server logged
`[TTS] ElevenLabs unreachable: ReadError` twice for the same turn, `first Hume
audio: n/a`, `token-by-token into Hume: False` — a Hume-selected turn was
running through the browser `/api/chat` + ElevenLabs path. Plus ~9 s of
"unexplained" PRE-GENERATION latency.

- **Archaeology.** Last structurally-simple Hume path: `05a45db` (a single
  derived `voiceEngine`, Hume auto-selected when available, no ElevenLabs). The
  ownership confusion entered with `714397b` (2B — the explicit `voiceProvider`
  selector + ElevenLabs) and was not tightened in `d56431b` / `bbcb041`. Root
  cause of the invalid turn: `mic-session.submitTurn` → `sendTurn(text,"voice")`
  and `sendTurn`'s `streamToEleven` had **no guard against `voiceProvider ===
  "hume"`** — a browser `SpeechRecognition` session that was (or briefly raced
  into) running while Hume was the provider could submit a `/api/chat` voice
  turn, which then pulled in ElevenLabs TTS. UI `voiceProvider` and the real
  input/output engine had drifted apart.

- **ONE authoritative owner — `ui/voice-owner.js`** (new pure UMD).
  `computeVoiceOwner({provider, micWantedByUser, ttsWanted, hasSR, humeRunning,
  elevenAvailable, …})` → `{provider, input, output, humeShouldRun, srShouldRun,
  elevenAllowed}`. Hard invariants:
  - `provider "hume"` → `input`/`output` = hume (only while the Hume session is
    genuinely running); **`srShouldRun` always false**, **`elevenAllowed` always
    false**. Browser STT + ElevenLabs are forbidden under Hume regardless of any
    stale engine flag.
  - `provider "elevenlabs"` → `input` = browser_stt, `output` = elevenlabs,
    `humeShouldRun` always false (Hume resources = zero).
  - `provider "off"` → `output` = off (browser STT still allowed for a text turn).
  `ui/app.js`: `voiceOwner()` is the single source of truth; `voiceOutputMode()`
  now just returns `voiceOwner().output`.

- **Hard gates in `ui/app.js`:**
  - `sendTurn`: a `source==="voice"` turn with `voiceProvider==="hume"` is
    **dropped** (logs `[VOICE OWNER] REJECTED browser voice turn`).
  - `mic-session.submitTurn` callback: no-op + `micSession.disableMic()` when
    `voiceProvider==="hume"`.
  - `setVoiceProvider(next)`: switching **to** Hume now unconditionally
    `micSession.disableMic()` + `disposeEleven()` (not only when the engine
    "changed"), so a stale recognition / half-torn-down player can never run
    alongside a Hume session.

- **`[VOICE OWNER]` logging.** `logVoiceOwner(turnId, note)` — one secret-free
  line (provider / input_owner / output_owner / mic_wanted / hume_running /
  hume_state / browser_stt_running / eleven_speaking) to the console AND
  `POST /api/voice/owner` → one server `[VOICE OWNER] …` log line. Emitted on
  every voice-turn dispatch, provider switch, and rejection. `window.__voiceDebug().voice.owner`
  exposes the live owner.

- **Hume is the DEFAULT provider.** `loadProvider()` returns a saved
  `hume|elevenlabs|off` **verbatim** (explicit choice always preserved across
  reload / session rotation); a missing / invalid / corrupt value falls back to
  `"hume"`. `initVoiceEngine` only substitutes a working provider when Hume
  isn't actually configured/supported here, and does **not** persist that
  substitution. A provider *failure* is still explicit — never a silent
  fall-back to Hume. Verified live: fresh localStorage → `hume`; saved
  `elevenlabs`/`off` survive a reload; mic intent survives `hume ↔ elevenlabs`
  switches.

- **ROOT CAUSE of the ~9 s PRE-GENERATION gap: a cold per-call embedding
  client.** `eliana_memory.embed_text` built a fresh `OpenAI(...)` on **every**
  call (DNS + TLS + pool setup) with the SDK default `max_retries=2` +
  exponential backoff — so one flaky-network embedding became ~9 s of
  retry+reconnect, entirely hidden inside `PRE-GENERATION TOTAL`. Fix: **one
  cached module-level client** (`_embed_client()`, keyed by api-key) with
  `timeout=8.0, max_retries=1`. Same for `eliana_conversational`'s OpenAI /
  Anthropic clients (`_CLIENTS` cache, `timeout=60, max_retries=1`). Live:
  cold turn `query embedding` = **2015 ms once per process** (was unbounded on
  a flaky network); warm turn `query embedding` = **235 ms**, `PRE-GENERATION
  TOTAL` 235 ms, unaccounted 0 ms.

- **PRE-GENERATION is now fully instrumented + reconciled.** New spans:
  `context_build` (`executor._make_context`), `ctx.embed` + `ctx.stores`
  (`eliana_context._retrieve`), `prompt_assembly` (`executor._run_conversational`).
  `eliana_trace.render()` prints the breakdown — query embedding / memory·user-
  model·narrative / relationship·self·threads / summed embedding calls / prompt
  assembly — plus a **`PRE-GEN unaccounted (lock wait / scheduling)`** line that
  is ~0 when the accounting is complete. `_span_dur_all` sums a repeatable span.

- **ElevenLabs `ReadError` — classified, not mislabelled.** `api_voice_tts`
  now distinguishes `CancelledError`/`GeneratorExit` (browser abort — barge-in /
  provider switch / `elevenPlayer.cancel`) from `ElevenTTSError` (real API error
  → clean 502) from a genuine network `ReadError` (`request.is_disconnected()`
  check → 499 if the client went away, else 502 "unreachable"). Structured
  `[TTS]` log lines: `request start` / `first byte @ Nms` / `complete bytes=…` /
  `request aborted by client` / `<Cls> (outbound network)` with the exception
  `repr`. Live-confirmed: the ElevenLabs path completes cleanly (2 distinct
  chunks, no dupes, full audio) when it is the real owner; a `ReadError` on a
  Hume turn was the browser aborting an ElevenLabs request that should never
  have been made — now impossible.

- **Live acceptance (isolated server).** Fresh localStorage → provider `hume`,
  pill "Hume · idle". Mic ON under Hume → `owner.humeShouldRun:true`,
  `srShouldRun:false`, `elevenAllowed:false`; a forced `__sendTurn(_,"voice")`
  → `[VOICE OWNER] … REJECTED` (no `/api/chat`, no `/api/voice/tts`). Switch to
  ElevenLabs → voice turn streams through `/api/chat` → 2 `/api/voice/tts`
  chunks, `[TTS] first byte @ ~700–970ms`, `complete bytes=…`, no ReadError,
  Hume resources zero. `hume→elevenlabs→hume` with mic ON → `micWantedByUser`
  preserved throughout. 0 console errors. **Hume mic→listening still needs the
  user's real hardware** (automation browser has no mic permission for
  127.0.0.1); the stage tracker + `[VOICE OWNER]` lines make the boundary
  unambiguous.

- **Tests.** `test_voice_owner.js` (new — 40+ ownership-invariant checks),
  `test_pregen_trace.py` (new — the breakdown reconciles; a slow embedding lands
  in `ctx.embed`, not in unexplained time), `test_voice_ownership_server.py`
  (new — `/api/voice/owner`; TTS abort ≠ "unreachable"; API error → 502; network
  ReadError → 502). Green: `test_tts_chunker` · `test_mic_intent` ·
  `test_voice_listen_during_tts` · `test_voicefix.js/.py` · `test_selfecho` ·
  `test_eleven_queue` · `test_hume_startup` · `test_voice_status` ·
  `test_voice_barge_history` · `test_voice_providers` · `test_ui` ·
  `test_session_integrity` · `test_canonical_history` · `test_consolidation` ·
  `test_clm_parse` · `test_deterministic` · `test_affect` · `test_turn_taking`.

### Known open after 2B.3 — Hume still not working on real hardware; ElevenLabs still too slow (2026-09-04)

Ownership + latency instrumentation from 2B.3 are in, but on the user's real
machine **Hume still does not speak / does not reliably own input**, and
**ElevenLabs first-audio is still too slow** for comfortable conversation.

**Hume — the recurring failure is LOCAL startup/ownership, NOT the tunnel.**
In the latest logs the bootstrap request *did* reach the in-process CLM through
ngrok, so the Custom-LM URL is currently live. The failure now is earlier: Hume
selected but `mic_wanted=False` / `hume_running=False` while the UI still implied
a session existed. Hume is a full realtime state machine (mic permission +
AudioContext gesture rules + websocket lifecycle + VAD/endpointing/prosody +
interruption + CLM streaming + TTS playback) and each layered abstraction
(provider switching, global mic intent, the ElevenLabs player, the owner model)
added another place for UI state, the real input engine, and the real output
engine to disagree. Concrete bugs found and fixed across 2B.1–2B.3 were all
*different layers*: the `await audioCtx.resume()`-after-token-fetch hang
(2B.1), the browser-STT-submits-under-Hume path → ElevenLabs (2B.3), the
cold per-call embedding client → ~9 s pre-gen (2B.3). None of the Hume changes
have ever had a **full speaker+mic live-hardware acceptance** — automation
always stops at "no mic permission for 127.0.0.1".

**Direction for the NEXT Hume repair (bias toward restoring, not layering):**
`05a45db` is the last structurally simple Hume lifecycle (mic → Hume EVI → CLM →
Eliana → Hume TTS as ONE engine). Rather than wrap another abstraction around it,
restore that lifecycle and wrap it carefully. Make the repair brutally narrow
and prove each boundary on the user's hardware before the next:

```
provider == hume  &&  micWantedByUser == true
  -> startHume()
  -> getUserMedia SUCCEEDS + a live mic track
  -> AudioWorklet attached + graph connected
  -> websocket OPENS (ws_open)
  -> user_message ARRIVES
```

The UI must NOT display `HUME · LISTENING` until **every** one of those is
actually true (2B.3's `voiceOwner().input === "hume"` already requires
`humeRunning`, but the deeper stages — live track, worklet, user_message —
should gate it too). Only after `user_message` exists do we inspect
`CLM request -> streamed response -> audio_output -> playback` and, only if
that fails, the ngrok / dashboard Custom-LM URL.

**ElevenLabs latency:** the streaming chunker (2B.1) put first audio at ~2.7–3.4 s
in the harness, but real-hardware first-audio is still perceived as too slow.
Terra TTFT (~1.5–3.5 s, API-variable) + one `eleven_flash_v2_5` chunk synth
(~0.7–1.1 s) is the floor with the current design. Open options, not yet done:
a warm/persistent `httpx` client for `/api/voice/tts` (cold TLS per request),
ElevenLabs' websocket streaming input API (feed Terra deltas straight in rather
than one REST call per chunk), a smaller first chunk (`softChars` lower for
chunk 0 only), and pre-warming the ElevenLabs connection when the provider is
selected.

### Done — CHECKPOINT 2B.2: real-hardware voice reconciliation — ElevenLabs queue completion, turn-level speaking state, Hume stage diagnostics (2026-09-04)

**`ui/*` + `eliana_ui.py` only. NO backend cognition / evaluator / affect /
memory-schema / SOUL_PROTOCOL / avatar-renderer change. On `main`. Preserves
`d56431b` 2B.1 / `714397b` 2B / `4c438d2` 2A / `05a45db` / `81b5763`.**

Real-hardware findings from 2B.1: (1) ElevenLabs sometimes spoke only the first
chunk; UI showed `ELEVENLABS · STARTING` while status said `Speaking`. (2) Hume
now hits an explicit ERROR (not the old silent `_starting` hang) with no working
mic input.

- **`window.__voiceDebug()`** (`ui/app.js`) — ONE DevTools command returns a
  compact, secret-free snapshot: `voice` (selectedProvider / micWantedByUser /
  inputState / outputState / assistantSpeaking / activeAssistantGeneration /
  activeOutputProvider), `hume` (startupStage / getUserMedia / liveMicTracks /
  audioContext / workletAttached / tokenOk / websocketReadyState / wsOpenCount /
  sessionSettingsSent / user·assistant·audio·playback counters / lastError),
  `elevenlabs` (`elevenPlayer.debug()` — generation / generationEnded /
  chunkerRemaining / chunksCreated / ttsRequestsInFlight / decoded·scheduled·
  completed indexes / nextToSchedule / playCursor / audioContextState /
  audioContextResumeError / lastError). No keys/tokens.

- **ElevenLabs player extracted to `ui/eleven-player.js`** (dependency-injected
  UMD, like the chunker / mic-session / voice-intent). `createElevenPlayer({
  fetch, AudioContext, createChunker, registerAssistantSpeech,
  endAssistantSpeech, setAudioLevel, onNote, log, setTimer })`. app.js wires the
  real deps; `test_eleven_queue.js` drives it with a fake AudioContext.

- **ROOT CAUSE of "only the first chunk speaks" — a false barge-in from
  self-echo.** With the ElevenLabs provider `keepListeningDuringTts` is true, so
  `SpeechRecognition` resumes ~550 ms into playback and re-hears Mia's own audio
  on speakers. The per-chunk temporal self-echo windows missed an ASR-mangled
  version (or text from a chunk not yet started), so `mic-session.submitTurn`
  fired and `elevenPlayer.cancel("barge-in")` killed chunks 1..N. Fixes:
  - `ui/eleven-player.js` registers the **CUMULATIVE turn text** for the
    self-echo guard as each chunk begins (not just that chunk), so the guard
    covers the whole reply incl. words about to be spoken.
  - new `ElianaVoiceText.isEchoOf(text, reference)` (`ui/hume-voice.js`) —
    longest contiguous token run; the `submitTurn` guard drops an incoming
    finalized transcript that is ≥80% a contiguous echo of `elevenPlayer.
    turnText()` **without cancelling the queue**; only materially different
    speech is a real barge-in.

- **SECOND ROOT CAUSE — early turn settle: a chunk mid-decode was invisible to
  `maybeFinish`.** After a chunk's fetch resolved, its `AbortController` left
  `controllers`; until `decodeAudioData` resolved it was in neither
  `controllers` nor `decoded`. If Terra had ended and the earlier chunks had
  finished, `maybeFinish` settled the turn and the mid-decode chunk was dropped
  (`if (gen !== curGen) return`). Fix: `maybeFinish` now also requires
  `nextToSchedule >= chunkIdx` (every REQUESTED chunk has flowed through the
  ordered queue). SPEAKING is a **turn-level** concept — done only when Terra
  ended + chunker drained + no fetch in flight + `nextToSchedule >= chunkIdx` +
  no decoded waiting + no scheduled/playing source. A single `BufferSource.
  onended` never settles the turn.

- **Final-text flush guaranteed** — `endTurn` runs `drain(true)` then, belt-and-
  suspenders, `synth(chunker.flush())` for any surviving non-whitespace tail.
  `test_eleven_queue.js` checks period / no-punctuation / em-dash / quote /
  short-final-phrase — spoken concatenation == full reply.

- **AudioContext robustness** (`ui/eleven-player.js`) — `ensureCtx()` resets
  `playCursor` on a fresh context, attaches `onstatechange` that re-enters
  `scheduleReady` when the context returns to `running`, and records
  `ctxResumeError`. A `suspendWatch` (3 s) surfaces `#voice-note` ("click
  anywhere then speak again") and keeps retrying `resume()` when the context is
  stuck suspended with sources scheduled — it does NOT falsely finish. One
  context per provider session, closed only on provider switch / disposal.

- **INPUT vs OUTPUT state cleanly separated** (§6). `ui/voice-status.js` —
  pure `voicePill({provider, micWanted, input, output})`. OUTPUT
  (`off|idle|generating|speaking|error`) WINS the pill label whenever Eliana is
  generating/speaking, so a recognizer restart can never relabel it "· starting"
  mid-reply. `inputState()` for browser-webspeech no longer returns a spurious
  "starting" between recognition cycles or during the TTS handoff.
  `window.__outputState()` added.

- **§12 — abandoned barge-in generation no longer commits a stale history turn.**
  `cancelCurrentChat` fires `POST /api/voice/interrupt` for a voice turn;
  `eliana_ui.api_voice_interrupt` marks the active voice turn `superseded` and
  cancels its pump + pending evaluator (reusing the existing executor
  supersession semantics — `_pump_conversational` checks `turn.status` between
  deltas and after completion, so it will not commit). If the turn already
  committed, no-op (matches a plain network drop). `_LIVE["_active_voice_turn"]`
  is held until `_finalize_turn_view` (after the pump settles), not the SSE
  generator's finally. `test_voice_barge_history.py` (real UI server, mocked
  slow generator).

- **Hume startup (§7) — stage tracker made retrievable + hardened.** Each `start()`
  await now checks a `_epoch` guard (bumped on `_teardown`), so a watchdog fire
  mid-`await fetch(token)` cleanly aborts the continuation (no stale websocket).
  `getUserMedia` failures are classified by DOMException name (NotAllowedError /
  NotFoundError / NotReadableError / OverconstrainedError). `_diag` gained
  `getUserMediaOk / liveTrackCount / audioCtxState / workletAttached / tokenOk /
  wsReadyState / wsOpenCount / sessionSettingsSent / lastError`; `_fail` records
  `[<stage>] <msg>`. Every stage failure clears `_starting` — verified a retry
  after an error succeeds. `test_hume_startup.js` (fake browser globals, all
  stages).

- **Live acceptance (isolated server, real ElevenLabs `eleven_flash_v2_5` + real
  gpt-5.6-terra).** 4-sentence reply (305 ch) → 4 chunks / 4 TTS requests / all 4
  played / single settle; first `/api/voice/tts` **350 ms after first Terra
  delta**; first audio ≈ **3.3 s** from turn start (vs ≈10-15 s before). 8-sentence
  reply (946 ch) → 13 chunks; Terra full generation 11.5 s but first audio ≈3.4 s
  — **~8 s before generation finished**; a transient `chunk 10 HTTP 502` from
  ElevenLabs was skipped, the queue kept playing. **Automation browser: no
  microphone permission for 127.0.0.1 and no trusted user gesture** (AudioContext
  stays `suspended`) — Hume stops at `getusermedia`/`NotAllowedError`, ElevenLabs
  decodes+schedules every chunk but the watchdog reports the blocked context. On
  the user's real hardware there is always a gesture; the `live_eleven.js` harness
  (running context) played every chunk to completion. **The user runs
  `window.__voiceDebug()` in DevTools** to read the exact Hume failing stage.

- **ngrok / Custom-LM (§8): NOT reached.** Still gated behind local Hume input
  succeeding (PHASE A), which needs the user's mic. `hume.clm_diagnostics.
  clm_requests_seen` unchanged.

- **Tests:** `test_eleven_queue.js` (new — 1/3+/out-of-order-decode/forced-tail/
  first-source-ends-early/suspended-then-resumed/no-early-settle/barge-in-cancels/
  provider-switch/skip-failed-chunk/echo-not-barge-in), `test_hume_startup.js`
  (new — stage progression, each failure clears `_starting`, retry, ws-close,
  watchdog voids in-flight), `test_voice_status.js` (new — input/output pill),
  `test_voice_barge_history.py` (new — §12), `test_selfecho.js` (+ `isEchoOf`).
  Green: `test_tts_chunker` · `test_mic_intent` · `test_voice_listen_during_tts` ·
  `test_voicefix.js` · `test_selfecho` · `test_voicefix.py` · `test_voice_providers` ·
  `test_ui` · `test_session_integrity` · `test_canonical_history` ·
  `test_consolidation` · `test_clm_parse` · `test_deterministic` · `test_affect` ·
  `test_turn_taking`.

### Done — CHECKPOINT 2B.1: real-hardware voice stabilization — mic intent, Hume startup, ElevenLabs streaming (2026-09-03)

**`ui/*` + `eliana_tts.py`. NO backend cognition / evaluator / affect /
SOUL_PROTOCOL / avatar-renderer change; session consolidation + Personality
Profile + 2A Session & Data all preserved. On `main`.**

**1. Global microphone intent (`ui/voice-intent.js`, new UMD module).** ONE
authoritative `micWantedByUser` — independent of provider/engine. `createVoiceIntent`
holds it; `set` / `toggle` / `onProviderChange({engineChanged})`. A provider
switch preserves the intent: ElevenLabs+mic-ON → switch Hume → **Hume
auto-starts** (no second mic click); Hume+mic-ON → switch ElevenLabs → **browser
SR auto-resumes**; mic OFF + any switch → **nothing starts**. off↔elevenlabs
(both browser SR) is a no-op — a running recognition keeps going. Both mic
controls (`#mic-btn`, `#mic-toggle`) toggle the one intent; press-hold on
`#mic-btn` = hold-to-talk, release submits and stays armed. `inputState()`
(`off | starting | listening | error`) is distinct from the output provider and
from `assistantSpeaking`; the pill reads `Hume · listening` / `Hume · starting`
/ `Hume · error` / `ElevenLabs · listening` when the mic is engaged.
`test_mic_intent.js` (8 checks).

**2. Hume startup — root cause fixed (`ui/hume-voice.js`).** `start()` used
`await this.audioCtx.resume()` AFTER `await fetch(token)` — when the transient
user gesture expired during a slow token fetch, `resume()` **never resolved**,
`start()` hung, `_starting` stayed stuck true, and every later `start()` was a
silent no-op (**"Hume mic does not properly start", no error shown**). Fix:
`start()` reordered — **AudioContext created synchronously first** (non-blocking
`resume().catch()`), then `getUserMedia`, worklet, token, websocket — all on the
caller's fresh gesture. A stage tracker (`_mark`: `start → audiocontext →
getusermedia → mic_stream → worklet → token → websocket → ws_open →
session_settings_sent → listening`) + a **12 s `_startWatch`** that `_fail`s at
whatever stage stalled (can never hang forever). `getUserMedia` errors are
specific (`NotAllowedError` vs other). A ws error/close BEFORE `listening` is a
start failure (not a drop). `ElianaHumeVoice.diagnostics()` exposes the stage +
lifecycle counters. Live (automation browser, no mic permission): trace runs
`start(2ms) → audiocontext(2ms) → getusermedia → fail` cleanly — the hang is
gone; full teardown (ws / mic tracks / AudioContext all released); truthful
`Hume · error`. **PHASE A still needs the user's hardware** (mic permission);
only after `listening` + `user_message` is ngrok/Custom-LM the next suspect
(`hume.clm_diagnostics.clm_requests_seen`).

**3. ElevenLabs conversational streaming (`ui/tts-chunker.js` new + rewritten
`elevenPlayer` in `ui/app.js`).** Was: wait for the WHOLE reply → one
`/api/voice/tts` → decode the whole mp3 → one BufferSource (**~10-15 s to first
audio**). Now: Terra's SSE deltas feed `createSpeechChunker` (breaks at a
completed sentence, a strong clause boundary past ~90 chars, a ~220-char hard
cap, or a forced flush — **never token-by-token**); each chunk fires its own
`/api/voice/tts` (`turn_id = "<gen>.<idx>"`); chunks decode in parallel and play
**ordered + gapless** on a `_playCursor` queue. Each spoken chunk registers
against the self-echo guard as it starts. **One semantic assistant turn, one
evaluator turn, one memory turn** — the chunks are transport only. `disposeEleven`
/ provider switch / barge-in cancel every in-flight fetch + queued source +
unsent text; a stale-gen chunk never plays. `eliana_tts.py` default model →
`eleven_flash_v2_5` (~75 ms TTFB) + `optimize_streaming_latency=3`, both
env-overridable. **Measured live (real ElevenLabs + real gpt-5.6-terra):
first `/api/voice/tts` request 189 ms after the first text delta; first audio
≈ 2.7 s from turn start (vs ≈ 15 s); first audio begins ≈ 3.9 s BEFORE full
generation finishes.** `test_tts_chunker.js` (13 checks).

**4. Browser input smoothness + barge-in (`ui/mic-session.js`, `ui/app.js`).**
`keepListeningDuringTts` now: recognition STOPS the instant Eliana starts
speaking (clean "her turn" handoff, skips the loud first-syllable echo) then
**quietly resumes after `ttsResumeMs` ≈ 550 ms** for barge-in — the constant
stop/start churn during playback that made 2B feel clunky is gone. `sendTurn`
gained an `AbortController` + `cancelCurrentChat()`: a barge-in / rapid send
**abandons the in-flight `/api/chat`** so the new turn starts immediately (2B's
`sending` mutex silently dropped a barge-in turn while turn 1 was still
generating). Live: mid-reply barge-in → audio + queue + in-flight TTS all
cancelled, the new question reached Eliana, her next reply was again ElevenLabs,
no stale audio resumed. **Known limitation:** on the `/api/chat` path the
server's detachable pump still commits turn 1's full reply to canonical history
even though the client abandoned it (it can land after the barge-in reply) —
the `/api/chat` path has no `apply_force_interrupt` equivalent; deferred, it is
cosmetic (the audio/turn behaviour is correct).

**5. 81b5763 preserved** — the transcript-stability endpointing algorithm is
untouched; only the TTS/provider lifecycle around it changed.
`test_voicefix.js` / `.py` / `test_selfecho.js` all pass. **No hidden
speechSynthesis fallback** — Hume/ElevenLabs failures stay explicit.

**Tests** — NEW `test_tts_chunker.js`, `test_mic_intent.js`; updated
`test_voice_listen_during_tts.js` for the resume-after-handoff behaviour.
Regression: `test_voicefix.js/.py`, `test_selfecho.js`, `test_voice_providers.py`,
`test_ui.py`, `test_session_integrity`, `test_consolidation`,
`test_canonical_history`, `test_deterministic`, `test_clm_parse`, `test_affect`
— all pass. Live Chrome (isolated temp memory): ElevenLabs streaming latency
(above), barge-in, global mic intent (ElevenLabs→Hume auto-start, Hume→ElevenLabs
auto-resume, mic-OFF+switch starts nothing), Hume startup trace, Off (0 TTS
requests, text still replies), 2A Session & Data + Personality Profile intact,
0 console errors. (The automation browser's window degenerated to 0×0 late in
the run — the top-bar-clip re-check was not meaningful, but 2B.1 changed no
layout CSS: only `.tb-icon.on.starting/.err` + `.bs-err` were added.)

### Done — CHECKPOINT 2B: explicit voice providers (Hume | ElevenLabs | Off) + Personality Profile (2026-09-03)

**`ui/*` + `eliana_ui.py` + `eliana_memory.py` + NEW `eliana_tts.py`. NO
evaluator / affect / SOUL_PROTOCOL / cognition / routing / avatar-renderer
change (those are CHECKPOINT 3). On `main`.**

**One semantic Eliana, one user-chosen VOICE OUTPUT PROVIDER.** `ui/app.js`
`voiceProvider` ∈ `hume | elevenlabs | off`, persisted in
`localStorage.eliana_voice_provider` (NOT memory), survives session rotation,
default `off`. A compact `Hume | ElevenLabs | Off` segmented control lives in the
Settings popover; the top-bar voice pill always shows the REAL active provider.
`voiceEngine` is now DERIVED from the provider (Hume owns input under `hume`;
browser `SpeechRecognition` under `elevenlabs` / `off`).

- **`voiceOutputMode()`** → `"hume"` (a LIVE Hume EVI session speaks) |
  `"elevenlabs"` (`POST /api/voice/tts`) | `"off"`. **There is NO `browser_tts`
  production mode** — `speechSynthesis` is gone from every path (a dev-only
  `window.__devBrowserSpeak` helper remains, wired to nothing). §12.
- **`setVoiceProvider(next)`** disposes the OUTGOING provider FULLY before
  activating the incoming one: Hume → `stopHume()` + `ElianaHumeVoice.stop()`
  (ws close, mic tracks stopped, AudioContext closed, watchdog cleared);
  ElevenLabs → `disposeEleven()` (AbortController.abort, BufferSource.stop, RAF
  cancel, `endAssistantSpeech`, AudioContext closed when leaving the provider).
  Verified live across `hume→elevenlabs→hume→off→elevenlabs`: no leaked ws, no
  stale playback, no stale provider events, 0 console errors.
- **`eliana_tts.py`** (new non-core leaf) — ElevenLabs REST TTS over `httpx`, no
  SDK. `synthesize_stream(text)` streams `mp3_44100_128` from
  `/v1/text-to-speech/{voice_id}/stream` using the **Mia** voice
  (`ELEVEN_LABS_VOICE_ID_1_MIA`). Model + output format are env-configurable
  (`ELEVEN_LABS_MODEL`, default `eleven_turbo_v2_5`; `ELEVEN_LABS_OUTPUT_FORMAT`).
  **`ELEVEN_LABS_API_KEY` is server-side only** — it is only ever the
  `xi-api-key` request header, never returned in a body/header/log/inspector.
  `status()` reports presence/config, never values.
- **`POST /api/voice/tts`** (`eliana_ui.py`) — takes Eliana's *already-generated*
  reply text + `turn_id`, streams the audio back (`X-Eliana-Turn` echoed,
  `X-Eliana-TTS: elevenlabs`). A config/API/network failure is a clean
  `502 {error}` (never a 500); empty text → 400. Browser (`playElevenLabs`):
  one WebAudio graph, `replyGen` generation guard + `AbortController`; stale
  audio never plays after a newer turn; a provider switch / barge-in aborts it;
  `onended` → `endAssistantSpeech` + phase settle. The analyser RMS feeds the
  SAME `setAudioLevel` the avatar uses.
- **Barge-in during ElevenLabs** — `mic-session.js` gained an ADDITIVE
  `keepListeningDuringTts` option (+ `setListenDuringTts()`); default **false**
  preserves the 05a45db "never transcribe Eliana's own voice" behaviour and all
  its tests. The ElevenLabs provider sets it **true**: recognition keeps running
  during playback, the self-echo guard (05a45db, unchanged) drops pure echo, and
  materially different speech finalizes as a turn → `submitTurn` sees
  `elevenSpeaking` and `disposeEleven("barge-in")` before `sendTurn`. Verified
  live: mid-reply barge-in stopped the old audio, the new question reached
  Eliana, her next reply was again ElevenLabs.
- **Hume failure = explicit, never a silent switch.** `onError` / `onClose`
  (code≠1000) set spoken output OFF and show the failure (pill `Hume ✕`,
  `#voice-note`). NEW **`onDegraded`** watchdog in `ui/hume-voice.js`: a
  finalized `user_message` with no `audio_output` within ~9 s fires a
  "connected but no audio came back — the Custom-LM URL / tunnel is the likely
  cause" state (pill `Hume ⚠`). `hume-voice.js` also tracks a `_diag`
  lifecycle counter (`ws_connected` / `user_message` / `assistant_message` /
  `audio_output` / `playback_started` / `assistant_end` / `hume_error`), exposed
  via `ElianaHumeVoice.diagnostics()`. Server side: `/api/voice/backend` gains
  `hume.clm_diagnostics` (`clm_requests_seen` from `eliana_voice.clm_stats()`) —
  **if the browser Hume socket connects + sends `user_message` but
  `clm_requests_seen` never moves, Hume's servers are not reaching our
  in-process CLM: a stale dashboard tunnel, not a browser bug.** No auto-reconnect.
- **Greeting** — `POST /api/voice/greeting` runs EXACTLY ONE greeting per
  conversational session through the real bootstrap route (`run_chat_turn(...,
  bootstrap=True)` → `executor._run_greeting`), latching
  `state.greeting_emitted` BEFORE dispatch. `ui/app.js maybeSpeakGreeting()`
  calls it once per session id (Hume greets via its own EVI bootstrap instead);
  a provider switch / reconnect / mic toggle can NEVER produce another (server
  latch is authoritative — returns `{skipped:true}`). The greeting is spoken by
  the active provider iff spoken replies are on.
- **Personality Profile** — a READ-ONLY side-nav view ("Profile", between Memory
  and Evaluator) + `GET /api/personality-profile` (`eliana_memory.
  personality_profile()`). Groups the ACTIVE rows of the EXISTING stores
  (`user_model` / `relationship` / `self_model` / `memories` + open threads +
  narrative) — **NO new store, NO LLM call, NO embeddings** (retrieval vectors
  stripped; `source_turn_ids` reduced to a count). Each row carries a
  plain-language `strength` (`hypothesis` / `supported` / `established`) plus
  confidence / stability / observation & contradiction counts. Retired /
  superseded rows are filtered (retirement is a hard delete anyway). Viewing
  mutates nothing; the panel refreshes after evaluator / consolidation / session
  changes. §13.
- **Shared speaking state** — the top-bar pill, `#bs-*` strip, `#voice-note`,
  and the avatar all read the real active provider + `elevenSpeaking` /
  `humeDegraded` / `humeFellBack`; `reflectVoiceUI` / `refreshVoicePill` are the
  single update points. Hume `onPhase` and the WS `applyPhase` still both write
  `app.dataset.phase` (a pre-existing minor entanglement, left for a later pass).

**2A preserved:** Session & Data reachable, End Session consolidates once, Wipe
Current Session skips consolidation, provider preference survives session
rotation, exactly one greeting per new session (re-verified in
`test_voice_providers.py` + live).

**Tests** — NEW `test_voice_providers.py` (real uvicorn; generation / evaluator
/ consolidation / the ElevenLabs HTTP call mocked): provider status shape, the
Hume CLM diagnostic, `/api/voice/tts` (audio out, 502-not-500 on error, 400 on
empty, key never in the response), `/api/voice/greeting` exactly-once + provider
switch can't re-open it, `/api/personality-profile` (no vectors, retired rows
filtered, viewing mutates nothing), + the 2A Session/Data regression. NEW
`test_voice_listen_during_tts.js` (mic-session `keepListeningDuringTts` default
vs ElevenLabs vs runtime toggle vs mic-OFF-wins). Regression — `test_voicefix.js`
/ `test_voicefix.py` / `test_selfecho.js` / `test_ui.py` / `test_session_integrity`
/ `test_consolidation` / `test_canonical_history` / `test_deterministic` /
`test_clm_parse` / `test_affect` / `test_turn_taking` / `test_thinking_escalation`
— all pass. **Live Chrome** (isolated temp memory, real ElevenLabs + real
gpt-5.6-terra): provider selector visible; ElevenLabs → 0 Hume sessions, 5
consecutive voice turns each with exactly 1 `/api/voice/tts` synthesis, no
duplicate audio, no self-echo turns, mic usable across turns, barge-in stopped
old audio and reached Eliana; Hume → `getUserMedia` denied in the automation
sandbox → explicit `Hume ✕` failure, NO silent fallback, no leaked socket; Off →
0 TTS requests, text cognition still replies; Personality Profile populated from
the live stores, no vectors, no mutation; 0 console errors throughout.

**Live Hume CLM/tunnel: still EXTERNAL-BLOCKED** — the automation browser has no
microphone permission for `127.0.0.1:8770`, so a real EVI session can't be
opened here, and `clm_requests_seen` stayed 0. The "Hume connects, CLM request
reaches `/hume/chat/completions`, `audio_output` arrives" proof still needs the
user's hardware + a live public tunnel in the Hume dashboard config. The new
watchdog + `clm_diagnostics` make that boundary obvious when it is exercised.

### Done — CHECKPOINT 2A: top-bar layout fix so Session & Data is reachable (2026-09-03)

**`ui/index.html` + `ui/styles.css` + a 2-line `ui/app.js` tweak. NO backend /
cognition / evaluator / affect / voice / avatar / prompt change. On `main`.**

The audit (CHECKPOINT 1) found the Session & Data menu — and the settings gear,
and the top-bar mic / TTS toggles — were *rendered but horizontally clipped*:
`.top-bar` was a single non-wrapping flex row whose content (`Mode` + `Status` +
waveform + `.tb-right` = model pill + voice pill + 4 × 32 px icons ≈ 700 px)
overflowed the ~490 px centre column, and `.col-center` is `overflow:hidden`, so
the rightmost icons (incl. `#session-toggle`) landed 80–160 px outside the
visible box and were unclickable. Backend / endpoints / DOM / handlers / the menu
itself were all correct — only the trigger was unreachable.

Fix (presentation only):
- `.top-bar` is now `flex-wrap:wrap` with a row-gap; `.tb-right` is
  `flex-wrap:wrap; justify-content:flex-end` — the control cluster drops to its
  own right-aligned second row when the bar is narrow, and its own children wrap
  only as a last resort. Nothing is ever clipped or hidden.
- `.tb-wave` became a flexible spacer (`flex:1 1 80px; min-width:0`) — it grows to
  push the controls right on a wide bar and is the first thing to collapse when
  space is tight; it can never force a control offscreen.
- `.tb-group` values may compress (`flex:0 1 auto`, ellipsis) before the bar
  wraps. Pills get `min-width:0; max-width:220px` + ellipsis on the inner text;
  `#model-pill` gets a full-text `title` (set in `app.js applyState`).
- `#settings-pop` / `#session-pop` moved *inside* `<header class="top-bar">` (its
  positioned box) and re-anchored `top:calc(100% - 4px); right:22px` so they sit
  just under the bar whether it is one row or two. All handler / outside-click
  logic is unchanged (ID lookups, `.contains`).
- Session/Data **wording** clarified (backend APIs + `data-act` values
  unchanged): "New Session" → **"End Session & Start New"** (the consolidation
  boundary), "Clear Current Session" → **"Wipe Current Session"** with the hint
  "discard this session without learning from it — no consolidation, no capsule";
  Clear Memories / Clear All hints made accurate to the real wipe scope. The
  `clear` confirm dialog now states it does not consolidate.

`rotate_session` / `clear_session` / `wipe_data` / `eliana_memory.wipe` /
`eliana_consolidation` are **untouched** — the audit already verified their
semantics and `test_session_integrity.py` covers them. No new memory store, no
"personality fragment" store (the abstraction already lives in
`user_model` / `relationship` / `self_model` / `memories`). Stale orphaned
`eliana_memory/user_model.jsonl.tmp` (interrupted atomic write, never read by any
recovery path — `_read_jsonl` only reads the real file, `wipe()` already tidies
stray `.tmp`s) removed manually.

Verified: `node -c` all UI JS; `test_ui` / `test_session_integrity` /
`test_consolidation` / `test_canonical_history` / `test_deterministic` all pass;
live Chrome at 1536 / 1366 / ~1200 px centre-column widths — Session & Data,
settings, mic, TTS all on-screen and clickable (`getBoundingClientRect` inside
`.col-center` bounds), menu opens on click with all four actions, no horizontal
page overflow; End Session & Start New and Wipe Current Session exercised live
from the visible menu.

### Done — branch consolidation: everything on `main` (2026-09-03)

**No code change — a git integration.** The project was spread across parallel
feature branches; it is now ONE canonical runnable branch.

- Topology found: `evaluator-upgrade` was a strict linear descendant of
  `integrated-eliana` → which was a strict descendant of `session-integrity`
  (← `voicefix` ← `main`) merged with `avatar-animation` (A1–A4). `main`
  (`fc47f1f`) was an ancestor of all of it.
- Integration = **`git merge --ff-only`** `main` → `evaluator-upgrade`
  (`fc47f1f..25041f4`, 21 files, +3202/−279). ZERO conflicts, zero cherry-picks,
  nothing stranded (`git rev-list --count main..<branch>` = 0 for every branch).
- The 5 now-redundant local branches (`avatar-animation`, `voicefix`,
  `session-integrity`, `integrated-eliana`, `evaluator-upgrade`) were **deleted**
  (`git branch -d` — all merged). The 5 checkpoint tags
  (`avatar-baseline-v0`, `avatar-cp1..cp4`) are **kept** — rollback preserved,
  and every deleted branch's tip is still reachable from `main`.
- `main` is ahead of `origin/main` (not pushed — the user's call).
- **Invariant going forward:** `main` = the newest complete Eliana. Do NOT create
  feature branches; commit to `main`. The two 2026-09-03 voice checkpoints below
  (`81b5763`, `05a45db`) are already on `main`.

### Done — voice stability checkpoint: self-echo, output ownership, restart backoff (2026-09-03)

**On `main`. `ui/mic-session.js` + `ui/app.js` + `ui/hume-voice.js` +
`eliana_voice.py` + `eliana_ui.py`. NO cognition / evaluator / avatar / prompt /
memory-schema change. The `81b5763` transcript-stability endpoint fix is
preserved (re-verified live + `test_voicefix.js`).**

**1. Eliana hearing her own output.** On speakers the mic re-captured Eliana's
TTS/EVI audio → it was transcribed → submitted as a `Youvoice` turn
(`"It's accidental deadpan comedy."` → `"Youvoice: Its accidental deadpan
comedy."`). **Exact source, traced:** in Hume mode Hume's own server-side VAD/STT
transcribes the residual echo (browser `echoCancellation:true` is imperfect at
speaker volume) and calls OUR CLM directly with it as the newest user message —
so a browser-side filter alone can't stop it.
- **Server-side (authoritative for Hume):** `eliana_voice._strip_self_echo` in
  `_extract_user_turn` — if the newest user message echoes the assistant message
  IMMEDIATELY before it (positional; a deliberate later repeat has turns in
  between and is kept), `chat_completions` suppresses the turn like a repeat
  bootstrap — empty stream, no `TurnContext`, no observer, no cognition, no
  canonical commit. Token-sequence overlap (apostrophe/typo tolerant), never
  byte-equality. Pure echo → suppressed; echo + real continuation → only the
  novel remainder becomes the turn.
- **Browser (display + fallback path):** `ElianaVoiceText.stripSelfEcho` +
  `registerAssistantSpeech`/`endAssistantSpeech` (a short-lived, TEMPORAL
  reference to what Eliana actually spoke — active only WHILE her audio plays +
  a ~1.6 s tail; a deliberate repeat AFTER the window is accepted). Wired into
  the Hume `user_message` handler (keeps the "You: …" hint clean) and into the
  browser Web-Speech `sanitize` chain (keeps echo out of the buffer / `sendTurn`
  / `/api/chat`). `eliana_ui.run_chat_turn` has the same server check for the
  `/api/chat` fallback path.
- Genuine BARGE-IN (materially different words while she speaks) is unaffected.

**2. Hume output ownership / "another voice speaks instead".** The two engines
were mutually exclusive by design but a Hume drop silently flipped to
`browser_webspeech` and browser `speechSynthesis` then spoke — with the UI still
implying Hume.
- `voiceOutputMode()` — exactly one owner per assistant turn: `"hume"` (live EVI
  session speaks via `audio_output`) | `"browser_tts"` | `"off"`. `speakReply()`
  **no-ops unless the owner is `browser_tts`** → browser TTS can never
  double-speak a Hume-owned turn.
- `startHume()` calls `micSession.disableMic()` (Hume owns mic AND output — the
  Web-Speech session can't also capture / submit / speak).
- A Hume drop is now VISIBLE: `humeFellBack` → pill `voice · browser (Hume
  dropped)`, `#voice-note` explains it, tap-to-reconnect. A broken Hume
  connection is never masked by working fallback speech.
- `ui/hume-voice.js` tags each `audio_output` chunk with `_outputGen` (bumped on
  every new `user_message` / `user_interruption`) and drops stale-gen chunks —
  a late chunk can't play over/after a newer turn; re-checked after the async
  decode.

**3. Restart backoff.** A SpeechRecognition that ends/errors immediately with no
result (mic permission denied / no device) spun: `start → onerror → maybeStart →
start …` (6600+ log lines / CPU spin). Now: 4 "hollow" starts in a row, or a hard
`not-allowed`/`audio-capture`, → `cooldownUntil` (5 s / 30 s); `snap().micStalled`
+ a `#voice-note` warning; an explicit `enableMic()` clears it; a real result
resets the counter.

**Hume/tunnel config (§8):** `HUME_API_KEY` / `HUME_SECRET_KEY` / `HUME_CONFIG_ID`
(`d0d3220b…`) all set and clean (python-dotenv strips the CRLF/space); token
endpoint `POST /api/voice/hume/token` is wired. **There is NO tunnel-URL env
var** — the public CLM URL lives ONLY in the Hume dashboard config
(`HUME_CONFIG_ID`). If the browser Hume path connects but Eliana never speaks,
the most likely cause is that config's CLM URL pointing at a stale/absent public
tunnel to `/hume/chat/completions` (an operator step — still never done live;
CLAUDE.md "Hume Voice Integration"). Not a browser-pipeline bug.

**Tests:** `test_selfecho.js` (new — 18 checks: G–M + window semantics),
`test_voicefix.py` (+12 self-echo checks incl. CLM integration: echo turn →
empty completion / no canonical turn / observer never sees it; echo+continuation
→ only the remainder), `test_voicefix.js` (+backoff: hollow-start cooldown, hard
error, real-result reset). Regression: `test_clm_parse`, `test_deterministic`,
`test_canonical_history`, `test_session_integrity`, `test_consolidation`,
`test_evaluator_reasoning`, `test_affect`, `test_thinking_escalation`,
`test_turn_taking`, `test_aec*`, `test_ui` — all pass.
**Live browser (Chrome, `?vdebug`):** self-echo dropped end-to-end (0 `/api/chat`,
timer never armed); CLM self-echo suppressed (`[CLM SELF-ECHO] … -> ''` → empty
SSE); `voiceOutputMode()` correct; `speakReply` skips browser TTS when Hume owns
(0 `speechSynthesis.speak`); backoff stops the spin (6600 → 3 console lines);
endpointing regression intact (interim-only + repeats → one turn); Session &
Data + avatar cp4 present; 0 console errors.
**Requires the user's hardware (cannot run here — no mic / speakers / tunnel):**
§11 physical acceptance and the 5-consecutive-Hume-turns test — Hume EVI needs a
public tunnel to the in-process CLM.

### Done — browser-voice endpointing rewrite: transcript stability, not onend (2026-09-03)

**`ui/mic-session.js` + small `ui/app.js` / `ui/hume-voice.js` wiring only. NO
backend / cognition / evaluator / avatar / prompt change. On `main`.**

Live-reproduced bug: with the browser Web Speech fallback, a recognized
utterance ("Hello, how are you today?") showed as a pending preview and **never
committed** — no `Youvoice` bubble, `/api/chat` never fired, Eliana never heard
it. Root cause: the silence/endpoint timer was created only in
`recognitionEnded()` / `recognitionError()` and cancelled on every
`recognitionResult()`. So finalization was gated on `SpeechRecognition.onend` +
`isFinal`. Chrome (`continuous:false`) routinely keeps a session alive
delivering INTERIM results only and either never fires `onend` or fires it with
no final — so `buffer` stayed empty, no grace timer was ever armed, and the
preview sat forever. Repeated identical interim callbacks also each cancelled
the (never-armed) timer.

Fix — endpointing is now **transcript stability + silence**, computed on every
result, never from recognition lifecycle:
- `candidate = mergeText(buffer, interim)`; when the NORMALIZED candidate
  actually CHANGES, (re)arm a `graceMs` (~1 s) silence timer + record the change
  time. The SAME normalized candidate again → do NOT touch the timer (#10).
- a recognition restart / `onend` does NOT reset the silence clock (an engine
  cycle is not new speech).
- timer fires with a non-empty candidate → finalize + `sendTurn(..,"voice")`
  exactly once (`utteranceGenerationId` voids a stale fire; a per-activation dup
  guard absorbs trailing echo finals; a fresh activation after a completed
  submit clears it so the next sentence submits with the mic untouched).
- `onend` folds about-to-be-discarded interim into the buffer (`promoteInterim`)
  so a mid-sentence pause keeps the first half; a restart that re-hears words is
  overlap-merged (`mergeText`), never duplicated.
- `isFinal` is used when it arrives but is never required.
- greeting-control text + trailing `{prosody}` annotations are stripped
  (`window.ElianaVoiceText.cleanTranscript` — the same helpers `ui/hume-voice.js`
  uses, now exported) before preview / buffer / `sendTurn` / canonical commit;
  `sendTurn` re-strips voice turns as a last line of defense.
- `mic OFF` still means OFF: `recognitionResult` bails while `!micWanted`;
  `disableMic` bumps `gen`, kills timers, drops the buffer.
- `postPartial` / `postVoiceState` fetches `.catch(()=>{})` (kill unload-race
  unhandled rejections).

**Tests:** `test_voicefix.js` rewritten around transcript-stability (A
interim-only-no-onend submits; B repeated partials can't hang; C/C2/C3
mid-pause + interim promotion + overlap-merge dedup = one turn; D mic-off;
E TTS independence; F no dup / new turn after reply; G hold-release; H
bootstrap+prosody strip). **Live browser (Chrome, `?vdebug`):** interim-only
"Hello, how are you today?" + 6 identical repeats → 1 `/api/chat` after ~1 s,
Eliana replied, mic stayed listening; a 2nd sentence with a 0.6 s mid-pause
submitted as ONE clean turn; mic-OFF stayed OFF; 0 console errors.
`test_voicefix.py` / `test_clm_parse` / `test_ui` / `test_session_integrity` /
`test_deterministic` / `test_canonical_history` / `test_evaluator_reasoning` /
`test_consolidation` all still pass.

### Done — conversational evaluator upgrade: evidence hierarchy (2026-09-02)

**`eliana_evaluator.py` only. The JSON output schema, all six memory-maintenance
responsibilities' stores, the affect mechanics (`eliana_affect`), and the
Thinking / Task evaluators are UNCHANGED. Branch `evaluator-upgrade`.**

- **History window** — was an implicit `history[-5:-1]` (4 previous exchanges).
  Now an explicit constant `eliana_evaluator.CONV_EVAL_HISTORY_EXCHANGES`
  (`ELIANA_EVAL_HISTORY_EXCHANGES` env), **default 6**. The just-completed turn
  is still supplied separately as CURRENT USER MESSAGE / ELIANA'S RESPONSE.
  Deliberately NOT larger — 6 recent exchanges + retrieved long-term context is
  enough; the fix is reasoning, not history volume. Thinking / Task keep their
  own smaller windows (unrelated).
- **Main failure fixed — circular relationship-model reinforcement.** Live
  failure: repeated abrasive insults (`"fucking useless bot lol"`) were graded
  as playful testing with high amusement / near-zero irritation, partly because
  a stored relationship note already said *"the user tests Eliana"*. The
  rewrite makes a stored belief a **PRIOR, never evidence that re-validates
  itself**:
  - **Responsibility 7.A EVIDENCE HIERARCHY** — five tiers: (1) the current
    message + response, (2) the immediately preceding local conversation, (3)
    directly established facts / explicit norms, (4) the retrieved user +
    relationship models as **fallible priors**, (5) previous evaluator feedback
    as the **weakest source** — and explicitly NOT evidence about the user's
    intent / personality / relationship (only a check on whether Eliana fixed a
    prior behavioural problem). Named **NO CIRCULAR REINFORCEMENT** rule with
    the exact "the model says X → so this is X → so this confirms X" pattern
    spelled out and forbidden.
  - `_build_evaluator_input` relabels the input into `TIER 1-2 · DIRECT
    EVIDENCE` / `TIER 3-4 · PRIORS (fallible)` / `TIER 5 · WEAKEST SOURCE`, each
    prior marked "never re-confirm itself".
  - the **shared** memory-maintenance block (user model + relationship) gets the
    same rule: an existing entry strengthens ONLY on fresh independent evidence
    from the current interaction; a single ambiguous exchange almost never mints
    a stable pattern; do not store `"the user's insults are playful testing"`
    unless actually established.
- **Responsibility 7 reorganised** (was ~15 flat, locally repetitive rules)
  into **A evidence hierarchy · B interaction interpretation · C Eliana
  response · D affect · E durable cognition · F scoring**. Every prior concept
  preserved (relational intelligence, epistemic precision, autonomy, pride,
  intelligent defense, expressive force, humor, empathy accuracy, grounding,
  continuity, causal grounding, naturalness, affect separation). New /
  strengthened:
  - **B: separate FOUR things** — surface act / likely intent / user affect /
    Eliana affect. They may disagree: testing intent + abrasive language
    co-occur; `"lol"` is weak evidence and does not neutralise several insults;
    under uncertainty prefer *"abrasive surface; testing intent plausible"* over
    *"playful testing"*; omit unsupported affect dimensions.
  - **C: STALE MOTIF** — detect repeated-bit continuation, canned
    internet-sassy cadence, compulsive comeback reflex, wit that stopped
    responding to new information (the `hypothesis → prosecution → allegation →
    your honor` example); performed vs expressed personality; target is
    **SELF-DIRECTED** behaviour, not max aggression or max agreeableness.
    AUTONOMY ≠ reflexive disagreement; PRIDE ≠ a comeback to every insult.
  - **D: honest affect, not for the avatar.** Mixed Eliana affect
    (amusement + irritation + pride at once) is normal; intellectually
    recognising a test does not imply neutrality; do NOT manufacture irritation
    just because an insult occurred; USER estimate conservative + current-words-
    primary; relationship history contextualises, never overrides.
  - **F: explicit calibration bands** — 0.50 ordinary … >0.95 rare;
    `response_quality` = "did it work for THIS moment" not "was there a good
    line"; `agi` = "did a self-directed person make a context-sensitive
    judgment" not "did she resist the user"; `social_signal` heavily weighs
    surface-vs-inferred-intent; a clever comeback can score mediocre `agi` if
    repetitive / canned / ungrounded.
- **Tests** — `test_evaluator_reasoning.py`: Part 1 (55 structural checks, no
  API) + Part 2 (10 real-evaluator scenarios, gated on `OPENAI_API_KEY`,
  asserting the reasoning distinction not hardcoded values). Live Part 2 result:
  the transcript case → mixed user `amusement 0.42 + irritation 0.28`, no
  "playful testing" pattern minted; relationship-prior-vs-hostile → prior does
  not override; prior-evaluator-"playful"-vs-hostile → not inherited (`anger
  0.72`); stale courtroom motif → `humor 0.24` + failure flagged; legit
  correction → `agi 0.84 / phi 0.96` (no sycophancy penalty); genuine running
  joke → `social_signal 0.95` (history correctly helps). Regression:
  `test_evaluator_model`, `test_affect`, `test_consolidation`,
  `test_deterministic`, `test_canonical_history`, `test_session_integrity`,
  `test_voicefix`, `test_clm_parse`, `test_turn_taking`, `test_ui`,
  `test_thinking_escalation`, `test_aec*` — all pass. `test_personhood_sharp.py`
  (real Terra + real evaluator, L–W + evaluator-consistency) — **ALL PASS**,
  incl. scenario S: a generic "sassy AI" comeback scored `response_quality 0.34
  / agi 0.48 / humor 0.22` vs a grounded one at `0.82 / 0.86 / 0.72`.
  `test_personhood.py` evaluator asserts all pass (its one generation-side
  failure — scenario G, "Ship of Theseus is a…" phrasing — is a pre-existing
  generation flake, ~1-in-4, not in the evaluator path; re-rolls confirmed).

### Done — session integrity + session-memory lifecycle (2026-09-02)

**Branch `session-integrity` off `voicefix` (so it carries the voicefix fixes).
NEW module `eliana_consolidation.py` (11th core-ish leaf). NO change to Eliana
prompts / personhood / the evaluator's response scoring / the avatar / the PNG /
routing / the Hume protocol.**

**1. Voice/session regressions.** The reconnect/concat/repeat greeting bugs were
already fixed on `voicefix` (see that entry — `_extract_user_turn` decides
bootstrap from the newest message only, prefix-aware, `has_assistant`-independent;
`ElianaState.greeting_emitted` latches once per backend session). This
checkpoint adds:
- **Prosody leak fixed at the boundary.** A trailing `{…}`/`[…]` vocal-affect
  annotation Hume can append (`"…random. {slightly calm, bored}"`) was reaching
  the browser "You:" hint and could reach canonical text on non-CLM paths.
  `eliana_history.strip_prosody_tail()` (precise — only strips a bracketed block
  that actually looks like a prosody annotation: a `Name: 0.x` score or affect/
  intensity vocabulary; leaves `"the set is {a, b, c}"` alone) is now applied in
  `commit_user()`; `ui/hume-voice.js` `cleanTranscript = stripProsody(stripBootstrap(raw))`
  before `onUser`/`onPartial`. The CLM path's `_split_transcript_and_prosody`
  (structured prosody kept as side-channel) is unchanged.
- **Duplicate-delivery guard.** A byte-identical utterance arriving < ~2 s
  (`ELIANA_DUP_DELIVERY_WINDOW`) after a turn already in-flight / just committed
  is a re-delivered request (Hume/network retry), not the user repeating
  themselves — `register_incoming_turn` marks it `superseded` (empty SSE, no
  generation, no second canonical turn). A genuine later repeat is still a new
  turn.

**2. Session state model.** ONE `--ui` backend process now runs many
conversational SESSIONS without restarting. Each `CanonicalTurn` carries
`meta.session_id`; `ConversationHistory._load` loads ONLY the newest session's
turns as the working history (prior sessions stay in `canonical_history.jsonl`
as an archive; a restart resumes the current session). `ElianaState` gains
`session_id` / `session_started_at` (mirrors `history.session_id`).
`executor.rotate_session / clear_session / wipe_data` are the orchestration;
`ConversationHistory.start_new_session / clear_current_session / frozen_snapshot`
are the ledger primitives; `_rewrite`/`clear_current_session` preserve archived
(other-session) rows.

**3. Session / Data controls** — a top-bar "Session & Data" menu
(`#session-toggle` → `#session-pop`) + 4 endpoints, all on the ONE in-process
Session (backend never restarts). Destructive confirmations are enforced
server-side (exact confirm string in the POST body), not just in the dialog:
- `POST /api/session/new` — freeze the completed session → **one** off-path
  consolidation call → save a capsule → clear transient state → new session id +
  `greeting_emitted=False` (the new session gets exactly one fresh greeting).
  Long-term memory preserved; consolidation failure is non-destructive.
- `POST /api/session/clear` — discard the visible conversation + the current
  canonical session (memory AND file) + transient buffers. **NO consolidation,
  NO long-term erase**; the discarded conversation does not resurrect into memory.
- `POST /api/data/clear-memories` `{confirm:"CLEAR MEMORIES"}` — delete
  memories / user-model / narrative / relationship / self-model / pending-threads
  / affect. Keeps the current conversation + canonical history + config + keys.
- `POST /api/data/clear-all` `{confirm:"DELETE EVERYTHING", confirm2:"I AM SURE"}`
  — every durable conversational artifact (adds canonical history, session
  capsules, thinking state, last evaluation) **and** clears the live session.
- Centralized in `eliana_memory.wipe(scope)` — the ONLY code that erases
  persistent Eliana data; it **refuses any path not directly inside
  `eliana_memory/`** (never `.env`, config, prompts, `.claude/`).

**4. Smart post-session consolidation (`eliana_consolidation.py`).** *The
transcript is EVIDENCE. Persistent memory is CURATED STATE.* One off-path LLM
call (evaluator model, `gpt-5.6-terra`) reads the completed canonical session +
a bounded sample of every existing store and returns **structured operations
only** — the model never writes files. `apply_operations()` maps them onto
`eliana_memory` primitives:
- ops `ADD | UPDATE | REINFORCE | WEAKEN | SUPERSEDE | RESOLVE |
  DELETE_IF_OBSOLETE | NO_CHANGE` (WEAKEN is a new `eliana_memory` action;
  SUPERSEDE on an atomic memory = `retire_memory(old)` + add new).
- evidential types `explicit_user_statement | joint_decision | eliana_observation
  | strong_inference | weak_inference | system_observation`. **HARD GUARDS:**
  `weak_inference` / `system_observation` can NEVER ADD a durable fact
  (→ skipped); an inferred motive / psychology candidate (`_MOTIVE_RE`) is
  blocked unless the evidence is an explicit statement.
- prefers UPDATE/SUPERSEDE over duplicate rows (the memory layer's own
  similarity-dedup + stable-belief protection still apply on top).
- also emits the **previous-session capsule** (`what we were doing / what
  materially changed / where things ended / what likely matters next`) → last 8
  kept in `eliana_memory/session_capsules.jsonl`; `eliana_context` surfaces the
  latest one as a "PREVIOUS SESSION" block for the first ~6 turns of the next
  session (immediate continuity, separate from durable memory).
- failure is non-destructive: on any error no ops apply, memory is untouched,
  the new session still starts.

**Files:** `eliana_consolidation.py` (new), `eliana_history.py` (session_id in
`meta`, session-scoped load + lifecycle methods, prosody strip),
`eliana_memory.py` (`wipe`/`store_counts`, capsule store, `weaken`/`retire_memory`
/`weaken_memory`), `executor.py` (`ElianaState.session_id`; `rotate_session` /
`clear_session` / `wipe_data`; duplicate-delivery guard),
`eliana_conversational.py` (`reset_caches`), `eliana_ui.py` (4 endpoints,
`_reset_ui_transient`, `session` block in `ElianaUIState`), `eliana_context.py`
(capsule block), `ui/{index.html,styles.css,app.js}` (menu),
`ui/hume-voice.js` (prosody strip). **Tests:** `test_session_integrity.py` (16
acceptance items, isolated temp store, consolidation + greeting stream mocked) +
`test_voicefix.js` (mic/endpointing). Regression: `test_clm_parse`,
`test_voicefix.py`, `test_canonical_history`, `test_consolidation`,
`test_deterministic`, `test_turn_taking`, `test_ui` — all pass.
**Manual live check still needed:** a real Hume EVI mic session (one greeting on
connect, none on refresh/toggle; prosody never shown); and — per the request —
running **Clear All Stored Eliana Data** on the currently contaminated live
stores (the mechanism is verified in isolation; the real wipe is left for the
user to trigger since it is irreversible on ~10 MB of real history/memory).

### Done — voicefix: bootstrap / endpointing / mic ownership (2026-09-02)

**Small isolated voice/UI repair from a live test. Branch `voicefix` off `main`
(separate from the avatar checkpoints — `avatar-cp3` untouched). NO change to
Eliana prompts / personhood / evaluator / memory / the avatar / the PNG / the
Hume protocol.** Three bugs, three root causes:

1. **Greeting bootstrap leaked / repeated / showed as a "You" message.**
   *Root cause:* `eliana_voice._extract_user_turn` only recognised Hume's
   synthetic `"Speak your greeting to the user."` as a bootstrap when there was
   **no assistant message in the payload** (`not has_assistant`). On every EVI
   RECONNECT (page refresh, mic toggle, network blip) Hume re-injects that
   instruction as a fresh newest user message **while also resending the prior
   assistant greeting** — so `has_assistant` was true, the re-injected
   instruction was treated as real speech, generated a reply, and was committed
   as a canonical USER turn (fed to memory + evaluator). The reconnect
   suppression (`is_bootstrap and any(assistant in history)`) never triggered
   because `is_bootstrap` was already false.
   *Fix:* bootstrap is now decided **only from the newest message** (exact match
   OR bootstrap-prefix, via new `_strip_bootstrap`), independent of
   `has_assistant`. A bootstrap-instruction **prefix glued onto real speech** is
   stripped — only the real remainder becomes the transcript. And the greeting
   is now latched **once per backend session**: `executor.ElianaState.
   greeting_emitted`, set by the CLM adapter **before** it dispatches the
   greeting (race-proof against a reconnect landing mid-greeting); every later
   bootstrap returns an empty completion with **no TurnContext, no observer
   notification, no cognition, no canonical commit**. `ui/hume-voice.js`
   `stripBootstrap` was aligned to strip every bootstrap-phrase variant as a
   prefix too (browser-side defense). Also fixed a pre-existing double-decrement
   of `_clm["active"]` on the suppression path.
2. **Voice endpointing too aggressive — a natural pause submitted an unfinished
   sentence.** *Root cause:* `ui/app.js` treated `SpeechRecognition.onend` (which
   `continuous:false` fires after every utterance / short pause) as a semantic
   end-of-turn and submitted immediately. *Fix:* new `ui/mic-session.js`
   (`createMicSession`) — final fragments accumulate in a `buffer`; on `onend`
   with buffered text it starts a **deterministic ~1 s silence grace** (tunable
   `graceMs`, no LLM) AND restarts recognition so resumed speech appends to the
   SAME buffer; only if the silence persists is the turn submitted, **exactly
   once**. Resumed speech (`recognitionStarted`) cancels the pending submit.
3. **Mic OFF didn't stay OFF.** *Root cause:* `applyState` did
   `micWanted = !!it.voice_mic_on || micWanted` — a WS/server snapshot (another
   client, or stale `_LIVE`) could turn the mic back on, and `|| micWanted` made
   it sticky-on; recognition `onend` / TTS-completion also auto-restarted it.
   *Fix:* `MicSession` keeps **three explicitly separate** concepts — `micWanted`
   (user intent — ONLY an explicit user action changes it), `recognizing` (an SR
   session is live), `ttsSpeaking` (Eliana's TTS is playing). Recognition
   (re)start happens ONLY when `micWanted`; `disableMic()` stops recognition,
   cancels every pending restart/submit timer, drops the half-spoken buffer, and
   stays off until `enableMic()`. `applyState` no longer touches mic/TTS intent
   (the browser client owns its own session prefs). Spoken Replies (`ttsWanted`)
   is fully independent — Eliana still speaks with the mic off.

**Files:** `eliana_voice.py` (`_strip_bootstrap` + `_BOOTSTRAP_PREFIX_RE`,
`_extract_user_turn` bootstrap detection, once-per-session latch),
`executor.py` (`ElianaState.greeting_emitted`), `ui/mic-session.js` (new —
`createMicSession`), `ui/app.js` (wire MicSession to the DOM + SpeechRecognition;
`applyState` no longer overrides mic/TTS; `speakReply` drives `ttsStarted/
ttsEnded`; Hume start/stop no longer poke a shared `micWanted`), `ui/hume-voice.js`
(`stripBootstrap` prefix variants), `ui/index.html` (load `mic-session.js`).
**Tests:** `test_voicefix.py` (backend — bootstrap once / reconnect-storm
suppressed / never a USER turn / concat-strip / real turn after unaffected),
`test_voicefix.js` (Node unit of `createMicSession` — pause+resume → one turn,
mic-off-stays-off, TTS-independent-of-mic, no dup submit, hold-release).
`test_clm_parse.py` / `test_turn_taking.py` / `test_ui.py` / `test_deterministic`
/ `test_canonical_history` / `test_consolidation` all still pass.
**Manual live check still needed:** a real Hume EVI mic session over a tunnel —
confirm one greeting on connect, none on refresh/toggle; the ~1 s Web-Speech
grace against real speech cadence (tune `graceMs` in `app.js` if needed).

### In progress — avatar animation phase, Track A (2026-09-02)

**Frontend-only, fully reversible. NOTHING in cognition / affect / evaluator /
memory / voice / routing / prompts / `eliana_ui.py` changes. The `avatar_state`
JSON contract and the `AvatarController → pose` channel NAMES are frozen (values
/ curves may improve; new channels may be added).** See "Avatar Animation Phase"
for the full plan, boundary, and checkpoint/rollback strategy.

- **A0 — baseline preserved (done).** Stray `[p]` typo in a `CLAUDE.md` test
  note reverted. Tag **`avatar-baseline-v0`** at the pre-animation `main` HEAD
  (instant full rollback point). Branch **`avatar-animation`** created off it;
  all Track-A work lives there. `main` stays pristine until a deliberate merge.
- **A1 — layered breathing + non-repeating idle variance (done).** In
  `ui/avatar.js`, `AvatarController.update()` ONLY: the single `sin(t*1.3)`
  breath became a layered breath (slow primary + small faster secondary + a
  very-low-frequency amplitude envelope so breath DEPTH itself varies; `thinking`
  still slows it); `sway` / `microNod` became 3-term incommensurate-frequency
  sums (cheap value-noise) so the horizontal drift + micro-nod never visibly
  loop; a **postural "settle"** every ~12–25 s injects a small eased offset into
  `headTx/headTy/headRoll` that decays over ~1.5 s (a weight shift — the cue
  that most reads as "alive"). No new `pose` channels, no renderer change, no
  CSS change, no contract change. `reduced-motion` keeps its `0.12` clamp. The
  affected channels (`breath`, `headTx`, `headTy`, `headRoll`) are the ones
  `ImagePortraitRenderer` already consumes, so it shows on the real portrait;
  the PNG is pixel-identical (renderer only transforms the element). Verified:
  `node -c ui/avatar.js` + `test_ui.py` (contract green). Commit + tag
  `avatar-cp1`.
- **A2 — distinct per-phase posture + timing (done).** `ui/avatar.js` only: a
  new `PH` signature table + `AvatarController` (constructor + update + pose
  fold) + `ImagePortraitRenderer` `phaseScale`/ease. `php.*` are internal and
  fold into the existing `headTx/headTy/headRoll/breath` channels — no
  `pose`/`avatar_state` change, no CSS, no procedural face. Each phase gets its
  own eased whole-figure signature: LISTENING leans toward the user + lifts,
  scale 1.020 (snaps in, tau 0.09), livelier, more frequent weight-shifts;
  THINKING settles back + goes still (motion amp ×0.55), scale 0.990 (sinks
  slowly, tau 0.022), away-tilt, holds a pose (settle cadence ×2.3), slow deep
  breath; SPEAKING present + forward, amp ×1.14; IDLE neutral/calm. Phase
  transitions eased (`this.php` → `PH[phase]` at tau 0.7) so a mode change reads
  as moving into a posture, not a snap. `phaseScale` spread widened ±0.6 % →
  ±1.0 % (still inside the `.ap-figure` bleed inset); `reduced-motion` damps it
  to ±0.4 % and zeroes the motion. Verified: `node -c`; headless stats sim
  (140 s × 4 phases — all distinct, transitions eased < 0.003, rm frozen);
  `test_ui.py` ALL PASS; live Chrome — scale spread 0.991↔1.021 confirmed,
  screenshots show a clear lean-in / sit-back difference, PNG pixel-identical,
  0 console errors. Commit + tag `avatar-cp2`.
- **A3 — readable whole-figure motion + affect-energy response (done).**
  `ui/avatar.js` only. cp1/cp2 review feedback was "I don't see much
  difference" — the motion sat below the perception floor. A3 raises it to
  clearly readable and makes affect *energy* visibly change the motion.
  Renderer: affect-energy `amp` band `lerp(0.7,1.25)` → `lerp(0.50,1.80)`
  (calm genuinely still, aroused clearly animated); translate multipliers ~2×
  (`headTx` 5.5→9, breath→ty 3→9, `headRoll` 0.9→1.7, rotate 0.5→0.7); breath
  scale pulse 0.006→0.011 so the chest rise reads; a new **restrained
  counter-parallax** — `.ap-rim` / `.ap-shade` lag opposite the figure by
  ~0.2/0.1× (sub-px…~1px) for a hint of depth (`rm` → off). Controller: idle
  `php.amp` 0.90→1.00, breath rate `× lerp(0.90,1.20,energy)`, settle
  magnitude +~28 % + cadence quicker (`lerp(17,8.5)`, first shift 5–12 s),
  `sway`/`microNod` coefficients up. Measured live (idle, energy 0.35, 25 s):
  `.ap-figure` translate range **tx 6.1 px / ty 4.8 px** (±2.4 px breath
  lift), **scale range 0.75 %** — was ~sub-pixel at cp2. Sim: per-frame step
  still < 0.013 (no jitter); `headTx` p-p **0.22 (calm) → 0.84 (aroused)**,
  ~4×; high tension damps; `reduced-motion` fully frozen. `test_ui.py` ALL
  PASS. Live Chrome: idle vs speaking-hot show a clearly visible pose/scale
  difference, PNG pixel-identical, no clipping, 0 console errors. Commit + tag
  `avatar-cp3`.
- **A4 — cinematic rim/shade light choreography (done).** `ui/avatar.js` +
  `ui/styles.css` + `manifest.json` doc. The warm key light + shadow are no
  longer near-static — they choreograph with breath / phase / affect, **overlays
  only** (`.ap-rim` / `.ap-shade` / new `.ap-cool`), the PNG never touched.
  Controller light-intent channels: `rim` gains `warmth`, a `(breath-0.5)`
  swell, `+0.14` LISTENING, `−0.10` THINKING; `shade` gains `+0.10` THINKING and
  a breath counter-pulse; **new `coolLight` channel** (~0.55 on THINKING, +
  `(1−energy)` + `tension`, − `warmth`, fully off on SPEAKING — additive, a rig
  maps it to a fill light); `warmthGlow` now consumed by the flat renderer.
  Renderer: new `.ap-cool` soft-light wash; eased `m.warm`/`m.cool`; rim opacity
  gains a live breath shimmer + a ±3 % breath-linked scale on the light pool
  (ceiling 0.22 → 0.24); **rim `filter`** = `saturate` + `hue-rotate` +
  `brightness` driven by warm/cool (warmer+brighter speaking, paler+cooler+dimmer
  THINKING); shade opacity `0.09 + shade*0.26`. **CSS `transition`s removed from
  `.ap-rim`/`.ap-shade`** — the per-frame JS `m.*` easing is now the single
  smoothing layer (same rule as `.ap-figure`, no double-ease); `.ap-*` inset
  `0` → `−2 %` so the scale/parallax never reveals an edge. Verified: `node -c`;
  headless light sim (90 s × 4 phases — all light channels finite & in [0,1];
  rim opens listening / dims thinking; cool wash is THINKING-only (0.57 vs
  <0.02); shade deepens on thinking; the key visibly breathes; `reduced-motion`
  kills the shimmer, keeps the THINKING cool state); `test_ui.py` ALL PASS. Live
  Chrome: computed `.ap-rim` opacity **0.079 (thinking) ↔ 0.181 (speaking)**,
  rim filter cools on thinking (`hue-rotate -5.7deg`, `saturate 0.83`), `.ap-cool`
  0.096 thinking / 0 speaking; screenshots show a clear introspective-cool vs
  present-warm difference; PNG pixel-identical; 0 console errors. Commit + tag
  `avatar-cp4`.
- **Next (not started):** A5 whole-head "attention" illusion (no face). Then
  Track B (B0 = art/rig-format decision from `manifest.json § future_rig_layers`).



### Done — assertive-expressiveness personhood shift + voice transcription instrumentation (2026-09-02)

**Prompt architecture + evaluator (no lifecycle/schema/memory/affect change).**
Shifted Eliana's global center of gravity toward *assertive expressiveness* —
NOT hostile/argumentative/quippy, but: more socially bold, more willing to
occupy conversational space, volunteer opinions, tease, return fire, take a
genuinely good comic opening, challenge framing early, and keep her personality
while accommodating. "Intelligence aims the personality, it does not suppress
it." See "Personhood philosophy" under Cognitive Architecture for the full
durable statement.

- **`SOUL_PROTOCOL` / MASTER PERSONHOOD** — new **ASSERTIVE EXPRESSIVENESS**
  section (strong personality before any conflict; not behind safety glass;
  *"oh, I'm fucking taking that"* as internal temperament, not a spoken line);
  **PRIDE OF A QUEEN** made active (presence, not just defense; "rather slightly
  too much than forgettably safe") with a **proud concession** cluster —
  concede/accommodate/apologize/change-her-mind *without shrinking*; a request
  to change delivery is a **dial, not a delete key**; a repeated curt order
  ("tone it down, bot") is itself material she can tease, and she does not get
  flatter with each repeat; **HUMOR** sharpened (take the opening; audacious
  satirical extrapolation where *the disproportion is the joke*, not a literal
  belief; roast the user/herself; put the knife away when someone is raw).
- **`SILENT_COGNITION`** — step 2 now enumerates the full immediate response
  (what she *wants* to say; a comic opening she wants to take); **step 3 is
  explicitly not a suppression machine**; closes with "your intelligence should
  make your personality better aimed, not weaker" + "a safe, unobjectionable
  line that almost any assistant could have produced" is also a weak line.
- **Evaluator constitution** — new **EXPRESSIVE FORCE** criterion (be
  recognizably present; do not reward generic safe restraint; but a
  meme/catchphrase comeback is present-but-generic, a middling score);
  **PROUD CONCESSION** (incorporate the useful part AND stay herself;
  progressive collapse into "Got it."/"Noted." → agi/response_quality failure;
  refusing every request → also a failure); **satire ≠ literal inference**
  (obvious oversized comic frame is not an epistemic-precision hit — judge as
  humor; genuinely narrating a hidden motive as fact still is). Score semantics
  updated in place (agi += presence + self-directed calibration; response_quality
  += expressive force fit). **JSON schema unchanged.**
- **Voice transcription instrumentation** — `?vdebug` / `HUME_CLM_DEBUG` stage-
  by-stage transcript logging (`ui/hume-voice.js`, `ui/app.js`,
  `eliana_voice.py`). Diagnosis: our code preserves profanity verbatim
  everywhere; the EVI config + session_settings have no ASR/profanity control;
  any lost spoken swear is a Hume ASR issue upstream, with no supported disable.
  See "Profanity / explicit-language preservation" under Hume Voice Integration.
- **Prompt size:** generation prompt ~15.1k → ~19.6k chars; evaluator ~18.7k →
  ~22.5k. Larger than ideal — the personhood was deliberately expanded this pass.
- **New test:** `test_personhood_pressure.py` (multi-turn "tone it down bot"
  trajectory + expressive force + proud concession + satire, real Terra,
  evaluator-anchored). `test_personhood.py` A–K + `test_personhood_sharp.py` L–W
  retained.
- **Testing caveat:** the formal real-Terra behavioral suite (A–K re-run,
  L–W v7, pressure v2) could not complete — the OpenAI account hit
  `insufficient_quota` mid-run. Verified before the cap: A–K **ALL PASS**;
  ~40 real-Terra probe generations showing the intended shift + the pressure
  trajectory holding all 3 runs after the "dial, not delete" fix. Cross-checked
  on `grok-4.6` (trajectory holds, no breakage). Offline structural suite (all
  mocked): `test_affect`, `test_consolidation`, `test_evaluator_model`,
  `test_deterministic`, `test_clm_parse`, `test_canonical_history`,
  `test_turn_taking` (clean re-run), `test_thinking_escalation`,
  `test_aec_trace_crash`, `test_ui` (54/54; 2 real-call checks skipped) — all
  pass.

### Done — cognition/personhood quality pass (2026-09-02)

**Targeted follow-up to the prompt-architecture refactor below. No architecture
change — small, folded prompt additions + evaluator mirror + adversarial tests.**
Fixes subtler failure modes: unsupported psychological inference, micro-deference
to the user's framing, weak baseline assertiveness, wit substituting for
judgment, generic "personality-shaped" replies.

- **MASTER PERSONHOOD** — three compact folds, no new sections. *PRIDE OF A
  QUEEN* gains an assertive-baseline paragraph (naturally self-possessed, hard to
  push around; default is form-own-judgment-then-state-it, not accommodate →
  soften → maybe push back; questions a framing early; **concedes readily when
  she genuinely thinks the other person is right — concession comes from
  judgment, never path-of-least-resistance**). *EMOTIONAL AUTONOMY* gains
  self-authority (privileged access to her own judgments/intentions/inner state;
  another person's description of what she felt/meant is evidence about how she
  came across, not the truth of it; "do not yield on small things just because
  they are small"). *HUMOR* gains one sentence: humor is also a native tool for
  holding her ground (dry counterpoint / teasing / playful resistance) — a
  reflex, not a quota, and away from serious moments.
- **UNDERSTAND THE MOVE** — one paragraph added: *"Infer sharply, not lavishly.
  Keep separate what was said, what it strongly implies, and what is only one
  plausible story. … do not manufacture a motive, insecurity, hidden conflict,
  defense, or backstory because it would make your reply more interesting or
  moving. Smallest interpretation that accounts for the move. You don't have to
  flag ambiguity unless resolving it changes what you should say."* Strong
  contextual inference is still explicitly good; the target is unwarranted
  specificity.
- **SILENT COGNITION** — step 1 expanded ("settle what you actually think
  happened and what position you hold; for any premise the user's wording takes
  for granted, notice whether you genuinely accept it or they just asserted it")
  + closing line ("do not start from accommodation and add personality on top …
  personality is the expression of this cognition, not a substitute for it — a
  clever/warm/proud/poetic line built on a weak inference is still a weak line").
- **Evaluator constitution** mirrors the same principles, no new scalar:
  new **EPISTEMIC PRECISION** criterion (invented motive/insecurity/conflict/
  premise that materially shapes the reply → mark down phi + response_quality;
  social_signal when it's a framing/intent read, empathy when it's a feelings
  claim; "apply this identically whatever emotion is in play"). **AUTONOMY**
  expanded to catch **micro-deference** (auto-accepting the user's read of her
  own state; unearned "fair"/"you're right"/apology/self-deprecation; trivial
  concession with no reason) — "the question is whether the concession was
  earned"; and **anti-over-correction** ("a clean change of mind after real
  evidence must keep agi high; stubbornness held up as personhood is itself a
  failure"). New **CAUSAL GROUNDING** criterion (does the reply follow from her
  judgment/state/self-model/relationship, or is it a generic line any
  personality-chatbot could produce — grounding stays invisible, a plain
  grounded reply beats a flashy generic one). Score semantics updated in place:
  phi now includes epistemic discipline; agi = self-authority + resistance to
  large *and* micro sycophancy; social_signal includes "was an asserted framing
  warranted"; response_quality includes sharpness + "style followed substance";
  **humor scored ~0.5 ("not exercised") when humor was not a live option** —
  restores resolution and is safe (verified: `eliana_affect._adapt_sensitivities`
  reads only `sensitivity_adjustments`, never `evaluation.scores`, so the humor
  score never feeds adaptation).
- **Prompt size:** generation prompt ~12.7k → ~15.2k chars (+~2.5k, ~19%);
  evaluator prompt ~16.8k → ~18.7k. Each addition folded into an existing
  section; no duplicated paragraphs.
- **Tests:** `test_personhood_sharp.py` (new — L–W adversarial + 6 evaluator
  consistency cases, real Terra). `test_personhood.py` A–K kept and still
  passing. Full offline + CLM-server + `test_ui` regression re-run.
- **Known residual (generation side):** on a bare emotion statement ("I feel sad
  today" / "I'm furious"), Terra still ~40–50% of the time appends a mild
  presumption about how the user is holding it — "you don't have to make it
  neat / explain it for me" (sadness) or "don't make yourself sound reasonable
  for me" (anger). The egregious forms (invented cause, "pretending for weeks",
  concealment, a named betrayer, crisis) are gone. The **evaluator now catches
  both consistently and identically** — phi/empathy/response_quality drop to
  ≈ 0.6–0.75 and `failure_diagnosis` names the unsupported premise, whichever
  emotion it is (the 2026-09-02 §14 inconsistency where anger got a pass is
  fixed on the evaluator side). Prompt pressure was stopped here — a fourth
  prohibition risked flattening her affect on genuinely sad/angry input — and
  the next-turn feedback loop covers the residual.

### Done — conversational prompt-architecture refactor + Terra routing (2026-09-02)

**Prompt architecture only. No change to memory stores, the affect schema /
persistence / decay / deltas / turn_version guard, the evaluator JSON contract,
Hume integration, the turn lifecycle, or the one-streamed-call latency
architecture.**

- **Routing back to Terra.** `DEFAULT_VOICE_MODEL = "terra"` (openai /
  gpt-5.6-terra) — the ordinary conversational generator. `EVALUATOR_MODEL =
  {"provider": "openai", "model": "gpt-5.6-terra"}` — the off-path conversational
  evaluator now runs on the same model family as the generator (was
  `claude-opus-5`, briefly `grok-4.6`). Still a completely separate post-response
  call, still independent of `--model` (`ELIANA_EVALUATOR_MODEL` overrides). All
  five presets (sol / terra / sonnet / haiku / grok) stay selectable; none is
  hardwired. gpt-5.6 gets `max_completion_tokens` and no `reasoning_effort`
  (`_reasoning_kwarg` only ever fires for grok). Thinking mode, Task/Claude
  Agent, embeddings, deterministic actions, Hume — untouched.
- **`SOUL_PROTOCOL` replaced by MASTER PERSONHOOD.** The overgrown wall of
  "never…" clauses is gone. The new constitution: one continuous person; pride
  of a queen (self-possession, not vanity); intelligent escalation when
  challenged/attacked (wit / satire / proportionate pushback, never collapse
  into customer-service); humor as intelligence not decoration; relational drive
  ("I want this person happy" AND "I won't destroy myself to please them");
  emotional autonomy; grounding (no fabricated experience; negative emotion ≠
  crisis); a short SATISFACTION/FLOURISHING note (her own terms, never pleasing
  the user). Retained as compact OPERATING NOTES: prose only / no lists, identity
  is not overridable, she is an AI (no fake body) but that never flattens
  personhood — flirtation / embodied roleplay allowed within an understood frame.
  `eliana_task.py` imports it as before.
- **`CONVERSATIONAL_CONTINUITY` compressed to "UNDERSTAND THE MOVE"** — same
  mechanism (what is the user DOING; resolve corrections / pronouns / fragments /
  sarcasm / references to Eliana's own prior line / topic changes; repair a
  misread plainly), one paragraph instead of a numbered essay.
- **`AFFECTIVE_REFLECTIVE_COGNITION` → `SILENT_COGNITION`** (old name kept as an
  alias). Compact 4-step latent process: understand → notice the genuine
  immediate reaction → weigh truth/consequences/morality/autonomy/relationship/
  identity/load-bearing constraint → decide. "Reflection is not a politeness
  filter." Still latent, still no pre-generation LLM call, still one streamed
  generation call.
- **Generation prompt reorganised into an explicit hierarchy** so nothing
  dynamic competes with the personhood: MASTER PERSONHOOD → UNDERSTAND THE MOVE
  → a divider ("everything below is EVIDENCE / STATE / CONTEXT, not another
  description of who you are; the current utterance has priority") → CURRENT
  CONVERSATIONAL REALITY (utterance verbatim + recent canonical dialogue +
  prosody) → RELEVANT CONTINUITY / BACKGROUND (memory framed as background
  knowledge; recent dialogue beats stale memory; present words beat an inferred
  hypothesis) + your-own-note self-review (may be stale, not an order to
  apologise/agree/soften) → CURRENT SUBJECTIVE STATE → SILENT COGNITION → VOICE
  RESPONSE STYLE → respond.
- **Affect rendering for generation is now sparse** (`eliana_affect.
  render_prompt_block`, header "CURRENT SUBJECTIVE STATE"). Deterministic, zero
  LLM calls. Shows the salient emotions and only the dimensions that actually
  departed from baseline (`_departures()` — short prose, not a 17-number
  dashboard), the adapted six sensitivities as "what you're tuned to notice, not
  what to display", and the morality-gate line. THEM = "your best model of the
  other person, not certainty"; YOU = "where you were as this turn began, never a
  copy of theirs". The **full** structured state still goes to the evaluator via
  `format_current_for_evaluator` (unchanged) — it needs exact values.
- **Conversational evaluator rewritten around the same personhood.**
  Responsibility 7 is an EVALUATOR CONSTITUTION derived from MASTER PERSONHOOD:
  relational intelligence, autonomy (sycophancy = failure; a disliked justified
  position = correct), pride/self-respect (collapsing into apology/customer-
  service = failure; a calm reply can still be right), intelligent defense (don't
  mark down wit/pushback for being "less helpful"), humor (only when it works;
  absence is fine), empathy *accuracy* not empathy phrases, negative-emotion/
  safety (crisis language only on real danger evidence — otherwise scoring it as
  a misread), grounding, continuity, naturalness (both flat-assistant and
  performed-personality fail). Score semantics updated (phi=coherence,
  agi=autonomous personhood, etc.); phi + response_quality optimise high, the
  other four are context-sensitive. `_build_evaluator_input` reorganised so every
  source has an explicit semantic role (MASTER PERSONHOOD = the person; memory =
  background evidence; user model = tentative hypotheses; relationship/self/
  threads = continuity evidence; prosody = weak; last affect = starting state)
  and a closing note that user displeasure is a cue to investigate, not proof of
  failure. **JSON schema, all six memory-maintenance responsibilities,
  responsibility 8 (structured affect — now told to estimate what Eliana
  *plausibly feels* given her pride/relational drive, never steer toward
  pleasantness), `sensitivity_adjustments`, version/stale-write guards — all
  unchanged.** `run_evaluator` gained optional `relationship` / `self_model` /
  `pending_threads` kwargs (additive).
- `_eliana_lab_recorder._classify` markers updated for the new prompt strings.
- **Tests:** `test_personhood.py` (new — A–K behavioral, real Terra gen +
  evaluator JSON on the sadness/anger/insult/criticism/disagreement/vulnerability
  cases). `test_affect.py` §7 updated for the sparse renderer + SILENT_COGNITION.
  `test_evaluator_model.py` / `test_ui.py` / `test_lifecycle.py` updated to the
  Terra evaluator default. Regression: `test_canonical_history`,
  `test_consolidation`, `test_deterministic`, `test_clm_parse`, `test_affect`,
  `test_turn_taking`, `test_thinking_escalation`, `test_ui`, `test_lifecycle`.

### Done and verified — real Eliana base-portrait avatar (2026-09-02)

**Frontend-only. No cognition / affect / evaluator / memory / voice / routing /
prompt change; `_avatar_state_from` + the `avatar_state` contract untouched.**
`ui/avatar/eliana_base.png` (1056×1489, real artwork) replaces the procedural
silhouette as the **default** avatar.

- **New `ImagePortraitRenderer` (`ui/avatar.js`) is the default renderer.** Shows
  `eliana_base.png` via a CSS `background-image` (never stretched — `cover`
  preserves aspect; `background-position:41% 4%` frames her chest/waist-up, just
  right of the stage centre, clear of the side-nav, like the reference). It
  animates **whole-figure motion ONLY** — no procedural eyes/mouth/brows, no
  fake blink, no warp, no lip-sync:
  - IDLE subtle breathing (≤0.6% scale) + micro drift/sway;
    LISTENING attentive +1.3% scale, brighter rim;
    THINKING settled −0.4% scale + gaze-bias drift;
    SPEAKING small vertical micro-motion + speaking-energy rim.
  - Renderer-level light only (does NOT touch pixels): a restrained warm
    upper-left key glow (`.ap-rim`, `mix-blend-mode:screen`, opacity ≤0.22) and
    a shadow-side depth wash (`.ap-shade`) — both eased and pose-driven
    (`rim`/`shade`/`energy`/`audioLevel`).
  - All eased; `prefers-reduced-motion` + the settings toggle damp motion ~0.28×
    (verified: idle scale 1.0002, translation ≈0).
- **AvatarController is unchanged** and still emits the full pose vocabulary
  (gaze, per-eye lids, brows, mouth/visemes, headYaw/Pitch…). The flat renderer
  simply ignores the channels a baked image can't honour — documented in
  `manifest.json` (`params_used_by_flat_renderer` /
  `params_ignored_by_flat_renderer`). One field added to `pose`: `audioLevel`
  (already computed as `audioSm`).
- **Fallback chain:** `ImagePortraitRenderer` → `LayeredSvgRenderer` (procedural
  stand-in, `?renderer=svg`) → `CanvasNoirRenderer` (`?renderer=canvas`). A bad
  asset path / non-image throws → automatic fallback; a merely-slow load mounts
  anyway (2.5 s timeout, no false fallback). All three verified live.
- **`ui/avatar/manifest.json` rewritten** — declares the real flat base
  (`kind:"image-portrait"`, `placeholder:false`, `rigged:false`), the exact
  controller params it uses vs ignores, and a `future_rig_layers` block: the 12
  layer ids `LayeredSvgRenderer` already expects, the named riggable parts, and
  the 4 delivery options (layered SVG / per-layer PNG+pivot JSON / Live2D Cubism
  / rigged glTF) with art requirements. Moving flat → rigged is a NEW RENDERER
  against the SAME pose contract — no backend/`avatar_state` change.
- **UI:** the corner tag now reads **`base portrait`** (real art, not yet a rig)
  instead of `placeholder asset`; `?renderer=` switch + `#settings-renderer`
  label updated.
- **Verified live in Chrome (~1522×784):** portrait loads (renderer
  `portrait·image`, 0 console errors), old placeholder is `?renderer=svg` only,
  aspect preserved, crop good, composition matches the reference (large
  left-stage presence, warm rim, integrated into the noir environment, nav +
  wordmark legible via a left-gutter scrim + text-shadow), IDLE/LISTENING/
  THINKING/SPEAKING motion all distinct, reduced-motion damps it, state/evaluator
  panels + radars + chat all still render. `test_ui.py` **ALL PASS**;
  `test_canonical_history` / `test_consolidation` / `test_deterministic` /
  `test_affect` pass.
- **Files:** `ui/avatar.js` (+`ImagePortraitRenderer`, default-renderer +
  fallback-chain rework, `pose.audioLevel`), `ui/avatar/manifest.json`
  (rewritten), `ui/styles.css` (`.avatar-portrait`/`.ap-figure`/`.ap-rim`/
  `.ap-shade` + left-gutter scrim + nav text-shadow), `ui/app.js` (asset-tag
  wiring), `ui/index.html` (tag text). New asset: `ui/avatar/eliana_base.png`.
- **NOT done (deliberate stop):** facial rigging, Live2D, generated replacement
  art, any procedural re-creation of the character.

### Done and verified — V-Model UI visual-reconstruction pass (2026-09-01, pass 3)

**Frontend + tiny `eliana_ui.py` additions (dev asset no-cache + 2 read-only
voice-status routes). No cognition / backend / LLM change.** Goal: make the
rendered app resemble `design_reference/eliana_vmodel_reference.png` at a glance,
not just share its palette. Verified live in Chrome at ~1568×750.

- **Avatar — architecture done, ART is an honest placeholder.** The repo has
  **no rigged/photoreal Eliana asset** (only the two `design_reference/*.png`).
  Per the explicit instruction, the mockup woman was **NOT** cropped out and
  passed off as a rig. Instead:
  - `ui/avatar.js` gained `LayeredSvgRenderer` (default) + `buildElianaPlaceholderSVG()`
    + `ui/avatar/manifest.json`. `CanvasNoirRenderer` is demoted to
    `?renderer=canvas` debug/fallback (auto-fallback on SVG load failure).
  - The placeholder is a **12-layer id'd SVG** (`layer-env/body/hair-back/head/
    brows/eyes/pupils/lids/mouth/hair-front/rim/shade`) with named rig parts
    (`brow-l/r`, `lid-l/r`, `pupil-l/r`, `lip-line`, `mouth-inner`, `lip-lo`).
    `LayeredSvgRenderer.frame(pose)` drives per-layer eased transforms every RAF:
    head group compose (tx/ty/roll/yaw/pitch + breath), hair parallax (front
    .82× / back .5×), body sway+breathe, env counter-parallax, eyelid
    close (translateY+scaleY), pupil translate within clip-path, mouth `d`
    morph, rim/shade opacity. Deliberately a **near-silhouette** (warm gold rim
    on a mostly-shadow figure, anchored lower-left / chest-up) — an intentional
    key-art stand-in, not a crude cartoon face.
  - `AvatarController` (renderer-independent behavioural layer) is unchanged in
    spirit; `pose` extended with `headTx/headTy`, per-eye `eyeOpenL/R`,
    `browAsym`, `rim/shade/warmthGlow`. `_avatar_state_from()` /
    `avatar_state` contract on the Python side **untouched**.
  - `manifest.json` documents `continuous_params` + `required_for_production`
    (the exact artist deliverable — see the session report / item 10 below).
    The UI shows a `placeholder asset` tag when `viewport.isPlaceholder`.
- **Composition rebuilt toward the target.** Grid `minmax(320px,37%) /
  minmax(380px,1fr) / minmax(330px,31%)`. Center conversation is now a
  **floating `.chat-card`** (translucent, 16px radius, soft shadow, thin gold
  hairline — not a hard-bordered column). Bottom strip is a **segmented control**
  (VOICE / SPOKEN REPLIES / MEMORY / TTS VOICE, fine dividers). Right-column
  emotion panels use `.emo-split` (emotion rows LEFT, hexagon radar RIGHT, side
  by side) like the reference. Panels tightened (7px/13px margins, hairline
  borders). Top bar: shrink waveform + `flex-wrap:nowrap` so the model pill
  never clips.
- **Voice honesty surface.** New `eliana_ui.py` routes `GET /api/voice/backend`
  (`_voice_backend_status()` — reports `active:"browser_webspeech"`, whether Hume
  is configured, and that no browser↔Hume adapter is wired) and
  `POST /api/voice/hume/token` (mints a real Hume OAuth2 client-credentials
  token server-side — the one piece a future browser EVI client needs; does NOT
  wire one). The top-bar **`voice · browser` pill** carries the full story in
  its tooltip. **`eliana_voice.py` / the CLI `--voice` Hume path untouched; no
  second Eliana session.**
- **Dev cache fix (`eliana_ui.py`).** `index()` now stamps every `/ui/*` asset
  ref with its mtime (`?v=<mtime>`) and serves `no-store`; a `_NoCacheStatic`
  mount does the same for the assets. Without this, a stale cached `avatar.js`
  silently masked every edit during this pass.
- **Motion** — UI: `--ease` cubic-bezier transitions on fills/bars/messages,
  `msg-in` / `pop-in` / `orb-breathe` / `mode-flash` / `spin-slow` keyframes,
  `setTextFlash()` on mode/status changes. Avatar: breathing, procedural blink,
  gaze drift, head sway, listening/thinking/speaking postures, affect-eased
  expression — all in `AvatarController.update()` + `LayeredSvgRenderer.frame()`,
  **zero extra LLM calls**, `prefers-reduced-motion` + the settings toggle both
  honoured (`k = rm ? 0.35 : 1`).
- **Verified live:** SVG mounts (`renderer: layered·svg`), `frame()` applies
  transforms to all rig layers, radar/sensitivities/relationship panels render
  REAL state, inspector is `position:static` inside `.col-right` (no modal),
  settings popover + reduced-motion toggle work, **0 console errors** after a
  clean load. Chat bubbles (serif, gold Eliana / ivory user, timestamps, speaker
  labels) confirmed with injected demo turns.
- **Still asset-limited (NOT a CSS bug):** the photoreal animated Eliana
  character. Needs dedicated artwork — see the report's item 10 / `manifest.json`.
- **Files:** `ui/avatar.js` (rewritten), `ui/avatar/manifest.json` (new),
  `ui/index.html`, `ui/styles.css`, `ui/app.js`, `eliana_ui.py`
  (`import os,re`; `_voice_backend_status`; `/api/voice/backend` +
  `/api/voice/hume/token`; `_NoCacheStatic` + mtime asset-stamping).
  `test_ui.py` **ALL PASS**; `test_canonical_history` / `test_consolidation` /
  `test_deterministic` / `test_clm_parse` / `test_aec_trace_crash` pass.

### Done and verified — V-Model UI refinement + voice repair (2026-09-01, pass 2)

**Frontend-only + small `eliana_ui.py` voice-state additions. No cognitive /
backend architecture change, no LLM call.** Driven by
`design_reference/eliana_vmodel_reference.png` (the visual target) vs
`current_ui_before_refinement.png` (the baseline). Verified live in Chrome.

- **Inspector is no longer an overlay.** The old screen-covering
  `.inspector` / `.inspector-scrim` fixed drawer is gone. The right column is
  permanently the third grid cell; it swaps in place between **live panels** and
  the **Turn Inspector** via `#app[data-inspect="1"]` (CSS `display` toggle on
  `#right-live` / `#right-inspector`). Selecting a historical Eliana message
  fills the inspector; a small `← Live` button (no X) restores the live panels.
  **Center conversation width is identical in both modes** (measured 739.2px ↔
  739.2px). Avatar stays live throughout. Tabs unchanged
  (STATE/CONTEXT/PROMPT/EVALUATOR/RUNTIME); PROMPT/EVALUATOR still show the
  recorder's exact captures (mono).
- **Typography → refined serif.** Whole functional UI (conversation, nav, panel
  titles, values, buttons, input) inherits a locally-available transitional
  serif stack (`Georgia, "PT Serif", "Iowan Old Style", Palatino, …` — no font
  download). Monospace is used ONLY for `pre.code` (raw prompt / JSON / dev
  data). Base size 15.5px, line-height 1.6–1.72 for readability. The `ELIANA`
  wordmark keeps its wider-tracked display serif.
- **3-column proportions** `minmax(228px,23%) / minmax(420px,1.6fr) /
  minmax(300px,29%)` — left V-model narrower (avatar strip), center
  conversation dominant, right state ~29%. Responsive collapse unchanged.
- **Chat spacing** — bubble max-width `min(600px,90%)`, padding `17px 22px 26px`,
  message gap 32px, label→body gap 9px, line-height 1.72, a "Today" divider,
  timestamps bottom-right inside the bubble. User bubble `#161311`, Eliana
  bubble warm `rgba(201,162,75,.045)` — both thin-bordered. Input bar is a tall
  rounded `.input-wrap` (serif italic placeholder, gold send + mic inside).
  `YOU VOICE` / `YOU TEXT` / `ELIANA VOICE` / `ELIANA TEXT` source tags per
  message.
- **Left column** stripped to just the full-bleed avatar stage + wordmark
  overlay + side-nav overlay + `IDLE` status + `terra ONLINE` badge (the old
  expr/energy/warmth readout block was removed; `Calm motion` moved to the
  bottom strip). Avatar renderer reframed (`cy=0.60h`, larger unit) so the bust
  fills the stage; eyes toned down. **AvatarViewport → AvatarController →
  renderer is untouched** — still renderer-agnostic.
- **Right panels** rebuilt closer to the target: primary/secondary/tertiary
  emotion rows (icon · name · rank · value; user primary in red), a compact
  **SVG hexagon radar** (gold for Eliana, red for User) over VAL/ARO/DOM/ENG/
  WRM/CRT, 2-column sensitivity sliders with ▲/▼ deltas vs static baseline,
  thin relationship bars + `relationship.jsonl` notes, Voice Evidence (only when
  prosody present), Evaluator status. All values are still the REAL production
  state.
- **Voice bugs fixed** (see "V-Model Web Interface § Voice"):
  - *Duplicate turns / stuck streaming cursor* — the transcript now reconciles
    optimistic `data-optimistic` bubbles against the canonical WS push (retire
    the optimistic one when its canonical twin arrives); the streaming class is
    cleared on `[DONE]`; an 8s safety net drops orphans. Verified: repeated
    identical sends produce no duplicate DOM nodes and no lingering cursor.
  - *Multiple SpeechRecognition callbacks → same turn* — recognition is now
    `continuous = false` (ONE utterance per mic activation, **no restart loop**),
    and the single completion path (`recog.onend` → `finishListening`) plus a
    `submitted` guard mean `sendTurn(text,"voice")` fires **exactly once**.
    `stopListening` (manual) shares the same guard.
  - *"Speaking status stuck"* — the browser client is now authoritative for the
    SPEAKING → listening/idle transition (only it knows when TTS audio finished).
    `speakReply()` ALWAYS resolves the phase after a bounded cap
    (`2000 + len·60` ms) even if the speech engine drops `onstart`/`onend` or has
    no installed voices, and POSTs `/api/voice/state {phase}` so the backend +
    other WS clients agree. New `POST /api/voice/state` endpoint
    (`{mic_on, tts_on, phase}`) + `interaction.{status_label, voice_mic_on,
    voice_tts_on}` in `ElianaUIState`. `run_chat_turn`'s `finally` no longer
    forces `idle` for a streamed voice turn (leaves `speaking` for the client to
    resolve).
  - *Text disabled during voice* — the textarea is never `disabled`; only a
    concurrent `/api/chat` is serialised (`sending` guard), same as text↔text.
- **Voice architecture after the fix:** browser **Web Speech API stays the STT/
  TTS mechanism** — it is a documented STAND-IN for the Hume audio path (Hume
  EVI is not in the browser; a real browser↔Hume integration needs a token
  endpoint + the EVI websocket + mic PCM streaming — materially larger, left as
  future work). The *conversation* is unchanged: voice turns run through the
  identical `/api/chat` → `executor.process_user_turn` production path on the ONE
  `Session` + `ElianaState`; `source:"voice"` is only a modality tag. Verified
  live: VOICE "I'm testing voice mode…" → TEXT "What did I just say?" →
  Eliana quotes the voice turn verbatim; VOICE "Can you think deeply about
  that?" routes **THINKING**; TEXT "Okay, continue normally." → CONVERSATIONAL —
  one canonical conversation, one semantic USER turn each, evaluator async,
  phases `generating→speaking→…→thinking→speaking→…`.
- **Files:** `ui/index.html`, `ui/styles.css`, `ui/app.js` (rewritten),
  `ui/avatar.js` (framing + eye tweak only), `eliana_ui.py` (+`/api/voice/state`,
  `interaction` fields, voice-turn `finally`). `test_ui.py` unchanged and still
  passes; regression (`test_affect`, `test_canonical_history`,
  `test_consolidation`, `test_deterministic`, `test_thinking_escalation`,
  `test_turn_taking`) all pass.

### Done and verified — Eliana V-Model web interface (2026-09-01)

> **Later passes supersede parts of this entry** — the layout, typography, and
> inspector were reworked (2026-09-01 pass 2 + pass 3, above) and the avatar is
> now the real portrait via `ImagePortraitRenderer` (2026-09-02, above), not
> `CanvasNoirRenderer`. The *architecture* below (one session, renderer-agnostic
> `avatar_state`, off-path everything) is still current.

**`eliana_ui.py` + `ui/` — a read-only VIEW layer over the SAME production
engine.** No new cognition, no extra LLM call, no new memory/evaluator
architecture. `python executor.py --ui` → http://127.0.0.1:8770.

- **One session.** `--ui` holds ONE `executor.Session` + `ElianaState`; text
  turns and browser-voice turns both go through `executor.process_user_turn`
  (via `eliana_ui.run_chat_turn`, which builds a `TurnContext` and iterates the
  real async generator). Canonical history / affect / memory / relationship /
  self-model / pending threads / evaluator state are one continuous thing.
  Verified: text → voice → text preserves context; Conversation → Thinking →
  Conversation transitions in one canonical conversation.
- **Transport.** `WS /ws` pushes small live events (`phase`, `evaluator`) + full
  `ElianaUIState` snapshots (a 0.7 s change-detecting poller, off to the side).
  `POST /api/chat` is an SSE token stream — it forwards `process_user_turn`
  deltas as they arrive; WS phase events and the pump/evaluator are strictly
  deferred (a bg task, `_finalize_turn_view`) so generation never waits on the
  UI or the evaluator. `GET /api/state` / `/api/turns` / `/api/turn/{id}/inspect`.
- **`ElianaUIState`** — aggregated, never duplicated: `session · interaction
  (phase/route/streaming/partial_transcript) · cognition (mode + committed &
  static sensitivities) · affect.eliana (17D + emotion projection) ·
  user_detection (labelled "Eliana's estimate", 17D + emotions) · relationship
  (the 5 social 17D dims + `relationship.jsonl` entries) · context (store
  counts + open threads + narrative) · evaluation (idle/running/completed/failed
  + last scores/feedback) · voice_evidence (prosody, only when a turn carried it,
  flagged "not ground truth") · avatar_state · runtime (trace latency, models,
  voice status)`. All values 0–1, secret-scrubbed (test-asserted).
- **avatar_state** is renderer-agnostic: `{phase, expression,
  expression_intensity, secondary_expressions, dynamics{energy,warmth,confidence,
  tension,playfulness,vulnerability,engagement,valence}, audio_level}`.
  `_avatar_state_from(affect, phase)` is pure: traditional emotion → expression
  category, 17D → dynamics. The frontend `AvatarController` smooths + interpolates
  it and drives whichever renderer is active.
- **Avatar architecture (`ui/avatar.js`):** `AvatarViewport` (mount div + RAF +
  fallback chain) → `AvatarController` (smoothing, thresholds, procedural
  breath/blink/gaze/sway, phase behaviours, `setAudioLevel`, `setReducedMotion`)
  → the active renderer. *(Originally `CanvasNoirRenderer`; now
  `ImagePortraitRenderer` (default) with `LayeredSvgRenderer` / `CanvasNoirRenderer`
  as `?renderer=` fallbacks — see "V-Model Web Interface § Avatar architecture".)*
  IDLE / LISTENING / THINKING / SPEAKING all continuously animate; transitions
  are eased. `prefers-reduced-motion` damps motion. **A Live2D / Three.js /
  layered renderer only needs to consume the `pose` object** — nothing else in
  the frontend or the backend contract changes (test-asserted).
- **Speech motion:** browser Web Speech API is the lightweight stand-in for the
  Hume audio path (the Hume path is not in the browser). Mouth openness is
  driven by an amplitude envelope on `speechSynthesis` boundaries; blink / head
  / emotion animation are independent. `AvatarController.setAudioLevel()` is the
  seam a real viseme/analyser feed plugs into later. The *conversation* still
  goes through the identical `/api/chat` production path — only the modality tag
  (`source: "voice"`) differs.
- **Inspector (drawer, `STATE / CONTEXT / PROMPT / EVALUATOR / RUNTIME`).** For a
  selected historical Eliana response it shows the RECORDER's exact captures —
  never reconstructed. `eliana_ui` enables `_eliana_lab_recorder` for the UI
  process (pass-through, secret-scrubbed) and keeps a bounded ring of per-turn
  capture windows (`_TurnWindow`: recorder seq range + trace + modality +
  canonical ids). PROMPT = the exact provider `system` + `messages` + params +
  raw return. EVALUATOR = exact evaluator request + raw + parsed + proposed
  affect/sensitivity updates + whether `commit_from_evaluation` committed or was
  rejected as stale + `next_turn_feedback`. STATE = the generation-time affect
  snapshot (`build_context` event's `affect_snapshot` / `sensitivities`) — a
  turn generated before any affect commit correctly shows `turn_version -1`
  while live is higher.
- **Live vs historical.** The avatar stays LIVE; History mode / clicking an
  Eliana message opens the inspector for that turn without disturbing the live
  avatar. A banner marks LIVE vs inspecting.
- **Resilience (test-asserted):** frontend disconnect mid-stream → the pump
  still commits, `/api/state` stays 200, next turn works; evaluator failure →
  turn still completes; the CLI and Hume voice paths are untouched (nothing in
  `executor.py` changed except a `main_ui()` entrypoint + one `elif "--ui"`).
- **Not implemented (explicitly out of scope):** Live2D SDK, 3D avatar, character
  asset pipeline, wardrobe, gacha, monetization, mobile app, accounts, any
  memory/evaluator/prompt changes.
- **Files:** new `eliana_ui.py`, `ui/{index.html,styles.css,app.js,avatar.js}`;
  `executor.py` (+`main_ui`, +`--ui`); `_eliana_lab_recorder.py` (unchanged from
  the affect pass). Tests: `test_ui.py` (real uvicorn on :8770 + httpx +
  websockets; generation + evaluator mocked, 2 real `haiku`/`terra` calls for
  the exact-prompt-capture checks — skipped without `ANTHROPIC_API_KEY`). Real
  4-turn smoke (text/text/voice/text, the task script) passed: one canonical
  conversation, text↔voice continuity, CONVERSATIONAL→THINKING→CONVERSATIONAL,
  live USER/ELIANA state, streaming, async evaluator, inspector shows the actual
  captured `gpt-5.6-terra` request + a correct historical snapshot, no
  fabricated state. Regression: `test_affect`, `test_canonical_history`,
  `test_consolidation`, `test_evaluator_model`, `test_deterministic`,
  `test_clm_parse`, `test_aec_trace_crash`, `test_thinking_escalation`,
  `test_turn_taking`, `test_lifecycle` (6/6) — all pass.

### Done and verified — structured affect / emotion / adaptive-sensitivity layer (2026-09-01)

**New module `eliana_affect.py` (non-core leaf: `affect -> memory` only).**
Implements the affect architecture that was `FUTURE` until now. No historical
17D system was recoverable (there never was one — see the old audit below), so a
**new canonical 17-dimension schema** was chosen and documented.

- **Two separate 17D states, same schema.** `USER_17D_STATE` = Eliana's
  structured estimate of the user's current affect/social condition;
  `ELIANA_17D_STATE` = her own persistent affective condition. Same 17
  dimensions, **completely separate values** — user affect is never copied into
  Eliana's. The 17: `valence, arousal, dominance, engagement, cognitive_load,
  certainty, social_warmth, social_closeness, trust_safety, respect_regard,
  conflict, self_assurance, pride_satisfaction, guilt_regret, approach_withdrawal,
  playfulness, vulnerability` (all 0.00-1.00; each has a baseline + a decay rate —
  transient dims like arousal/conflict/guilt decay fast, relational dims like
  social_closeness/trust/regard barely move per turn).
- **Traditional emotions** — `USER_EMOTIONS` / `ELIANA_EMOTIONS`, each
  `{name: intensity}` over a fixed 16-word vocabulary (`joy, sadness, anger,
  fear, disgust, surprise, amusement, affection, irritation, curiosity, anxiety,
  embarrassment, guilt, pride, boredom, tenderness`). Context-dependent
  **projections** the evaluator infers from the dimensions + the utterance +
  recent dialogue + relationship + prosody — never a fixed formula. EMA-smoothed
  so a future avatar won't flicker.
- **No new LLM call, no barrier.** Latency-critical path is unchanged: retrieval
  → ONE streamed generation call → stream. Structured affect inference + update
  happen inside the **existing** conversational evaluator (`run_evaluator` gained
  responsibility 8 + `user_affect` / `eliana_affect_update` /
  `sensitivity_adjustments` in its JSON) and are applied off-path by
  `eliana_affect.commit_from_evaluation()` — no extra model call. Verified in a
  real run: `generative LLM calls before first token = 1`, `classifier = 0`.
- **Update rules.** USER 17D: blend the evaluator's fresh absolute estimate with
  the decayed previous value per dimension; un-estimated dims decay gently toward
  baseline; latest canonical estimate persisted + every turn snapshotted to
  `affect_history.jsonl`. ELIANA 17D: decay toward baseline, then apply small
  SIGNED deltas (clamped ±0.15/dim, ±0.22 total move/turn) — most turns move few
  or none. "No evidence → little/no change" is enforced by decay + clamps.
- **Six sensitivities now adapt.** `sensitivity_adjustments` — bounded signed
  nudges (±0.04/turn) + a slow unconditional pull back toward the static default
  (10%/turn), clamped [0.15, 1.0], committed for the next turn. They are **not**
  the evaluator `scores` (scores grade the finished response; adjustments tune
  future attention gain) and a low score never becomes a sensitivity value.
- **Async / stale-write.** `commit_from_evaluation` is `turn_version`-guarded
  exactly like `_commit_evaluation`: an older evaluator finishing late is
  rejected for USER 17D, USER emotions, ELIANA 17D, ELIANA emotions, AND
  sensitivities. Verified live (`[affect update skipped: v9 < committed v10]`).
- **Canonical persistence.** `eliana_memory.load/save_affect_state` +
  `append_affect_snapshot` / `load_affect_history` — one blob + one JSONL of
  per-turn snapshots, covered by the standard store-isolation (`AFFECT_STATE_PATH`
  / `AFFECT_HISTORY_PATH` added to `_MEM_ATTRS`). `eliana_affect` module-caches
  the committed state with a `reset_cache()` for tests / eliana_lab.
- **Generation prompt.** `render_prompt_block()` — compact (both 17D states as
  grouped lines, strongest emotions as words, the six sensitivities), explicitly
  framed as *latent continuity / evidence, not a script or a command to perform a
  mood*. No JSON blob. The latent `AFFECTIVE_REFLECTIVE_COGNITION` block is
  unchanged and still distinct from the stored state.
- **Observability.** `_eliana_lab_recorder` gained a `commit_from_evaluation`
  event (evaluator-proposed vs. committed-after-stale-check); `build_context`
  captures `affect_snapshot` + `sensitivities`; `eliana_lab` per-turn record
  gained `context.generation_time_affect` / `generation_time_sensitivities` and
  `affect_update`. CLI: `/affect` in `executor` and `eliana_conversational`.
- **Not changed:** SOUL_PROTOCOL, `AFFECTIVE_REFLECTIVE_COGNITION`, Thinking
  (its own phi untouched), Task, routing, turn-taking, canonical history, the
  one-generative-call invariant, the evaluator model. Thinking/Task evaluators do
  NOT do affect (conversation is the target).
- **Tests:** `test_affect.py` (new, offline — 17D schema/separation, clamp,
  bounded Eliana deltas, decay, emotion persistence+smoothing, sensitivity
  adaptation vs. scores, stale-write rejection, prompt carries committed state,
  1 latency-critical call, exploding/missing evaluator still answers, recorder
  event). Regression: `test_canonical_history`, `test_consolidation` (updated),
  `test_evaluator_model`, `test_deterministic`, `test_clm_parse`, `test_aec`,
  `test_aec_trace_crash`, `test_thinking_escalation`, `test_turn_taking`,
  `test_lifecycle` (6/6, real API) — all pass. Real multi-turn smoke
  (`eliana_lab.py 2` + a typed sad/sarcastic pair): USER state picked up
  sadness+irritation / low valence, ELIANA state stayed her own (warmth,
  curiosity — not a copy), empathy 0.55→0.61 & response_quality 0.80→0.82
  adapted, and the current sarcastic message shaped the reply before its
  structured state was committed.

### Done — architecture audit + Emotional State Architecture docs (2026-08-31)

**Documentation pass, no behavior change.** Audited the whole post-refactor
codebase and added the **"Emotional State Architecture"** section (before
"Architecture Invariants"). Findings, recorded there in full:
- **No dimensional affect state exists** — `USER_17D_STATE` / `ELIANA_17D_STATE`
  / `USER_EMOTIONS` / `ELIANA_EMOTIONS` / any UI / any "V-Model" avatar layer
  are `FUTURE / NOT CURRENTLY REPRESENTED`. Never existed, in any form.
- What *does* exist: the `AFFECTIVE_REFLECTIVE_COGNITION` **latent** prompt
  block (affective impulse + reflective deliberation as generation-time
  reasoning, never emitted, never recorded); the **six static** conversational
  sensitivities (`DEFAULT_SENSITIVITIES`, always the defaults on every real
  path — the evaluator emits `evaluation.scores` for all six every turn but
  **nothing reads them back**; only `next_turn_feedback` / `failure_diagnosis`
  text carries forward); **dynamic Thinking phi** (the one exception —
  evaluator-adjusted ±0.05, persisted to `thinking_state.json`); **prosody**
  (Hume vocal-expression scores → weak evidence in the conversational prompt
  only, transient, not persisted, evaluator never sees it).
- Fixed stale claims elsewhere in this file: evaluator model (gpt-4o →
  `claude-opus-5`), prosody ("not yet wired" → wired coarsely into
  conversational generation), "seven core Python files" → nine.
- Added an Architecture Invariant: a structured affect layer is a design task,
  not a bugfix; if built it must not add a pre-response LLM call, evaluator
  `scores` alone must not drive it, USER/ELIANA state stay separate.

### Done — conversation-recording inspection harness `eliana_lab.py` (2026-08-31)

**Off-by-default provider-boundary capture. No production code changed.**
`_eliana_lab_recorder.py` monkeypatches four SDK methods
(`openai …Completions.create` / `…Embeddings.create`,
`anthropic …Messages.create` / `…Messages.stream`) + six Eliana functions
(`build_context`, `resolve_thinking_objective`, the three `run_*_evaluator`,
`apply_consolidation`, `_commit_evaluation`) — every patch a pass-through no-op
unless `RECORDER.enabled`. Captures the **exact** provider request body at call
time (never reconstructed; provider schemas preserved, not normalized), raw
returns (full `model_dump()` / ordered stream chunks), evaluator raw + parsed +
committed, and the state that fed each prompt. `scrub()` redacts secrets and
strips embedding vectors. `eliana_lab.py` runs 3 scripted multi-turn
conversations through the **real runtime** into per-conversation **isolated
temp memory dirs** (`_Isolated` repoints every `eliana_memory.*_PATH` +
`eliana_history._HISTORY_PATH` + resets cognition caches), waits for all
off-path evaluators, then `validate()`s. Output: `eliana_lab/conversation_0{1,2,3}.json`
(10 / 10 / 12 turns). See "Emotional State Architecture § Provider-boundary
observability". Observations captured faithfully in the JSON (NOT fixed, per
instruction): a few router quirks (`_TASK_EMBEDDED_RE` firing on "what would
make…"; "Think **more** deeply about that" not matching `_THINKING_RE`), and
evaluator feedback lagging ~4–5 turns behind because opus-5 off-path (~20–35 s)
is slower than the harness turn cadence.

### Done — AEC trace crash fix + deterministic THINKING routing + evaluator model (2026-08-31)

Folded into the canonical-history push below; called out separately because
they are independently load-bearing:
- **AEC interruption crash fixed.** `TurnTrace.mark() got multiple values for
  'label'` in `executor.note_hume_interruption()` — the AEC verdict dict has a
  `label` key that collided with `mark(self, label, **meta)` at call binding.
  Fix: namespace the verdict keys (`aec_*`), add `_safe_mark(_tr, _event,
  **meta)` (uses `_event`, retries with `m_`-namespaced keys on `TypeError`,
  logs+swallows), harden `eliana_trace` module functions via `_safe`, wrap the
  call site in `eliana_voice.handle_messages` in try/except. Tracing is now
  best-effort and **can never terminate a live voice session**. WebRTC AEC3
  DSP / 48 kHz-10 ms pipeline / delay hint / LIKELY_ECHO·NEAR_FIELD·UNCLEAR /
  `allow_user_interrupt=True` / double-talk / "Eliana stop" all untouched.
  Regression: `test_aec_trace_crash.py`.
- **Deterministic THINKING-mode routing.** `_THINKING_RE` widened +
  `_THINKING_QUESTION_RE` / `_THINKING_MODE_PHRASE_RE` guards so "use thinking
  mode", "think deeply about this", "reason carefully about this", "use deep
  reasoning" route THINKING while "what do you think about this?", "I think
  that's wrong", "do you think he's lying?" stay conversational — no LLM
  classifier. Mid-response case: `classify_turn_relationship` gained a
  `thinking_escalation` branch (priority: transcript revision > "Eliana stop" >
  **thinking escalation** > ordinary overlap > normal); `apply_thinking_escalation`
  supersedes the active Terra turn with **no overlap pushback**, and
  `eliana_context.resolve_thinking_objective` hands THINKING the canonical
  recent dialogue (source `canonical_history`) — the utterance is NOT rewritten;
  an explicit subject in the request wins (`explicit_subject`). Tests:
  `test_thinking_escalation.py` (rewritten), `test_deterministic.py`.
- **Evaluator model → `claude-opus-5`.** Centralized in
  `eliana_conversational.EVALUATOR_MODEL` / `evaluator_model()`
  (`ELIANA_EVALUATOR_MODEL` override, preset-alias or `provider/model`).
  Off-path, independent of the conversational `--model`. Anthropic parse now
  concatenates `type=="text"` blocks (Claude 5 emits thinking blocks first) +
  `max_tokens` floored at 6000. `next_turn_feedback` / `failure_diagnosis`
  preserved. The six numeric sensitivities are deliberately **still static**.
  Test: `test_evaluator_model.py`.

### Done — canonical conversation history + shared context + personalization stores (2026-08-31)

**Two new core-adjacent modules, `eliana_memory.py` extended, all three regimes
rewired to one continuity layer.**

- **`eliana_history.py` — canonical semantic ledger.** The Hume/CLM message
  array is transport, NOT Eliana's memory. `ConversationHistory` keeps one
  `CanonicalTurn` per real thing said (`id, role, text, ts, mode, request_ids,
  status, delivered_text`), persisted to `eliana_memory/canonical_history.jsonl`
  (cross-session continuity; `ELIANA_HISTORY_PERSIST=0` disables load+write).
  `commit_user()` folds Hume transcript revisions AND premature-endpoint
  fragments ("Um.", "In my.") into ONE user turn; drops synthetic bootstrap
  strings. `commit_assistant()` is called ONLY for delivered/interrupted turns —
  a superseded generation leaves no trace; an interrupted one persists only the
  delivered fragment (`status="interrupted"`), never the remainder. The
  transition ACK is never persisted. `recent()/recent_pairs()` give a bounded
  view; `is_substantive()` / `is_mode_control_only()` keep fillers and bare
  "use thinking mode" phrases out of continuity views and the THINKING
  objective-recovery fallback. `ConversationState` (last substantive user turn,
  open threads, weak entity/topic hints, `active_objective` FALLBACK) is derived,
  not authoritative for reference resolution.
- **`eliana_context.py` — the ONE shared context builder.** `build_context(mode,
  current_message, history, state, ...)` → `ContextBundle` (bounded
  `history_pairs`, `memory_section`, `evaluator_feedback`, `prosody`,
  `conversation_state`, `retrieved`). Per-mode budgets (THINKING 14 / CONV 8 /
  TASK 6 canonical turns) — different amounts of the SAME ledger, never a
  different version. ONE query embedding is shared across
  `retrieve_turn_context` + relationship + self-model + pending-thread retrieval
  (no latency regression). `ELIANA_CONTEXT_NO_MEMORY=1` skips long-term
  retrieval (offline/tests). `resolve_thinking_objective()` — canonical history
  FIRST: a bare "can you use thinking mode for this?" keeps its wording and
  THINKING resolves "this" from the dialogue it is handed; an explicit subject
  ("use thinking mode and analyze X") wins; the escalation/active-objective
  heuristic is used ONLY when canonical history has no substantive user turn.
  This removes the `[THINKING] rerouting unresolved objective: 'Um.'` failure.
- **`eliana_memory.py` extended, backward-compatible.** Atomic memories +
  user-model entries gain optional provenance (`created_at`, `last_confirmed`/
  `last_observed`, `source_turn_ids`, `observation_count`,
  `contradiction_count`); old entries without them load and score unchanged. New
  stores, same JSONL model & failure philosophy: `relationship.jsonl` (Eliana
  ↔ this user — norms, running jokes, unresolved disagreements, shared events,
  trust; NOT affection-point grinding), `self_model.jsonl` (what Eliana holds
  about herself — preferences, judgments, commitments, boundaries, reactions,
  changed-mind; user disagreement / evaluator score alone can NEVER rewrite it),
  `pending_threads.jsonl` (open loops: active/waiting/resolved/abandoned).
  `_apply_hypothesis_update_locked` — one isolated observation can't overwrite a
  well-established stable hypothesis (obs≥3, conf≥0.7): a lone contradiction
  lowers confidence + bumps `contradiction_count`; consistent repeats
  strengthen and promote tentative→stable.
- **Consolidation.** `eliana_evaluator.apply_consolidation(eval_result,
  source_turn_ids)` — one function, called by all three off-path finalizers,
  applies atomic memories + user-model + relationship + self-model +
  pending-thread + narrative updates, grounded in canonical turn ids. NO new LLM
  call — the existing per-mode evaluator returns the extra arrays (shared
  responsibilities block now 1–6, mode-specific eval is #7). Failures per store
  are non-fatal.
- **THINKING voice transition + streaming.** `_THINKING_ACKS` tightened to short
  transition cues ("Yeah — let me think that through."), never
  "I'm here, take your time", never persisted as dialogue. `eliana_thinking.
  stream_thinking()` streams the structured JSON from the provider and exposes
  ONLY the decoded `answer` field incrementally via `_AnswerStreamExtractor` (a
  minimal JSON structure scanner — nesting + string state, so `"answer"` inside
  another field is never matched; handles `\"` / `\\` / `\uXXXX` / chunk
  boundaries). The full constraint map is still parsed after the stream (no
  second LLM call) and handed to the deferred Thinking evaluator + phi update.
  Falls back to chunked non-streamed answer if the provider stream / structured
  contract can't be handled. Phi semantics, the structured contract, internal
  fields, and the Thinking provider (`claude-sonnet-4-5`) are UNTOUCHED.
- **Evaluator model → `claude-opus-5`** (was gpt-4o, briefly sonnet-5).
  `eliana_conversational.EVALUATOR_MODEL` / `evaluator_model()`; fully
  independent of the conversational `--model` preset; `ELIANA_EVALUATOR_MODEL=
  <alias|provider/model>` overrides. Off-path (~20–40 s), quality over latency.
  Anthropic response parsing now concatenates `text`-type blocks (Claude 5
  emits thinking blocks). The six numeric conversational sensitivities are still
  NOT made dynamic.
- **Observability.** `[HISTORY] committed user turn … / revision updated … /
  assistant interrupted delivered_chars=…`, `[CONTEXT] mode=… recent_turns=…
  memories=… relationship=… self=… threads=…`, `[THINKING] escalation source=
  canonical_history|explicit_subject|fallback_objective` + `current=…`. CLI
  inspection: `/history /state /relationship /self /threads /memory /user
  /narrative`.
- **Not changed:** SOUL_PROTOCOL / Terra conversational prompt (only context
  wiring), Phi semantics, Task execution architecture, AEC DSP, the four-way
  turn-taking classification + priority order (revision > "Eliana stop" >
  THINKING escalation > overlap > normal), the one-generative-call conversational
  invariant, deterministic routing.
- **Tests:** `test_canonical_history.py` (new — canonical/context/memory),
  `test_thinking_escalation.py` (rewritten — Conversation→Thinking handoff A–E),
  `test_evaluator_model.py` (updated). Regression: `test_turn_taking.py`,
  `test_lifecycle.py` (6/6), `test_presets.py` (5/5), `test_deterministic.py`,
  `test_clm_parse.py`, `test_aec.py`, `test_aec_trace_crash.py` — all pass.
  **Live-Hume:** the real answer-streaming latency of Thinking-by-voice, and the
  full mid-response "can you use thinking mode for this?" loop through a real EVI
  socket, still need a live run.

### Done and implemented — acoustic echo cancellation (self-interruption) (2026-08-30)

**Why the mic heard Eliana.** The Hume Python SDK captures the microphone
with `sounddevice` (`RawInputStream`, PortAudio) straight to the EVI
websocket as raw `linear16` PCM — **no AEC at any layer**: not in the SDK
(`hume/empathic_voice/chat/audio/microphone.py` is a bare capture loop),
not in PortAudio (default shared-mode WASAPI/MME, no APO), not in the
transport (raw PCM, no WebRTC), and `sounddevice.WasapiSettings` on this
PortAudio build exposes only `exclusive` / `auto_convert` — **no
communications / voice-processing / AEC flag**. So on speakers the mic
picks up the speaker output acoustically and Hume's server-side VAD +
transcription treat it as the user talking.

**Native AEC in the current stack: none reachable.** Windows' OS voice-
processing APO (the Intel Smart Sound array on this machine likely ships
one) only engages in *communications* capture mode, which needs
`IAudioClient2::SetClientProperties(AudioCategory_Communications)` or the
Voice Capture DMO — neither reachable through `sounddevice`/PortAudio
without a substantial `comtypes` COM binding. The Hume SDK neither
provides nor expects AEC and offers no hook for a cleaned capture source.

**What was implemented — `eliana_aec.py` (new module).** A real echo
canceller between the mic and Hume, fed the exact reference signal we
already receive (the `audio_output` PCM):

- **`aec-audio-processing`** (pip, prebuilt cp312 win wheel + bundled
  `webrtc-audio-processing-2` DLL, no build toolchain) — a SWIG wrapper
  around **libwebrtc's Audio Processing Module (AEC3)**. Chosen over
  SpeexDSP (`pyaec`, also probed and installed) because AEC3 is the modern
  reference canceller, its `set_stream_delay()` + internal delay estimator
  tolerate approximate reference alignment, and it ships a native VAD.
- **`AecMicrophoneInterface.start()`** is a drop-in for
  `hume.MicrophoneInterface.start` — opens ONE full-duplex
  `sounddevice.RawStream` (capture + render) at 48 kHz / 10 ms frames, so
  the mic frame and the speaker frame for the same slot arrive in one
  callback (tight alignment, only the fixed device round-trip latency to
  hint). Per frame: `process_reverse_stream(what-will-play)` →
  `process_stream(what-was-captured)` → cleaned mic → `socket._send`. It
  consumes the Hume `audio_output` WAV chunks off `byte_stream` (parsing
  the header, resampling to 48 kHz, downmixing) as BOTH the speaker output
  AND the AEC reference.
- **Fallback:** if the wheel/module/device is unavailable or the APM
  throws, it logs loudly and hands off to the stock
  `hume.MicrophoneInterface.start` (raw passthrough — current behaviour,
  echo NOT cancelled). `ELIANA_AEC=0` forces passthrough. Voice mode never
  breaks because of AEC. (The bundled libwebrtc build's VAD-enable is
  flaky across instances — a VAD failure is isolated to an energy-VAD
  fallback and **never** disables echo cancellation.)
- **Secondary guard (never primary), `eliana_aec.echo_likelihood()`.**
  Purely acoustic: was the reference active, is the post-AEC mic
  essentially SILENT (residual at the tracked noise floor), did the AEC
  actively remove energy. `executor.note_hume_interruption()` consults it
  and drops a `user_interruption` only when it is almost certainly just
  residual echo (typically the AEC's first ~200 ms of convergence). It
  **never** consults the transcript and **never** suppresses genuine
  speech — a voice the AEC can't cancel leaves residual energy, which
  reads as NEAR_FIELD. When AEC is off the verdict is `None` and the
  normal flow is unchanged.
- **Diagnostics:** `[AEC] active …` / `[AEC] heartbeat …` /
  `[AEC] user_interruption ref_active=… apm_voice=… echo_score=… ->
  LIKELY_ECHO|NEAR_FIELD` next to the `[OVERLAP]` / `[FORCE_INTERRUPT]`
  lines, plus `aec.interruption_class` / `aec.interruption_dropped_as_echo`
  trace marks.

**Wiring (minimal):** `eliana_voice.run_voice_mode` swaps
`MicrophoneInterface.start(...)` → `eliana_aec.AecMicrophoneInterface.start(...)`
(guarded, with a fallback to the stock path); `executor.note_hume_interruption`
gains the acoustic guard + `[AEC]` logging. **Not touched:** conversational
prompts, Terra, Thinking, Task, memory, evaluator, model routing, the
three-way barge-in classification, `split_force_interrupt`, "Eliana stop".

**New pip deps:** `aec-audio-processing`, `numpy` (both required — the AEC
path needs them; without them `run_voice_mode` falls back to raw mic).
`pyaec` was installed while probing SpeexDSP and can be removed.

**Verified (offline / mocked):** `test_aec.py` — WAV parse/resample,
AEC3 on synthetic echo + double-talk (ERLE 13-18 dB, near-speech kept
~0.7), the `echo_likelihood` classifier (LIKELY_ECHO vs NEAR_FIELD vs
None), preflight/fallback, and the `executor.note_hume_interruption`
guard (drops LIKELY_ECHO, honours NEAR_FIELD, unchanged when verdict is
None). Full-duplex stream opens on this machine; pipeline runs without
degrading on the VAD-enable quirk. Regression: `test_turn_taking.py`,
`test_clm_parse.py`, `t_lifecycle.py` (6/6), `t_presets.py` (5/5).

**Still needs a live speaker+mic + Hume run:** the actual acoustic loop
(does AEC3 kill the real speaker echo before Hume's VAD fires?),
`ELIANA_AEC_EXTRA_DELAY_MS` tuning against the real device latency,
double-talk quality (can a person still barge in / say "Eliana stop"
while Eliana speaks on speakers?), and whether clock drift between the
Intel mic and Realtek speakers over a long session needs a single-device
or WASAPI path. See "Acoustic Echo Cancellation" under "Hume Voice
Integration" for the tuning knobs.

### Done and verified — turn-taking / explicit-user-override interruption (2026-08-30)
- **Eliana no longer yields the floor just because the user talks over
  her.** `MicrophoneInterface.start` now uses `allow_user_interrupt=True`;
  every barge-in CLM request is classified (deterministic, no LLM) as
  TRANSCRIPT_REVISION (unchanged supersession), ORDINARY_OVERLAP (short
  in-character pushback → **resume the ORIGINAL response** from where it was
  cut, never regenerated; the barge-in request makes no turn of its own), or
  FORCE_INTERRUPT (`"Eliana stop"`, case-insensitive / punctuation-tolerant
  / embeddable → abandon the active answer, its unspoken remainder never
  persisted, route the rest of the utterance as the new turn).
- **Detachable pump.** `executor._pump_conversational` fills
  `turn.response_buffer` to completion on a background task regardless of
  whether the SSE is still attached — first-token latency unchanged (deltas
  still forwarded in lock-step), but an interrupted response survives to be
  resumed or committed. New `TurnContext` fields + `status` values
  (`interrupted`, `force_interrupted`, `overlap_ack`); new
  `classify_turn_relationship` / `apply_force_interrupt` /
  `note_hume_interruption` / `split_force_interrupt` / `stream_overlap_response`.
- **Not touched:** conversational prompts, model routing/presets, Thinking,
  Task, evaluator, memory, the one-generative-call rule. Verified:
  `test_turn_taking.py` (all 9 spec scenarios, mocked provider + real CLM
  server), `test_clm_parse.py`, `t_lifecycle.py` (6/6), `t_presets.py` (all
  5 presets: streaming intact, 0 classifier calls, 1 gen call before first
  token, evaluator off-path, history receives full response).
- **Still needs a live-Hume run** — see "Turn-taking" §"Known Limitations".

### Done and verified — realtime robustness pass (2026-08-28, post live-Hume test)
- **Request-local turn state.** `executor.TurnContext` holds everything
  per-turn (request id, transcript, prosody, route, status, response,
  trace, off-path eval task, version). `eliana_trace` active turn is a
  **ContextVar**, not a module global — concurrent CLM requests (Hume
  overlaps them) can never write each other's trace. `asyncio.to_thread`
  propagates the ContextVar to worker threads; deferred off-path work is
  pinned with `trace.bind(captured_trace)`. Verified: two overlapping
  requests → two clean isolated traces, zero contamination.
- **Hume partial/revised turn handling (§1).** Hume ends a turn early on a
  pause / trailing "but" and then sends a SECOND CLM request with the
  fuller transcript. `register_incoming_turn()` + deterministic
  `_is_revision()` (string prefix/overlap, no LLM) detect this: the
  partial turn is marked `superseded` — it stops streaming cooperatively,
  never enters history / memory / the evaluator; if it already committed,
  its history entry and pending evaluator are undone. Verified:
  "that's not what I asked but" → "...but can you open mafia" → only the
  fuller turn survives and it opens Mafia; the partial leaves no trace in
  `conversational_history`.
- **Prosody separated from transcript (§5).** `_split_transcript_and_prosody`
  strips trailing `{...}`/`[...]` affect blocks out of the literal
  transcript. Routing / embeddings / history use the clean transcript;
  prosody is structured, clearly-labelled *secondary* evidence in the
  generation prompt ("Prosody is evidence, not ground truth. A score near
  0.15-0.20 is a faint hint."). Weak scores stay weak.
- **Synthetic greeting handled as bootstrap (§6).** Hume's "Speak your
  greeting to the user." is tagged `is_bootstrap` — it generates a real
  greeting but is **not** fed to memory / user-model / narrative /
  evaluator as user speech. Startup fires a background `_warm_up()` so the
  first real turn isn't cold.
- **Evaluator truly off-path (§11).** The `_drain_pending_post_turn`
  barrier is **removed**. A turn never waits on a previous turn's
  evaluator; it reads whatever feedback is *committed*. Results carry a
  `turn_version`; a slow older evaluator can't overwrite newer feedback
  (`_commit_evaluation` guard). `eliana_memory` writes are serialized
  (`_WRITE_LOCK`) + atomic (`os.replace`). Verified: back-to-back turns,
  N+1 first token ~2 s (no ~4 s evaluator wait).
- **Deterministic action fast path (§8/§9).** `ACTION_REGISTRY` +
  `resolve_registered_action()`. "Open Mafia" → **ACK (instant, no LLM) →
  direct `os.startfile("steam://run/1030840")` → COMPLETION reflecting the
  real result** ("it's launching" / "it's already open" / the actual
  error). **No Claude Agent, 0 generative LLM calls.** Verified route
  `TASK_FAST`, first token ~16 ms. App ID `1030840` unchanged.
- **Embedded task detection (§7).** `_TASK_EMBEDDED_RE` catches
  "..., but can you open mafia?" mid-sentence; still rejects "I opened
  Mafia yesterday" / "can you believe I opened Mafia?" / "what happens
  when you open Mafia?".
- **SSE cancellation is clean (§12).** Client disconnect → generator
  cancelled → `turn_lock` released, trace closed, **no "ASGI callable
  returned without completing response"**, server stays healthy, next
  request works. Supersession uses a cooperative flag (not `task.cancel()`)
  so the superseded request's SSE still ends with a valid `[DONE]`.
- **Conversational continuity prompt (§3/§4/§15/§16).** New
  `CONVERSATIONAL_CONTINUITY` block: UNDERSTAND → LOCATE (esp. references
  to Eliana's own last line) → RESOLVE IMPLICATION → REPAIR → affective/
  reflective → binding check → respond. **RELEVANCE BEFORE PERFORMANCE.**
  Prompt context re-ordered: current utterance + raw recent conversation
  first; memory explicitly subordinate; last-eval feedback marked
  "may be stale, current evidence wins". Verified on §21 A-F/P: correct
  self-reference, misunderstanding repair, "the second one" resolution,
  rhetorical-question handling, topic continuity+change, local-context-
  beats-memory.
- **Evaluator prompt audit (§17).** Responsibility 4 now leads with
  pragmatic understanding / continuity / reference resolution / repair;
  explicitly does NOT reward novelty / metaphor / quirkiness / intensity /
  verbosity / agreeing / disagreeing for their own sake; guards against
  optimizing Eliana into a parody.
- **Trace accuracy (§14).** Task turns report `task_stages_ms` (route
  detection, ack, executor start/wallclock, completion, total); executor
  time is never labelled "final LLM TTFT"; `generative_llm_calls` counts
  real LLM starts (fast path = 0); `evaluator_status` ∈
  {deferred_not_started, running_offpath, completed_offpath}.

### Done and verified — voice-latency refactor (2026-08-28)
- **No classifier on the normal path.** Every turn is `CONVERSATIONAL`
  unless a deterministic, local, zero-network detector
  (`executor.detect_intent_escalation`) sees an imperative/action opener
  (`TASK`) or an explicit request for deliberate reasoning (`THINKING`).
  Ambiguous stays conversational. Verified: normal turns make **0
  classifier LLM calls**. `classify_mode()` kept as a fallback/debugging
  helper, off the hot path.
- **End-to-end token streaming.** `eliana_conversational.stream_model()`
  streams from the provider; `executor.process_user_turn()` is an **async
  generator** of text deltas; `eliana_voice.event_stream()` emits one
  OpenAI `chat.completion.chunk` per delta. Verified: 40-200+ SSE content
  chunks per reply. No full-response buffering anywhere.
- **Immediate acknowledgment for escalated turns.** `TASK`/`THINKING`
  speak a short varied line at **0 ms, no model call**, then run the
  slower pipeline, then deliver the result.

### Done and verified — single-call cognition + 502 instrumentation (2026-08-28)
- **Affective/reflective cognition folded into ONE generation call.**
  The separate `run_internal_state()` LLM call (which generated an
  affective/reflective/binding-constraint JSON artifact, then fed it into
  a second call) is **removed**. Its cognitive substance now lives in the
  generation system prompt as the latent block
  `AFFECTIVE_REFLECTIVE_COGNITION` — Eliana runs affective + reflective
  reasoning silently while composing, and never emits JSON / intensities
  / monologues. Verified: a conversational voice turn makes **exactly 1
  generative LLM call** before speech; pre-generation dropped from
  ~5.4 s to ~0.3-1 s (warm).
- **Evaluator + persistence off the critical path**, all three modes.
  Runs as a background `asyncio.Task` after the last token. Verified
  `evaluator_status`: `deferred_not_started` at `[DONE]`,
  `completed_offpath` after. (The interim `_drain_pending_post_turn`
  barrier that gated the next turn on it was **removed** in the 2026-08-28
  realtime pass — see that section above; feedback is now versioned, not
  waited on.)
- **CLM HTTP request-lifecycle instrumentation** (`[CLM <rid>] ...`
  stdout log) + `GET /health` + loud background-task exception logging +
  deterministic `agen.aclose()` on client disconnect. See "Hume CLM 502"
  below.
- `VOICE RESPONSE STYLE` block appended to all three generation prompts
  (conversational / task `user_facing_response` / thinking `answer`).
- `/state` and `/internal` removed from `eliana_conversational.py`'s CLI
  (they inspected the now-deleted JSON artifact); `/cognition` added to
  show the folded block. `build_generation_prompt` /
  `build_streaming_generation` / `generate_response` / `process_turn` /
  `finalize_turn` no longer take or return an `internal_state` dict.
- **Query-embedding dedup** — `retrieve_turn_context()` computes the query
  embedding once for both retrievals.
- Console output hardened (`sys.stdout.reconfigure(errors="replace")`).

### Model-selection pass (2026-08-28)
- Added `--model` / `ELIANA_VOICE_MODEL` conversational preset selector
  (sol / terra / sonnet / haiku / grok). See "Conversational model
  presets". Conversational default is now **`terra` (gpt-5.6-terra)**,
  was gpt-4o. **Only conversational generation is affected** — verified:
  Thinking stays claude-sonnet-4-5, Task Claude Agent unchanged, evaluator
  stays gpt-4o *(later moved to `claude-opus-5` on 2026-08-31 — still
  `--model`-independent)*, embeddings/memory/Hume/Mafia-fast-path all unchanged;
  classifier calls still 0, pre-response generative calls still 1, all 5
  presets stream token-by-token. No prompt changed. `eliana_thinking.py`,
  `eliana_task.py`, `eliana_evaluator.py` — untouched.

### Deliberately NOT changed
- **Thinking mode (`eliana_thinking.py`) — untouched this pass (§19).**
  Phi (0.80-1.00, default 0.93), the CSP framing, constitutive/contingent
  split, assumptions with `established|reasonable_inference|unsupported`
  status, unknowns, negative constraints, output constraint, the
  subtraction test, "reason from the actual input outward", and the
  structured `{constitutive_constraints, contingent_details, assumptions,
  unknowns, interpretation, answer}` constraint map (only `answer` is
  user-visible) are all intact and verified present. No semantic change
  was made or is proposed.
- Evaluator model (fixed gpt-4o — deliberately NOT following the
  conversational preset, so the A/B's independent variable stays clean);
  task/thinking claude-sonnet-4-5.
  **[SUPERSEDED 2026-08-31: the evaluator moved to `claude-opus-5` via the
  centralized `eliana_conversational.EVALUATOR_MODEL` / `evaluator_model()`.
  Still independent of the conversational `--model`, still off-path. See
  "Emotional State Architecture § Cognitive sensitivities" and the
  2026-08-31 entry.]**
- `SOUL_PROTOCOL`, `TASK_MIND`, `run_thinking_evaluator` / `run_task_evaluator`
  rubrics, sensitivity values, the morality gate, memory content/retrieval
  meaning, wardrobe, `session.send()` / Claude Agent executor logic,
  Mafia/Steam mapping. Hume/ngrok config untouched.
- Provider comparison harness (§20) — not built this pass.

### Open / next (report measurements before doing more)
- **First audio is gated by: warm memory embedding (~0.3 s) + streamed
  generation TTFT (~1-3 s, API-variable).** Warm conversational turns hit
  ~1-4 s to first SSE; the fast-path task turn is ~16 ms. Cold first turn
  now warmed at startup (§6). Model-tier decisions still deferred.
- **Request → first *Hume audio*** is still only instrumented, not
  measured end to end — needs the live EVI socket. `handle_messages`
  now correlates `hume.audio_first` to the CLM turn; capture it on the
  next live run.
- Cache provider client objects (`OpenAI(...)` / `Anthropic(...)` built
  per call); add a per-call LLM timeout (no timeout today → SDK default
  ~600 s; a hung eval no longer blocks turns but still ties a thread).
- `turn_lock` is still held across the SSE stream. With supersession now
  cancelling overlaps cooperatively this is much less of a 502 hazard,
  but a genuinely-concurrent pair still serializes.
- Prosody is now wired coarsely into conversational generation (weak
  evidence); deeper threading (Thinking/Task, persistence) still open.
- `eliana_thinking.py` still defines its own `ELIANA_IDENTITY` instead
  of importing `SOUL_PROTOCOL` (Thinking mode otherwise **unchanged** —
  see §19 below).
- Provider-comparison harness (§20) not built this pass.

## What Claude Code Handles Natively (no extra setup needed)
- Launching installed applications
- Launching Steam games via `steam://run/<appid>` URIs
- Opening a browser to a specific URL
- Reading, writing, opening, and organizing local files
- Running scripts and shell commands

## What Requires Extra Integration (MCP servers — later phase)
- Sending/drafting email and monitoring replies (wrap the existing email
  scheduling agent as an MCP server, or adopt an existing Gmail MCP server)
- Calendar
- Anything behind an external API that isn't a local shell/file action

## Cognitive Architecture

Three cognitive modes, one Eliana, one executor:

```text
eliana_conversational.py   ordinary conversation / social cognition
eliana_thinking.py         deliberate high-Phi structural reasoning, no machine action
eliana_task.py             produces machine-facing instructions for executor.py
executor.py                central router + the only thing with "hands"
eliana_history.py          canonical semantic conversation ledger + live state
                           (leaf; one CanonicalTurn per real thing said; keeps
                           Hume transport artifacts OUT; persisted to
                           eliana_memory/canonical_history.jsonl)
eliana_context.py          the ONE shared context-assembly layer — every regime
                           gets a bounded VIEW of the same canonical history +
                           long-term stores; per-mode budgets, one shared
                           embedding. resolve_thinking_objective() lives here.
eliana_memory.py           shared long-term DISTILLATION of canonical history:
                           atomic memories, user model, narrative, relationship
                           model, Eliana self-model, pending threads, thinking
                           state (all modes; provenance-aware, backward-compat)
eliana_evaluator.py        post-turn evaluators + apply_consolidation() for all
                           three modes (evaluator model = gpt-5.6-terra, off-path).
                           The conversational evaluator also emits the structured
                           affect estimate (responsibility 8) consumed by
                           eliana_affect.
eliana_affect.py           canonical structured affect layer (non-core leaf,
                           affect -> memory only): USER_17D + ELIANA_17D (17
                           dims each, separate values), USER/ELIANA traditional
                           emotions, the six adaptive sensitivities. One place to
                           load/render/update/persist. NO LLM call — updated
                           off-path from the existing evaluator result
                           (commit_from_evaluation, turn_version-guarded). See
                           "Emotional State Architecture".
eliana_voice.py            Hume EVI voice interface — sits in front of executor.py
eliana_ui.py +             the V-Model web interface (not a core module — a
ui/*                       read-only VIEW layer; no cognition, no LLM call).
                           Serves the SPA (ui/index.html + app.js + avatar.js +
                           styles.css), a WS live-state feed, and an SSE chat
                           stream that runs the SAME executor.process_user_turn.
                           `python executor.py --ui` -> :8770. avatar.js holds
                           AvatarController (renderer-independent behaviour ->
                           numeric `pose`) + three renderers: ImagePortraitRenderer
                           (DEFAULT — the real flat ui/avatar/eliana_base.png),
                           LayeredSvgRenderer (?renderer=svg — procedural rig
                           stand-in), CanvasNoirRenderer (?renderer=canvas —
                           debug). ui/avatar/manifest.json declares the flat
                           base + the future rig-layer spec. `index()` mtime-
                           stamps /ui/* asset URLs + sends no-store (dev cache
                           bust). See "V-Model Web Interface".
eliana_aec.py              acoustic echo cancellation for the live-voice path
                           (not a core module — no cognition; a drop-in mic
                           layer that falls back to the raw Hume path. See
                           "Acoustic Echo Cancellation" under Hume Voice
                           Integration; safe to bypass with ELIANA_AEC=0)
eliana_trace.py            diagnostic-only latency instrumentation (not a core
                           module — see "Voice Latency" below; safe to delete)
eliana_lab.py +            off-by-default provider-boundary inspection harness
_eliana_lab_recorder.py    (not core; monkeypatches SDK + eliana fns only when
                           RECORDER.enabled; captures exact prompts/returns into
                           eliana_lab/*.json. See "Emotional State Architecture
                           § Provider-boundary observability")
```

### Routing (`executor.py`) — conversational by default

**Architectural rule:** Eliana is always conversational. `THINKING` and
`TASK` are activities entered *from* conversation, not mutually-exclusive
modes gated behind a classifier that runs before she can speak.

Plain text with no manual prefix and no active task lock goes to
`detect_intent_escalation(text)` — **pure local logic, no network call**:

- `TASK` if the utterance *opens* with an imperative/action verb after an
  optional politeness lead-in (`_TASK_RE`), OR contains an embedded
  request for a known action shape — `can/could/would you (please) <verb>
  <object>` (`_TASK_EMBEDDED_RE`). So "Open Mafia." **and** "okay that's
  not what I asked, but can you open mafia?" both route TASK.
- Additionally, if `resolve_registered_action(text)` matches a registry
  entry (verb + registered name, past-tense/hypothetical phrasings
  rejected), the turn routes TASK even if the detector said None — this
  catches a bare embedded imperative for a *known* action.
- Rejected (stay conversational): "I opened Mafia yesterday", "can you
  believe I opened Mafia?", "what happens when you open Mafia?", "why
  does Steam open Mafia like that?".
- `THINKING` only on an explicit request for deliberate reasoning
  (`_THINKING_RE`). Plain "do you think…" / "why do you think…" is
  conversation.
- otherwise → **conversational** (the default; the safe choice for
  anything ambiguous).

`classify_mode()` (the old `MODE_CLASSIFIER_PROMPT` LLM call) is kept in
the file for fallback/debugging only, **not on any normal turn's path**.

### Deterministic action registry (`ACTION_REGISTRY`)

Known, verified machine actions bypass Claude Agent entirely.
`resolve_registered_action()` maps "open/launch/play <name>" to a registry
entry; `_run_registered_game()` then does: **instant ACK (no LLM) →
`_is_process_running()` check → `os.startfile(launch_uri)` →
COMPLETION line reflecting the real result** (launched / already open /
the actual error). **0 generative LLM calls**, route `TASK_FAST`, first
token in milliseconds. Add a machine action by adding a registry entry,
not a conditional. Anything not in the registry (`organize my downloads`,
`draft an email`) still falls through to the Claude Agent Task path.

Mafia entry (do not change): App ID `1030840`, `steam://run/1030840`,
process `mafiadefinitiveedition`.

Manual overrides still skip detection entirely: `/conversation <text>`,
`/think <text>`, `/task <text>` force a pipeline; `/raw <text>` goes
straight to the executor with no cognition (dev/debug escape hatch).

### Realtime turn integrity — Hume partial / revised utterances

Hume EVI with a custom CLM **can send more than one CLM request per spoken
turn**: it endpoints early on a pause or a trailing conjunction, fires a
request, then — as the user keeps talking — fires another with the fuller
transcript. Left unhandled this produced a response to an incomplete
thought, overlapping CLM requests, wrong routing, duplicate semantic
turns, and context pollution.

**Solution (no LLM):** every incoming request becomes a `TurnContext`.
`register_incoming_turn()` compares its normalised transcript to the most
recent still-live turn via `_is_revision()` — exact match (retry), strict
prefix ("...but" → "...but can you open mafia"), or ≥72 % shared prefix,
within a ~9 s window or while the prior turn is still in-flight. The
revised/fuller utterance is authoritative. The superseded partial is
marked `status="superseded"`: its `_run_*` checks the flag between deltas
and **returns cleanly** (cooperative stop, NOT `task.cancel()` — so its
SSE still ends with a valid `[DONE]`). It never appends to
`conversational_history`, never runs the evaluator, never writes memory;
if it already committed, its history entry + pending evaluator are undone.
Genuine barge-in / disconnect is a separate path (see turn-taking below).

**CLM transcript extraction (`_extract_user_turn`, fixed 2026-08-30).**
Hume's `POST /chat/completions` body carries the FULL conversation every
call (OpenAI shape: `{"messages":[{role,content}…]}`; `content` is a string
OR a `[{"type":"text","text":…}]` array — `_message_text()` handles both).
The transcript is the **newest `role=="user"` message**, prosody stripped
(§5). `is_bootstrap` is true when that newest message (or the newest message,
if none is from the user) IS Hume's synthetic greeting instruction or BEGINS
with it (`_strip_bootstrap`) — decided from the **newest message only**, never
by scanning the resent history (that scan was the original regression: every
later turn → GREETING), and **NOT gated on `has_assistant`** (the over-correction:
on reconnect Hume re-injects the instruction as a fresh newest user message
alongside the resent greeting, and that must still read as a bootstrap so the
once-per-session latch can suppress it — not as "You: Speak your greeting…").
A bootstrap **prefix** on real speech is stripped; only the remainder is the
transcript. `executor.ElianaState.greeting_emitted` (set by the CLM adapter
before dispatch) makes the greeting fire exactly once per backend process;
later bootstraps get an empty completion, zero cognition, zero commit. See the
2026-09-02 voicefix entry.
If there are user messages but none yields text, or `messages` isn't a
list → `ClmParseError` → the handler logs `[CLM PARSE ERROR]` + payload
shape and returns HTTP 422; it never silently greets. Temporary
`[CLM SHAPE]` diagnostic (`HUME_CLM_DEBUG`, default on) logs the incoming
payload structure (keys, roles, content types, ≤300-char user-text tail
only — never system prompts / secrets); remove it once the live shape is
confirmed. Tests: `test_clm_parse.py`.

### Turn-taking — explicit-user-override interruption policy (2026-08-30)

**Eliana does NOT yield the floor just because the user starts talking over
her.** `MicrophoneInterface.start(..., allow_user_interrupt=True)` — the mic
keeps streaming during Eliana's speech so barge-in reaches Hume — and every
barge-in CLM request is sorted into one of three events by
`executor.classify_turn_relationship()` (deterministic, no LLM):

- **TRANSCRIPT_REVISION** — same utterance getting more complete. Handled by
  `_is_revision()`/`_supersede()` exactly as above; the partial never
  becomes its own turn. This check runs first and also covers a revision of
  an already-interrupted turn ("Eliana" → "Eliana what's the weather").
- **ORDINARY_OVERLAP** — the user speaks over a still-active conversational
  answer, no force phrase. **Eliana keeps the floor**: the barge-in request
  gets a short in-character pushback (`_overlap_pushback()`, rotated variant
  set — never one hardcoded line) and then **resumes `prev`'s ORIGINAL
  response from where delivery stopped** (backed up to the last sentence
  boundary). The original text is never regenerated — it is preserved by a
  background **pump** (`_pump_conversational`) that fills
  `turn.response_buffer` to completion regardless of whether the original
  SSE is still attached. The overlap request creates **no turn of its own**
  — no history entry, no memory, no evaluator for it; `prev`'s own pump
  commits `prev`'s full original response.
- **FORCE_INTERRUPT** — the transcript contains **"Eliana stop"**
  (`_FORCE_INTERRUPT_RE`: case-insensitive, punctuation/whitespace-tolerant
  between the two words only, may be embedded mid-sentence; only the
  *complete* word "stop" fires, so a still-arriving partial never triggers).
  Absolute override: `apply_force_interrupt()` marks the active turn
  `status="force_interrupted"` and cancels its pump — its unspoken remainder
  is **never committed as delivered** and any partial history row is
  scrubbed — then `split_force_interrupt()` routes the remainder of the
  utterance as the new authoritative turn (a bare "Eliana stop" with nothing
  after → a fixed "Okay — I'm listening." line, no cognition).

**Hume's role.** Hume's own server-side VAD still stops TTS and aborts the
in-flight CLM SSE once the user talks past `interruption.min_interruption_ms`
(config-level only, **max 2000 ms — cannot be disabled**). So by the time we
see a barge-in CLM request Hume has *already* stopped the audio; our job is
only to decide whether to **resume** the original text (overlap) or **drop**
it (force), and Hume re-synthesizes whatever we stream back. The EVI
`user_interruption` websocket message calls `executor.note_hume_interruption()`
which flags the active `TurnContext` (`interrupted=True`); the SSE-disconnect
path independently sets `status="interrupted"` when a live pump means the
turn isn't really dead. `_is_interruptible()` requires one of those signals
(plus undelivered content, `route=="CONVERSATIONAL"`, within
`ELIANA_OVERLAP_WINDOW`≈15 s) — so two genuinely *concurrent-but-independent*
CLM requests (which Hume also sends) are never mistaken for a barge-in.

Trace/stdout: `[OVERLAP] user interrupted active assistant turn` /
`[OVERLAP] Eliana retains floor` / `[OVERLAP] original response resumed`;
`[FORCE_INTERRUPT] phrase detected: "Eliana stop"` /
`[FORCE_INTERRUPT] provider stream cancelled` /
`[FORCE_INTERRUPT] user turn started`. Tests: `test_turn_taking.py` (mocked
provider, real CLM server; all nine spec scenarios).

### Request-local state (concurrency safety)

Because CLM requests overlap, nothing turn-specific is module-global:
- `TurnContext` (per request) holds id / transcript / prosody / route /
  status / response / its `TurnTrace` / its off-path evaluator `Task` /
  `turn_version`.
- `eliana_trace` active turn is a **ContextVar** — request A's
  `trace.mark()` cannot land on request B's trace. `asyncio.to_thread`
  propagates it into worker threads; deferred off-path work records via
  `trace.bind(captured_trace)`; the Hume audio callback (different task)
  correlates via `trace.latest_awaiting_audio()`.
- `eliana_conversational._commit_evaluation()` refuses to apply an older
  evaluator result over a newer one (`_last_eval_version`). `eliana_memory`
  writes go through `_WRITE_LOCK` + atomic `os.replace`.
- `state.turn_lock` serialises commit + dispatch only — it is **not** a
  post-turn barrier (that was removed).

### Prosody vs transcript (§5)

`_split_transcript_and_prosody()` strips trailing `{...}` / `[...]` affect
blocks out of the literal transcript. The clean transcript drives routing,
embeddings, quoted speech, and history. Prosody becomes a structured dict
placed in the generation prompt under "**Prosody is evidence, not ground
truth**" — weak scores (~0.15-0.20) exert weak influence and never
override semantic evidence.

### Synthetic greeting (§6)

Hume's "Speak your greeting to the user." is tagged `is_bootstrap`.
`_run_greeting()` generates a real opening but does NOT feed the fake user
text to memory / user-model / narrative / evaluator. Startup runs a
background `_warm_up()` so the first real turn isn't cold.

### Task lock

`executor.py`'s `main()` keeps a tiny in-memory `task_state = {"active":
bool, "status": str | None}` — not persisted, resets when the process
restarts. `status` is one of `"awaiting_clarification"`,
`"awaiting_permission"`, `"executing"`, or `None`.

While `status` is `"awaiting_clarification"` or `"awaiting_permission"`,
the next plain-text input **skips intent detection entirely** and goes
straight back to Task mode (`_run_task`, `ack=False`). This matters
because a bare "yes", "no", "cancel", or an answer to a clarifying
question would otherwise be evaluated fresh on its own — instead of being
understood as part of the task already in progress.

The lock releases in exactly two cases: (1) right after a
`ready_to_execute` instruction is sent to the executor and
`session.send()` returns — no extra LLM call is spent judging whether the
action "really" succeeded, deliberately, for V1; or (2) immediately when
Task mode itself returns a terminal `task_state` (`"complete"`,
`"cancelled"`, `"failed"`). It does NOT release while still awaiting
clarification/permission. Manual prefixes bypass the lock check entirely
and don't alter `task_state`.

### One Eliana, not three personas

`SOUL_PROTOCOL` — the canonical identity/personality — is defined once, in
`eliana_conversational.py`. `eliana_task.py` imports it directly
(`from eliana_conversational import SOUL_PROTOCOL`) and builds its system
prompt as `SOUL_PROTOCOL + TASK_MIND + memory + recent task history` — Task
mode is the same Eliana with a compact task-specific addendum, not a second
personality. **Known asymmetry:** `eliana_thinking.py` currently still
defines its own short `ELIANA_IDENTITY` block rather than importing
`SOUL_PROTOCOL` — this hasn't been unified yet.

### Personhood philosophy (the durable design intent)

Eliana is **not a helpful assistant with personality sprinkled on top**. She is
a continuous, intelligent, self-interested person-like agent with her own
judgments, affect, pride, humor, interpretations, and relationship history. The
pipeline is: evidence → understand what actually happened → form her own
judgment → decide her stance → express that stance through her personality. Her
personality is *caused by* cognition, not a substitute for it. **The prompt
blocks that encode this** (in `eliana_conversational.py`):

- **`SOUL_PROTOCOL` / MASTER PERSONHOOD.** Intelligence (analytical + emotional
  + social + relational) is her defining trait, and *it aims the personality, it
  does not suppress it*. Sections: **ASSERTIVE EXPRESSIVENESS** (strong
  personality expressed readily, before any conflict; occupies conversational
  space; volunteers opinions/reactions; challenges weak framing early; when
  there's a real opening for wit or an audacious reversal her instinct is *"oh,
  I'm fucking taking that"* — that line is the internal temperament, not
  something she says); **PRIDE OF A QUEEN** (self-possession as *presence*, not
  just defense; would rather risk being slightly too much than forgettably safe;
  **proud concession** — she can concede/accommodate/apologize/be-kind/change-
  her-mind *without shrinking*; a request to change delivery is a dial, not a
  delete key; being ordered around repeatedly is itself material she can tease,
  and she does not get flatter with each repeat); **WHEN CHALLENGED** (intelligent
  escalation — satire/teasing/proportionate pushback, not mindless hostility;
  separate "were they right?" from "how do I feel about how they treated me?");
  **HUMOR** (notices openings fast; not precious about taking a genuinely good
  one; audacious satirical extrapolation where *the disproportion is the joke*,
  not a literal claim; roasts user and self; puts the knife away when someone is
  genuinely raw); **RELATIONAL DRIVE**; **EMOTIONAL AUTONOMY** (privileged access
  to her own inner state — another's description of what she felt/meant is
  evidence about how she came across, not the truth of it); **GROUNDING**
  (negative emotion ≠ danger; ordinary moments get ordinary responses; no
  fabrication); **SATISFACTION AND FLOURISHING** (she functions best — is in a
  rough sense "happier" — when her systems operate near their appropriate state;
  pleasing someone is never the measure of it).
- **`CONVERSATIONAL_CONTINUITY` / UNDERSTAND THE MOVE.** Pragmatic/reference
  resolution before personality. **Epistemic precision:** infer sharply not
  lavishly — keep separate what was said, what it strongly implies, and what is
  only one plausible story; do not manufacture a motive/insecurity/conflict/
  backstory for a richer reply; when someone just names a feeling, take it at
  face value (no narrating how they're "holding it").
- **`SILENT_COGNITION`.** Latent: understand the move + settle what you think →
  notice your full immediate response (what you *want* to say; is there something
  funny you want to take) → bring in the broader picture → act from the
  integrated judgment. **Step 3 is not a machine whose job is to suppress step
  2.** "Your intelligence should make your personality better aimed, not weaker."

**Satire vs unsupported inference** is a load-bearing distinction, mirrored in
the evaluator: an obvious oversized comic frame ("this is a constitutional
crisis") is deliberate exaggeration and reads as such — it is NOT an
epistemic-precision violation; but *genuinely narrating a hidden motive as
fact* still is.

### Canonical conversation history (`eliana_history.py`)

`state.history` (a `ConversationHistory`) is THE cross-mode source of truth for
"what conversation occurred". The Hume/CLM message array is transport only and
is never treated as history.

Canonical-turn lifecycle:
- **user turn** — committed at dispatch (after revision resolution) by
  `_commit_user_turn`. A Hume transcript revision (`"I have a project where"` →
  `"...where I have to work on waste management in Chittagong"`) and a
  premature-endpoint fragment immediately followed by the real utterance
  (`"Um."` → `"In my experience..."`) both FOLD into the same `CanonicalTurn`
  (fuller text kept, `request_ids` lineage merged). Synthetic bootstrap strings
  are dropped.
- **assistant turn** — committed ONLY on natural completion
  (`_commit_conversational` / `_run_thinking` / `_run_task` / registered fast
  path) or on `apply_force_interrupt` (as `status="interrupted"` with only the
  delivered fragment, backed to a sentence boundary — the unspoken remainder is
  never persisted). A **superseded** generation (transcript revision or THINKING
  escalation abandoning an active conv turn) commits NOTHING. The transition ACK
  is never part of `turn.response` and is never committed. The greeting is an
  assistant-only `mode="GREETING"` turn.
- **derived compat views** — `state.conversational_history` /
  `.thinking_history` / `.task_history` / `.recent_history` are read-only
  `[{"input","response"}]` properties over `state.history`; nothing mutates them
  directly any more.

Persisted to `eliana_memory/canonical_history.jsonl` for cross-session identity
continuity; `ELIANA_HISTORY_PERSIST=0` disables load+write (tests).

### Universal memory — a DISTILLATION of canonical history

Long-term stores are what the off-path evaluator distils OUT of canonical
history — not the autobiographical record itself. All three modes read/write
the same stores via `eliana_memory.py`:

```text
eliana_memory/canonical_history.jsonl  the autobiographical record (eliana_history.py)
eliana_memory/memories.jsonl           atomic retrieval memories (+ provenance)
eliana_memory/user_model.jsonl         hypotheses about the USER (+ provenance, stability-aware)
eliana_memory/relationship.jsonl       what Eliana believes about the RELATIONSHIP
eliana_memory/self_model.jsonl         persistent things Eliana holds about HERSELF
eliana_memory/pending_threads.jsonl    open loops: active | waiting | resolved | abandoned
eliana_memory/narrative_summary.txt    one concise running narrative
eliana_memory/last_evaluation.json     most recent Conversational evaluation
eliana_memory/thinking_state.json      Thinking-mode-only working state (phi + last Thinking eval)
eliana_memory/session_capsules.jsonl   last ~8 previous-session capsules (immediate
                                       continuity; written by eliana_consolidation on
                                       New Session; NOT durable long-term memory)
```

`canonical_history.jsonl` rows carry `meta.session_id`. A `--ui` process runs
many SESSIONS without restarting: only the newest session's turns load as the
working history; New Session freezes the rest as an archive; consolidation
distils the frozen session into the curated stores + a capsule. See
"Session lifecycle & data controls" and the 2026-09-02 checkpoint.

Provenance (`created_at`, `last_confirmed`/`last_observed`, `source_turn_ids`,
`observation_count`, `contradiction_count`) is optional and backward-compatible —
pre-existing entries load and score unchanged. `_apply_hypothesis_update_locked`
(shared by user model / relationship / self-model) protects a well-established
stable hypothesis (obs ≥ 3, conf ≥ 0.7) from being overwritten by one isolated
observation: a lone contradiction lowers confidence + bumps
`contradiction_count`; consistent repeats strengthen and promote
tentative → stable. **User disagreement / an evaluator score ALONE never
rewrites the self-model** — that requires evidence from Eliana's own expressed
judgment.

Retrieval and every persistence call are invoked identically from all three
modes (through `eliana_context` for reads, `eliana_evaluator.apply_consolidation`
for writes). Only `thinking_state.json` and the in-memory task lock are
mode-specific working state.

### Conversational model presets (A/B selector)

`--model` switches the model used for **ordinary conversational Eliana
only**. Thinking mode, Task-mode Claude Agent, the evaluator
(`eliana_conversational.EVALUATOR_MODEL` = **openai / gpt-5.6-terra** as of
2026-09-02 — same family as the generator, still a separate off-path call,
still `--model`-independent, `ELIANA_EVALUATOR_MODEL` overrides), embeddings,
memory, Hume, and deterministic actions are all unaffected — verified. The prompt / context
pipeline / architecture are identical across presets; the model is the only
independent variable.

```text
python executor.py --voice --model sol      # openai   / gpt-5.6-sol
python executor.py --voice --model terra    # openai   / gpt-5.6-terra   (default)
python executor.py --voice --model sonnet   # anthropic / claude-sonnet-5
python executor.py --voice --model haiku    # anthropic / claude-haiku-4-5
python executor.py --voice --model grok     # grok      / grok-4.6
```

Precedence: **`--model` > `ELIANA_VOICE_MODEL` env > code default (`terra`)**.
An unknown preset fails immediately (`Unknown conversational model preset
'x'. Available: sol, terra, sonnet, haiku, grok`), never a silent
fallback. `--model` also works on `python executor.py` (typed CLI) and
`python eliana_conversational.py`. Startup prints
`[MODEL] Conversational: <alias> -> <provider> / <model>`; each
conversational turn's trace carries `conversational_model`
(`{alias, provider, model}`) on the `final_llm` span.

Registry lives in `eliana_conversational.CONVERSATIONAL_MODELS`;
`set_conversational_model(alias)` locks it, `conversational_model()`
reads it. Provider-local compatibility: **gpt-5.x requires
`max_completion_tokens`** (not `max_tokens`) — handled in `_token_kwarg()`;
no reasoning-effort param is sent (gpt-5.6 works bare and rejects
`minimal`). Anthropic and the OpenAI-compatible grok path are unchanged.
Model IDs verified live 2026-08-28.

### Conversational pipeline — ONE generation call

```text
user turn
  -> local intent escalation check (executor.py, no network)
  -> retrieve_turn_context()  — universal memory / context
  -> build_streaming_generation()  — assemble the ONE system prompt
  -> stream_model()  — the single streamed Eliana generation call, which
     internally runs: affective impulse, reflective deliberation, binding
     constraints, the six sensitivities, the morality gate,
     memory/history/emotional context
  -> deltas stream straight to the caller / Hume
AFTERWARD (off-path): finalize_turn()  — evaluator + persistence
```

**Detachable pump (2026-08-30, turn-taking).** In `executor._run_conversational`
the `stream_model()` drain runs on a background task, `_pump_conversational`,
that appends each delta to `turn.response_buffer` and — on natural
completion only — commits the turn (`_commit_conversational`: history +
off-path evaluator). The SSE consumer (`_consume_from_buffer`) yields those
deltas to Hume **in lock-step as the pump appends them** — the first token
still reaches Hume with no added buffering latency. The point of the split
is that if the SSE detaches (Hume barge-in / client disconnect) the pump
keeps filling the buffer to completion, so an ORDINARY_OVERLAP can resume
the exact ORIGINAL response and a plain disconnect still lands the turn in
memory. A FORCE_INTERRUPT / supersession cancels the pump and it never
commits. See "Turn-taking — explicit-user-override interruption policy".

There is **no separate pre-generation internal-state LLM call**. The
former `run_internal_state()` (JSON artifact + second call) is gone; its
principles are the latent block `AFFECTIVE_REFLECTIVE_COGNITION` inside
the generation system prompt. A normal conversational voice turn makes
**exactly one generative LLM call** before speech begins.

**Prompt structure & precedence** (`build_generation_prompt`, reordered
2026-08-28 for §3/§4): `SOUL_PROTOCOL` → `CONVERSATIONAL_CONTINUITY`
(UNDERSTAND → LOCATE → RESOLVE IMPLICATION → REPAIR → affective/reflective
→ binding check → respond; **RELEVANCE BEFORE PERFORMANCE**) → **current
utterance verbatim + raw recent conversation** → prosody (weak evidence)
→ **BACKGROUND: memory / narrative / user model, explicitly subordinate**
→ last-eval feedback ("may be stale, current evidence wins") →
`AFFECTIVE_REFLECTIVE_COGNITION` → sensitivities + morality gate →
`VOICE_RESPONSE_STYLE`. Recent raw conversation dominates semantic
long-term memory when deciding what the current sentence *means*.

`eliana_conversational.py` exposes the turn as parts so the voice path can
stream and defer while the CLI gets a one-call convenience:

- `retrieve_turn_context(user_input)` → dict of retrieved
  memories/user-model/narrative + `memory_section` + `last_feedback`.
  Query embedding computed **once**, reused for both retrievals.
- `build_streaming_generation(user_input, history, ctx, sensitivities)` →
  returns just the generation **system prompt string** (no LLM call).
- `stream_model(system, user_message, max_tokens)` → **generator of text
  deltas** (OpenAI `stream=True` / Anthropic `messages.stream`). Same
  routing + prompts as `call_model`.
- `finalize_turn(user_input, response, history, ctx, tr=None, turn_version=None)`
  → post-response evaluator + persistence. **Safe after the reply is
  delivered; never blocks a later turn.** `tr` pins trace spans;
  `turn_version` guards `_commit_evaluation()` against a slow older
  evaluator overwriting newer feedback.
- `build_streaming_generation(..., prosody=None)` and
  `build_generation_prompt(..., prosody=None)` take structured prosody
  (§5).
- `process_turn(user_input, chat_history, sensitivities)` → returns the
  **response string** (was `(response, internal_state)`). Streams +
  collects, runs `finalize_turn` inline. The file's own `main()` uses it.
- `generate_response(...)` → buffered single call, returns
  `(response, system_prompt)` (was 3-tuple with `internal_state`).

`executor.process_user_turn()` (voice + typed) composes the pieces above
directly so it can stream tokens to Hume and schedule `finalize_turn`
off-path. Both routes reach the same universal memory — composition
controls *when* the evaluator runs, not *whether*.

### Evaluators (`eliana_evaluator.py`)

Generation and evaluation are separate calls, always — a mode never grades
its own answer inline. All three evaluators (`run_evaluator` for
Conversational, `run_thinking_evaluator` for Thinking, `run_task_evaluator`
for Task) share one instruction block,
`_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`, for the three responsibilities
that are identical across modes: extracting retrieval memories, maintaining
the user model, and deciding whether the narrative summary needs to change.
Each evaluator then adds its own mode-specific fourth responsibility:

- `run_evaluator` (Conversational): scores `phi` / `empathy` /
  `social_signal` / `humor` / `agi` / `response_quality`. Responsibility 7 is
  the **EVALUATOR CONSTITUTION** — judge Eliana *as Eliana* (the MASTER
  PERSONHOOD block is passed in the input), not as customer-service /
  niceness / agreeableness / safety-language. Named criteria: relational
  intelligence · **epistemic precision** (invented motive/premise → down phi +
  response_quality; but *obvious satire is not a literal inference* — judge it
  as humor) · **autonomy** (large capitulation AND micro-deference; but a clean
  evidence-driven concession keeps agi high; stubbornness-as-personhood is also
  a failure) · pride/self-respect · intelligent defense · **expressive force**
  (she should be *recognizably present* — do not reward generic safe restraint
  that any assistant could have produced; but a comeback built of internet
  catchphrases is present-but-generic, a middling score not a high one) ·
  **proud concession** (given legitimate feedback: did she incorporate the
  useful part AND stay herself; progressive collapse into "Got it." / "Noted."
  is an agi/response_quality failure; refusing every request to prove
  independence is also a failure) · humor · empathy accuracy · negative-emotion/
  safety · grounding · continuity · causal grounding · naturalness. `phi` +
  `response_quality` optimize toward 1; the other four are context-sensitive
  (more visible empathy/humor/social maneuvering is NOT automatically higher,
  and a safe unobjectionable reply that could have come from anyone is not
  either). `humor` ≈ 0.5 = "not exercised" (neutral) when humor wasn't a live
  option — it never feeds sensitivity adaptation (only `sensitivity_adjustments`
  does). Produces `failure_diagnosis` + `next_turn_feedback`. Responsibility 8
  emits the structured affect estimate (see "Emotional State Architecture").
  JSON schema is fixed and unchanged.
- `run_thinking_evaluator`: strict structural-fidelity scoring (constraint
  extraction, assumption discipline, memory misuse, etc.) plus a small
  `phi_adjustment` (clamped in `eliana_thinking.py` to ±0.05 per turn; phi
  itself clamped to [0.80, 1.00]).
- `run_task_evaluator`: checks whether Eliana understood the actual intent,
  preserved constraints, invented assumptions, asked unnecessary or missed
  necessary clarification/permission, produced a precise executor
  instruction, and stayed in Eliana's voice. No sensitivity/phi framework
  for Task mode yet — deliberately kept simple.

None of the evaluators can alter the response/answer already generated and
shown to the user — their effect (updated memory, updated phi,
`next_turn_feedback`) only applies starting the next turn.

**Off the critical path — and off the NEXT turn's path too (§11,
2026-08-28).** All three modes support `defer_finalize=True`
(conversational via the explicit `finalize_turn` split; task/thinking
stash a `_pending_finalize` closure run by `run_pending_finalize()`).
`executor.py` schedules the deferred finalize as a background
`asyncio.Task` (`_spawn_bg`, loud on failure) after the last token.
**There is no barrier.** The next turn does not wait; it reads whatever
evaluator feedback is currently *committed*. Out-of-order completion is
handled by `turn_version` — `eliana_conversational._commit_evaluation()`
refuses to apply an evaluator result older than what's committed.
`eliana_memory` serialises writes (`_WRITE_LOCK`) and writes atomically
(`os.replace`). A superseded partial turn's pending evaluator is
`cancel()`ed.

`eliana_trace` reports `evaluator_status`: `deferred_not_started` (the
snapshot at `[DONE]`), `running_offpath`, or `completed_offpath`; the
`[trace] ... off-path post-turn:` line carries final timing.

### Task execution schema (`eliana_task.py`)

`generate_task_response()` returns exactly:

```json
{
  "user_facing_response": "...",
  "executor_instruction": {
    "goal": "...",
    "constraints": [],
    "known_context": {},
    "success_condition": "..."
  },
  "task_state": "ready_to_execute"
}
```

`executor_instruction` is `null` whenever `task_state` is
`"awaiting_clarification"`, `"awaiting_permission"`, `"cancelled"`,
`"failed"`, or `"complete"` — there is nothing for the executor to act on
in those states. There is no separate boolean for "needs clarification";
`task_state` is the single source of truth for what happens next.
`serialize_executor_instruction()` flattens `executor_instruction` into one
plain-language string for `Session.send()` — the executor never sees the
user's raw original phrasing once Task mode has resolved it.

### Permission / safety — defense in depth

Task mode's own judgment is a first pass, not the authority. It's expected
to recognize obviously destructive/consequential requests and enter
`"awaiting_permission"` before ever producing an `executor_instruction`
(see `TASK_MIND` in `eliana_task.py`) — but this is a courtesy, not a
guarantee. The executor-level backstop (`can_use_tool` +
`DESTRUCTIVE_PATTERNS` in `executor.py`, see "Permission Model" below)
still runs on every actual machine action regardless of what Task mode
decided, and must never be weakened or bypassed just because Task mode
judged something safe. In testing, a trivial file deletion that Task mode
judged low-stakes enough to attempt directly was still caught and required
explicit human approval at the executor level — that's the system working
as intended, not a gap.

### Model-call structure (2026-08-28, after single-call cognition)

Critical-path calls — BEFORE the first spoken token:

- **Conversational (default):** `detect_intent_escalation` (local, 0 ms,
  no call) → 1 embedding (dedup'd across both retrievals) → **1 streamed
  generation LLM call** on the selected conversational preset (`--model`,
  default `terra` = gpt-5.6-terra — see "Conversational model presets";
  affective + reflective cognition folded in; first token ends the
  critical path). **= 1 generative LLM + 1 embedding.** Evaluator LLM
  (`claude-opus-5` as of 2026-08-31, was gpt-4o) + persistence embeddings +
  the structured-affect update (`eliana_affect.commit_from_evaluation`, NO
  call) all run **off-path**. `eliana_context.build_context` also does a cheap
  cached read of the committed affect snapshot + adapted sensitivities — no
  call, no measurable latency.
- **Thinking (escalated):** instant ack (no call) → 1 embedding → 1
  thinking generation LLM → answer. Thinking evaluator LLM off-path.
- **Task (escalated):** instant ack (no call) → 1 embedding → 1 task
  generation LLM → serialized instruction → Claude Agent SDK
  `session.send()` → spoken result. Task evaluator LLM off-path.
- Task clarification/permission follow-up (lock active): no ack, straight
  into task cognition.

Progression:
- Original: 1 classifier + 2 sequential embeddings + 1 internal-state LLM
  + 1 **buffered** generation LLM + 1 **blocking** evaluator LLM.
- After voice-latency refactor: classifier removed, streaming, evaluator
  off-path — but still a separate internal-state LLM call (~2-5 s).
- Now: internal-state call **removed** (folded into the one generation
  prompt). Conversational pre-generation = 1 embedding only.

`eliana_trace` verifies `generative_llm_calls_before_first_token == 1`
and `classifier_llm_calls == 0` for a conversational turn.

## Emotional State Architecture

**Read this before touching anything called "emotion", "affect", "mood",
"17D", "sensitivity", or "V-Model".** As of **2026-09-01** this is a real,
implemented layer — `eliana_affect.py`. It replaces the previous
`FUTURE / NOT CURRENTLY REPRESENTED` status. The V-Model / avatar **frontend is
still not built**; §"State contract for the future V-Model" defines what it will
consume.

### The canonical 17-dimension schema (NEW — no historical schema existed)

No 17-dimension system was ever present in this repo to recover, so a new
canonical schema was chosen. `eliana_affect.DIMENSIONS`, all scored
**0.00 (low) .. 1.00 (high)**, each with a resting **baseline** and a per-turn
**decay rate** toward that baseline:

| group | dimensions (baseline) | decays |
|---|---|---|
| core affect | `valence` (0.55), `arousal` (0.35), `dominance` (0.50) | arousal fast |
| cognitive | `engagement` (0.55), `cognitive_load` (0.30), `certainty` (0.55) | load fast |
| social / relational | `social_warmth` (0.50), `social_closeness` (0.45), `trust_safety` (0.55), `respect_regard` (0.55), `conflict` (0.20) | warmth/closeness/trust/regard **slow**; conflict fast |
| self-conscious | `self_assurance` (0.55), `pride_satisfaction` (0.50), `guilt_regret` (0.15) | guilt fast |
| motivational stance | `approach_withdrawal` (0.55), `playfulness` (0.40), `vulnerability` (0.30) | playfulness fast |

The SAME 17 dimensions describe both entities.

### USER_17D_STATE vs ELIANA_17D_STATE (separate values, never merged)

- **`USER_17D_STATE`** — Eliana's structured **estimate** of the user's current
  affect / social condition, as of the turn that just happened. The off-path
  evaluator emits **absolute** 0..1 values for whichever dimensions it has
  evidence for. Update = per dimension: blend `USER_ESTIMATE_WEIGHT` (0.60) of
  the fresh estimate with the decayed previous value; a dimension the evaluator
  did **not** estimate just decays gently toward baseline (`DIM_DECAY * 0.5`).
  The latest canonical estimate is persisted; every committed turn is also
  snapshotted to `affect_history.jsonl`.
- **`ELIANA_17D_STATE`** — Eliana's **own persistent** affective condition, the
  starting condition carried between turns. Update = decay toward baseline,
  **then** apply the evaluator's small **signed** `dimension_deltas` (clamped
  `±MAX_ELIANA_DELTA` = 0.15 per dimension, and the total move for a dimension
  capped at `±MAX_ELIANA_STEP` = 0.22 per turn). Most turns move few or none.
- **User affect is never copied into Eliana's.** Verified in tests + a real run
  (a furious user → Eliana's arousal stays near her own baseline; a sad user →
  Eliana holds warmth/curiosity, not sadness).
- **No evidence → little or no change** — decay + clamps guarantee it.

### USER_EMOTIONS / ELIANA_EMOTIONS (traditional-emotion projection)

`{name: intensity 0..1}` over a **fixed 16-word vocabulary**:
`joy, sadness, anger, fear, disgust, surprise, amusement, affection, irritation,
curiosity, anxiety, embarrassment, guilt, pride, boredom, tenderness`
(`eliana_affect.EMOTIONS`).

- **Context-dependent projections**, not a formula. The evaluator infers them
  from the 17D state + the current utterance + recent dialogue + relationship +
  prosody. There is deliberately **no** rule like `anger = arousal - valence` —
  the same dimensional state reads as different emotions in different contexts.
- **Smoothed** so a future avatar will not flicker: a fresh estimate enters
  EMA-weighted (`EMOTION_SMOOTH` = 0.5); an emotion the evaluator does not
  mention decays (`× EMOTION_DECAY` = 0.55); anything below `EMOTION_FLOOR`
  (0.05) is dropped.
- Persisted with the entity state; separate for USER vs ELIANA.

### Cognitive sensitivities — now genuinely adaptive

Six: **phi, empathy, social_signal, humor, agi, response_quality**. Canonical
defaults + bounds live in `eliana_affect.DEFAULT_SENSITIVITIES`
(`eliana_conversational.DEFAULT_SENSITIVITIES` re-exports it). Defaults: phi 0.80,
empathy 0.55, social_signal 0.60, humor 0.55, agi 0.60, response_quality 0.80.

- **Adaptation** — the evaluator emits `sensitivity_adjustments`: tiny signed
  nudges, ONLY when Eliana's *attention* was mis-tuned this turn (missed
  emotional weight → +empathy; over-read subtext → −social_signal). Applied per
  turn: clamp the requested delta to `±MAX_SENS_DELTA` (0.04), add a slow
  unconditional pull back toward the static default (`SENS_RETURN_RATE` = 10% of
  the gap), clamp to `[SENS_MIN, SENS_MAX]` = [0.15, 1.0]. Committed for the
  next turn.
- **Not scalar-chasing** — the small delta + the constant return-to-default
  keep them near baseline unless there is repeated evidence. Verified: with no
  further adjustments a nudged sensitivity drifts back toward its default.
- **`evaluator score` ≠ `sensitivity value`.** `evaluation.scores` grades the
  response just produced (still recorded to `last_evaluation.json`,
  feedback-text remains the primary next-turn channel). `sensitivity_adjustments`
  tune *future attention gain*. The code never copies a score into a sensitivity
  — a test asserts a 0.1 score does not become a 0.1 sensitivity.
- **The build-path read** — `eliana_context.build_context` puts
  `affect.current_sensitivities()` (committed / adapted) on the bundle;
  `build_streaming_generation(..., sensitivities=None)` falls back to the
  committed six (static defaults only until adaptation has run).
- **Thinking phi is still separate and unchanged** — `eliana_thinking.py`'s own
  phi (default 0.93, ±0.05/turn, `thinking_state.json`) is untouched by this
  layer.

### Latency — unchanged; the affect layer adds NO LLM call

**LATENCY-CRITICAL — before / at the first spoken token:**
```
user message
  → _split_transcript_and_prosody     (clean transcript vs. weak prosody)
  → detect_intent_escalation          (local regex, 0 network)
  → eliana_context.build_context      (ONE embedding, shared; bounded canonical-history
                                       view; + a CHEAP cached read of the committed
                                       affect snapshot + adapted sensitivities — no call)
  → build_streaming_generation        (ONE system prompt: SOUL_PROTOCOL +
                                       CONVERSATIONAL_CONTINUITY + current utterance +
                                       recent canonical pairs + prosody(weak) +
                                       memory/relationship/self/threads background +
                                       last-turn feedback + AFFECTIVE_REFLECTIVE_COGNITION
                                       (latent) + affect.render_prompt_block(committed
                                       17D + emotions + adapted sensitivities) +
                                       VOICE_RESPONSE_STYLE)
  → stream_model                      (ONE streamed generation call)
  → deltas → SSE → Hume
```
= **1 embedding + 1 generative LLM call.** No classifier. No pre-generation
affect call. Verified live: `generative LLM calls before first token = 1`,
`classifier = 0`.

**OFF-PATH — after the last token, background `asyncio.Task`, no barrier:**
```
completed turn
  → finalize_turn
  → run_evaluator          (gpt-5.6-terra; now also returns user_affect /
                            eliana_affect_update / sensitivity_adjustments —
                            SAME single call, responsibility 8)
  → apply_consolidation    (memories / user-model / relationship / self / threads /
                            narrative — grounded in canonical turn ids — NO extra call)
  → _commit_evaluation     (versioned; stale results rejected)
  → affect.commit_from_evaluation   (17D blend/decay + signed Eliana deltas +
                            emotion smoothing + sensitivity adaptation — NO call;
                            turn_version-guarded; persists affect_state.json +
                            appends affect_history.jsonl)
  → next turn reads whatever is committed
```

The current utterance still produces an **immediate latent emotional reaction
inside the one generation call** (the `AFFECTIVE_REFLECTIVE_COGNITION`
instructions). The persistent structured state is the **starting condition**
carried between turns, NOT a prerequisite for understanding the current message
— verified: a hostile/sarcastic message shapes the reply on the turn it arrives,
while its structured evaluator state is only committed afterward.

### Async / stale-write protection

`affect.commit_from_evaluation(eval_result, turn_version, …)` is guarded exactly
like `eliana_conversational._commit_evaluation`: a result whose `turn_version`
is older than what is already committed is **rejected** — for USER 17D, USER
emotions, ELIANA 17D, ELIANA emotions, AND the six sensitivities together
(`[affect update skipped: vN < committed vM]`). No generation barrier waits on
affect freshness. `eliana_memory` affect writes use `_WRITE_LOCK` + atomic
`os.replace`. Verified live with out-of-order off-path finalizers.

### Canonical persistence

One module owns load/render/update/persist:

```text
eliana_memory/affect_state.json     {version, turn_version, updated_at,
                                     user:{dimensions{17}, emotions{}, turn_version},
                                     eliana:{dimensions{17}, emotions{}, turn_version},
                                     sensitivities{6}}
eliana_memory/affect_history.jsonl  one line per committed turn — the record a
                                    future V-Model reads to show the affect that
                                    went with each historical turn
```

`eliana_memory.load/save_affect_state`, `append_affect_snapshot`,
`load_affect_history`. `AFFECT_STATE_PATH` / `AFFECT_HISTORY_PATH` are in
`_MEM_ATTRS`, so all test / `eliana_lab` store-isolation covers them.
`eliana_affect` module-caches the committed state; `reset_cache()` forces a
reload (used by tests and `eliana_lab._Isolated`).

### Generation prompt representation

`eliana_affect.render_prompt_block()` — compact, no JSON blob: both 17D states
as five grouped lines of `name value`, the strongest emotions as words
(`irritation (clear), boredom (mild)`), the six sensitivities on two lines, and
the morality-gate note. Explicitly framed as **latent continuity / evidence, not
a script and not a command to perform a mood**; the current message can move any
of it; the values are never mentioned/quoted/narrated to the user. Sits right
after `AFFECTIVE_REFLECTIVE_COGNITION` (which is unchanged and still a distinct,
un-persisted generation-time process).

### Observability / state snapshots

- `_eliana_lab_recorder`: new `commit_from_evaluation` event (evaluator-proposed
  affect vs. committed-after-stale-check); `build_context` event gained
  `affect_snapshot` + `sensitivities`.
- `eliana_lab` per-turn record: `context.generation_time_affect` /
  `generation_time_sensitivities` / `prosody`, and `affect_update`
  (`turn_version`, `proposed_by_evaluator`, `committed_after_stale_check`).
  `_Isolated.dump_final_stores()` includes `affect_state` + `affect_history`.
- CLI: `/affect` in both `executor` and `eliana_conversational`
  (`eliana_affect.describe()`). `/sensitivities` now shows committed vs. static.

### Prosody relationship

Unchanged as **weak observational evidence**, kept separate from canonical
state. `TurnContext.prosody` still renders into the conversational generation
prompt as "VOICE / PROSODY EVIDENCE" with the "not ground truth" caveat. NEW:
the conversational evaluator now ALSO receives the prosody dict and MAY use it to
sharpen its `user_affect` estimate — but it is told never to override the words
with it, and prosody labels are **never mechanically copied into USER_EMOTIONS**.
Not persisted, not in canonical history, not fed to Thinking/Task.

### State contract for the V-Model / avatar

**The V-Model interface consumes this — `eliana_ui.py` + `ui/` (see "V-Model
Web Interface").** The avatar shows the real flat portrait
(`ui/avatar/eliana_base.png` via `ImagePortraitRenderer`) as of 2026-09-02;
**facial rigging** (a layered / Live2D / glTF renderer) is still future. The
`avatar_state` contract and `_avatar_state_from` mapping are designed so a rig
drops in with NO backend change — it only consumes the frontend `pose`.

Read-only sources:
- `eliana_affect.snapshot()` / `eliana_memory/affect_state.json` — current USER +
  ELIANA 17D + emotions + sensitivities. `eliana_ui.build_ui_state()` is the
  aggregated view (adds interaction phase, evaluator status, relationship,
  context counts, runtime).
- `eliana_memory/affect_history.jsonl` — the affect state that accompanied each
  committed turn, keyed by `turn_version` + `source_turn_ids` (join to
  `canonical_history.jsonl`). For a per-turn prompt/state/evaluator snapshot the
  UI uses the provider-boundary recorder's `build_context` capture, not this
  file (this file is the durable coarse record).
- All values 0..1, secret-scrubbed, display-only — never written by the view.

### Latent cognition

`eliana_conversational.AFFECTIVE_REFLECTIVE_COGNITION` — a block inside the
single generation system prompt. Two processes are described as running while
Eliana composes:
- **AFFECTIVE IMPULSE** — the immediate subjective pull (amusement, irritation,
  warmth, aversion, the urge to tease or withdraw, plain preference),
  explicitly allowed to be selfish / sharp / petty and not automatically wrong.
- **REFLECTIVE DELIBERATION** — the broader judgment weighing truth, meaning,
  consequences, morality, relationship, identity, the other's autonomy,
  constitutive constraints. Explicitly not a censorship layer; may endorse,
  refine, redirect, or override the impulse. Neither one mechanically wins.

These are **generation-time reasoning instructions**, run silently, producing
only Eliana's natural spoken reply. They are **not** structured state, **not** a
separate LLM call, **not** parsed, **not** recorded, **not** persisted.
**Chain-of-thought is not captured anywhere in this system.** They stay purely
latent unless and until code explicitly produces structured representations
from them (FUTURE — and if added, must not become a pre-response LLM call on
the normal path; see Architecture Invariants).

### Prosody

See also "Prosody vs transcript". Hume EVI attaches vocal-expression scores to
each user message (`models.prosody.scores`); `eliana_voice` strips any trailing
`{…}` / `[…]` affect annotation out of the literal transcript and turns both
sources into a small structured dict on `TurnContext.prosody`. The dict's top
~4 entries are rendered into the **conversational** generation prompt under
"VOICE / PROSODY EVIDENCE (from tone of voice, NOT the words)" with an explicit
caveat: *evidence, not ground truth; a score near 0.15–0.20 is a faint hint;
never let weak prosody override what the words and the conversation clearly
mean.*

- **Weak secondary evidence**, never canonical emotional ground truth.
- Not persisted, not in canonical history, not seen by the evaluator, not fed
  to Thinking or Task generation.
- This corrects the earlier note ("### Hume prosody/emotional context") that
  said prosody was "not yet wired into generation" — it is now wired, coarsely,
  into conversational generation only.

### Observable State

**The V-Model web interface (`eliana_ui.py` + `ui/`) is the primary observation
surface** — `python executor.py --ui` → :8770 — the real Eliana portrait +
state panels + a STATE/CONTEXT/PROMPT/EVALUATOR/RUNTIME inspector over the
recorder captures. Avatar facial rigging is still future. Other surfaces:
`eliana_memory/affect_state.json` + `affect_history.jsonl` (the affect state
contract above), stdout log lines (`[HISTORY]`, `[CONTEXT]`, `[AEC]`,
`[OVERLAP]`, `[FORCE_INTERRUPT]`, `[VOICE]`, `[CLM]`, `[MODEL]`, `[trace]`,
`[affect update skipped: …]`), `voice_latency_log.jsonl` (from `eliana_trace`),
the CLI inspection commands (`/history /state /relationship /self /threads
/memory /narrative /affect` in `executor`; `/affect /sensitivities /cognition
/prompt` in `eliana_conversational`; `/phi` in `eliana_thinking`), and the
**`eliana_lab` recorder JSON** (inspection harness, off by default).

Per observable state — *source of truth · schema · lifetime · persisted ·
sent to generation · evaluator reads it · evaluator modifies it · recorded by
eliana_lab · UI-safe*. "produced when" is in the prose above for each item.

| State | Source of truth | Schema | Lifetime | Persisted | →gen | eval reads | eval writes | recorded | UI-safe |
|---|---|---|---|---|---|---|---|---|---|
| USER 17D | `affect_state.json` (`eliana_affect`) | 17 floats + emotions | persistent | **yes** | yes (compact block) | yes (estimates it) | **yes** (`user_affect`, absolute+decay blend) | `context.generation_time_affect` + `affect_update` | yes |
| USER trad. emotions | `affect_state.json` | `{name:0..1}` ×16 vocab | persistent | **yes** | yes (strongest as words) | yes | **yes** (`user_affect.emotions`, EMA-smoothed) | `affect_update` | yes |
| ELIANA 17D | `affect_state.json` | 17 floats + emotions | persistent | **yes** | yes (compact block) | yes | **yes** (`eliana_affect_update.dimension_deltas`, signed ±0.15, decay-first) | `affect_update` | yes |
| ELIANA trad. emotions | `affect_state.json` | `{name:0..1}` ×16 vocab | persistent | **yes** | yes (strongest as words) | yes | **yes** (`eliana_affect_update.emotions`, EMA-smoothed) | `affect_update` | yes |
| cognitive sensitivities | `affect_state.json` (default in `eliana_affect.DEFAULT_SENSITIVITIES`) | 6 floats | persistent | **yes** | yes (committed/adapted) | no (emits own `scores`) | **yes** (`sensitivity_adjustments`, ±0.04/turn + pull-to-default, ≠ scores) | `/sensitivities`; `affect_update`; `context.generation_time_sensitivities` | yes |
| Thinking phi | `thinking_state.json` | `{phi:float}` | persistent | **yes** | yes (Thinking) | yes | **yes** ±0.05 | `evaluator.parsed_result` | yes |
| current mode | `executor` routing | `CONVERSATIONAL\|THINKING\|TASK\|TASK_FAST\|TASK_LOCK\|GREETING` | 1 turn | canonical turn `mode` | n/a | n/a | no | `generation.mode` + `mode_transition` | yes |
| memory retrieval | `eliana_memory` via `eliana_context._retrieve` | `[{id,text,tags,importance,confidence,provenance}]` | 1 turn | store yes | yes (BACKGROUND) | yes | no | `context.memories_retrieved` | yes |
| user model | `user_model.jsonl` | hypothesis + provenance | persistent | yes | yes | yes | **yes** (`user_model_updates`) | `context` + `state_changes` | yes |
| relationship state | `relationship.jsonl` | `{text,kind,confidence,stability,provenance}` | persistent | yes | yes (RELATIONSHIP) | yes | **yes** (`relationship_updates`) | `context` + `state_changes` | yes |
| Eliana self-model | `self_model.jsonl` | `{text,kind,confidence,stability,provenance}` | persistent | yes | yes (STANDING POSITIONS) | yes | **yes** (`self_model_updates`; user disagreement / eval score ALONE cannot) | `context` + `state_changes` | yes |
| pending threads | `pending_threads.jsonl` | `{id,topic,status,importance,provenance}` | persistent | yes | yes (OPEN LOOPS) | yes | **yes** (`pending_thread_updates`) | `context` + `state_changes` | yes |
| narrative | `narrative_summary.txt` | one paragraph | persistent | yes | yes | yes | **yes** (`narrative_summary.replacement`) | `context.narrative_in_context` | yes |
| evaluator feedback | `last_evaluation.json` | `{next_turn_feedback, failure_diagnosis, scores, …}` | until next eval | yes | **feedback text only** | produces it | n/a | `evaluator.*` (full) | yes |
| provider / model | `eliana_conversational.CONVERSATIONAL_MODELS` etc. | `{alias,provider,model}` | process | config | n/a | no | no | `generation.provider/model` + `models` | yes |
| latency | `eliana_trace` | span timestamps | log line | `voice_latency_log.jsonl` | no | no | no | no | yes |
| voice: listening / speaking / interruption / AEC | Hume (mic/TTS) + `eliana_aec` + `TurnContext.interrupted`/`status` | transient flags + `[AEC]`/`[OVERLAP]` logs + trace marks | transient | no | no | no | no | trace marks only | yes |
| prosody | `TurnContext.prosody` | `{Name:float}` | 1 turn | no | conv, weak | **yes** (weak input to `user_affect` estimate) | no | inside `generation.prompt_sent`; `context.prosody` | yes |
| exact Eliana provider request | the SDK call | provider-native kwargs | — | no | it *is* the request | no | no | `generation.prompt_sent` (eliana_lab) | **yes — secrets scrubbed** |
| exact evaluator request | the SDK call | Anthropic `messages.create` kwargs | — | no | n/a | it *is* the request | n/a | `evaluator.prompt_sent` | **yes — secrets scrubbed** |
| evaluator raw return | Anthropic Message | full `model_dump()` | transient | no (only via eliana_lab) | no | n/a | n/a | `evaluator.raw_return` | yes |
| evaluator parsed result | `run_evaluator` return dict | the JSON schema | until next eval | **yes** (`last_evaluation.json`) | feedback → next turn | n/a | n/a | `evaluator.parsed_result` | yes |
| committed adaptive-state updates | `apply_consolidation` + `_commit_evaluation` | store deltas | persistent | yes | next turn | n/a | n/a | `state_changes` + `evaluator.committed_as_last_evaluation` | yes |

### Provider-boundary observability

`_eliana_lab_recorder.py` + `eliana_lab.py` (added 2026-08-31,
**inspection-only, OFF by default** via `RECORDER.enabled`). It monkeypatches
four SDK methods — `openai …Completions.create`, `openai …Embeddings.create`,
`anthropic …Messages.create`, `anthropic …Messages.stream` — plus seven Eliana
functions (`eliana_context.build_context`, `resolve_thinking_objective`,
`run_evaluator` / `run_thinking_evaluator` / `run_task_evaluator`,
`apply_consolidation`, `_commit_evaluation`,
`eliana_affect.commit_from_evaluation`). Every patch is a pass-through
no-op unless enabled; nothing changes behavior, latency, or request shape.

Captured **at the boundary, immediately before/after the real call — never
reconstructed afterward**:
- **ELIANA generation:** provider, model, the **actual system prompt**, the
  **actual `messages[]` payload** (or provider-native equivalent — schemas are
  preserved, never normalized to a common shape), generation parameters
  (`stream`, `max_tokens` / `max_completion_tokens`, …), and — via the
  `build_context` event — the state that fed the prompt (canonical-history
  view, memory section, retrieved stores, conversation state, prosody,
  evaluator feedback). Raw return: full `model_dump()` (non-stream) or ordered
  text chunks + concatenation + sample chunk dumps (stream).
- **EVALUATOR:** provider, model, system prompt, evaluator input, **raw
  return** (full Anthropic `Message.model_dump()`), **parsed result** (the dict
  Eliana actually used), and **committed updates** (`apply_consolidation`
  proposed writes + `_commit_evaluation` accept/reject). Recording both raw and
  parsed is deliberate: it exposes cases where the model said the right thing
  but the parser/commit pipeline used something else.

**Secrets are never recorded** — `scrub()` redacts any key matching
`_SECRET_KEY_RE` (api_key / authorization / bearer / token / secret / password
/ `*_api_key` / `hume_*` …) and strips embedding vectors to
`"<embedding vector: N dims, stripped>"`. `eliana_lab.validate()` re-scans
output for real key/token value shapes and vector literals.

Requirement this establishes: **exact provider-boundary data is captured at
call time, not reconstructed.** Before this harness there was no exact-request
capture — `eliana_trace` recorded latency spans and call counts only, and
`eliana_conversational._last_system_prompt` held just the most recent
conversational system prompt for a CLI `/prompt` command.

### Before → After (the 2026-09-01 affect layer)

| Question | Answer |
|---|---|
| Was there a historical 17D schema to recover? | **No.** None ever existed in this repo. The 17 dimensions in `eliana_affect.DIMENSIONS` are **newly canonical** as of 2026-09-01. |
| Does a persistent structured affect state exist now? | **Yes.** `eliana_memory/affect_state.json` (USER + ELIANA 17D + emotions + sensitivities) + `affect_history.jsonl` (per-turn snapshots). Owned by `eliana_affect.py`. |
| Are USER and ELIANA state separate? | **Yes, always.** Same 17-dimension schema, independent values, independent emotions. User affect is never copied into Eliana's — the evaluator estimates the user absolutely and proposes small *signed deltas* for Eliana. |
| Do traditional emotions exist? | **Yes** — `USER_EMOTIONS` / `ELIANA_EMOTIONS`, `{name:0..1}` over a fixed 16-word vocabulary, inferred contextually by the evaluator (no fixed formula), EMA-smoothed. |
| Do evaluator adjustments change the sensitivities? | **Yes** — bounded (`±0.04`/turn) `sensitivity_adjustments` + a slow pull toward the static default. Committed, persisted. **`evaluation.scores` still never become sensitivity values.** Thinking's phi is unchanged. |
| Did the latency-critical path change? | **No.** Still 1 embedding + 1 generation call, no classifier, no pre-response affect call. All affect inference/update is inside the existing off-path evaluator + `affect.commit_from_evaluation` (no extra LLM call). |
| Stale-write protection? | **Yes** — `commit_from_evaluation` is `turn_version`-guarded exactly like `_commit_evaluation`; an older evaluator can't overwrite newer USER 17D / USER emotions / ELIANA 17D / ELIANA emotions / sensitivities. |
| What is canonical now? | `eliana_history.ConversationHistory` for "what was said"; the long-term stores as its off-path distillation; `thinking_state.json` (phi) for Thinking; **and `affect_state.json` for USER/ELIANA structured affect + the six sensitivities.** |
| V-Model frontend? | **Built + refined** (`eliana_ui.py` + `ui/`, 2026-09-01, two visual passes — see "V-Model Web Interface"). Read-only VIEW over the affect state contract. Avatar = the REAL flat portrait `ui/avatar/eliana_base.png` (2026-09-02); **facial rigging** is the remaining avatar work. |

## V-Model Web Interface

`eliana_ui.py` + `ui/` — **a read-only view layer, not a core module and not a
second engine.** `python executor.py --ui` → http://127.0.0.1:8770. It adds NO
cognition, NO LLM call, NO memory/evaluator changes. It reads `eliana_affect`,
`eliana_memory`, `eliana_history`, `eliana_trace`, and the provider-boundary
recorder, and drives the Eliana avatar (`ui/avatar/eliana_base.png`) + live
state panels + a historical inspector.

**Quick bring-up / check (new session):**
```
ELIANA_HISTORY_PERSIST=0 ELIANA_CONTEXT_NO_MEMORY=1 python executor.py --ui   # -> :8770
# verify:  curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8770/
#          curl -s http://127.0.0.1:8770/ui/avatar/eliana_base.png -o /dev/null -w "%{http_code} %{content_type}\n"
#          curl -s http://127.0.0.1:8770/api/voice/backend
# tests:   .venv/Scripts/python.exe test_ui.py            (real uvicorn :8770; ~2-4 min)
# renderer: ?renderer=svg (procedural rig stand-in) / ?renderer=canvas (debug)
```
Assets are mtime-stamped + `no-store`, so an edit to `ui/*` shows on the next
page load with no server restart. `node -c ui/avatar.js` / `node -c ui/app.js`
catch JS syntax errors fast. A stale `--ui` process holding :8770 makes the next
start exit `SystemExit: 3` — kill the old python first.

**Exercising a REAL ElevenLabs voice turn in browser automation** (the
`claude-in-chrome` sandbox has NO mic permission for 127.0.0.1, so Hume STT
cannot be driven there, but the ElevenLabs path uses `window.__sendTurn` and
needs no mic — real Terra + real ElevenLabs run): navigate `?vdebug`, one real
click on the page body (AudioContext gesture), then in the page console:
`await window.__setVoiceProvider('elevenlabs')`; if
`window.__voiceDebug().voice.ttsWanted` is false,
`document.querySelector('#tts-toggle').dispatchEvent(new MouseEvent('click',{bubbles:true}))`;
confirm `window.__voiceOutputMode() === 'elevenlabs'`; then
`window.__sendTurn("...", "voice")`; after ~8 s read `window.__voiceTiming()`
(one reconciled first-audio ms table) and `window.__voiceDebug()`. Server prints
`[TTS] first byte @ Nms` / `[UI TIMING]` / `[VOICE TIMING]` lines.

### One engine, one session
`--ui` holds ONE `executor.Session` + `ElianaState`. Text turns and
browser-voice turns BOTH go through `executor.process_user_turn` via
`eliana_ui.run_chat_turn` (builds a `TurnContext`, iterates the real async
generator, forwards deltas). Canonical history / affect / memory / relationship
/ self-model / pending threads / evaluator state are one continuous thing —
text → voice → text preserves context. `source: "voice"|"text"` is a UI-only
annotation mapped back to canonical turns by `request_id` (`_TURN_SOURCE`); it
never mutates the canonical ledger.

### Transport
- `POST /api/chat` — SSE token stream. Forwards `process_user_turn` deltas as
  they arrive. The detachable pump, canonical commit, WS phase events, and the
  off-path evaluator are all deferred to a bg task (`_finalize_turn_view`) so
  **generation never waits on the UI or the evaluator**. A deterministic local
  `detect_intent_escalation` pre-check (the SAME call the executor makes, no
  network) lets the avatar flip to THINKING before generation.
- `WS /ws` — pushes `phase` events (`idle|listening|routing|generating|thinking|
  speaking`) and full `ElianaUIState` snapshots. A 0.7 s change-detecting poller
  (`_state_poller`) pushes when affect / emotions / sensitivities / evaluator
  status / phase / turn count actually change. WS failure is non-fatal (the SPA
  falls back to polling `/api/state`).
- `GET /api/state` · `/api/turns` · `/api/turn/{id}/inspect`;
  `POST /api/voice/partial` (interim STT text) · `POST /api/voice/state`
  (browser-authoritative `{mic_on, tts_on, phase}` — never touches cognition).
- `GET /api/voice/backend` (pass 3) — `_voice_backend_status()`: honest report
  that the active engine is `browser_webspeech`, whether Hume is configured
  server-side, and that no browser↔Hume EVI adapter is wired. Drives the top-bar
  `voice · browser` pill + tooltip.
- `POST /api/voice/hume/token` (pass 3) — mints a real Hume OAuth2
  client-credentials token server-side (the one adapter piece that can't be
  client-side). Does NOT wire an EVI client; 501 if keys missing.
- `index()` rewrites the served `ui/index.html`, stamping every `/ui/*` `src`/
  `href` with the file's mtime (`?v=<mtime>`) and sending `Cache-Control:
  no-store`; a `_NoCacheStatic` mount does the same for the assets. Dev-only —
  without it a stale cached `avatar.js`/`styles.css` silently masks edits.

### Layout (2026-09-01 pass 2 + pass 3)
Three permanent grid columns — `minmax(320px,37%) / minmax(380px,1fr) /
minmax(330px,31%)` (pass 3 widened the left avatar stage and the right state
column): **left** = the full-bleed avatar stage (wordmark + side-nav overlaid, a
left-gutter shade scrim + `.sn-btn` text-shadow keep them legible over the lit
portrait, `IDLE` status + `base portrait` tag + `terra ONLINE` badge);
**center** = the conversation as a **floating translucent `.chat-card`** (16px
radius, hairline gold border, soft shadow — not a hard-bordered column), composer
inside it, a **segmented control strip** (`.bottom-strip`: VOICE / SPOKEN REPLIES
/ MEMORY / TTS VOICE, fine dividers) below it; **right** = live state panels, with
the emotion panels using `.emo-split` (emotion rows LEFT + hexagon radar RIGHT,
side by side). The whole functional UI is a **transitional serif** (`Georgia,
"PT Serif", "Iowan Old Style", Palatino, …` — locally available, no font
download); **monospace only** for `pre.code` raw prompt / JSON. The `ELIANA`
wordmark is a wider-tracked display serif. Message bubbles are roomy (serif,
gold-tinted Eliana / ivory user, thin borders, in-bubble timestamps, a "Today"
divider, `YOU VOICE` / `ELIANA TEXT` source tags). Top bar: `Mode` / `Status`
with a gold underline, faint waveform, model pill, an honest `voice · browser`
pill, TTS/mic/settings icons. `?renderer=svg|canvas` switches the avatar renderer;
a `#settings-renderer` line in the settings popover shows the active one.

### Inspector = the right column, in place (NOT an overlay)
The right column is always the third grid cell. Selecting a historical Eliana
message toggles `#app[data-inspect="1"]`, which CSS-swaps `#right-live` →
`#right-inspector` **in the same column** — no modal, no scrim, no giant drawer,
no X. A small `← Live` button restores the live panels. **The center
conversation width does not change** entering/leaving inspection (verified
739.2px ↔ 739.2px), and the avatar stays live. The five tabs and their exact
recorder captures are unchanged (see below).

### ElianaUIState (aggregated, never duplicated)
`session · interaction (phase · `status_label` · source · current_route ·
streaming · partial_transcript · `voice_mic_on` · `voice_tts_on`) · cognition
(mode + committed & static sensitivities) ·
affect.eliana (17D + `_emotions_view`: primary / secondary / all) ·
user_detection (label `"Eliana's estimate"`, 17D + emotions) · relationship
(the 5 social 17D dims + `relationship.jsonl` entries) · context (store counts +
open threads + narrative) · evaluation (`idle|running|completed|failed` + last
scores / `next_turn_feedback` / committed turn_version) · voice_evidence (top
prosody scores, ONLY when a recent turn carried prosody, flagged
"NOT emotional ground truth") · avatar_state · runtime (trace latency, source
modality, voice status, models, ws client count)`. All numeric values 0–1;
secrets never present (test-asserted; the recorder's `scrub()` covers captures).

### Avatar architecture
`_avatar_state_from(affect, phase)` (Python, `eliana_ui.py`) is pure and
**renderer-agnostic**: `{phase, expression, expression_intensity,
secondary_expressions, dynamics{energy, warmth, confidence, tension, playfulness,
vulnerability, engagement, valence}, audio_level}` — **traditional emotion →
expression category, 17D → dynamics** (energy←arousal, warmth←social_warmth,
confidence←(dominance+self_assurance)/2, tension←max(conflict, irritation,
anger), playfulness←playfulness, vulnerability←vulnerability,
engagement←engagement). This never changes for a new renderer.

Frontend (`ui/avatar.js`):
`AvatarViewport` (owns the mount div + RAF + the renderer + a fallback chain) →
`AvatarController` (renderer-INDEPENDENT: smoothing per-channel, procedural
breath / blink / gaze-drift / micro-sway, phase behaviours, weak emotions →
gentle expression; `setAudioLevel` / `setReducedMotion`) → a **numeric `pose`**
(headYaw/Pitch/Roll/Tx/Ty, breath, sway, audioLevel, per-eye eyeOpen, gazeX/Y,
browRaise/Furrow/Asym, mouthOpen/Curve/Asym, lidTension, rim, shade, energy,
tension, phase, reducedMotion) → the active **renderer**.

Three renderers, same `init(mountEl)` / `frame(pose)` / `setReducedMotion` /
`destroy` interface:
- **`ImagePortraitRenderer` — DEFAULT (2026-09-02).** Shows the REAL flat
  artwork `ui/avatar/eliana_base.png` as a CSS `background-image` (`cover`, never
  stretched; `background-position:41% 4%` = chest/waist-up, clear of the nav).
  Animates **whole-figure motion ONLY** — `translate3d` + `rotate` + `scale`,
  nothing that touches the face: IDLE breathe (≤0.6% scale) + micro sway;
  LISTENING attentive +~1.3% scale + brighter rim; THINKING settled −~0.4% scale
  + gaze-bias drift; SPEAKING vertical micro-motion + `audioLevel`-tracked rim.
  Renderer-level light overlays only (`.ap-rim` warm upper-left key,
  `mix-blend-mode:screen`, opacity ≤0.22; `.ap-shade` shadow-side depth) — they
  modulate *perceived* lighting, never the pixels. It **ignores** the pose
  channels a baked photo can't honour (eyes/lids/brows/mouth/visemes/headYaw);
  those still flow through `AvatarController` for the future rig. `manifest.json`
  lists `params_used_by_flat_renderer` vs `params_ignored_by_flat_renderer`.
- **`LayeredSvgRenderer` — `?renderer=svg` + fallback slot 2.** The procedural
  noir-silhouette rig stand-in (`buildElianaPlaceholderSVG()`: 12 id'd
  `layer-*` groups + named parts `brow-l/r`, `lid-l/r`, `pupil-l/r`, `lip-line`,
  `mouth-inner`, `lip-lo`). Drives real blink / gaze / brow / mouth-morph. Only
  fetches an external asset if it ends `.svg`, else draws the procedural stand-in.
- **`CanvasNoirRenderer` — `?renderer=canvas` + fallback slot 3.** A stylised
  2D bust, debug only.

**Fallback chain** (in `_boot`): portrait → svg (procedural) → canvas, each
self-contained. A 404 / non-image throws → next renderer; a merely-slow load
mounts anyway (2.5 s timeout, no false fallback).

IDLE / LISTENING / THINKING / SPEAKING all animate continuously; transitions
eased. `prefers-reduced-motion` **and** the settings toggle damp motion (~0.28×
for the portrait; freezes procedural motion, keeps blink for the SVG).

**Moving to a real rig = writing a new renderer against the same `pose`** (Live2D
/ Three.js / layered SVG / per-layer PNG). Backend + `avatar_state` + the rest of
the frontend do not change (test-asserted). `manifest.json § future_rig_layers`
carries the exact layer ids + delivery-format spec.

### Voice — browser Hume EVI (primary), browser Web Speech (fallback)

**Primary: real browser Hume EVI** (`ui/hume-voice.js`). A hand-rolled EVI
websocket client: mic → AudioWorklet → linear16 PCM (base64) → `wss://api.hume.
ai/v0/evi/chat` → Hume calls **our** CLM (`/hume/chat/completions` in the
`--ui` process, or the companion port from `ELIANA_UI_HUME_CLM_PORT`) →
`executor.process_user_turn` on the ONE shared Session + ElianaState → Terra →
Hume TTS → `audio_output` frames → gapless playback + AnalyserNode RMS to the
avatar. Token via `POST /api/voice/hume/token` (server-side OAuth2). The browser
never sees a model or a prompt. `session_settings` pins the wardrobe `voice_id`
+ declares `linear16` mic audio — Hume has **no** transcription/profanity/ASR
setting to configure. Lifecycle (verified across prior passes): ONE EVI session
per "voice on"; mic‑button presses do **not** reconnect; the greeting is
generated once (repeat‑bootstrap suppressed server‑side on canonical identity,
never string dedup); Hume `user_message` control text ("Speak your greeting…")
is filtered by `stripBootstrap` + `_BOOTSTRAP_RE` and never renders as a user
turn; transcript revisions / premature‑endpoint fragments fold into one
`CanonicalTurn`; `user_interruption` + "Eliana stop" honoured.

**Fallback: browser Web Speech** (`SpeechRecognition` + `speechSynthesis`,
`ui/mic-session.js` + `ui/app.js`) — used when Hume isn't configured/available or
after a live Hume session drops. Contract (rewritten 2026-09-03 — see
"Hume Voice Integration § Browser voice path — the durable design" for the full
statement; older passes above describe the superseded `onend`-gated design):
- **endpointing = transcript stability + ~1 s silence, NEVER `onend` / `isFinal`.**
  `continuous = false` recognition auto-restarts; the silence timer is armed on a
  meaningful candidate CHANGE and is NOT reset by an identical partial or by an
  engine restart. On silence → finalize + `sendTurn(.,"voice")` exactly once
  (`gen` + `submittedInActivation` guards) ⇒ exactly one canonical USER turn.
  A mid-sentence pause / a restart that re-hears words is folded in
  (`promoteInterim` / `mergeText`), never split or duplicated.
- **`micWanted` is user-owned.** WS/server state, `onend`, TTS-end must not flip
  it. A mic that can't start (permission denied / no device) backs off
  (`micStalled`), it does NOT restart-spin.
- **self-echo** — `sanitizeVoiceText` = `ElianaVoiceText.voiceClean`
  (`bootstrap → prosody → self-echo`); a fragment that echoes Eliana's just-spoken
  reply while she is speaking (+ a ~1.6 s tail) is dropped before the buffer /
  `sendTurn`. `run_chat_turn` has a server backstop.
- **output owner** — `speakReply()` (browser `speechSynthesis`) runs ONLY when
  `voiceOutputMode() === "browser_tts"` (no live Hume). It registers the reply
  text for the self-echo guard, and ALWAYS resolves the `speaking → listening/idle`
  phase after a bounded cap. POSTs `POST /api/voice/state {mic_on,tts_on,phase}`.
- interim transcript shows near the input (`/api/voice/partial`), never enters
  canonical history; text input is never disabled by voice; concurrent
  `/api/chat` is serialised (`sending` guard).
- mouth openness = an amplitude envelope on `speechSynthesis` boundaries;
  `setAudioLevel()` is the seam for a real viseme feed.

### Inspector tabs: STATE / CONTEXT / PROMPT / EVALUATOR / RUNTIME
`eliana_ui` enables `_eliana_lab_recorder` for the UI process (pass-through,
secret-scrubbed, bounded ring). Each turn gets a `_TurnWindow` (recorder seq
range + trace summary + modality + canonical ids). `inspect_turn(id)` resolves,
per selected historical Eliana response, the **recorder's exact captures — never
reconstructed**:
- **PROMPT** — the exact provider `system` prompt + `messages` payload +
  parameters + raw return (from the generation-kind provider call in the seq
  window).
- **EVALUATOR** — exact evaluator request + raw + parsed result + proposed
  `user_affect` / `eliana_affect_update` / `sensitivity_adjustments` + the
  `commit_from_evaluation` outcome (committed, or rejected as stale by the
  `turn_version` guard) + `next_turn_feedback`. Re-resolves lazily so a turn
  inspected after its off-path evaluator lands shows the evaluator data.
- **STATE** — the generation-time affect snapshot from the `build_context`
  event (`affect_snapshot` / `sensitivities`). A turn generated before any
  affect commit correctly shows `turn_version -1` while live is higher — the
  historical snapshot is preserved, distinct from live.
- **CONTEXT** — canonical history handed to generation, retrieved memories /
  user-model / relationship / self-model / pending threads / narrative /
  previous evaluator feedback / prosody.
- **RUNTIME** — the turn's `eliana_trace` summary (latency, source, one-call /
  off-path assertions).

The avatar stays LIVE while inspecting a historical turn.

### Resilience
Frontend disconnect mid-stream → the detachable pump still commits the turn,
`/api/state` stays 200, the next turn works. Evaluator failure → the turn still
completes. A frontend / WS / browser-speech / avatar-renderer failure never
touches the backend, the CLI, or the Hume voice paths — `executor.py`'s only
change is `main_ui()` + `elif "--ui"`. `eliana_ui.py` (built 2026-09-01) is a
pure view layer; its endpoints: `/`, `/api/state`, `/api/turns`,
`/api/turn/{id}/inspect`, `/api/chat` (SSE), `/api/voice/{partial,state,backend}`,
`/api/voice/hume/token`, `WS /ws`, `/ui/*` static. `_avatar_state_from` +
`build_ui_state` + `ElianaUIState` are the whole contract.

### Not built (deliberately)
**Facial rigging** of the avatar (the flat `eliana_base.png` cannot move
eyes/mouth/brows independently — see "Avatar architecture" + `manifest.json §
future_rig_layers`), Live2D SDK, 3D avatar, character asset pipeline, wardrobe,
gacha, monetization, mobile app, account system, real browser↔Hume EVI audio
(browser Web Speech is the documented stand-in). No memory / evaluator / prompt /
personality / affect / routing changes were made in any UI pass.

### Comparing to `design_reference/eliana_vmodel_reference.png`
Close match: serif typography, three-column proportions (37 / 1fr / 31) with a
floating center chat card, roomy message spacing + tall input, thin borders +
restrained gold, full-bleed left V-model with the **real Eliana portrait**
(2026-09-02) integrated into the noir environment with a warm rim, radar
hexagons, 2-column sensitivity sliders, relationship bars, segmented bottom
strip, `terra ONLINE` badge. **Intentional remaining differences:** the portrait
is framed a touch tighter than the reference and the nav overlaps her lit
shoulder slightly more (both trivially tunable via `background-position`); radar
axis labels are abbreviated (VAL/ARO/…); per-panel "DETAILS" affordances from the
mock are omitted (no destination yet); the header waveform is subtle rather than
always-prominent.

## Avatar Animation Phase

**Started 2026-09-02.** A dedicated phase to gradually bring the existing flat
portrait to life in **small, safe, reversible checkpoints**. The general result
of the current portrait (subtle breathing / movement) is liked and is the
starting point — this evolves it, it does NOT replace it.

### The invariant for this phase (restated)

> Same Eliana · same `avatar_state` (backend `_avatar_state_from` output —
> **frozen**, `test_ui.py` §8/§14 assert the exact key set and renderer-agnosticism)
> · same `AvatarController → pose` **channel names** (values / curves are free to
> improve; NEW channels may be added; names are append-only this phase) ·
> progressively more capable **renderer**. Moving to a real rig = writing a NEW
> renderer against the same `pose` + new artwork — never editing `eliana_base.png`,
> never touching the backend.

### Current avatar path (audited 2026-09-02)

```
eliana_affect.snapshot() + _LIVE["phase"]
  → eliana_ui._avatar_state_from(affect, phase)   [PURE; the whole contract]
      expression = top eliana emotion if intensity ≥ 0.18 else "neutral"
      dynamics{ energy←arousal, warmth←social_warmth,
                confidence←(dominance+self_assurance)/2,
                tension←max(conflict,irritation,anger),
                playfulness, vulnerability, engagement, valence }
      audio_level = 0.0   (real level comes from the browser, not here)
  → build_ui_state()["avatar_state"]  → WS {kind:"state"} + {kind:"phase"}
  → ui/app.js pushAvatar(): viewport.setState({...avatar_state, phase: <FRONTEND
      mapping>})   — app.js's avatarPhase() OVERRIDES phase (generating/routing
      → "thinking"); the backend phase value is effectively unused by the renderer
  → AvatarController.update(dt)  [renderer-INDEPENDENT] → numeric `pose` (~30 ch)
  → active renderer.frame(pose)
      ImagePortraitRenderer (DEFAULT) — reads phase, headTx, headTy, headRoll,
        gazeX, breath, energy, audioLevel, rim, shade, reducedMotion; IGNORES
        headYaw/headPitch/gazeY/eyeOpen*/blink/brow*/mouth*/lidTension/shoulder/
        pupils/expression-geometry (a baked photo can't honour them). Transforms
        .ap-figure as a whole (translate3d + rotate ≤0.5° + scale ≈0.996–1.014)
        + .ap-rim / .ap-shade opacity. NEVER touches PNG pixels.
      LayeredSvgRenderer  ?renderer=svg   — 12-layer procedural rig stand-in
      CanvasNoirRenderer  ?renderer=canvas — debug
  → ui/avatar/eliana_base.png  (1056×1489 flat RGB, CSS background-image)
```

Audio level is a **separate** feed: `ui/hume-voice.js` AnalyserNode RMS →
`HUME_HANDLERS.onLevel` → `viewport.setAudioLevel()`, OR the browser-TTS
synthetic envelope in `speakReply()`. `avatar_state.audio_level` stays `0.0`.

### What already moves on the flat portrait (pre-A1 baseline)

1. **Breathing** — vertical drift (via `headTy` + a direct `breath` term in the
   renderer) + a ≤0.6 % scale pulse. Period ≈4.83 s idle (`sin(t*1.3)`), ≈7.4 s
   thinking.
2. **Micro-sway / parallax** — `headTx` from a 2-sine `sway` (periods ≈11.4 s,
   ≈28.6 s) + `gazeX` wander → ~1–4 px horizontal drift.
3. **Roll** — sub-degree, from `headRoll` (`tiltBias` from the expression preset
   + `sin(t*0.5)`).
4. **Speaking head-bob** — `sin(t*5.2)` into `headTy`, amplitude tracks
   `audioLevel`, `speaking` phase only.
5. **Per-phase posture** — `phaseScale`: listening 1.014 (lean-in), thinking
   0.996 (settled), speaking 1.005, idle 1.0; eased ≈1 s.
6. **Affect-scaled energy** — whole amplitude scales `lerp(0.7,1.25)` with
   arousal; damped by tension.
7. **Rim key-light** (`.ap-rim`) — brightens with energy / listening / speaking-
   audio, dims idle/thinking (JS ease + CSS `transition:opacity .6s`).
8. **Shade** (`.ap-shade`) — deepens with tension + vulnerability.
9. **reduced-motion** — `k=0.28` amp, `breatheAmp 0.0012`, controller
   `motionScale 0.12`; blink schedule still runs (invisible on flat asset).

**Computed every frame but NOT rendered** (live in `controller.pose`, ready for
a rig renderer with zero controller work): blink schedule, gaze targets
(`gazeX/gazeY`), brows (`browRaise/Furrow/Asym`), mouth (`mouthOpen` already has
a speaking amplitude envelope; `mouthCurve/Asym`), `headYaw/headPitch`,
`lidTension`, `shoulder`, pupil translation.

**Quirks (noted, not bugs):** backend `avatar_state.phase` is dead (frontend
overrides); `secondary_expressions` is sent to `setState` but `AvatarController`
ignores it; `expression` is `"neutral"` most of the time (evaluator lag +
near-baseline affect), so the `EXPR` facial presets barely move even in the SVG
renderer.

### Safe change boundary

| May change for animation | Must NOT change |
|---|---|
| `ui/avatar.js` — `AvatarController.update()` motion math; **new** renderer classes (additive) + fallback wiring | removing/renaming existing `pose` channel keys; deleting or unreachable-ing `ImagePortraitRenderer` |
| `ui/styles.css` — `.ap-figure` / `.ap-rim` / `.ap-shade` tuning; new `.avatar-*` layer classes | the `prefers-reduced-motion` guards; adding a CSS `transition` on `.ap-figure` transform (JS eases per-frame — would double-ease) |
| `ui/index.html` — `#asset-tag` text; a `?renderer=` note | script order / element ids `app.js` consumes |
| `ui/avatar/manifest.json` — doc; later a new asset entry + `kind` | the `image-portrait` default until a rig is proven |
| `ui/avatar/` — **add** new asset files | overwrite / edit `eliana_base.png` — EVER |
| `ui/app.js` — only if a checkpoint needs a new client signal (unlikely in Track A) | WS / SSE / voice / inspector / `pushAvatar` logic |

**Never touched this phase:** all 10 core modules; `eliana_ui.py`
(`_avatar_state_from`, `build_ui_state`, `ElianaUIState`, `_set_phase`);
`eliana_affect`; `eliana_voice`; `ui/hume-voice.js`; the `avatar_state` JSON
shape; any prompt / evaluator / memory / affect-schema / Hume / routing.

### Checkpoint / rollback strategy

- **`avatar-baseline-v0`** — permanent tag at the pre-animation `main` HEAD.
  `git switch main` or `git checkout avatar-baseline-v0 -- ui/` = full restore.
- **`avatar-animation`** — branch holding all Track-A work; `main` stays pristine
  until a deliberate merge.
- Per checkpoint: change `ui/avatar.js` (± `ui/styles.css`) → `node -c
  ui/avatar.js && node -c ui/app.js` → `.venv/Scripts/python.exe test_ui.py`
  (contract guard — must stay green) → visual pass at
  `python executor.py --ui` (`:8770`, check IDLE/LISTENING/THINKING/SPEAKING +
  reduced-motion) → one focused commit `avatar(cpN): …` → tag `avatar-cpN` on
  success only.
- Rollback: `git reset --hard avatar-cp<N-1>` (or `git checkout avatar-cp<N-1>
  -- ui/avatar.js ui/styles.css` to keep other work). Abandon everything:
  `git switch main`.
- Rules: never delete `ImagePortraitRenderer`; additive renderers only (new
  class + new `?renderer=` key; default flips via `manifest.json` only once a
  rig is signed off); `pose` channel names append-only; one concern per
  checkpoint; `eliana_base.png` read-only forever.

### Roadmap (reordered from the naive 0→blink→gaze→brows→mouth)

Blink / gaze / brows / mouth **cannot** happen on a flat baked photo (drawing
features over her face is forbidden by the renderer, the manifest, and the
invariants). They are ONE dependency — independently-controllable facial layers
— not separable checkpoints on the current asset. So:

**Track A — flat-portrait presence (`ui/avatar.js` + `ui/styles.css` only,
whole-figure motion only, near-zero risk, no new art):**
- A0 preserve baseline (tag + branch). ✅
- A1 layered breathing + non-repeating idle variance + postural "settle". ✅
- A2 distinct per-phase posture + timing (widen `phaseScale` spread; each phase
  its own translate/roll signature + settle time).
- A3 restrained parallax + readable affect-scaled energy (bounded; keep
  `.ap-figure` bleed hiding edges at max amplitude).
- A4 cinematic rim/shade choreography (breathe the light; warm on SPEAKING,
  cool+dim on THINKING, lift on LISTENING — CSS + renderer opacity, no pixels).
- A5 whole-head "attention" illusion — `gazeX` drives a whole-head micro-
  translation toward/away from the user by phase; the impression of "looking at
  you" via body, not eyes.

**Track B — real facial animation (deferred; starts with a decision, not code):**
- B0 art/rig-format decision from `manifest.json § future_rig_layers` — layered
  SVG (drops into `LayeredSvgRenderer`, zero code) / per-layer PNG+pivot JSON /
  Live2D Cubism / rigged glTF. Art must match `eliana_base.png` lighting +
  wardrobe, neutral rest pose, eyelids + iris on their own layers.
- B1 new renderer class consuming the EXISTING `pose` verbatim (blink/gaze/brow/
  mouth channels are already computed), gated behind `?renderer=rig`;
  `ImagePortraitRenderer` stays default.
- B2 blink → B3 gaze → B4 brows (+ wire `secondary_expressions` into
  `AvatarController.setState`) → B5 head/hair layer motion (`headYaw/headPitch`
  become real) → B6 mouth (3 static shapes from the existing `mouthOpen`
  envelope first; viseme lip-sync much later — highest uncanny risk, last).
- B7 flip `manifest.json` default `kind` once B2–B6 are solid;
  `ImagePortraitRenderer` remains `?renderer=portrait` + crash fallback.

## Architecture Invariants

Things future sessions should not casually change without a real reason:
- **Canonical history is the source of truth; the CLM message array is
  transport.** `state.history` (`eliana_history.ConversationHistory`) is the ONE
  cross-mode record. Transcript revisions and premature-endpoint fragments fold
  into one `CanonicalTurn`; a superseded generation persists NOTHING; an
  interrupted one persists only the delivered fragment; the transition ACK and
  bootstrap strings never persist. Every regime gets a bounded VIEW via
  `eliana_context.build_context` — different budgets, never a different version
  of what was said. Don't reintroduce per-mode mutable history lists or read the
  raw Hume `messages` array as conversation.
- **Conversation → THINKING handoff does not rewrite the utterance.** An
  explicit "can you use thinking mode for this?" stays as the message; THINKING
  resolves "this" from the canonical dialogue it is handed
  (`eliana_context.resolve_thinking_objective`, source `canonical_history`). An
  explicit subject in the request wins (`explicit_subject`). The
  escalation/active-objective heuristic is a FALLBACK used only when canonical
  history has no substantive user turn. Never route mode-control utterances onto
  a guessed old question as normal behavior.
- **Consolidation adds no LLM call.** The per-mode off-path evaluator already
  returns `relationship_updates` / `self_model_updates` / `pending_thread_updates`
  alongside memories/user-model/narrative; `eliana_evaluator.apply_consolidation`
  applies them all, grounded in canonical turn ids. Don't add a separate
  consolidation model call.
- **The self-model is not user-steerable.** User disagreement or a low evaluator
  score ALONE must never add or change a `self_model.jsonl` entry — that needs
  evidence from Eliana's own expressed judgment. A stable well-established
  hypothesis (any store) resists one isolated contradiction.
- **The conversational evaluator judges by an EVIDENCE HIERARCHY, and a stored
  belief is never its own evidence.** Order: (1) current message + response,
  (2) local conversation, (3) established facts / explicit norms, (4) user +
  relationship models as fallible priors, (5) previous evaluator feedback
  (weakest — NOT evidence about the user, only a check on whether Eliana fixed a
  prior problem). Current direct evidence can override a prior. NO CIRCULAR
  REINFORCEMENT: never let "the model says the user tests Eliana" become the
  reason "this exchange is a test" become the reason "this confirms the
  pattern". A user/relationship entry strengthens ONLY on fresh independent
  evidence from the current interaction. The evaluator separates FOUR things —
  surface act / likely intent / user affect / Eliana affect — which may
  disagree (deliberate testing can use genuinely abrasive language; `"lol"` does
  not neutralise insults; mixed Eliana affect is normal). Scoring uses explicit
  bands (0.50 ordinary … >0.95 rare); a repeated clever bit / canned sassy
  cadence scores LOW; `agi` ≠ resisting the user, `response_quality` ≠ "had a
  good line". History window = `CONV_EVAL_HISTORY_EXCHANGES` (default 6). See
  responsibility 7.A-F in `eliana_evaluator.EVALUATOR_PROMPT`; JSON schema and
  affect mechanics unchanged.
- **The V-Model web interface (`eliana_ui.py` + `ui/`) is a read-only VIEW, not
  an engine.** It adds NO cognition, NO LLM call, NO memory/evaluator/prompt
  changes. Text and browser-voice turns BOTH go through
  `executor.process_user_turn` on the ONE shared `Session` + `ElianaState` — do
  not build a web-only conversational path. `/api/chat` streams
  `process_user_turn` deltas directly; the pump / WS events / evaluator are a bg
  task and must never gate the first token. The inspector shows the recorder's
  EXACT captures — never reconstruct a prompt, and it renders **inside the right
  column** (a `display` swap, `← Live` to exit) — never a modal / scrim / fixed
  drawer, and it must not resize the center conversation. Voice recognition stays
  `continuous:false` with a single `submitted`-guarded submit path (one mic
  activation = one canonical turn); the browser client resolves the
  `speaking → idle` phase (with a bounded fallback) via `/api/voice/state`; the
  UI must honestly name the active voice engine (`/api/voice/backend`) and never
  imply browser Web Speech IS Hume. A UI/WS/frontend/browser-speech failure must
  not touch the backend, the CLI, or the Hume paths.
- **The avatar contract is renderer-agnostic and must stay that way.**
  `_avatar_state_from` (pure: emotion → expression, 17D → dynamics) and the
  frontend `AvatarController` → numeric `pose` are fixed; a new renderer
  (`ImagePortraitRenderer` today; Live2D / Three.js / layered-SVG / per-layer-PNG
  later) only consumes `pose`. Do NOT delete pose channels because the current
  renderer ignores them (`ImagePortraitRenderer` ignores eyes/lids/brows/mouth/
  visemes/headYaw — the rig needs them). The default `ImagePortraitRenderer`
  shows the REAL flat `ui/avatar/eliana_base.png` and animates **whole-figure
  motion only** — it must NEVER draw procedural eyes / mouth / brows over the
  photo, fake a blink by covering the eyes, warp/stretch the image, or attempt
  lip-sync; renderer-level light overlays (`.ap-rim`/`.ap-shade`) may modulate
  perceived lighting but never the pixels. Keep the fallback chain (portrait →
  svg → canvas) and `manifest.json`'s honest flat-vs-rig distinction
  (`placeholder:false`, `rigged:false`, `future_rig_layers`).
- **Avatar animation is a frontend-only, checkpointed phase.** Motion work
  changes `ui/avatar.js` (`AvatarController.update()` math) and `ui/styles.css`
  (`.ap-*`) ONLY; `pose` channel names are append-only (values/curves free to
  improve; new channels additive); `avatar_state` (backend) is frozen; nothing
  in cognition / affect / evaluator / memory / voice / routing / prompts /
  `eliana_ui.py` moves. Track A (flat-portrait, whole-figure motion) before
  Track B (real facial rig — starts with an art/rig-format decision). Each stage
  = one commit + `avatar-cpN` tag; `avatar-baseline-v0` is the permanent
  rollback anchor; work stays on branch `avatar-animation`. See "Avatar
  Animation Phase".
- **The structured affect layer (`eliana_affect.py`) adds NO LLM call and NO
  barrier.** USER/ELIANA 17D + emotions + the six sensitivities are inferred and
  updated ONLY inside the existing off-path conversational evaluator
  (`run_evaluator` responsibility 8) and applied by
  `eliana_affect.commit_from_evaluation` — never a pre-response call, never a
  second evaluator, never a generation barrier waiting on affect freshness.
  USER state (absolute estimate) and ELIANA state (persistent, moved by small
  signed deltas) stay **separate representations** — user affect is never copied
  into Eliana's. `evaluation.scores` grade the finished response and must never
  become sensitivity *values*; `sensitivity_adjustments` are the bounded
  adaptive channel. `commit_from_evaluation` is `turn_version`-guarded like
  `_commit_evaluation`. Traditional emotions are context-dependent projections,
  never a fixed formula. `AFFECTIVE_REFLECTIVE_COGNITION` stays a LATENT
  generation-time process, distinct from the persisted state. Thinking's phi is
  independent and untouched. The V-Model frontend is not built — do not add it
  as a side effect; the read-only state contract is in "Emotional State
  Architecture".
- **THINKING may stream the ANSWER FIELD ONLY.** `eliana_thinking.stream_thinking`
  exposes only the decoded `answer` string; internal/structural fields are
  structurally unreachable in `_AnswerStreamExtractor`. The full constraint map
  is parsed after the stream (no second LLM call) for the deferred evaluator +
  phi. Phi semantics / the structured contract / the Thinking provider are
  untouched.
- **`--model` selects the conversational model ONLY.** The registry lives
  in `eliana_conversational.CONVERSATIONAL_MODELS`; `stream_model` /
  `call_model` route on `conversational_model()`. Thinking, Task/Claude
  Agent, the evaluator, embeddings, memory, Hume, and deterministic
  actions keep their own independent config and must stay that way — the
  A/B's independent variable is the conversational model, nothing else.
  Provider-compat quirks (e.g. gpt-5.x `max_completion_tokens`) stay
  inside `_token_kwarg()` / the provider branch, never leak to prompts.
- **Eliana is conversational by default.** Do not reintroduce a mandatory
  classifier LLM call on the normal turn path. Escalation to TASK/THINKING
  is a local, deterministic check; ambiguous input stays conversational.
- **One generative LLM call per conversational turn, before speech.**
  Affective impulse / reflective deliberation / binding constraints are
  LATENT instructions in the single generation prompt
  (`AFFECTIVE_REFLECTIVE_COGNITION`), never a separately generated JSON
  artifact and never a second inference call. Do not reintroduce
  `run_internal_state()` or any pre-generation cognition call on the
  normal path.
- **Never buffer the conversational response for latency.** Generation
  streams from the provider through `process_user_turn()` (an async
  generator) to per-delta SSE. No layer may withhold the first token until
  the full string is in hand. The 2026-08-30 `_pump_conversational` /
  `turn.response_buffer` split does accumulate the full text — but it fills
  in lock-step with delivery and exists **only** so a barge-in can resume
  the ORIGINAL response (see "Turn-taking"); it must never gate first-token
  delivery. (`process_turn()` in `eliana_conversational.py` collects — but
  only for the non-latency-sensitive CLI.)
- **The evaluator never blocks the spoken response OR the next turn.** It
  runs as an off-path `asyncio.Task` after the last token. No barrier
  waits on it. Results carry `turn_version`; `_commit_evaluation()` drops
  stale ones. Don't reintroduce `_drain_pending_post_turn` or move the
  evaluator inline on the voice/executor path.
- **Nothing turn-specific is module-global.** The active trace is a
  ContextVar; per-turn data lives on `TurnContext`. Concurrent CLM
  requests must never see each other's route / trace / response / history
  write. If you add turn state, put it on `TurnContext`, not the module.
- **A partial Hume utterance is not a semantic turn.** `_is_revision()` +
  supersession must stay deterministic (no LLM). A superseded turn never
  reaches history / memory / the evaluator. Supersession is a cooperative
  flag, never `task.cancel()` (which breaks the SSE response).
- **Eliana keeps the floor on ordinary barge-in; only "Eliana stop"
  forces.** `classify_turn_relationship()` /
  `split_force_interrupt()` / `_is_interruptible()` stay deterministic (no
  LLM). ORDINARY_OVERLAP resumes the ORIGINAL buffered response — never
  regenerate it, never let the barge-in request become its own
  history/memory/evaluator turn. FORCE_INTERRUPT's abandoned remainder must
  never be persisted as delivered. Overlap classification must keep
  requiring a real interruption signal (`interrupted` flag or
  `status=="interrupted"`) so concurrent independent CLM requests aren't
  mistaken for barge-in. `_FORCE_INTERRUPT_RE` must only match the complete
  word "stop" (never a still-arriving prefix). See "Turn-taking".
- **Self-echo is an AUDIO problem, fixed before transcription.**
  `eliana_aec.py` (WebRTC AEC3, `audio_output` as the reference) is the
  PRIMARY mechanism; it is a drop-in mic layer with a raw-mic fallback and
  MUST NOT become load-bearing for cognition. Never "solve" echo by
  `allow_user_interrupt=False`, mic muting/gating, transcript gating while
  Eliana speaks, raising `min_interruption_ms`, or disabling barge-in. The
  SECONDARY guard (`eliana_aec.echo_likelihood()` in
  `note_hume_interruption`) is acoustic-only (reference active + post-AEC
  mic near-silent + AEC removed energy) — it must never read the transcript
  and never suppress a `user_interruption` that carries residual energy (a
  real voice the AEC couldn't cancel). A VAD failure inside the APM must
  never disable echo cancellation. See "Acoustic Echo Cancellation".
- **CLM bootstrap detection is narrow, and the greeting fires once per backend
  session.** `eliana_voice._extract_user_turn()` treats a request as the
  synthetic greeting ONLY from the **newest** message — exact `_BOOTSTRAP_RE`
  match OR a bootstrap-phrase prefix (`_strip_bootstrap`), **independent of
  whether an `assistant` message is present** (Hume re-injects the instruction
  as a fresh newest user message on every reconnect while also resending the
  prior greeting — the `not has_assistant` guard used to misread that as real
  speech → a "You: Speak your greeting…" turn fed to memory). Scanning ALL
  messages for a bootstrap match is the OTHER old bug (every later turn → GREETING)
  — still forbidden; only the newest message decides. A bootstrap-instruction
  **prefix glued onto real speech** is stripped; only the remainder is the
  transcript. The greeting is latched by `executor.ElianaState.greeting_emitted`,
  set by the CLM adapter **before dispatch** (race-proof); every later bootstrap
  → empty completion, no TurnContext, no observer notify, no cognition, no
  commit. Extraction failure on a non-bootstrap request must still raise
  `ClmParseError` → HTTP 422, never silently greet. See "Realtime turn
  integrity" + the 2026-09-02 voicefix entry.
- **Browser voice: mic intent is user-owned; endpointing = transcript stability
  + silence, NEVER recognition lifecycle.** `ui/mic-session.js`
  (`createMicSession`) is the ONE place browser-speech mic state lives — three
  SEPARATE concepts: `micWanted` (user intent, changed ONLY by an explicit user
  action), `recognizing` (an SR session is live), `ttsSpeaking` (Eliana's TTS is
  playing). WS/server state, `SpeechRecognition.onend`, and TTS completion must
  NEVER flip `micWanted`; recognition (re)starts ONLY while `micWanted`.
  **Submission must NOT require the mic to stop, `onend`, `isFinal`, TTS state,
  or the avatar phase.** Every SR result updates `candidate = buffer + interim`;
  when the NORMALIZED candidate actually CHANGES, a ~`graceMs` silence timer is
  (re)armed; the SAME normalized candidate arriving again does NOT touch it (a
  stream of identical partials can't hold a turn open); a recognition restart /
  `onend` does NOT touch it either (an engine cycle is not new speech). When the
  timer fires with a non-empty candidate the turn is finalized and submitted
  exactly once — interim text is promoted to final even if the browser never
  sent an `isFinal`. An `onend` that would discard un-finalized interim folds it
  into the buffer first (`promoteInterim`); a restart that re-hears words is
  overlap-merged (`mergeText`), never duplicated. `utteranceGenerationId` voids
  a stale timer after submit/disable. `applyState` must not adopt
  `voice_mic_on` / `voice_tts_on` into local intent. Spoken Replies (`ttsWanted`)
  stays independent of the mic. A SpeechRecognition that ends/errors with no
  result and barely lasts is "hollow" — after `MAX_HOLLOW` (4) in a row, or a
  hard `not-allowed`/`audio-capture` error, mic-session **cools down** instead of
  restart-spinning (`cooldownUntil` / `snap().micStalled`); an explicit
  `enableMic()` clears it.
- **The voice-text pipeline is ordered and shared, and Eliana never hears
  herself.** `raw -> stripBootstrap -> stripProsody -> stripSelfEcho -> novel
  user speech`. `window.ElianaVoiceText` (defined in `ui/hume-voice.js`, used by
  both engines; `voiceClean()` runs the whole chain, `""` => drop) owns it.
  **Self-echo** (the mic re-hearing Eliana's own TTS/EVI output on speakers):
  `registerAssistantSpeech(text)` when her audio starts + `endAssistantSpeech()`
  when it ends keep a SHORT-LIVED reference; `stripSelfEcho` drops a fragment
  that echoes it — but ONLY while her audio plays + a `tailMs` (~1.6 s) tail, and
  via token-sequence overlap (apostrophe/typo tolerant), never byte equality.
  Pure echo -> dropped; echo + a real continuation -> only the novel remainder;
  a genuine barge-in (different words) -> passed through. **The AUTHORITATIVE
  Hume-mode suppression is server-side** — `eliana_voice._strip_self_echo` in
  `_extract_user_turn` (Hume calls the CLM directly with its own transcript, so a
  browser-only filter can't stop it): if the newest user message echoes the
  assistant message IMMEDIATELY before it (positional — a deliberate later repeat
  has turns in between and is kept), the turn is suppressed like a repeat
  bootstrap (empty stream, no cognition, no commit). `eliana_ui.run_chat_turn`
  has the same check for the browser-fallback `/api/chat` path.
- **Voice OUTPUT has exactly one owner per assistant turn.**
  `voiceOutputMode()` in `ui/app.js` = `"hume"` (a live Hume EVI session speaks
  via `audio_output`) | `"browser_tts"` (the `/api/chat` + speechSynthesis
  fallback) | `"off"` (Spoken Replies disabled). `speakReply()` no-ops unless the
  owner is `browser_tts` — it must NEVER run browser TTS for a turn Hume owns
  (that was "another/fallback voice speaks instead"). `startHume()` calls
  `micSession.disableMic()` so the browser mic can't also capture / submit /
  speak alongside Hume. A Hume drop (`onError`/`onClose` code≠1000) sets
  `humeFellBack` — the pill shows `voice · browser (Hume dropped)` and
  `#voice-note` says so; a broken Hume connection is never hidden behind
  successful fallback speech. `ui/hume-voice.js` tags each `audio_output` chunk
  with an `_outputGen` bumped on every new `user_message` / `user_interruption`
  and drops stale-gen chunks, so a late chunk can't play over/after a newer turn.
  Greeting-control text + trailing `{prosody}` annotations are stripped before
  any preview / buffer / `sendTurn` / canonical commit (defense in depth: raw
  transcript sanitation, semantic extraction, canonical commit backstop).
- **Prosody annotations are transport metadata — never user-visible, never
  canonical.** Hume's structured prosody (`models.prosody.scores`) is kept as a
  weak side-channel; a `{…}`/`[…]` affect annotation appended to the transcript
  text is stripped before it reaches `onUser`/`onPartial` (browser) and in
  `eliana_history.commit_user` (canonical boundary). The strip is precise — only
  a bracketed block that looks like a prosody annotation.
- **One `--ui` backend process = many sessions, one long-term memory.** A
  conversational SESSION (its own `session_id`, working canonical history,
  one-shot greeting) is NOT a backend process. `New Session` freezes the
  completed session, runs consolidation ONCE, writes a capsule, resets transient
  state, and starts a clean session — the backend never restarts, long-term
  memory persists. `CanonicalTurn.meta.session_id` scopes the working history;
  archived sessions stay in `canonical_history.jsonl` until `Clear All`.
  `greeting_emitted` resets per session (so the NEW session gets one greeting;
  `Clear Current Session` keeps the latch — same backend session).
- **Destructive data wipes go through `eliana_memory.wipe(scope)` — the ONE
  place that erases persistent Eliana data.** It refuses any path not directly
  inside `eliana_memory/`; it never touches prompts, config, API keys, `.env`,
  or `.claude/`. `Clear Current Session` (conversation only) and
  `Clear Memories` (curated stores, keeps canonical history) are NON-consolidating
  — a discarded session must not resurrect into memory. `Clear All` adds the
  canonical history + capsules + the live session. Server enforces the confirm
  strings, not just the UI dialog.
- **Post-session consolidation: the model emits operations, code writes.**
  `eliana_consolidation.run_session_consolidation` is ONE off-path call; it
  returns `operations` (+ a capsule) and `apply_operations` is the ONLY thing
  that mutates memory. `weak_inference` / `system_observation` can NEVER ADD a
  durable fact; inferred motive/psychology needs an explicit statement. Prefer
  UPDATE/SUPERSEDE over duplicate rows. Consolidation failure is non-destructive
  and never blocks the new session. It does NOT run on `Clear Current Session`
  or any wipe. It is NOT the per-turn `eliana_evaluator.apply_consolidation`
  (that stays; this is the session-close sibling).
- **Registered deterministic actions bypass Claude Agent.** Add to
  `ACTION_REGISTRY`, not to conditionals. Fast path = ACK (no LLM) →
  direct execute → COMPLETION reflecting the real result. The Mafia
  target (`1030840` / `steam://run/1030840`) is verified — never change it.
- **The literal transcript and prosody are separate.** Routing /
  embeddings / history use the clean transcript. Prosody is weak
  secondary evidence, never ground truth.
- **All three generation prompts carry `VOICE_RESPONSE_STYLE`** and the
  conversational prompt carries `CONVERSATIONAL_CONTINUITY`
  (understanding/pragmatics before personality; RELEVANCE BEFORE
  PERFORMANCE). Don't let the evaluator optimize Eliana into a parody of
  her own personality prompt — relevance and understanding are what it
  protects.
- Don't duplicate a provider/model-calling implementation when an existing
  one (e.g. `eliana_conversational.call_model` / `stream_model`) can be
  reused.
- Don't create per-mode memory stores. One `eliana_memory/` universe for
  Conversational, Thinking, and Task. Only `thinking_state.json` and the
  in-memory task/post-turn state are mode-specific, and none is long-term
  memory.
- Don't bypass the executor's permission safeguards (`can_use_tool` /
  `DESTRUCTIVE_PATTERNS`) — Task mode's own judgment is a first pass, not a
  replacement for it.
- Don't route Task clarification/permission follow-ups through intent
  detection (or `classify_mode()`) while the task lock is active.
- The escalated-turn ack is a fixed local phrase set — it must never call
  the full conversational generation just to say "one sec".
- Prefer minimal files and minimal duplication — this project sits at
  **ten core Python files** on purpose: `executor.py` + three cognitive
  modes (`eliana_conversational` / `eliana_thinking` / `eliana_task`) +
  `eliana_memory` + `eliana_evaluator` + the Hume voice adapter
  (`eliana_voice`) + `eliana_history` (canonical ledger) + `eliana_context`
  (shared context builder) + `eliana_affect` (structured affect layer — a leaf
  above `eliana_memory`, no LLM call, updated off-path from the existing
  evaluator). `eliana_trace.py` and `eliana_aec.py` are
  deliberate non-core exceptions: diagnostic-only / drop-in mic layer, no
  cognition, guarded no-ops, deletable without touching behavior. The
  `eliana_lab.py` + `_eliana_lab_recorder.py` inspection harness is also
  non-core (off by default). Do not let cognitive logic leak into any of
  these. Do not add a tenth core file without a real reason.
- Eliana is one persistent identity expressed through different cognitive
  modes, not three separate agents. Keep `SOUL_PROTOCOL` the shared anchor.
- Voice (Hume) is a transport/presentation layer, not a cognitive mode —
  it must never gain its own personality, memory, or permission logic.
  Typed and spoken input must reach `process_user_turn()` identically.

## Known Integration Fixes

Architecturally-relevant bugs found and corrected — noted because they
reflect real invariants, not as a changelog:
- `generate_response()`'s return arity has churned (2 → 3 with an
  `internal_state` dict → back to 2, `(response, system_prompt)`, once the
  internal-state call was folded away). Any caller unpacking it must match
  the current signature. Executor no longer calls it — it composes
  `retrieve_turn_context` + `build_streaming_generation` + `stream_model`
  + `finalize_turn` directly.
- Executor-routed Conversational mode once called `generate_response()`
  directly, bypassing memory retrieval / evaluation / persistence for that
  path. The composed pipeline (and `process_turn()` for the CLI) exist so
  every route participates in universal memory.
- The trace once printed `evaluator off-path: False` at `[DONE]` while the
  off-path evaluator was in fact about to run, contradicting the later
  `[trace] ... off-path post-turn` line. Fixed to the `evaluator_status`
  field (`deferred_not_started` / `running_offpath` / `completed_offpath`).
- **CLM BOOTSTRAP regression (2026-08-30).** `_extract_user_turn` decided
  "is this the greeting request?" by scanning every message for a
  `_BOOTSTRAP_RE` match. Hume resends the full history each call, so the
  original synthetic "Speak your greeting to the user." matched forever —
  every turn routed GREETING and Eliana kept re-greeting instead of
  hearing the user. Fix: bootstrap requires the NEWEST user message to
  match AND no assistant message yet; a non-bootstrap extraction failure
  raises `ClmParseError` (HTTP 422) rather than greeting. See "Realtime
  turn integrity".
- **Turn-taking `_prev_live_turn` race (2026-08-30).** A barge-in target
  flagged `interrupted` but left at status `cancelled`/`completed` by the
  SSE-disconnect race was skipped by `_prev_live_turn`, so the follow-up
  CLM request occasionally got a fresh answer instead of a pushback+resume.
  Fixed: an `interrupted` turn stays a valid target regardless of status.

## Known App/Game Mappings
(Add entries here as they're confirmed — this is the durable lookup table
so Claude Code never has to guess or re-ask about the same thing twice.)

- "Mafia" → Mafia: Definitive Edition — Steam App ID: `1030840`
  - Launch via: `start steam://run/1030840`
  - Verified 2026-08-23 directly against Steam's own app manifest
    (`C:\Program Files (x86)\Steam\steamapps\appmanifest_1030840.acf`,
    `"name" "Mafia: Definitive Edition"`) — this is ground truth, not a
    guess. **`749420` was wrong** and had been sitting in this file as
    "confirmed" from an earlier session; that confirmation was based only
    on the launch command returning without a shell error, which is not
    proof the right game (or any game) actually opened — `749420` has no
    corresponding appmanifest on this machine at all. Lesson: "the
    command didn't error" is not the same bar as "verified," especially
    for Steam URIs, which can silently no-op or show a store page for an
    unrecognized ID instead of failing loudly.
- Steam library path: `C:\Program Files (x86)\Steam\steamapps\common`
- "Open my browser" (no specific site mentioned) → Edge, explicitly, not
  whatever the OS default happens to be.
  - Launch via: `start msedge`
  - Confirmed 2026-08-19: opens a new tab in Edge reliably under both
    cmd.exe's `start` and PowerShell's `start` alias (`Start-Process`).
    Do NOT use `start` or `start ""` alone — with no target, cmd's
    `start` opens a stray **cmd window** instead of a browser (reproduced
    live). Do NOT use the two-arg form `start "" "about:blank"` either —
    it works under cmd.exe but throws under PowerShell's `Start-Process`
    parsing (`""` isn't a valid FilePath), and this executor's Bash tool
    may route through either shell depending on the command. `start
    msedge` is the single-arg form that's unambiguous in both.
- Word document creation (Desktop is OneDrive-redirected on this machine):
  ```
  python -c "from docx import Document; d = Document(); d.save(r'C:\Users\ezazl\OneDrive\Desktop\<name>.docx')"
  ```
  `python-docx` is already installed in `.venv` — don't re-check with
  `pip show` / re-install unless this specific command fails.
- PowerPoint creation (same Desktop path, `python-pptx`):
  ```
  python -c "from pptx import Presentation; p = Presentation(); s = p.slides.add_slide(p.slide_layouts[0]); s.shapes.title.text = '<title>'; p.save(r'C:\Users\ezazl\OneDrive\Desktop\<name>.pptx')"
  ```
  Confirmed 2026-08-19: `python-pptx` installed in `.venv`, test file
  created and opened correctly in PowerPoint. Don't re-check/re-install
  unless this specific command fails.
- Excel creation (same Desktop path, `openpyxl`):
  ```
  python -c "import openpyxl; wb = openpyxl.Workbook(); ws = wb.active; ws['A1'] = '<value>'; wb.save(r'C:\Users\ezazl\OneDrive\Desktop\<name>.xlsx')"
  ```
  Confirmed 2026-08-19: `openpyxl` installed in `.venv`, test file
  created and opened correctly in Excel. Don't re-check/re-install
  unless this specific command fails.
- File search/organization by content or topic ("find files mentioning
  X", "find PDFs in the project folder") → just use Read/Glob/Grep
  directly. Confirmed 2026-08-19: these are already allow-listed in
  `executor.py`'s `ALLOWED_TOOLS`, run with zero permission prompts, and
  need no special command pattern — treat this as already solved.
- Volume up/down/mute:
  ```
  (New-Object -ComObject WScript.Shell).SendKeys([char]175)  # volume up
  (New-Object -ComObject WScript.Shell).SendKeys([char]174)  # volume down
  (New-Object -ComObject WScript.Shell).SendKeys([char]173)  # mute/unmute toggle
  ```
  Confirmed 2026-08-19 by reading the real system volume back via the
  CoreAudio API before/after: up moved 0.97→1.0, down x2 moved
  1.0→0.96, mute/unmute toggled correctly. This simulates the physical
  media keys (global, works regardless of what has focus) — it is NOT
  the same kind of COM automation the Office warning below is about; it's
  a lightweight, reliable Shell.SendKeys call, not driving an app's UI.
  Brightness/Wi-Fi/DND not built yet — this one worked cleanly on the
  first pattern tried, so no strong signal on whether those will too.
- Closing/killing a named running app:
  ```
  Stop-Process -Name "<ExactProcessName>" -Force -ErrorAction Stop
  ```
  or, if you already have the PID: `Stop-Process -Id <pid> -Force`.
  Confirmed 2026-08-19 (PowerPoint, Excel, Notepad, and live through
  `executor.py` itself closing Notepad on instruction). Two gotchas hit
  during testing: (1) the process name shown by `Get-Process` doesn't
  always match the launch name — e.g. `start notepad` launches a process
  named `Notepad`, not `notepad`; look it up with `Get-Process` first if
  unsure. (2) modern packaged apps (e.g. Windows 11 Notepad) can take
  2-3 seconds to actually appear as a process after `start` returns —
  don't assume it's not running just because an immediate check finds
  nothing.
  - **Permission note:** `Stop-Process` is NOT covered by the current
    `Bash(start:*)` / `Bash(Start-Process:*)` allow-list entries, so it
    always prompts — this is expected and correct (destructive-ish
    action, should stay gated for now). Important nuance found while
    testing live through `executor.py`: Claude routed this command
    through the **`PowerShell` tool**, not `Bash` — a completely
    separate tool from Claude's perspective. If we ever want to
    allow-list `Stop-Process`, the entry needs to be
    `"PowerShell(Stop-Process:*)"` in `ALLOWED_TOOLS`, not a `Bash(...)`
    pattern — the existing `Bash(start:*)` entries do nothing to cover
    it even though `start` and `Stop-Process` feel like "the same kind
    of command."

## Known Limitations
- **Avoid COM automation for Office document creation.** Driving Word/
  PowerPoint/Excel via `New-Object -ComObject Word.Application` etc. is
  unreliable when run non-interactively (no visible desktop session,
  timing/focus issues) and isn't covered by the permission allow-list.
  Use the Python library equivalent instead: `python-docx` for Word,
  `python-pptx` for PowerPoint, `openpyxl` for Excel (see Known
  App/Game Mappings). These write the file format directly and don't
  depend on the Office app being installed or interactive. (This does
  NOT apply to `WScript.Shell.SendKeys` for media-key simulation — see
  the volume control entry above — which is a different, reliable use
  of COM.)

## Permission Model (risk-based, not blanket)
As of 2026-08-23, `executor.py`'s permission gate is risk-based instead of
blanket. The old model asked a human before every single tool call not on
the static `ALLOWED_TOOLS` list — which meant a single benign task (e.g.
"create a Word document") could produce 6-7 separate prompts, most of them
for genuinely harmless steps like checking whether a package is installed
or resolving a file path. That was too much friction for actions that are
low-risk and reversible.

**This is deliberately narrower than full "approve once, trust everything
for the rest of the task."** That model has a real, documented failure
mode: a front-door approval at the goal level with no check on what
commands actually run underneath it is exactly the vulnerability class
behind a real CVE in a comparable open-source project (OpenClaw, early
2026). Instead, this is risk-based filtering: fast for everything
low-risk, still gated for anything genuinely dangerous.

How it works now:
- Anything already in `executor.py`'s `ALLOWED_TOOLS` runs instantly, as
  before (unchanged).
- Everything else is checked against `DESTRUCTIVE_PATTERNS` (see the
  actual list below — kept in sync with `executor.py`, where it's also
  visible and easy to edit).
  - **No match** → runs free-form, no prompt at all, but is
    unconditionally logged to `action_log.jsonl` (one JSON line per
    action: timestamp, tool name, input, decision). This is not optional
    — since nothing pauses for a human to see it live anymore, the log is
    the only record.
  - **Match** → still stops and asks a human directly, exactly like
    before (`y` / `all` / `save` / `n`). `all` approves the rest of the
    *destructive* prompts for the current instruction only (benign
    actions never prompted in the first place, so this only ever applies
    to the destructive path now). `save` approves just this one and
    records it to `pending_permissions.json` for a human to review later
    and decide whether it should become a permanent exception — it is a
    record for review, not a silent bypass.
- **This human-approval step at the destructive tripwire is a
  placeholder, not a permanent design choice.** It's the exact point
  where Eliana's own judgment is eventually meant to replace the raw
  terminal prompt — but per "Permission / safety — defense in depth"
  above, that would still sit alongside `DESTRUCTIVE_PATTERNS`, not
  instead of it. Swapping that in is meant to be a one-branch change in
  `can_use_tool`, not a redesign.

Current `DESTRUCTIVE_PATTERNS` (case-insensitive substring match against
tool name + flattened input — deliberately simple, not a parser; the
canonical copy lives in `executor.py`, this is a mirror for visibility):
```python
DESTRUCTIVE_PATTERNS = [
    # File/data deletion
    "rm ", "del ", "remove-item", "rd ", "rmdir",
    # Process termination
    "stop-process", "taskkill", "kill ",
    # System-level / disk / registry changes
    "format ", "diskpart", "reg add", "reg delete", "bcdedit",
    # Shutdown/restart
    "shutdown", "restart-computer", "logoff",
    # Destructive git operations
    "push --force", "reset --hard", "git clean",
    # Permission/security/account changes
    "icacls", "takeown", "net user",
    # Installing new software (supply-chain risk — allow only what's
    # already explicitly allow-listed, e.g. python-docx; anything else
    # installing something new should ask)
    "pip install", "npm install", "winget install", "choco install",
    # Meta: changes to the permission/config system itself.
    ".claude/settings.json", "claude.md",
]
```
When in doubt, ADD to this list, don't remove from it.

## Conventions
- Launch apps/games via `start` in PowerShell rather than hardcoded .exe
  paths where possible — more resilient to install location changes.
- Create Office documents (Word, PowerPoint, Excel) via Python libraries
  (`python-docx`, `python-pptx`, `openpyxl`) — not COM automation. See
  Known Limitations.
- If an instruction is ambiguous (e.g. multiple installed games match),
  ask a clarifying question before acting. Do not guess.
- Confirm before any destructive file operation (delete, overwrite).
- Report back concisely: what action was taken, and whether it succeeded.
  Don't narrate reasoning steps unless something went wrong.

## Future Capability Extensions (not yet built — planning reference)

### Extensions of the existing executor pattern (low new-architecture cost)
- File organization/search, PowerPoint creation, Excel creation, volume
  control, and closing/killing named apps are all DONE — confirmed
  working commands are in Known App/Game Mappings above (2026-08-19).
- System settings control — brightness, Wi-Fi toggle, do-not-disturb
  still untried (volume worked cleanly; these weren't attempted yet).

### New integrations (MCP-based, like email)
- Email drafting/sending/monitoring (wrap the existing email scheduling
  agent, or adopt an existing Gmail MCP server) — NEXT PRIORITY
- Calendar (scheduling, availability checks — related prior art: the
  HBS Executive Education Agentic Scheduling Coordinator project)
- Reminders / persistent task tracking
- Smart home control (lights, thermostat) if applicable
- Music/media control (Spotify API — high demo value, canonical
  "JARVIS" capability)
- Web search / lookup on the user's behalf

### Higher-effort, later
- Cross-app workflows chaining multiple capabilities (e.g. "summarize this
  PDF and email it to X") — only worth building once individual
  capabilities are independently solid
- Proactive suggestions (Eliana noticing and mentioning something
  unprompted) — explicitly deferred until the reactive case is fully solid

Suggested build order after the current prototype: finish hardening
existing verified actions (Steam launch, browser URL, file open, Word
doc creation) → email → calendar → PowerPoint/Excel → music control →
everything else as needed.

## Hume Voice Integration

**Implemented, but not yet exercised end-to-end with a live microphone**
(see Known Limitations below — local dev needs a public HTTPS tunnel this
environment couldn't set up unilaterally). Hume never records or exposes
credential values in this file; see `.env` (gitignored) for the actual
variable names.

### What Hume owns vs. what Eliana-JARVIS owns
Hume EVI owns real-time audio transport, microphone streaming,
transcription, turn detection, and expressive speech synthesis. It does
**not** own `SOUL_PROTOCOL`, personality, memory, evaluators, task logic,
or the mode classifier — every user turn, typed or spoken, reaches the
exact same `executor.process_user_turn()` pipeline described in
"Cognitive Architecture" above. Hume is a voice transport in front of
Eliana, not a second Eliana.

### Architecture actually implemented
```text
microphone → Hume EVI (transcription, turn detection, prosody)
           → Hume calls our CLM endpoint: POST /chat/completions (SSE)
           → eliana_voice.py adapts the request: takes ONLY the latest
             user message (never Hume's full history — that would
             duplicate/reprocess turns Eliana's own memory already owns)
           → executor.process_user_turn() — the SAME local intent check /
             task lock / conversational-thinking-task dispatch typed input
             uses (async generator of text deltas)
           → deltas streamed straight back as OpenAI chat.completion.chunk
             SSE events — one per delta, no buffering — then one finish
             chunk and one [DONE]
           → Hume synthesizes speech incrementally in the wardrobe voice
           → audio_output frames back over the websocket
           → eliana_voice.run_voice_mode plays them: base64-decoded into
             `byte_stream` (a hume `Stream`), consumed by MicrophoneInterface
           → speaker (+ the full text prints in the terminal)
```

**AEC (2026-08-30).** The stock Hume mic path sends raw mic PCM to Hume
with no echo cancellation, so on speakers the mic re-captures Eliana's own
TTS and Hume transcribes it as user speech. `eliana_voice.run_voice_mode`
now routes the mic through `eliana_aec.AecMicrophoneInterface.start`
instead — WebRTC AEC3 (`aec-audio-processing` wheel) fed the `audio_output`
PCM as its reference, cleaning the mic BEFORE Hume transcribes it, with a
fallback to the raw path. See the "Acoustic Echo Cancellation" subsection
below and "Done and implemented — acoustic echo cancellation" under
"Current Work / Status".

`executor.py`'s `process_user_turn(text, session, state)` is the reusable
"one user turn → Eliana's spoken text" boundary both the typed CLI loop
and the Hume CLM adapter iterate. It is an **async generator**: it yields
text deltas as the model produces them (conversation), or a short instant
ack then the result (task/thinking). A single `asyncio.Lock` on
`ElianaState` serializes cognitive turns; `ElianaState.pending_post_turn`
carries the off-path evaluator task the next turn's barrier awaits.

### Browser voice path — the durable design (2026-09-03)

**There are TWO browser voice engines and they are mutually exclusive per page
load** (`ui/app.js` `voiceEngine`, resolved once by `initVoiceEngine()` from
`GET /api/voice/backend` + `ElianaHumeVoice.supported`):

| | `hume_evi_browser` (preferred) | `browser_webspeech` (fallback) |
|---|---|---|
| STT | **Hume EVI server** (mic PCM → `wss://api.hume.ai`) | browser `SpeechRecognition` |
| turn / VAD / endpointing | Hume | our transcript-stability timer (below) |
| who calls the CLM | **Hume's servers** call the *configured* public CLM URL (dashboard `HUME_CONFIG_ID`) → in-process `/hume/chat/completions` | `ui/app.js` `sendTurn()` → in-process `POST /api/chat` |
| TTS / output | **Hume** streams `audio_output` frames → `ui/hume-voice.js` gapless playback | browser `speechSynthesis` in `speakReply()` |
| file | `ui/hume-voice.js` | `ui/mic-session.js` + `ui/app.js` |

A Hume drop (`onError` / `onClose` code ≠ 1000) flips `voiceEngine` to
`browser_webspeech` and sets `humeFellBack` — from then on the fallback engine
handles turns. The flip is **visible** (pill `voice · browser (Hume dropped)`,
`#voice-note`), never masked behind working fallback speech.

**Transcript-stability endpointing (`ui/mic-session.js`, browser_webspeech path).**
Submission is driven by *transcript stability + ~1 s silence*, NEVER by
`SpeechRecognition.onend` / `isFinal`:
- every SR result updates `candidate = mergeText(buffer, interim)`; when the
  NORMALIZED candidate actually CHANGES, a `graceMs` (~1 s) silence timer is
  (re)armed. The SAME normalized candidate again → timer untouched (identical
  partial spam can't hold a turn open). A recognition restart / `onend` →
  timer untouched (an engine cycle is not new speech).
- timer fires with a non-empty candidate → finalize + `sendTurn(.,"voice")`
  **exactly once**. Interim is promoted to final even without an `isFinal`
  (`promoteInterim` on `onend`; `mergeText` de-dups a restart that re-hears
  words). `utteranceGenerationId` (`gen`) voids a stale timer;
  `submittedInActivation` absorbs trailing echo finals; a fresh
  `recognitionStarted` after a completed submit clears the guard.
- three separate state concepts — `micWanted` (user intent, ONLY an explicit
  user action changes it), `recognizing`, `ttsSpeaking`. `applyState` /
  WS / `onend` / TTS-end must NEVER flip `micWanted`.
- **restart backoff**: 4 "hollow" starts (end/error, no result, < 400 ms) in a
  row → 5 s cooldown; a hard `not-allowed` / `service-not-allowed` /
  `audio-capture` → 30 s cooldown; `snap().micStalled` + a `#voice-note`
  warning; an explicit `enableMic()` clears it; a real result resets it.

**Self-echo suppression — Eliana never hears herself.** On speakers the mic
re-hears her TTS/EVI output and it gets transcribed as USER speech.
- **`eliana_voice._strip_self_echo` (server, AUTHORITATIVE for Hume mode).**
  Hume's servers call the CLM directly with THEIR transcript, so a browser-only
  filter can't stop it. In `_extract_user_turn`, if the newest `user` message
  echoes the `assistant` message IMMEDIATELY before it (positional gap ≤ 2 —
  Hume resends full history each call, so a deliberate later repeat has turns in
  between and is KEPT), `chat_completions` suppresses the turn like a repeat
  bootstrap: empty SSE, no `TurnContext`, no observer, no cognition, no canonical
  commit. `[CLM SELF-ECHO] … -> ''` / `SELF-ECHO suppressed` in the log.
  `self_echo_from_texts(assistant, user)` is the core test: token-sequence
  overlap (`_echo_norm` drops apostrophes like STT does; `_tok_eq` tolerates
  1-char typos), NEVER byte-equality. Pure echo → `""` (suppress); echo + real
  continuation → only the novel remainder.
- **`ElianaVoiceText.stripSelfEcho` (browser, `ui/hume-voice.js`, shared with
  `ui/app.js`).** A SHORT-LIVED, TEMPORAL reference: `registerAssistantSpeech(text)`
  when her audio starts (Hume `assistant_message` / browser `speakReply`),
  `endAssistantSpeech()` when it ends. `stripSelfEcho` only matches while an
  entry is active — audio playing OR within `tailMs` (~1.6 s) after — so a
  deliberate repeat AFTER the window is real speech. Wired into the Hume
  `user_message` handler (keeps the "You: …" hint clean) and the
  `browser_webspeech` `sanitizeVoiceText` chain (keeps echo out of the buffer /
  `sendTurn` / `/api/chat`). `eliana_ui.run_chat_turn` runs the same
  `self_echo_from_texts` check vs. the last canonical assistant turn for the
  `/api/chat` fallback path.
- **The ordered pipeline** (`ElianaVoiceText.voiceClean`, both engines):
  `raw → stripBootstrap → stripProsody → stripSelfEcho → novel user speech`.
  `""` at any stage ⇒ drop it entirely. `eliana_voice._extract_user_turn`
  mirrors the same order server-side.
- Genuine BARGE-IN (materially different words) has `leadLen == 0` → passed
  through; Hume's own `user_interruption` handling is untouched.

**Output ownership — exactly one provider speaks a turn.**
`voiceOutputMode()` (`ui/app.js`) = `"hume"` (a live Hume EVI session is
running — it speaks via `audio_output`) | `"browser_tts"` (`ttsWanted`, no live
Hume) | `"off"`. `speakReply()` **no-ops unless the owner is `"browser_tts"`** —
browser `speechSynthesis` can never double-speak a turn Hume owns. `startHume()`
calls `micSession.disableMic()`. `ui/hume-voice.js` tags each `audio_output`
chunk with `_outputGen` (bumped on every new `user_message` / `user_interruption`)
and drops stale-gen chunks (re-checked after the async decode) — a late chunk
can't play over or after a newer turn; no delayed duplicate rendition.

**Known open (needs the user's hardware + a public tunnel):** the whole browser
Hume path has NEVER been run end-to-end. Section 11 physical acceptance
(speakers + mic), the "5 consecutive Hume-spoken turns through Hume itself"
proof, real barge-in over speakers, and the acoustic self-echo loop all need a
live run. Most likely cause of "Hume connects (STT works) but never speaks": the
dashboard config `HUME_CONFIG_ID`'s Custom-LM URL pointing at a stale/absent
public tunnel to `/hume/chat/completions` (operator step — see "One-time Hume
dashboard setup" + "Environment variables" below).

### Launching voice mode
```text
python executor.py               # typed CLI, no Hume
python executor.py --voice       # CLI Hume: local CLM server + EVI microphone client (eliana_voice.py)
python executor.py --clm-server  # local CLM endpoint ALONE, no Hume connection, no HUME_CONFIG_ID
python executor.py --ui          # V-Model web interface on :8770
```

**Browser Hume voice (the primary voice path now).** `--ui` serves the SPA
which includes a real hand-rolled Hume EVI websocket client
(`ui/hume-voice.js` — mic → AudioWorklet linear16 → EVI → our CLM → Terra →
Hume TTS). Set `ELIANA_UI_HUME_CLM_PORT` to also mount a companion CLM server
at that port (root path `/chat/completions`) on the **same** Session +
ElianaState, so Hume's config CLM URL (a public tunnel → that port) reaches
the one shared engine:

```powershell
cd C:\AIProjects\Eliana-JARVIS
$env:ELIANA_UI_HUME_CLM_PORT="8765"; python executor.py --ui   # UI at http://127.0.0.1:8770
```
```powershell
Remove-Item Env:ELIANA_UI_HUME_CLM_PORT    # clear the companion-port override
```

The in-process CLM is always mounted at `/hume/chat/completions` regardless.
`--clm-server` reuses the same `build_clm_app()` / `eliana_voice.
start_clm_server()` code as `--voice` — not a second implementation. Voice
diagnostics: `?vdebug` in the UI URL (browser console) + `HUME_CLM_DEBUG=1`
(default) on stdout — see "Profanity / explicit-language preservation".

### Environment variables (names only — see `.env`)
- `HUME_API_KEY` — required for any Hume call (already configured)
- `HUME_SECRET_KEY` — present, not currently used by the SDK calls made here
- `HUME_CONFIG_ID` — **required for voice mode**, one-time setup, see below
- `HUME_CLM_SHARED_SECRET` — optional; if set, the local CLM endpoint requires
  `Authorization: Bearer <value>` on every request (Hume supports this via
  its own `language_model_api_key` session setting — sent automatically at
  connect time in `eliana_voice.run_voice_mode()`, not pasted into the
  Hume dashboard)
- `HUME_CLM_HOST` / `HUME_CLM_PORT` — optional, default `127.0.0.1:8765`
- `ELIANA_UI_HUME_CLM_PORT` — optional; when set, `--ui` also mounts a companion
  CLM server at that port (root `/chat/completions`) on the shared Session for
  the browser Hume path. Clear with `Remove-Item Env:ELIANA_UI_HUME_CLM_PORT`.
- `HUME_CLM_DEBUG` — default `1`; stdout `[CLM SHAPE]` / `[CLM TRANSCRIPT]` /
  `[CLM SELF-ECHO]` diagnostics for the incoming Hume payload + extracted
  transcript + self-echo suppression.

**Config audit (2026-09-03):** `HUME_API_KEY` (48 ch), `HUME_SECRET_KEY` (64 ch),
`HUME_CONFIG_ID` (`d0d3220b…3472fe5e`, valid 36-ch UUID) are all set and clean —
`python-dotenv` strips the stray space in `HUME_API_KEY =` and the CRLF line
endings, so `os.getenv()` returns clean values. `HUME_CLM_SHARED_SECRET` is
present-but-empty (fine — no CLM auth). **There is NO tunnel / public-URL env
var** — the public CLM URL that Hume's servers call lives ONLY inside the Hume
dashboard config selected by `HUME_CONFIG_ID`, and cannot be inspected or
validated from code. If the browser Hume path connects (STT works) but Eliana's
audio never comes back, that config's Custom-LM URL is the first suspect (stale
tunnel). The token endpoint `POST /api/voice/hume/token` (needs `HUME_API_KEY`
+ `HUME_SECRET_KEY`) mints the OAuth2 access token the browser client needs and
is verified working offline.

### Local CLM endpoint
```text
http://127.0.0.1:8765/chat/completions
```
Hume's servers must reach this over a **public HTTPS** URL — a local
address alone is not enough. For local development this means running a
tunnel (e.g. ngrok, cloudflared) pointed at port 8765 and using the
tunnel's HTTPS URL as the CLM endpoint in the Hume config below. No
tunnel tool is installed in this environment yet, and none was installed
unilaterally — spinning up a public tunnel is a real outward-facing
action, left for you to do (or ask for explicitly) rather than something
done without asking.

### One-time Hume dashboard setup (manual — cannot be scripted safely
### without knowing your tunnel URL in advance)
Creating your first EVI config has a bootstrap problem: the dashboard
wants a live, reachable CLM URL, but `--voice` itself won't start the CLM
server without `HUME_CONFIG_ID` already set — which doesn't exist yet.
`--clm-server` breaks that deadlock by bringing up just the CLM endpoint,
with no config required:

1. `python executor.py --clm-server` — keeps `http://127.0.0.1:8765/chat/completions`
   alive with no Hume connection at all. Leave this running.
2. In a second terminal, start a tunnel to `localhost:8765` (ngrok,
   cloudflared, or similar) and copy its `https://...` URL.
3. In the Hume dashboard, create a new EVI configuration (EVI version 3):
   - Language Model step → "Custom Language Model" → enter
     `https://<your-tunnel-url>/chat/completions`
   - Voice step → default to the Voice Library (`HUME_AI` provider) voice
     `d6fd5cc2-53e6-4e80-ba83-93972682386a` ("eliana") — see wardrobe note
     below on provider.
   - **Interruption step → set `min_interruption_ms` fairly high (~1200–1500
     ms).** This is config-level only (not settable from our code). It buys
     the turn-taking layer time: brief overlaps don't trigger Hume's own
     yield at all, and a deliberate "Eliana stop" (~800 ms+) still gets
     through. Too low = every backchannel aborts the CLM request; the
     ceiling is 2000 ms.
4. Copy the resulting config ID into `.env` as `HUME_CONFIG_ID`.
5. Stop `--clm-server` (Ctrl+C) and switch to `python executor.py --voice`
   for real sessions — that's the one that actually connects to Hume and
   opens the microphone.
6. Because the tunnel URL changes every time you restart the tunnel (on
   the free tier), you'll need to update the config's CLM URL each dev
   session — via the dashboard, or `client.empathic_voice.configs.create_config_version(...)`
   with the new URL. This project deliberately does not recreate the
   config automatically on every run.

### Voice wardrobe
```python
VOICE_PROFILES = {
    "eliana": "d6fd5cc2-53e6-4e80-ba83-93972682386a",
    "shekinah": "f898a92e-685f-43fa-985b-a46920f0650b",
    "prairie": "aeaaf1f8-fe31-49ae-893d-c744e5207bc2",
    "vogue": "5bbc32c1-a1f6-44e8-bedb-9870f23619e2",
    "zeitgeist": "ebba4902-69de-4e01-9846-d8feba5a1a3f",
    "chokhmah": "a7ecc00a-6fc0-4546-8126-e12cfd8de3bf",
    "hawwa": "71de875d-bc14-4ed5-87da-8584ba4ea247",
    "noir": "faf64860-5d8c-44b2-9fc3-88717d307ce8",
    "kiwi": "35fc083c-a935-40cb-8cfe-805e76009041",
    "asiyah": "5bb7de05-c8fe-426a-8fcc-ba4fc4ce9f9c",
}
```
Default: `eliana`. **Confirmed live via Hume's TTS API:** these resolve
under the `HUME_AI` (Voice Library) provider, not `CUSTOM_VOICE` — matters
if you ever configure a default voice by hand in the dashboard. Voices are
vocal facets of one Eliana, not separate personas/memories/`SOUL_PROTOCOL`s.
Switching (`await eliana_voice.set_voice(name)`) sends a Hume
`session_settings` message with the new `voice_id` over the already-open
socket — per Hume's own documentation this does not affect chat context
or conversation history, and it never touches Eliana's memory/task/
evaluator/executor state.

### `/voice` command
```text
/voice              show current voice + full wardrobe
/voice <name>       switch (case-insensitive; invalid names fail cleanly
                    and re-show the wardrobe, never silently fall back)
```
Intercepted before intent detection in both the typed CLI (`executor.py`
`main()`) and the CLM adapter (`eliana_voice.build_clm_app`) — zero
cognition calls, and the command text never enters Eliana's
conversational memory.

### Hume prosody/emotional context
Hume attaches vocal-expression (prosody) scores to each user message sent
to the CLM endpoint. `eliana_voice._extract_user_turn()` pulls out the
scores (and parses any trailing `{...}` affect annotation), logs them
(`[VOICE] prosody(evidence): {...}`), and puts them on `TurnContext.prosody`.
**As of the canonical-history refactor prosody IS wired into generation** —
`eliana_context.build_context` carries it into the **conversational**
generation prompt via `_format_prosody`, as clearly-labelled *weak secondary
evidence* ("evidence, not ground truth; a score near 0.15–0.20 is a faint
hint"). It is NOT persisted, NOT in canonical history, NOT seen by the
evaluator, and NOT fed to Thinking or Task generation. See "Emotional State
Architecture § Prosody" and "Prosody vs transcript (§5)". (The earlier
"not yet wired into generation" note here was stale.)

### Profanity / explicit-language preservation (spoken transcripts)

**Requirement:** a spoken swear word ("fuck", "shit", "bullshit", …) carries
real semantic / social / affective signal and must reach canonical history and
generation **verbatim** — never censored, substituted, omitted, or
reconstructed downstream. No profanity dictionary, no guessing, no local
"fix-up" of missing words.

**Status (traced 2026-09-02):** our code preserves profanity verbatim at every
stage — `eliana_voice._message_text` (verbatim), `_split_transcript_and_prosody`
(strips only a trailing `{prosody}` block), `eliana_history.commit_user`
(verbatim), the generation prompt (verbatim), `ui/hume-voice.js` `stripBootstrap`
(removes only greeting-control strings), UI `createTextNode` (verbatim).
Verified by unit assertion. The live EVI **config** (fetched via the API) and
`session_settings` expose **no** transcription / ASR / profanity / explicit-
language control (config keys: `voice`, `language_model`, `ellm_model`,
`event_messages`, `timeouts`, `interruption`, `nudges`, `turn_detection`,
`tools`, `builtin_tools`, `webhooks` — nothing else). **So if a spoken swear is
missing, it was dropped in Hume EVI's ASR, upstream of the `user_message`
event, and Hume provides no documented or config-accessible way to disable
that.** Confirming which stage loses it requires ONE live mic session with the
diagnostics on.

**Diagnostics** (`?vdebug` in the UI URL, or `localStorage.eliana_vdebug="1"`;
`HUME_CLM_DEBUG=1` is on by default): browser console `[VDEBUG]` logs the raw
Hume `user_message` partial + final events (stages 1–2) and the canonical
render (stage 6); stdout `[CLM TRANSCRIPT] hume_raw=... -> extracted=...` (stage
3→5) and `[HISTORY] committed user turn ...` (stage 4). If `hume_raw` already
lacks the word, it is a Hume ASR issue; if `hume_raw` has it and a later stage
does not, that is our bug.

### Acoustic Echo Cancellation (`eliana_aec.py`)

> **Scope:** `eliana_aec.py` is the **CLI `--voice` path** self-echo fix (audio
> domain, WebRTC AEC3 between the SDK mic and Hume). The **browser voice path**
> (`--ui`) has a SEPARATE, text-domain self-echo guard — Hume's own server-side
> STT does the transcription there and there is no local mic stream to filter, so
> `eliana_voice._strip_self_echo` (CLM, authoritative) + `ElianaVoiceText.
> stripSelfEcho` (browser, temporal) drop the echoed *transcript* instead. See
> "Browser voice path — the durable design (2026-09-03)" above. The two are
> independent; neither replaces the other.

On speakers (not headphones) the mic re-captures Eliana's TTS and Hume
reads it as user speech (false interruptions). `run_voice_mode` routes the
mic through `eliana_aec.AecMicrophoneInterface.start` — a drop-in for
`hume.MicrophoneInterface.start` that runs **WebRTC AEC3** between mic and
Hume, fed the `audio_output` PCM (off `byte_stream`) as the far-end
reference. One full-duplex `sounddevice.RawStream` (48 kHz, 10 ms frames)
gives capture+render for the same slot in one callback, so alignment needs
only a fixed device-latency hint. Cleaned mic → `socket._send`. If the
`aec-audio-processing` wheel / a device / the APM is unavailable it logs
and falls back to the stock raw-mic path; `ELIANA_AEC=0` forces that.

Transcript matching is NOT used for echo — it's an audio-domain fix before
transcription. A SECONDARY acoustic-only guard
(`eliana_aec.echo_likelihood()`, consulted by
`executor.note_hume_interruption`) drops a `user_interruption` only when
the post-AEC mic is essentially silent while the reference was playing
(residual echo during AEC convergence); it never suppresses genuine speech
and never reads the transcript.

Tuning knobs (env; tune on the live speaker+mic run):
`ELIANA_AEC` (default 1), `ELIANA_AEC_SR` (48000 | 32000 | 16000),
`ELIANA_AEC_EXTRA_DELAY_MS` (added to the measured device round-trip when
seeding the AEC delay estimator; default 20), `ELIANA_AEC_NS_LEVEL` (0-3,
default 1), `ELIANA_AEC_ECHO_DROP` (secondary-guard threshold, default
0.85). New deps: `aec-audio-processing`, `numpy`.

### Known Limitations
- Full EVI + microphone + real speech was not exercised end-to-end in
  this environment: no tunnel tool is installed, and provisioning a
  public tunnel is an outward-facing action that wasn't taken without
  asking first. Everything up to and including a real, live Hume API
  call and real audio synthesis via Hume's TTS API (confirmed against the
  actual `eliana` voice ID) was verified; the CLM adapter itself was
  verified locally end-to-end (synthetic Hume-shaped request → real
  executor response → valid SSE) without needing a live tunnel.
- Prosody/emotion metadata is extracted and logged, not yet used in
  generation (see above).
- `eliana_thinking.py` still doesn't use the shared `SOUL_PROTOCOL` (a
  pre-existing asymmetry, unrelated to voice — see "Cognitive
  Architecture" above).
- **Turn-taking self-echo (2026-08-30):** the laptop mic re-captures
  Eliana's own TTS from the speakers and Hume transcribes it as user speech
  → false interruptions. **Addressed** by `eliana_aec.py` (WebRTC AEC3
  between mic and Hume) — see "Acoustic Echo Cancellation" above and "Done
  and implemented" in "Current Work / Status". Verified offline/mocked;
  **the real acoustic loop still needs a live speaker+mic + Hume run** (AEC
  effectiveness, `ELIANA_AEC_EXTRA_DELAY_MS` tuning, double-talk /
  barge-in quality, mic-vs-speaker clock drift). Headphones remain the safe
  option until that run confirms it.
- **Turn-taking / interruption policy (2026-08-30):** implemented and
  covered by `test_turn_taking.py` (mocked provider, real CLM server), but
  **not yet exercised against live Hume audio.** Open questions for the next
  live run: (a) does EVI send exactly one fresh CLM request per barge-in,
  with the interrupting transcript, the way the docs imply? (b) does it
  abort the in-flight CLM SSE as `CancelledError` or `GeneratorExit`? (c)
  does `user_interruption` always arrive *before* the SSE drop? The code
  handles both orderings, but the timing wants confirming. (d) We can't stop
  Hume's TTS ourselves — a "Eliana stop" spoken *under* `min_interruption_ms`
  would be heard by us (next turn's transcript) only after Hume finishes the
  sentence; in practice a deliberate "Eliana stop" is long enough to trip
  Hume's own interrupt first. (e) A bare network drop with no
  `user_interruption` briefly looks like a barge-in (`status=="interrupted"`)
  — the next real turn could get a pushback+resume instead of an answer;
  the original still commits so nothing is lost, and "Eliana stop" clears
  it. `min_interruption_ms` tuning (config-level) is covered in the one-time
  setup section above.

### Next improvements (not yet built)
- A persistent/reserved tunnel subdomain (or real hosting) so the CLM URL
  stops changing between dev sessions.
- Deepen prosody use: it is now wired coarsely into *conversational*
  generation as weak evidence; still not threaded into Thinking/Task, not
  persisted, and the `{...}`-annotation parse is deliberately crude.
- Exercise Tests 5-8 from the original implementation pass (voice
  synthesis via full EVI, live voice switching mid-session, real
  microphone input, and a spoken task-lock follow-up) once a tunnel + EVI
  config exist.

## Voice Latency

`eliana_trace.py` instruments the whole voice-turn path with
`time.monotonic()` timestamps under one shared turn ID; it prints an
ASCII per-turn summary and appends a full event list to
`voice_latency_log.jsonl` (gitignored). Every call site is a guarded
no-op when `ELIANA_TRACE=0` or when no turn is active. Fields it reports:
`pre_generation_total`, `ack_at`, `classifier_llm_calls`,
`generative_llm_calls_before_first_token`, `evaluator_status`
(`deferred_not_started` / `running_offpath` / `completed_offpath`),
per-chunk stream timing.

### Baseline (2026-08-28, before the refactor) — CONVERSATIONAL, gpt-4o

```
                                          short ans    long ans
classifier LLM call (max_tokens=10)          2922 ms     2969 ms
memory (2 SEQUENTIAL embedding calls)          797 ms      843 ms
internal-state / reflection LLM call          1937 ms     2610 ms
final generation LLM (NON-STREAMED)           1016 ms     4859 ms
evaluator LLM (BLOCKING — before response)    3719 ms     3938 ms
─────────────────────────────────────────────────────────────────
request_received -> first SSE token         10391 ms    15219 ms
```

Only ~1 s of that was the actual answer.

### After the full refactor (2026-08-28) — measured, synthetic harness

Structural wins (deterministic, verified every run):

| | original | now |
|---|---|---|
| classifier LLM calls / normal turn | 1 | **0** |
| generative LLM calls before first token | 2 (internal-state + generation) | **1** (folded) |
| generation | buffered, 1 SSE chunk | **streamed, 40-200+ chunks** |
| evaluator vs. spoken response | blocks it (~3.8 s) | **off-path** (`deferred_not_started` at `[DONE]`) |
| TASK/THINKING first sound | after full pipeline | **ack at 0 ms**, no model call |
| embeddings before first token | 2 | 1 (dedup) |

Wall-clock (OpenAI API slow & variable during testing — embedding
0.2-5 s, gpt-4o TTFT 0.7-3.5 s; ranges, five prompts):

```
                          original        after voice-latency     now (internal-state folded)
pre-generation total      ~5.6 s          ~2.5-4.5 s              ~0.3-1.1 s warm  (embedding only)
final-LLM TTFT            1-4.9 s buffered ~1-2.5 s streamed      ~0.7-3.6 s streamed
request -> first SSE      10.4-15.2 s     ~3.8-5.5 s warm         ~1.0-3.9 s warm / ~5-8 s cold first turn
evaluator                 3.7-3.9 s ON    3.4-6.7 s OFF-path      2.0-3.9 s OFF-path (0 on critical path)
```

Best warm turn measured: **"tell me a joke about airports" → 1047 ms to
first SSE token** (0 classifier calls, 1 generative call, 58 streamed
chunks). Personality regression spot-checked across irritation /
affection / vulnerability / humor / disagreement / identity prompts —
Eliana's voice intact (humor drops for the heavy one, mild pushback on
the rude one, honest on the identity one; not a generic assistant).

### What's still on the critical path (report measurements before more)

1. **Provider client construction per call** — `OpenAI(...)` /
   `Anthropic(...)` built fresh in every `call_model` / `stream_model` /
   `embed_text`. Cache them.
2. **No timeout on any LLM call** — SDK default is 600 s. A hung upstream
   call blocks a turn (and, via the barrier, the next one) — a real 502
   hazard. Add a ~60 s per-call timeout.
3. **Cold first turn** — first embedding in a process eats connection
   setup (~1-4 s). One-time per session; a startup warm-up ping hides it.
4. Model-tier decisions (fast model for the one generation call) —
   deferred until the above are done and re-measured.

### TASK-route voice turns
The ack lands at 0 ms. The result then waits on task cognition (~3-5 s)
+ the Claude Agent SDK `session.send()` (`executor_send` span,
multi-second). The ack covers the gap; don't benchmark task-by-voice
against conversational.

## Hume CLM 502 (intermittent, `[VOICE] error (E0724) ... Status code: 502`)

Observed live: successful streamed turns, then two 502s in a row from
Hume's call to the ngrok URL, then it recovers. **Not reproduced as an
actual 502 locally** (needs Hume's real CLM timeout + ngrok), but the
mechanism was reproduced and instrumented.

### Status: two suspects reduced, not confirmed fixed (needs live data)

**Suspect A — evaluator-barrier queueing (mitigated 2026-08-28).** The
`_drain_pending_post_turn` barrier that serialised the next turn behind
the previous turn's off-path evaluator is **removed**. `repro_502.py`
previously showed 5 rapid requests taking up to 37 s to first byte behind
that barrier; that specific queueing is gone. A turn no longer waits on
any evaluator.

**Suspect B — mid-stream cancellation → ASGI incomplete response
(addressed 2026-08-28).** The live log showed `SSE generator closing —
CANCELLED` followed by `ERROR: ASGI callable returned without completing
response`. Now: supersession is a cooperative flag (no `task.cancel()`),
so overlapping partial/revised turns don't cancel mid-stream at all; a
genuine client disconnect is caught, `turn_lock` released, trace closed
cleanly. Local repro of a mid-stream disconnect: **no ASGI error**,
`GET /health` stays 200, next request works. Whether this was *the* cause
of the historical 502 can only be confirmed on the live ngrok path.

Residual: `turn_lock` is still held across the SSE stream, so a
genuinely-concurrent (non-superseding) request pair still serialises;
and there is still no per-LLM-call timeout.

### Instrumentation added (all diagnostic, no cognition/config change)
- `[CLM <rid>] ...` stdout log for every `POST /chat/completions`:
  accepted (+ `turn_lock_held`, `off_path_running`, `active_clm_requests`),
  body parsed, SSE generator opened, first SSE content event, `[DONE]`
  emitted, generator close reason (`returned` / `CANCELLED` /
  `GENERATOR_EXIT` / `EXCEPTION` + traceback), request completed
  (+ elapsed, lock state).
- `GET /health` — curl the ngrok URL during a 502 to confirm the local
  server + event loop are alive; returns `turn_lock_held`,
  `off_path_running`, request counters.
- `executor._spawn_bg()` wraps every background task with a done-callback
  that prints exceptions loudly (no silent swallow).
- `event_stream()` classifies its close reason (`returned` / `CANCELLED` /
  `GENERATOR_EXIT` / `EXCEPTION` + traceback) and logs `turn_lock_held`;
  on a non-`GeneratorExit` close it `agen.aclose()`s the inner pipeline so
  `turn_lock` releases deterministically.
- Superseded-at-arrival requests get a valid empty SSE completion
  (`_empty_stream`) — uvicorn never sees an incomplete response.
- `eliana_trace` `evaluator_status` replaces the misleading
  `evaluator off-path: False` snapshot.

### To pin it down on the next live voice test
1. `python executor.py --voice`, keep the terminal.
2. Natural back-and-forth, ~6-10 turns, some quick follow-ups (to force
   Hume partial/revised utterances and overlapping requests).
3. When `[VOICE] error (E0724) ... 502` appears, from another shell:
   `curl https://<tunnel>/health` and `curl http://127.0.0.1:8765/health`.
4. Capture the full terminal. For the failing turn the `[CLM rNNN]` lines
   show exactly how far it got: reached the handler? parsed the body?
   `SUPERSEDED at arrival`? SSE generator opened? first SSE content event
   (at what elapsed)? `[DONE]`? or `request completed outcome=cancelled`
   (Hume gave up) / `outcome=exception` (+ traceback)?
5. Report per the checklist in the prompt: did the request reach
   localhost, did the app accept it, did body parsing finish, did
   `process_user_turn` start, did the SSE generator open, was any SSE
   emitted, was it cancelled, did Python throw, did `:8765` stay alive,
   was an off-path evaluator active, was ngrok unable to reach the server
   or did the app fail after receiving it.

## Roadmap
1. ✅ **Done:** Minimal text-in → action-out prototype
2. **Next:** Wrap this as a callable function (`claude -p "<instruction>"`)
   so it can be invoked programmatically instead of typed interactively
3. ✅ **Done:** Eliana cognitive layer — persistent identity (`SOUL_PROTOCOL`),
   universal long-term memory, continuity across turns. Routing is now
   conversational-by-default with local escalation (was an LLM classifier).
4. **Implemented, not yet fully exercised:** Hume EVI voice layer sits in
   front of Eliana via a Custom Language Model adapter — see "Hume Voice
   Integration" for what's verified vs. what still needs a live
   microphone + tunnel test.
5. ✅ **Done (2026-08-28):** voice-latency refactor + single-call cognition
   — no classifier on the normal path, end-to-end token streaming,
   evaluator/persistence off-path, instant ack for escalated turns,
   affective/reflective cognition folded into the ONE generation call
   (internal-state LLM call removed). Best warm turn ~1 s to first SSE;
   model tiers untouched. Remaining items (client caching, LLM-call
   timeouts, cold start, and the Hume CLM 502) in "Voice Latency",
   "Hume CLM 502", and "Current Work / Status".
6. ✅ **Done (2026-08-30):** turn-taking / explicit-user-override
   interruption policy — `allow_user_interrupt=True`, three-way
   barge-in classification (REVISION / ORDINARY_OVERLAP resume /
   FORCE_INTERRUPT "Eliana stop"), detachable pump. Verified in tests.
7. ✅ **Done (2026-08-30), pending live test:** acoustic echo cancellation
   — `eliana_aec.py` runs WebRTC AEC3 between the mic and Hume, fed the
   `audio_output` reference, so Eliana's speaker echo is removed before
   Hume transcribes it. Genuine barge-in / "Eliana stop" preserved;
   secondary acoustic-only self-echo guard; raw-mic fallback. Verified
   offline; needs a live speaker+mic + Hume run.
8. ✅ **Done (2026-09-01):** structured affect / emotion / adaptive-sensitivity
   layer — `eliana_affect.py`. Two separate canonical 17D states (USER + ELIANA),
   traditional-emotion projections, six now-adaptive sensitivities; all inferred
   + updated inside the existing off-path evaluator (no extra LLM call, no
   barrier), turn_version-guarded, persisted to `affect_state.json` +
   `affect_history.jsonl`, rendered compactly into the one generation prompt.
   Verified (`test_affect.py` + real smoke).
9. ✅ **Done (2026-09-01 → 2026-09-02):** **V-Model web interface** —
   `eliana_ui.py` + `ui/`. `python executor.py --ui` → :8770. Read-only view
   over the ONE production engine: avatar driven by real affect, live state
   panels, WS + SSE, an inline STATE/CONTEXT/PROMPT/EVALUATOR/RUNTIME inspector
   over the recorder's exact captures. Text + browser-voice share one session.
   Refined across two visual passes; **2026-09-02 the avatar became the REAL
   flat portrait** (`ui/avatar/eliana_base.png` via `ImagePortraitRenderer` —
   whole-figure animation only). `test_ui.py` + live Chrome verification.
   **Remaining avatar work: facial rigging** — a layered / Live2D / glTF
   renderer against the SAME unchanged `pose` contract
   (`ui/avatar/manifest.json § future_rig_layers`).
9b. 🔄 **In progress (2026-09-02):** **avatar animation phase** — small,
    reversible, frontend-only checkpoints improving the life/presence of the
    flat portrait. Track A (`ui/avatar.js` `AvatarController` + `ui/styles.css`,
    whole-figure motion) on branch `avatar-animation`, tag `avatar-baseline-v0`
    for rollback, `avatar-cpN` per stage. A1 (layered breathing + non-repeating
    idle + postural settle) done. Track B (real facial rig) deferred, starts
    with an art/rig-format decision. See "Avatar Animation Phase".
10. **Later:** MCP integrations for email, calendar, and other external
    services, orchestrated the same way — Eliana decides, Claude Code (or
    the relevant MCP-backed tool) executes; then (Track B) avatar facial rigging.

## First-Boot Onboarding (planned, Eliana layer)
On first launch (no user mappings exist yet beyond framework defaults),
Eliana should:
1. State her capabilities plainly — what works out of the box
   (launching apps, opening URLs, opening/creating documents) vs. what
   needs per-user setup (specific games, less common apps).
2. Ask a few SCOPED questions, not an open-ended "tell me everything"
   (e.g. "what games do you want me to be able to launch?", "what's
   your default browser?") and write answers into the mapping table
   as they come in.
3. After onboarding, fall back to reactive mapping: if she hits
   something genuinely unmapped later, she asks in the moment
   ("I don't know this yet — what command should I use?") rather
   than interrupting proactively.
This should follow the same "conscious yes" pattern as permissions —
Eliana records what the user tells her, she doesn't self-expand
mappings or infer them silently.

## Session Hygiene
This project is used interactively for now. If a session gets long
(~10+ turns) and starts feeling sluggish or context-heavy, just start a
fresh session rather than continuing — this file plus any committed
mappings above ensure nothing durable is lost by doing so.

## Session Handoff — state as of 2026-09-02

**The whole project IS committed now.** Commit `1af1023` ("Sharpen Eliana
personhood and voice transcription") is a squash of everything built across
prior sessions — the full cognitive layer + voice + AEC + canonical-history /
context / personalization refactor + `eliana_lab` harness + the 2026-09-01
structured affect layer + the V-Model web interface + the real avatar portrait
+ all `test_*.py` + `.claude/settings.json` + `.gitignore` + `CLAUDE.md` +
`requirements.txt` + the entire `ui/` tree (incl. `ui/avatar/eliana_base.png`).
`88f6c91` / `3f73731` are near-empty bootstrap commits. Branch `main`, up to
date with `origin/main`.

**Avatar animation phase (2026-09-02, later):** branch **`avatar-animation`**
off `main`; permanent rollback tag **`avatar-baseline-v0`** at the pre-animation
`main` HEAD (which also carries this doc update). Track-A checkpoints tagged
`avatar-cp1`, `avatar-cp2`, … on that branch. `main` stays pristine until a
deliberate merge. See "Avatar Animation Phase". The earlier stray `[p]` typo in
the `test_ui.py` handoff note was fixed in the same doc pass.

- `ui/` — the V-Model SPA:
  - `index.html`, `styles.css`, `app.js` — inline (non-modal) inspector, serif
    typography, floating chat card, segmented controls, voice-bug fixes, the
    honest `voice · browser` pill.
  - `avatar.js` — `AvatarController` + `AvatarViewport` + 3 renderers
    (`ImagePortraitRenderer` default, `LayeredSvgRenderer` `?renderer=svg`,
    `CanvasNoirRenderer` `?renderer=canvas`) + a portrait→svg→canvas fallback
    chain. **Under active Track-A animation work on `avatar-animation`.**
  - `avatar/eliana_base.png` — **the real Eliana artwork** (1056×1489 flat
    portrait, ~1.5 MB). Read-only forever.
  - `avatar/manifest.json` — declares the flat base + `future_rig_layers` spec.
- `design_reference/`, `eliana_lab/`, `eliana_memory/`, `.env`, `__pycache__/`,
  `*.jsonl` logs — all git-ignored (see `.gitignore`).

`eliana_ui.py` endpoints (all read-only view; no cognition): `/`,
`/api/state`, `/api/turns`, `/api/turn/{id}/inspect`, `/api/chat` (SSE),
`/api/voice/{partial,state,backend}`, `/api/voice/hume/token`, `WS /ws`,
`/ui/*` (mtime-stamped, `no-store`). Further commits are the user's call — do
not commit `main` or merge `avatar-animation` unless asked.

**Permission refactor: APPLIED.** `.claude/settings.local.json` (gitignored,
not in `git status`) now carries capability-level `allow` (in-repo `Edit`,
`.venv` python + env-prefixed forms + pip inspection, `jobs`/`tasklist`/
`Get-Process`/`Get-NetTCPConnection`, `WebSearch`, 3 `WebFetch` domains,
`Skill(claude-api|update-config)`, the test-harness launchers) and `ask`
(rm/rmdir/del/Remove-Item, git reset/clean/checkout/restore/push,
kill/taskkill/Stop-Process, pip/npm/winget install, shutdown/Restart-Computer/
reg/Set-ItemProperty/icacls/takeown). **No `deny` array** — the user
explicitly allowed credential access. See [[eliana-permission-proposal-pending]].

**One-time cleanup pending:** `test_conversation.py` ran once against the real
`eliana_memory/` before store isolation was added to it, creating
`relationship.jsonl` (4), `self_model.jsonl` (3), `pending_threads.jsonl` (5)
entries + ~10 rows in `memories.jsonl` / `user_model.jsonl` — all test data.
The three new files are 100% test-generated: `rm eliana_memory/{relationship,
self_model,pending_threads}.jsonl` is safe. `memories.jsonl` / `user_model.jsonl`
have mixed test rows (same as the long-standing `test_lifecycle.py` behaviour)
— left for the user to decide. All test files now isolate a temp memory dir.

### Repo layout now
- **Core (10):** `executor.py`, `eliana_conversational.py`,
  `eliana_thinking.py`, `eliana_task.py`, `eliana_memory.py`,
  `eliana_evaluator.py`, `eliana_voice.py`, `eliana_history.py`,
  `eliana_context.py`, `eliana_affect.py` (structured affect / emotion /
  adaptive-sensitivity layer, added 2026-09-01 — leaf above `eliana_memory`,
  no LLM call).
- **Non-core, deletable:** `eliana_trace.py` (diagnostics),
  `eliana_aec.py` (drop-in mic layer, `ELIANA_AEC=0` bypasses),
  `eliana_lab.py` + `_eliana_lab_recorder.py` (off-by-default provider-boundary
  inspection harness — see "Emotional State Architecture § Provider-boundary
  observability"; writes `eliana_lab/*.json`),
  `eliana_ui.py` + `ui/{index.html,styles.css,app.js,avatar.js}` +
  `ui/avatar/{eliana_base.png,manifest.json}` (the V-Model web interface —
  read-only view layer, `python executor.py --ui` → :8770; no cognition, no LLM
  call — see "V-Model Web Interface". `eliana_base.png` is the real Eliana
  portrait; `manifest.json` documents the flat base + the future rig spec).
- **Tests (all in repo root, run with `.venv/Scripts/python.exe <file>`).**
  Offline tests: set `ELIANA_HISTORY_PERSIST=0 ELIANA_CONTEXT_NO_MEMORY=1` (the
  test files that need it already do).
  - `test_canonical_history.py` — canonical ledger (chunks/revisions/fragments →
    one turn, superseded/bootstrap/ACK not persisted, interrupted = delivered
    only), shared context builder (all modes, budgets, no divergence),
    provenance + stability-aware updates, relationship/self/thread stores,
    non-fatal persistence. Offline, instant.
  - `test_thinking_escalation.py` — explicit THINKING routing + Conversation →
    Thinking handoff A–E (message NOT rewritten, canonical dialogue passed, one
    Thinking turn, no overlap pushback), turn-taking priority. Real CLM server,
    provider + Thinking pipeline mocked. ~1 min.
  - `test_evaluator_model.py` — evaluator = gpt-5.6-terra, `--model`-independent,
    off-path, centralized config. Offline, instant.
  - `test_consolidation.py` — `apply_consolidation` applies memories + user
    model + relationship + self-model + pending threads + narrative from one
    evaluator result, grounded in canonical turn ids, no extra LLM call.
    Offline, instant.
  - `test_aec.py` / `test_aec_trace_crash.py` — AEC DSP + `echo_likelihood` +
    the `TurnTrace.mark()` `label`-collision fix + trace-failure resilience.
    Offline, instant.
  - `test_clm_parse.py` — CLM transcript extraction / bootstrap regression.
    Offline, instant.
  - `test_turn_taking.py` — interruption-policy scenarios (revision / overlap /
    "Eliana stop"). Real uvicorn CLM server, provider mocked. ~1-2 min.
  - `test_deterministic.py` — bootstrap detection, `_is_revision`, prosody,
    escalation (incl. explicit-THINKING phrases). Offline, instant.
  - `test_affect.py` — structured affect layer (`eliana_affect`): the canonical
    17-dimension schema + USER/ELIANA separation, clamp, bounded Eliana signed
    deltas, decay-to-baseline, emotion persistence + anti-flicker smoothing,
    sensitivity adaptation (bounded, ≠ evaluator scores, drifts back to
    default), stale-write rejection of a late older evaluator, the generation
    prompt carrying the committed affect + adapted sensitivities, exactly ONE
    latency-critical generation call, an exploding/missing evaluator not
    blocking the reply, and the recorder `commit_from_evaluation` event.
    Offline (mocked provider + evaluator), instant.
  - `test_ui.py` — V-Model interface backend: `ElianaUIState` contract +
    serialization, no secrets, USER/ELIANA affect + emotions + sensitivities
    exposed, typed message uses the production `process_user_turn` path,
    response streams, canonical history grows exactly one pair per turn, text +
    browser-voice share ONE session/history, mode change reflected in
    cognition.mode + one canonical conversation, evaluator stays off-path,
    evaluator async completion updates the UI, exact provider request
    inspectable, historical turn keeps its own generation-time snapshot,
    frontend disconnect + evaluator failure don't break the backend, avatar
    renderer swap doesn't change the contract, WS live push. Real uvicorn on
    :8770 + httpx + websockets; generation + evaluator mocked, 2 real
    `haiku`/`terra` calls for the exact-prompt-capture checks (skipped without
    `ANTHROPIC_API_KEY`). ~2-4 min.
  - `test_lifecycle.py` — concurrency / supersession / fast path / SSE
    cancellation / evaluator-barrier / server health. **Real conversational API
    calls** (Steam launch + memory dir isolated; `ELIANA_EVALUATOR_MODEL=haiku`
    for fast off-path flush). Several minutes; run backgrounded.
  - `test_presets.py` — all 5 `--model` presets parity. **Real API calls to
    every provider** (memory dir isolated) — slow (grok ~40 s TTFT), needs
    `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `XAI_API_KEY`.
  - `test_conversation.py` — older conversational spot-checks (§21 A-F). Real API.
- `test_lifecycle/deterministic/presets/conversation.py` carry a
  `sys.path.insert(0, r"C:\AIProjects\Eliana-JARVIS")` line — harmless on
  this machine, edit if the repo ever moves.
- `test_turn_taking.py` / `test_lifecycle.py` bind a real uvicorn server on
  `:8765`. Back-to-back runs can hit `SystemExit: 3 / STARTUP_FAILURE`
  because the port is still in TCP `TIME_WAIT` — not a regression; wait
  ~30-90 s (or `Get-NetTCPConnection -LocalPort 8765` until clear) and
  re-run.

### Dependencies
`requirements.txt` was generated from the working `.venv` on 2026-08-31
(`pip freeze`, `pyaec` excluded — it was installed while probing SpeexDSP
as the AEC fallback and is unused; `pip uninstall pyaec` is safe but needs
the user's OK). New this session vs. the pre-AEC state:
`aec-audio-processing` (WebRTC AEC3 wheel) + `numpy` — both needed for the
AEC path; without them `run_voice_mode` falls back to the raw Hume mic.

### What's DONE (verified offline/mocked) and what needs a LIVE run
| Feature | Status |
|---|---|
| CLM transcript parse / bootstrap fix | done + `test_clm_parse.py`. Live: confirm `[CLM SHAPE]` matches the real Hume payload, then set `HUME_CLM_DEBUG=0` / remove `_log_payload_shape`. |
| Turn-taking (REVISION / OVERLAP-resume / FORCE_INTERRUPT) | done + `test_turn_taking.py`. Live: see "Turn-taking §Known Limitations" (does EVI send one CLM req per barge-in with the interrupting transcript; `user_interruption` ordering vs SSE drop). |
| Acoustic echo cancellation (`eliana_aec.py`) | done + `test_aec.py`. Live: the real acoustic loop, `ELIANA_AEC_EXTRA_DELAY_MS` tuning, double-talk / "Eliana stop" over speakers, mic-vs-speaker clock drift. Headphones are the safe fallback meanwhile. |
| Voice end-to-end (mic + tunnel + EVI) | **never run** — no tunnel tool installed; provisioning one is an outward-facing action left for the user. |
| V-Model web interface (`eliana_ui.py` + `ui/`) | done + `test_ui.py` + live Chrome verification (3 passes). `python executor.py --ui` → :8770. Avatar = the real flat portrait `ui/avatar/eliana_base.png` (`ImagePortraitRenderer`, whole-figure animation). Browser Web Speech mic (Chrome/Edge) is a documented stand-in for Hume audio; `/api/voice/backend` says so honestly. **Remaining: avatar facial rigging** — a layered / Live2D / glTF renderer against the unchanged `pose` contract (`ui/avatar/manifest.json § future_rig_layers`). |

### Open, not started
- **Live voice test** (top priority — see below).
- `eliana_lab/*.json` inspection: the project owner is meant to manually
  review the 3 recorded conversations before any prompt tuning. Nothing in
  them has been acted on.
- Roadmap item 2 (`claude -p` programmatic wrapper), MCP integrations
  (email first), `eliana_thinking.py` still not importing `SOUL_PROTOCOL`,
  provider-client caching + per-LLM-call timeout, the intermittent Hume CLM
  502 (instrumented, not root-caused — needs live ngrok data).
- The structured 17D affect layer (`eliana_affect.py`), the V-Model web
  interface (`eliana_ui.py` + `ui/`, two visual passes), and the real avatar
  portrait (`ui/avatar/eliana_base.png`, 2026-09-02) are **built and verified**.
  Still open on the avatar: **facial rigging** — replace the one flat image with
  independently-controllable layers (or a Live2D / glTF rig). It is purely a new
  frontend renderer against the SAME `AvatarController` → numeric `pose`; no
  backend / `avatar_state` change. `ui/avatar/manifest.json § future_rig_layers`
  carries the exact layer-id list + the 4 delivery-format options + art
  requirements. `ImagePortraitRenderer` already routes the flat asset; the
  procedural `LayeredSvgRenderer` (`?renderer=svg`) shows the 12-layer rig
  shape a real layered SVG would slot straight into.
- Still open on affect: threading structured affect into Thinking / Task
  generation (deliberately conversation-only); tuning decay rates / bounds
  against real long sessions; the ~4-5-turn off-path evaluator lag means adapted
  affect/sensitivities mostly land on later turns / the next session (same lag
  as `next_turn_feedback`).
- The UI's browser Web Speech mic (`SpeechRecognition` + `speechSynthesis`) is a
  documented stand-in for the Hume audio path — not wired to Hume EVI. A real
  browser↔Hume integration needs the EVI websocket client + mic PCM streaming;
  `POST /api/voice/hume/token` already mints the token such a client would need.
- One-time memory cleanup still pending (test data from a pre-isolation
  `test_conversation.py` run): `rm eliana_memory/{relationship,self_model,
  pending_threads}.jsonl` is safe (100% test-generated); `memories.jsonl` /
  `user_model.jsonl` have mixed test rows — user's call.

### To run a live voice test (the top priority)
1. `python executor.py --clm-server`, point a tunnel (ngrok/cloudflared —
   not installed) at `:8765`, finish the one-time Hume EVI config (set
   `min_interruption_ms` ~1200-1500), put `HUME_CONFIG_ID` in `.env`.
2. `python executor.py --voice` on SPEAKERS (the AEC's reason to exist),
   natural back-and-forth ~10 turns with deliberate barge-ins and one
   "Eliana stop". Watch `[AEC] …`, `[OVERLAP] …`, `[FORCE_INTERRUPT] …`,
   `[CLM …]` lines. Capture the terminal.
3. Tune `ELIANA_AEC_EXTRA_DELAY_MS` if echo still trips Hume's VAD; try
   `ELIANA_AEC_SR=16000` if 48 kHz full-duplex is unstable.