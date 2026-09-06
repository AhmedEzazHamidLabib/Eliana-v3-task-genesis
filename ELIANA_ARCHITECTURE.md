# Eliana — System Architecture

*A walkthrough of the actual, current implementation, traced from the code — not from filenames or comments.*

---

## Executive overview

Eliana is not a chatbot with a system prompt — it is a persistent cognitive architecture in which a large language model is one replaceable component, invoked from a deterministic Python runtime that owns identity, memory, emotional state, evaluation, and the ability to act on a real machine. Every user turn — typed, or spoken through Hume's real-time voice API or ElevenLabs — passes through the same router (`executor.py`), which decides *without* an LLM call whether this is ordinary conversation, deliberate reasoning, or a request to do something in the world, then hands it to one of three cognitive modes that all read and write the *same* long-term memory. Nothing the model says is trusted as fact: every response is scored, after the fact and off the response's critical path, by an independent evaluator that updates a structured 17-dimension emotional state, a set of adaptive attention weights, and several confidence-tracked belief stores (about the user, about the relationship, and about Eliana herself) — and none of that ever blocks the reply the user actually hears. The result is a system where continuity, personality, and judgment are engineered properties of the surrounding architecture, not emergent hopes about a prompt. It is genuinely multi-provider (OpenAI, Anthropic, xAI, Hume, ElevenLabs are all live, swappable per subsystem), genuinely voice-native (both a self-hosted duplex telephony-style pipeline and a browser TTS/STT pipeline are implemented and working), and genuinely agentic (a Task-mode LLM call never touches a file or a process itself — it produces an instruction that a real Claude Agent SDK session executes under an explicit, risk-tiered permission system). It is a research-grade instance of the "LLM as organ, not organism" pattern, built by one person, with the seams visible enough that an experienced engineer can verify every claim in this document against a specific file and function.

---

## 1. What Eliana Is

Eliana-JARVIS is a persistent, voice-capable AI assistant that behaves like a continuous person rather than a stateless question-answering tool. You can type to her, or speak to her through a real microphone, and in both cases the same engine responds — with memory of your prior conversations, a stable personality that survives across sessions and even across which underlying LLM is answering, an internal (structured, not roleplayed) emotional state that persists and decays like a real one, and the ability to actually do things on your computer — launch an app, run a script, organize files — when asked.

The design philosophy, visible throughout the codebase, is: **the model generates language; the system is Eliana.** A language model is extremely good at producing a plausible next sentence and extremely bad at being a continuous, accountable agent across ten thousand turns. So the project puts almost none of Eliana's continuity, judgment, or identity *inside* a prompt-and-hope loop. Instead it's split into pieces a normal engineer would recognize from any long-lived stateful system: a canonical event log, a set of confidence-weighted belief stores, a scoring/feedback loop, explicit state machines for turn-taking and sessions, and a permission system for anything that touches the real world. The LLM is called into each of these pieces at a specific, bounded point, does its one job, and hands control back to deterministic code.

## 2. The Core Idea

The organizing idea is that **the LLM is one component inside a larger persistent agent, not the application itself.**

Concretely, this shows up as three separate disciplines the code enforces everywhere:

1. **Deterministic before generative.** Routing (which of three cognitive modes handles this turn), turn-taking (is this a barge-in, a revision, an interruption?), session lifecycle, and known machine actions ("open Mafia") are all decided by plain Python — regexes, state machines, a lookup table — with zero LLM calls. An LLM is only invoked once a genuinely open-ended judgment is needed: composing a reply, reasoning through a hard problem, or deciding *how* to accomplish an unfamiliar action.
2. **Generation is downstream of state, not the source of it.** Eliana's personality (`SOUL_PROTOCOL`), her current emotional state, her adaptive attention weights, her memory of you, and her model of your relationship are all assembled by ordinary code *before* the one generation call, and handed to the model as *evidence*, not as instructions to roleplay. The model's job is to produce the one response that follows from all of that; it never decides what the state itself is.
3. **Judgment happens after generation, out of the model's own hands.** Every response is graded by a second, independent LLM call (the evaluator) that never talks to the user and runs *after* the reply has already been delivered. Its verdict is what actually updates memory, relationship beliefs, and emotional state. The generating call is never trusted to also be the judge of its own output.

This is why the file `CLAUDE.md` in the repository states the philosophy in one line: *"one canonical conversation, one shared memory universe, one streamed conversational generation call, off-path evaluation/affect updates, deterministic escalation/action routing, and exactly one authoritative voice/mic owner at a time."* Every section below is that sentence traced down to actual functions.

## 3. System at a Glance

```mermaid
flowchart TB
    subgraph IN["Input surfaces"]
        CLI["Typed CLI\n(python executor.py)"]
        WEB["Browser UI\n(typed + ElevenLabs STT)"]
        HUME["Hume EVI\n(real microphone -> Hume STT)"]
    end

    CLI --> EXE
    WEB -- "WebSocket + SSE" --> EXE
    HUME -- "CLM HTTP POST /chat/completions" --> EXE

    EXE["executor.py\nrouter + the ONLY layer with 'hands'"]
    EXE --> ROUTE{"deterministic routing\n(no LLM call)"}

    ROUTE -- default --> CONV["eliana_conversational.py"]
    ROUTE -- "explicit ask for reasoning" --> THINK["eliana_thinking.py"]
    ROUTE -- "imperative / action" --> TASK["eliana_task.py"]

    CONV --> CTX["eliana_context.py\nONE shared context builder"]
    THINK --> CTX
    TASK --> CTX
    CTX --> HIST[("eliana_history.py\ncanonical ledger")]
    CTX --> MEM[("eliana_memory.py\nlong-term stores")]
    CTX --> AFF[("eliana_affect.py\n17D affect + sensitivities")]

    CONV --> LLM1[["conversational LLM\n(default: gpt-5.6-terra)"]]
    THINK --> LLM2[["reasoning LLM\n(default: claude-sonnet-4-5)"]]
    TASK --> LLM3[["task LLM\n(default: claude-sonnet-4-5)"]]

    TASK -- "executor_instruction (plain text)" --> AGENT["Claude Agent SDK\nClaudeSDKClient session"]
    AGENT -- "Bash / Read / Glob / Grep, permission-gated" --> MACHINE[("this computer\napps, files, Steam")]

    LLM1 --> EVAL["eliana_evaluator.py\nOFF-PATH, after the reply is sent"]
    THINK -.-> EVAL
    TASK -.-> EVAL
    EVAL --> MEM
    EVAL --> AFF
    HIST -. "session end only" .-> CONSOL["eliana_consolidation.py"]
    CONSOL --> MEM

    CONV -. "spoken text" .-> VOWN{"voice-output owner\n(exactly one at a time)"}
    VOWN -- Hume selected --> HUMETTS["Hume EVI TTS"]
    VOWN -- ElevenLabs selected --> ETTS["eliana_tts.py -> ElevenLabs REST API"]

    EXE --> UI["eliana_ui.py\nV-Model UI: read-only view + inspector"]
```

Data flows down and to the right: input becomes a `TurnContext`, the router picks a cognitive mode, the mode pulls a bounded slice of shared state, generates, and (for Task mode only) may reach an actual execution layer. The evaluator and consolidation loops run *after* the user already has their answer and only ever flow back into the stores, never back into the reply that already went out.

## 4. What Happens During One Conversation Turn

This is the actual sequence for an ordinary spoken or typed turn, traced through `executor.py`, `eliana_context.py`, and `eliana_conversational.py`.

1. **Input arrives and becomes a `TurnContext`.** Whether it's a typed string or a Hume CLM POST, `executor.py` wraps it in a `TurnContext` — one object per real utterance, carrying its raw text, a normalized form, an id, a status (`in_flight`, `committed`, `superseded`, `interrupted`, …), and (for voice) prosody scores. `register_incoming_turn` checks it against the last live turn to catch a Hume "premature endpoint, then fuller transcript" revision *before* anything else happens (`eliana_history.is_revision`).
2. **Turn-taking classification, still with zero LLM calls.** `classify_turn_relationship` decides, from pure pattern matching and timing, whether this is a normal turn, an explicit "Eliana stop" (`FORCE_INTERRUPT`), a genuine barge-in while she's still speaking (`ORDINARY_OVERLAP` — she keeps the floor, throws a short pushback line, and resumes the *original* response verbatim from a background buffer), or a mid-answer request to switch into deliberate reasoning (`THINKING_ESCALATION`).
3. **Mode routing — deterministic, then a fallback classifier only if ever needed.** `detect_intent_escalation` checks the utterance against compiled regexes for an imperative action verb at the front (`open`, `launch`, `send`, `delete`, …) or an embedded "can you open X" — that's `TASK`. An explicit ask for deliberate reasoning ("think this through carefully", "use thinking mode") is `THINKING`. Anything else, including "why do you think she did that", stays `CONVERSATIONAL`. A whole LLM-based classifier (`classify_mode`) still exists in the file but is explicitly documented as fallback/debug only — it is not on the live path.
4. **Context assembly — one shared builder, one embedding.** `eliana_context.build_context()` is called by *every* mode. It pulls a mode-sized window of the canonical conversation (8 turns for Conversational, 14 for Thinking, 6 for Task), retrieves long-term memory/user-model/relationship/self-model/pending-threads *using a single shared query embedding* (`eliana_memory.embed_text` is called once and reused across all four stores), and reads the last committed structured-affect snapshot. This produces a `ContextBundle` — the one object every mode's prompt builder consumes.
5. **Model-context construction.** For Conversational mode, `eliana_conversational.build_streaming_generation()` assembles one system prompt: the stable `SOUL_PROTOCOL` identity block, a compact "understand the conversational move" instruction, the retrieved memory/relationship/self-model text, the current affect state rendered as evidence (`eliana_affect.render_prompt_block`), the previous evaluator's feedback note, and a deterministic repetition flag if the user just said the same thing again.
6. **LLM generation — exactly one call, streamed.** `eliana_conversational.stream_model()` (or the Anthropic/OpenAI-compatible equivalent) opens one streaming completion. There is no separate "figure out how Eliana feels" call beforehand — that reasoning is a *latent instruction inside the same prompt* (`SILENT_COGNITION`), not a second round-trip. Tokens are forwarded to the caller (Hume's SSE response, or the browser SSE stream) as they arrive.
7. **Evaluation / gating — after the fact, off the reply's path.** Once the stream finishes, `_commit_conversational` (in `executor.py`) immediately commits the turn to canonical history and spawns `eliana_conversational.finalize_turn()` as a background task. The user has already received the full spoken/typed reply before this starts. `finalize_turn` calls `eliana_evaluator.run_evaluator()`, which grades the reply the model just gave (never sees it as "in progress"), and returns structured updates.
8. **State updates.** The evaluator's JSON result feeds `eliana_affect.commit_from_evaluation()` (updates the 17-dimension user/Eliana affect state and the six attention "sensitivities") and `eliana_evaluator.apply_consolidation()` (writes any proposed memory/user-model/relationship/self-model/pending-thread changes). Both are version-guarded against a stale, out-of-order evaluator overwriting a newer turn's state.
9. **Memory updates.** Any `retrieval_memories` the evaluator proposed are deduplicated against existing near-identical entries (cosine similarity ≥ 0.92) and either confirmed (bump observation count) or appended fresh.
10. **Voice / UI output.** The same streamed text is what Hume speaks aloud (through its own TTS) or what `eliana_tts.py` turns into ElevenLabs audio for the browser path — the text itself is never regenerated for voice; only the *delivery* differs.
11. **Possible tool/agent actions** happen only in Task mode (§10) — Conversational and Thinking turns never reach the Claude Agent SDK at all.

The critical property this buys: **the user-visible latency of a turn is exactly one LLM call plus prompt assembly** — nothing about memory retrieval consolidation, emotional-state updates, or grading adds a millisecond to what the user hears, because all of it happens after the token stream has already ended.

## 5. Major Subsystems

### Conversational model layer — `eliana_conversational.py`
**Problem it solves:** give Eliana one stable identity and one generation pipeline regardless of which underlying LLM is answering. **How it works:** `SOUL_PROTOCOL` is a ~450-line prose identity constitution (not a list of "never do X" rules but a description of who Eliana is — pride, humor, assertiveness, emotional autonomy) that is prepended to every generation prompt unchanged; `CONVERSATIONAL_MODELS` is a small preset table (`terra`→OpenAI gpt-5.6-terra as default, plus `sonnet`/`haiku`/`grok` alternates) selected once at process start via `--model`/env var, so an A/B swap of the underlying model never touches the identity text. `call_model`/`stream_model` are the one place per-provider request shape differences (Anthropic's `messages.stream`, OpenAI's `max_completion_tokens` for gpt-5.x, xAI's `reasoning_effort`) are absorbed, so every caller sees one interface. **In:** user text, history, memory section, affect state. **Out:** a streamed reply string, plus the exact system prompt (kept for the UI's PROMPT inspector). **Interacts with:** `eliana_context` (input), `eliana_evaluator`/`eliana_affect` (output side), `eliana_voice`/`eliana_ui` (consumers). **Deterministic or model-driven:** the one LLM call is model-driven; everything around it (prompt assembly, provider dispatch, repetition detection) is deterministic.

### Session / central runtime state — `executor.py: ElianaState`, `TurnContext`
**Problem it solves:** one process, potentially several concurrent CLM requests (Hume can send more than one in flight), needs one authoritative notion of "what is currently happening" that voice, typed CLI, and the browser UI all share. **How it works:** `ElianaState` holds the canonical history object, the current session id, a task-mode lock (so a pending clarification routes the next utterance straight back to Task instead of re-classifying it), an 8-entry turn ledger for revision/barge-in detection, and the monotonically increasing `turn_version` used to reject stale off-path writes. `TurnContext` (a `__slots__` class) is the *request-local* unit — every CLM POST or typed line gets its own instance, so two concurrent requests can never clobber each other's trace or response buffer. **Deterministic:** entirely — no model call anywhere in this file's state machinery itself.

### Personality / character representation — `SOUL_PROTOCOL` (in `eliana_conversational.py`)
**Problem it solves:** keep Eliana recognizably the same person across model swaps, sessions, and voice providers, without either (a) a giant list of stylistic prohibitions that flattens her, or (b) letting the model's own "helpful assistant" priors leak through. **How it works:** it's one static block of prose describing dispositions (assertiveness, pride, humor, emotional autonomy, groundedness against fabricating experiences) that is always injected first, with everything dynamic (memory, mood, feedback) explicitly framed afterward as *evidence for this turn*, never as competing identity text. **Data in/out:** none — it's a constant. **Interacts with:** every generation call in Conversational, Thinking, and Task mode (`eliana_task.py` imports it directly), and the evaluator (which is told to judge responses *as this specific person*, not by generic-assistant norms). **Deterministic or model-driven:** static text; the model-driven part is how faithfully generation follows it, which is exactly what the evaluator's "anti-assistant screen" (§8) checks.

### Emotional state — `eliana_affect.py`
**Problem it solves:** give Eliana (and the user model) a persistent, decaying emotional condition that behaves like a real affective system instead of being re-invented fresh from the last message every turn. **How it works:** two independent 17-dimension states (`USER_17D_STATE`, `ELIANA_17D_STATE` — valence, arousal, dominance, engagement, social warmth, conflict, pride, vulnerability, etc.), each with a per-dimension baseline and decay rate (fast states like arousal decay quickly; slow relational states like trust barely move per turn). A human-readable emotion projection (`joy`, `irritation`, `tenderness`, …) is derived per turn, not from a fixed formula but from the evaluator's contextual read. Six "cognitive sensitivities" (phi, empathy, social_signal, humor, agi, response_quality) are attention-gain parameters, not scores, that drift slightly with feedback and are pulled back toward defaults every turn (`SENS_RETURN_RATE`) so nothing drifts permanently. **Latency contract, stated explicitly in the module's own docstring:** *nothing in this file makes an LLM call* — it only reads a cached snapshot for the prompt and updates state from whatever the (already-running) evaluator produced. **In:** the evaluator's `user_affect`/`eliana_affect_update`/`sensitivity_adjustments` JSON. **Out:** a compact snapshot rendered into the next prompt, and a full history log (`affect_history.jsonl`) for the UI. **Deterministic or model-driven:** the *inference* of what the state should be is model-driven (inside the evaluator call); the *update mechanics* (blending, decay, clamping, version-guarding) are pure, tested arithmetic.

### User-state / emotion inference — inside `eliana_evaluator.py`, section 8 of its prompt
There is no separate "detect the user's emotion" model call. The same off-path evaluator call that grades Eliana's response also produces the structured affect read, explicitly told to weigh the *current words* far above any stored model of the user, and to keep "what they literally did" separate from "why they might be doing it" (surface act vs. likely intent vs. affect) — four axes the evaluator prompt names explicitly and requires kept distinct, specifically to stop the system from treating a stored personality guess as self-confirming evidence ("NO CIRCULAR REINFORCEMENT").

### Relationship modeling — `eliana_memory.py` (`relationship.jsonl`) via `apply_relationship_update`
**Problem it solves:** separate "facts about the user" from "facts about the *relationship between Eliana and this user*" — a running joke, an unresolved disagreement, an established norm — which is a different, smaller, more conservative store. **How it works:** the exact same confidence-weighted hypothesis-store mechanism as the user model (`_apply_hypothesis_update_locked`), with a specific safeguard: a "stable" entry (≥3 observations, ≥0.7 confidence) cannot be silently overwritten by one contradicting turn — it takes an explicit high-confidence `revise` action, otherwise it just logs a contradiction and nudges confidence down. **In:** evaluator-proposed `relationship_updates`. **Out:** retrieved entries rendered into the RELATIONSHIP block of every conversational prompt. **Deterministic or model-driven:** hybrid — proposal is model-driven, the update/dedup/stability logic is deterministic.

### Memory architecture — see §6 below (dedicated section, as requested).

### Prompt / context construction — `eliana_context.py`
Already covered in step 4 of §4. Worth stating separately here because it's genuinely the single most load-bearing "glue" file: every one of the three cognitive modes calls exactly this module's `build_context()`, so there is architecturally no way for Conversational, Thinking, and Task to end up seeing different *versions* of what happened — only different *amounts* of it (`_BUDGETS`).

### Response evaluator / alignment gating — `eliana_evaluator.py`
Covered in depth in §8. Three separate prompts (conversational, Thinking, Task) share one "maintain the long-term stores" block and diverge only in what "a good response" means for that mode.

### Voice pipeline, Hume integration, ElevenLabs integration — see §9 below.

### UI / V-Model interface, WebSocket / SSE / API layer — see §11 below.

### Tool execution / JARVIS capabilities, agent/task execution — see §10 below.

### Persistence / storage — `eliana_memory.py`
Everything durable is flat local JSONL/JSON files under `eliana_memory/` — no database, no vector store, no framework, by explicit design (the module docstring says so directly). Every write goes through a shared lock, a **unique** temp-file name per write plus a bounded retry (`_atomic_replace`), a fix for a real Windows race the project hit and documented (two off-path finalizers racing on the same `.tmp` filename). Deletion is centralized in one function, `wipe(scope)`, which refuses to touch anything outside `eliana_memory/` — it is the only code in the project allowed to delete persistent Eliana data.

### Genesis / game-world integration points — see §12.

### Provider abstraction
There isn't one single, fully unified provider layer — this is worth being precise about rather than glossing over. `eliana_conversational.py` has the most developed abstraction (`CONVERSATIONAL_MODELS` presets, `call_model`/`stream_model`, reused directly by `eliana_evaluator.py` via a lazy import to avoid a circular dependency). `eliana_task.py` and `eliana_thinking.py` each have their own small, independent `call_model()` with a single `MODEL_PROVIDER` env var (default `"claude"` → `claude-sonnet-4-5`, hardcoded model id, not a preset table). This is a real architectural asymmetry, not a bug: Task and Thinking are lower-traffic, single-provider-by-design paths, while Conversational is the one mode this project has actively A/B-tested across providers.

### Logging / debugging / observability — `eliana_trace.py`, `action_log.jsonl`, `eliana_lab.py`
`eliana_trace.py` attaches monotonic-timestamp spans/marks to a turn (`context_build`, `prompt_assembly`, `final_llm.first_token`, evaluator timing) specifically so pre-generation latency, provider time-to-first-token, and off-path work can be told apart — a guarded no-op when tracing is off. Every action `executor.py`'s Claude Agent session takes is unconditionally appended to `action_log.jsonl`, whether or not it needed a permission prompt. `eliana_lab.py` is an explicitly off-by-default harness that runs scripted conversations through the *real* production pipeline with the memory directory redirected to an isolated temp path, capturing every provider request/response at the exact boundary for manual inspection — useful for prompt-engineering work without touching real user data.

## 6. Memory and Persistence

Eliana's memory is not one thing — it's several purpose-built stores, all flat JSONL files under `eliana_memory/`, all going through the same module (`eliana_memory.py`):

| Store | File | What it holds |
|---|---|---|
| Canonical history | `canonical_history.jsonl` | Every real semantic turn, verbatim (owned by `eliana_history.py`, not `eliana_memory.py`) |
| Atomic memories | `memories.jsonl` | Discrete retrievable facts ("the user's dog is named X") |
| User model | `user_model.jsonl` | Hypotheses about how the user communicates, reasons, prefers to be talked to |
| Relationship model | `relationship.jsonl` | Norms, jokes, disagreements between Eliana and *this* user |
| Self-model | `self_model.jsonl` | Things Eliana holds about *herself* — preferences, boundaries, changed minds |
| Pending threads | `pending_threads.jsonl` | Open loops / unfinished business |
| Narrative summary | `narrative_summary.txt` | One concise running story of context, replaced (not appended) when it materially changes |
| Structured affect | `affect_state.json` + `affect_history.jsonl` | The 17D states + emotion projections + sensitivities, current + historical |
| Session capsules | `session_capsules.jsonl` | Compact "what we were doing / where it ended" recap, replaceable, last 8 kept |

**How information enters memory.** There are exactly two entry points, both off the response path: (1) the **per-turn evaluator** (`eliana_evaluator.run_evaluator`) proposes small, incremental updates after *every* conversational/thinking/task turn; (2) **session-end consolidation** (`eliana_consolidation.py`) runs *once*, only when a session is explicitly closed ("New Session"), reading the *entire* just-finished conversation plus a sample of existing memory and emitting a batch of structured operations (`ADD`/`UPDATE`/`REINFORCE`/`WEAKEN`/`SUPERSEDE`/`RESOLVE`/`DELETE_IF_OBSOLETE`) — explicitly instructed that "the transcript is EVIDENCE, persistent memory is CURATED STATE," never a transcript dump.

**How it is retrieved.** Every store supports semantic retrieval: a query is embedded once (`text-embedding-3-small`) and the *same* vector is reused across memories, user-model, relationship, and self-model lookups so adding a store never costs an extra embedding call. If embeddings are unavailable (API hiccup), retrieval silently falls back to lexical word-overlap scoring rather than failing — this is a "never turns a memory outage into a broken turn" guarantee visible directly in `_score_entry`.

**How it influences later responses.** Retrieved entries are formatted into a compact `BACKGROUND` block by `eliana_context._compose_memory_section` and handed to the generation prompt explicitly labeled as fallible priors — the prompt language is deliberate ("use an item only where someone who happened to remember it would naturally find it relevant... do not surface it just to show continuity"), and the evaluator prompt independently enforces an *evidence hierarchy* where the current message always outranks any stored belief, specifically to prevent a stored hypothesis from becoming self-confirming.

**Long-term continuity across sessions.** `eliana_history.ConversationHistory._load()` resumes only the *most recent* session's turns as working history on restart (older sessions stay archived in the same file, never re-loaded into the live window) — a deliberate choice documented in the code to keep a restart from re-triggering the greeting or re-processing history that's already been consolidated. Between sessions, a short session capsule bridges the gap: for the first few turns of a new session, `_compose_memory_section` injects "what we were doing / what changed / where it ended" as a fading recap, distinct from durable long-term memory.

**Compression / summarization.** The narrative summary is explicitly compress-not-append ("most turns should NOT change the narrative summary... compress rather than endlessly append"). Near-duplicate atomic memories are detected by cosine similarity (≥0.92) and *confirmed* (observation count bumped) rather than duplicated. A well-established hypothesis (stable, ≥3 observations, ≥0.7 confidence) cannot be silently rewritten by one contradicting turn — this stability rule is the main anti-drift mechanism in the whole memory system.

## 7. State and Relationship Modeling

Eliana carries several kinds of state that are explicitly *not* re-derived from scratch each turn, and explicitly *not* the same thing as a single conversation's context window:

- **Emotional state (structured, dual)** — `eliana_affect.py`'s 17-dimension `USER_17D_STATE` and `ELIANA_17D_STATE`, described in §5. These are never merged or mirrored into each other; the module asserts this as an invariant.
- **Mood-adjacent human-readable emotions** — `USER_EMOTIONS`/`ELIANA_EMOTIONS`, an EMA-smoothed projection over a fixed 16-word vocabulary (joy, irritation, tenderness, boredom, …), explicitly *not* computed by a fixed formula off the 17 dimensions — the evaluator infers it fresh each turn from the dimensions *plus* the current utterance, dialogue, relationship, and prosody.
- **Relationship dimensions** — the `relationship.jsonl` store (§5/§6): confidence-weighted, never a numeric "affection score," explicitly documented as *not* a running tally of how the user feels about Eliana.
- **Personality** — static (`SOUL_PROTOCOL`), never mutated by state; state is evidence layered *underneath* it, never a competing description of who she is.
- **User estimation** — the user model (`user_model.jsonl`) plus the current-turn affect read; kept as hypotheses, explicitly never promoted to certainty by an evaluator's own prior confirming itself.
- **Six adaptive "sensitivities"** — attention-gain parameters (how much weight Eliana's cognition gives to coherence, empathy, social read, humor, autonomous judgment, and response fit *this turn*), nudged in small bounded steps (±0.04) by the evaluator and always pulled back toward a static default, so they can respond to a real pattern of misjudgment without permanently drifting.

**How these values change.** All of it happens in exactly one place: `eliana_affect.commit_from_evaluation()`, called from the off-path `finalize_turn`/`_finalize` functions in each cognitive mode, and *only* from there — there is no other write path into the affect state anywhere in the codebase. Updates are version-guarded (a slower, older evaluator call can never overwrite what a faster, newer one already committed) and every dimension has its own decay rate, so "most dimensions should not change meaningfully on every turn" is a property of the arithmetic, not a hope about the prompt.

**How they affect generation.** `eliana_affect.render_prompt_block()` renders a *sparse* summary — only the dimensions that actually departed meaningfully from baseline, plus the salient projected emotions — explicitly not a 17-number dashboard, because the prompt itself warns that a full numeric dump invites the model to "perform" a score rather than genuinely carry a mood. It's injected into the generation prompt as continuity evidence with an explicit instruction: *"the current message can strengthen, weaken, or reverse any of it. Never mention, quote, or narrate these."*

## 8. Evaluation and Control

The distinction the codebase draws explicitly, in the evaluator's own prompt text, is between *"the model generated something"* and *"the system decided this was an acceptable Eliana response."* Only the second one changes anything.

**How it works.** After every conversational, Thinking, or Task turn, a *second, independent* LLM call (`eliana_evaluator.run_evaluator` / `run_thinking_evaluator` / `run_task_evaluator`) — using its own separately-configured model (`eliana_conversational.EVALUATOR_MODEL`, deliberately decoupled from whichever conversational preset is active for an A/B test) — is handed the exact user message and Eliana's exact response, the recent conversation, retrieved memory/relationship/self-model as *fallible priors*, and the previous evaluator's own feedback as the *weakest* source of evidence (explicitly, in that order, to prevent circular self-confirmation). It never continues the conversation and never alters the reply that already went out; its JSON output only affects the *next* turn.

**What it actually checks, for Conversational mode specifically:** the conversational evaluator prompt is the single most elaborate piece of prompt engineering in the repository — several thousand words dedicated to an explicit "anti-assistant screen." It scores six dimensions (`phi` = coherence/epistemic discipline, `empathy`, `social_signal`, `humor`, `agi` = autonomous personhood, `response_quality`), with `agi` given explicit numeric bands (0.90+ "unmistakably the same persistent mind"; 0.40–0.59 "strong AI-assistant signature: generic validation, stale continuity narration, near-literal repetition of a prior answer"; 0.00–0.19 "a generic assistant/template reply that effectively ignores the personhood architecture"). It explicitly penalizes things a naive RLHF-style rubric would *reward*: reflexive validation ("that makes sense", "I'm glad you"), narrating continuity instead of just remembering it, over-completeness where a real person would say "Yeah" or nothing, and — a specific, concretely named failure mode — answering a *repeated* user message as if it were fresh instead of treating the repetition itself as new evidence.

**What it checks for Thinking mode** is structurally different — a "phi adjustment" evaluator judging constraint extraction, assumption discipline, and whether the answer solved the actual stated problem rather than a nearby familiar one; verbosity and "sounding intelligent" are explicitly *not* rewarded.

**What it checks for Task mode** is different again — intent understanding, whether unnecessary clarification friction was introduced, and critically, whether Eliana *failed to ask permission* for something destructive/consequential; it explicitly does not evaluate whether the downstream machine action later succeeded, since it can't see that.

**Consequences of a verdict.** The evaluator's output drives four independent downstream effects, all off-path: (1) `apply_consolidation()` writes memory/user-model/relationship/self-model/pending-thread updates; (2) `commit_from_evaluation()` moves the 17D affect state and the six sensitivities; (3) `next_turn_feedback` — one or two sentences of specific, named correction — becomes part of the *next* prompt as a "your own note from last turn's self-review," explicitly framed as fallible and *not* an order to apologize or soften; (4) for Thinking mode specifically, a small signed `phi_adjustment` (±0.05 max) nudges the persistent reasoning-strictness parameter. None of these four effects can influence the turn that was already delivered — by the time any of them runs, the user already has their answer.

## 9. Voice Architecture

Two entirely separate, swappable voice paths exist and both currently work end-to-end on real hardware — this was explicitly verified, not assumed, and is the subject of most of the project's recent engineering effort.

**Hume EVI path (server-owned transport).** The browser (`ui/hume-voice.js`, a hand-rolled EVI WebSocket client — no Hume JS SDK dependency) captures the microphone via an `AudioWorklet`, streams raw linear16 PCM directly to Hume's cloud over a WebSocket it opens itself. Hume owns microphone capture, speech-to-text, turn-detection VAD, and speech synthesis entirely — Eliana never touches raw audio for this path. For *cognition*, Hume's cloud calls back into a **local HTTP endpoint** — a "Custom Language Model" (CLM) — for every spoken turn: `eliana_voice.py`'s `POST /chat/completions` route, which parses Hume's OpenAI-style request (`_extract_user_turn`), strips Hume's synthetic bootstrap/greeting control string and any trailing prosody annotation (`{very slightly amused, calm}`), detects self-echo (Hume's own TTS output re-transcribed as if the user said it — checked *positionally* against the immediately preceding assistant turn), and only then calls `executor.process_user_turn()` — the *exact same* function the typed CLI and the browser text path call — and streams the reply back as an OpenAI-style SSE completion that Hume then speaks aloud. Because Hume's cloud must reach this local endpoint from the public internet, a tunnel (commonly ngrok) is required in front of it; there is no way around this without hosting the CLM publicly.

**ElevenLabs path (browser-owned transport).** The browser's own `SpeechRecognition` API does speech-to-text; Eliana's streamed text response is chunked and sent to `eliana_tts.py`, which streams audio bytes back from ElevenLabs' REST TTS API (`synthesize_stream`, no ElevenLabs SDK — plain `httpx`) using a single warm, connection-pool-capped `AsyncClient` kept alive for the process (a fresh client per call was measured to cost a full cold TLS handshake per turn). The browser plays ordered chunks as they arrive.

**Ownership rule, enforced in both `mic-session.js` and the backend.** Exactly one provider ever owns spoken output for a given turn — the architecture explicitly forbids the browser's own `speechSynthesis` speaking over a turn Hume already owns, and forbids Hume and ElevenLabs capturing the microphone simultaneously. Switching providers goes through an explicit `suspendHardware()` state on the mic (distinct from the user's actual "I want the mic on" intent, which only an explicit user action ever changes) so a late `onend` event from one engine can't race the other engine's `getUserMedia()` call for the same physical device.

**Self-echo, handled twice, for two different reasons.** On the server side, `eliana_voice._strip_self_echo` is authoritative for Hume, because Hume bypasses whatever the browser does entirely. On the browser side, `ui/hume-voice.js` maintains a short-lived buffer of what Eliana actually just said (`registerAssistantSpeech`/`endAssistantSpeech`) and does token-overlap matching, tolerant of STT mangling, scoped to a narrow temporal danger window (~1.6s tail) so a *deliberate* later repetition of the same words by the real user is never mistaken for an echo.

**Endpointing.** Neither voice path treats browser lifecycle events (`onend`, `isFinal`) as semantic "the user is done" signals — both are documented as unreliable. Instead, `ui/mic-session.js` runs a transcript-stability timer: every time the *normalized* candidate text actually changes, a fixed grace window (1500ms as of the latest tuning pass) restarts; an unchanged repeated partial does not extend it; when the timer fires on non-empty text, it finalizes exactly once.

## 10. JARVIS / Tool-Using Agent Layer

Eliana's ability to act is deliberately split into two minds that never talk to the machine directly: **Eliana decides *what* should happen; a separate Claude Agent SDK session decides *how* to accomplish it and is the only thing that actually executes anything.** `eliana_task.py`'s own docstring states this split verbatim.

**Traced example — a known, registered action ("open Mafia"):** `detect_intent_escalation` catches the imperative verb, `resolve_registered_action` matches it against `executor.ACTION_REGISTRY` (currently one verified entry: Mafia: Definitive Edition, Steam App ID `1030840`) — this is a **fully deterministic fast path**: no LLM call of any kind, not even the Task-mode cognition call. `_run_registered_game` speaks an instant acknowledgment, checks via `tasklist` whether the process is already running, launches `steam://run/1030840` via `os.startfile`, and speaks a completion that reflects the *actual* outcome (`already_running` / `launched` / `failed`, never an optimistic "done" said before the check ran).

**Traced example — an open-ended request (anything not in the registry):** `eliana_task.generate_task_response()` makes one LLM call (own `MODEL_PROVIDER`, default Claude Sonnet 4.5) with a compact "Task Mind" prompt that treats the request as a constraint-satisfaction problem: what outcome is wanted, what's actually authorized, what would be an unsupported assumption, and — critically — whether this action is destructive/hard-to-reverse/consequential enough to require explicit permission before proceeding. It returns strict JSON: either `ready_to_execute` with a structured `executor_instruction` (goal, constraints, known context, success condition), or `awaiting_clarification`/`awaiting_permission` with nothing to execute. `serialize_executor_instruction()` flattens that structure into one plain instruction string — **Claude Code, inside the real executor, never sees the user's original words, only Eliana's already-resolved intent.** `executor.Session.send()` then hands that string to a live `ClaudeSDKClient` (the actual Claude Agent SDK), which is the only object in the entire codebase that ever calls a real tool.

**Permission model.** A small `ALLOWED_TOOLS` list (`Bash(start:*)`, `Read`, `Glob`, `Grep`) is pre-approved by the SDK itself. Everything else reaches `can_use_tool`, which checks a substring-matched `DESTRUCTIVE_PATTERNS` list (file/process deletion, shutdown, forced git operations, package installation, edits to the permission system itself). No match → runs immediately but is unconditionally appended to `action_log.jsonl` (there is no other record, since nothing pauses for a human anymore on the benign path). A match → still stops and asks a human directly, with `y`/`all`/`save`/`n` — `save` doesn't silently grant future trust, it records the request to `pending_permissions.json` for a human to explicitly review later.

**While a task is active** (awaiting clarification or permission), `executor.py`'s task-mode lock skips intent detection entirely and routes the *next* input straight back into Task mode — so a bare "yes" reply doesn't get misclassified as ordinary conversation.

## 11. The V-Model UI

`eliana_ui.py` + `ui/app.js` is explicitly a **read-only view layer over the production engine**, stated in its own module docstring — it introduces no cognition and makes no additional LLM call of its own. Typed text and voice both reach the identical `executor.process_user_turn()`; the UI only observes and renders what's already happening.

The panels correspond to real, load-bearing subsystems, not decoration:

- **Eliana's State / User Detection** render `eliana_affect.snapshot()` directly — the actual persisted 17D dimensions and projected emotions for both entities, plus the six sensitivities, live from `build_ui_state()`.
- **Cognitive Sensitivities** are `eliana_affect.current_sensitivities()` against the static baseline — the same numbers that fed the last generation prompt.
- **Relationship / Memory** panels are `eliana_memory.personality_profile()` — a read-only, LLM-free grouped view over the user model / relationship / self-model / memory stores, each row labeled `hypothesis` / `supported` / `established` from its actual confidence and observation count, never an invented summary.
- **Evaluator** and **Prompt** tabs (`inspect_turn()`) are backed by a real capture recorder (`_eliana_lab_recorder.py`/the provider-boundary recorder) — they show the *exact* system prompt and messages sent to the provider for a historical turn, and the *exact* evaluator request/response, not a reconstruction. `GET /api/turn/{id}/inspect` returns all five tabs (STATE / CONTEXT / PROMPT / EVALUATOR / RUNTIME) from that one capture.
- **Runtime** is `eliana_trace.py`'s span/mark summary for that specific turn.

**Transport:** a WebSocket (`/ws`) pushes live phase/affect/evaluator state to connected clients without any polling from the frontend; chat responses stream over SSE (`POST /api/chat`), the same SSE mechanism the Hume CLM adapter uses internally. The avatar (`ui/avatar.js`, `AvatarController`) is deliberately decoupled from its renderer — it emits a numeric `pose` (phase, gaze, breath, warm/cool light) that a swappable renderer (`ImagePortraitRenderer` over the current flat portrait by default, a procedural SVG or canvas renderer for dev/fallback) turns into pixels, so a future facial rig only needs a new renderer, never a change to backend cognition.

## 12. Extending Eliana Into Interactive Worlds

This section is deliberately conservative: **"Genesis" currently exists only as a git branch name and a stated intention** — `git branch -a` shows `genesis` created from the same commit as the frozen voice baseline, and the codebase has no game-loop, world-state, or simulated-environment code today. What follows is what the *existing* architecture already gives away for free, versus what would genuinely need to be built.

**Already exists and is directly reusable:**
- `TurnContext` is source-agnostic by construction (`source="voice"|"typed"|...`) — a game engine emitting an event is architecturally no different from a browser POST or a Hume CLM call; it just needs to become a `TurnContext` and reach `process_user_turn()`.
- The three-mode split (Conversational / Thinking / Task) and the deterministic `ACTION_REGISTRY` pattern generalize directly to "world actions" — a registered game verb ("open Mafia") is structurally identical to a registered *in-world* verb (e.g., "pick up the sword"), differing only in what `_launch_uri`-equivalent code does at the end.
- Canonical history, memory, relationship, and self-model are already transport-agnostic — nothing about them assumes the user is a human typing at a keyboard, only that turns arrive as text with a role.
- `executor.py` being the *only* layer with hands means a game/world execution layer would slot in exactly where the Claude Agent SDK does today — as a second kind of "hands" gated behind Task-mode cognition and the same explicit permission discipline, not a parallel unaccountable path.
- The personality/affect/evaluator stack is decoupled from any single interface, which is precisely the property needed for "the same persistent character intelligence inhabiting a companion UI, a JARVIS environment, and a simulated world" — none of those three files know or care which UI is calling them.

**Would need to be built, not merely reused:**
- Any actual world/game state (positions, inventory, NPCs, win conditions) — there is no analog of this anywhere in the current stores.
- A world-action registry and executor, mirroring `ACTION_REGISTRY`/Claude Agent SDK but acting on a simulated environment instead of a real OS.
- A context budget and prompt shape for "narrating a scene" or "playing a character within a scene," distinct from `CONVERSATIONAL`/`THINKING`/`TASK` — Eliana's existing prompts assume she is *herself*, talking to *the user*; a game world would need either a fourth mode or a meaningfully different context assembly path.
- Whatever multi-character handling a shared simulated world implies — today's memory/relationship model is built around exactly one Eliana and one user.

## 13. Repository / Codebase Map

**Core cognition (the ten files the project's own conventions call out as architecturally central):**
- `executor.py` — router, turn-taking state machine, permission model, Claude Agent SDK session, CLI/voice/UI entrypoints.
- `eliana_conversational.py` — identity (`SOUL_PROTOCOL`), generation prompt assembly, provider-agnostic `call_model`/`stream_model`.
- `eliana_thinking.py` — high-constraint-sensitivity ("Phi") reasoning mode; own streaming JSON-field extractor so only the visible answer is ever exposed.
- `eliana_task.py` — JARVIS cognition: turns a request into an `executor_instruction`, never executes anything itself.
- `eliana_memory.py` — every long-term store, embeddings, atomic file writes, the sole `wipe()` deletion path.
- `eliana_evaluator.py` — the three off-path grading prompts + shared memory-maintenance instructions.
- `eliana_voice.py` — Hume CLM HTTP adapter + EVI microphone client; self-echo/bootstrap parsing for the server side.
- `eliana_history.py` — canonical turn ledger; the one place bootstrap-stripping and revision/repetition detection are implemented.
- `eliana_context.py` — the one shared context-assembly layer every mode calls.
- `eliana_affect.py` — the 17D affect schema, decay/update mechanics, sensitivity adaptation.

**Supporting / replaceable layers:**
- `eliana_consolidation.py` — session-end memory consolidation (one LLM call, structured ops only).
- `eliana_tts.py` — ElevenLabs REST TTS client (pooled `httpx`, no SDK).
- `eliana_aec.py` — WebRTC acoustic echo cancellation between mic and Hume for the CLI voice path.
- `eliana_trace.py` — latency span/mark instrumentation, no-op when disabled.
- `eliana_lab.py` / `_eliana_lab_recorder.py` — off-by-default scripted-conversation recorder for prompt/provider inspection.
- `eliana_ui.py` — Starlette app: routes, WebSocket, SSE, the turn inspector, `build_ui_state()`.
- `ui/app.js` — browser app shell, `mic-session.js` wiring, inspector rendering.
- `ui/hume-voice.js` — hand-rolled Hume EVI browser client (no Hume JS SDK).
- `ui/mic-session.js` — browser `SpeechRecognition` state machine (endpointing, hollow-restart backoff, provider-suspension gate).
- `ui/avatar.js` + `ui/avatar/manifest.json` — `AvatarController`/renderer split; current flat-portrait renderer.

**Data (all under `eliana_memory/`, flat JSONL/JSON, no database):**
`canonical_history.jsonl`, `memories.jsonl`, `user_model.jsonl`, `relationship.jsonl`, `self_model.jsonl`, `pending_threads.jsonl`, `narrative_summary.txt`, `affect_state.json`, `affect_history.jsonl`, `session_capsules.jsonl`, `last_evaluation.json`, `thinking_state.json`.

**Operational:** `action_log.jsonl` (every Claude Agent tool call, always written), `pending_permissions.json` (destructive-pattern requests saved for human review), `VOICE_RUNBOOK.md` (start/stop procedure for the voice-enabled UI process).

**A discrepancy worth flagging rather than hiding:** `eliana_task.py`'s `load_known_mappings()` reads app/game mappings (e.g., the Mafia Steam ID) out of a file literally named `CLAUDE.md` by searching for a section header inside it. As of this writing that file has been renamed to `CLAUDE_COMPACT.md` on disk (visible in `git status` as a working-tree rename, not yet committed), so `load_known_mappings()` currently finds no file and silently returns an empty string — Task mode's "known mappings" context is presently disconnected, even though the hardcoded `ACTION_REGISTRY` fast path (which doesn't depend on this file at all) is unaffected. This is exactly the kind of implementation-vs-documentation gap worth trusting the code over the docs about.

## 14. Engineering Highlights

Ranked by how much real engineering problem they represent, not by how they sound:

1. **Off-path evaluation with version-guarded, non-blocking writes.** The hardest part of "let the model be graded without slowing down the reply" isn't spawning a background task — it's that overlapping turns can now finish *out of order*, and a slow evaluator from turn N must never overwrite a faster turn N+1's already-committed state. `_commit_evaluation`/`commit_from_evaluation`'s `turn_version` guard, threaded through every write path, is a small piece of code solving a real concurrency correctness problem, not a cosmetic detail.
2. **A conversational evaluator whose rubric explicitly fights RLHF-style assistant behavior.** Most alignment/evaluation rubrics reward helpfulness, safety-hedging, and validation. This one does the opposite on purpose — it names specific phrases ("that makes sense", "I'm glad you") as failures and gives numeric bands for "how AI-shaped does this sound," which is an unusual and technically interesting inversion of the normal RLHF reward-model target.
3. **Real-time duplex voice turn-taking without a hard cutover.** Distinguishing a Hume transcript revision (same utterance, fuller) from a genuine barge-in from an explicit "stop" command, all from timing and text alone, and then *resuming a partially-spoken response from a live background buffer* mid-sentence rather than regenerating it, is a nontrivial state machine (`TurnContext`, `classify_turn_relationship`, `_pump_conversational`) that most voice-assistant demos don't attempt.
4. **Session/memory separation that survives process restarts correctly.** `ConversationHistory._load()` resuming only the most recent session's turns, `greeting_emitted` compensating for not persisting across a restart by falling back to "is there already an assistant turn in this session," and atomic per-write temp filenames fixing a real Windows file-race — these are the unglamorous but genuinely hard parts of a long-lived stateful service.
5. **A deterministic-first routing philosophy that measurably removed LLM calls from the critical path.** The project's own latency notes record collapsing "normal classifier LLM calls: 1 → 0" and "generative calls before first token: 2 → 1" — a documented before/after of moving decisions out of the model and into code.
6. **A real permission-tiered agent, not a demo one.** The Task/executor split — a model that can only *propose* an instruction, handed to a separately-sandboxed agent session with an allow-list, a destructive-pattern gate, and an unconditional audit log — is a legitimate answer to "how do you let an LLM touch a real computer without trusting it unconditionally."
7. **Structured, decaying affect with explicit anti-flicker and anti-drift mechanics.** Per-dimension baselines/decay rates, EMA-smoothed emotion projections, and sensitivities that are pulled back toward default every turn are the kind of numerical hygiene that's easy to skip and shows up immediately as a broken feature (an avatar that jitters, a mood that never resets) if it's missing.

## 15. Architecture Summary

A conventional chatbot is a loop: take the user's message, take some history, call a model, show the answer. Everything that makes a *person* rather than an answer machine — memory, mood, relationship, judgment about its own output — is either absent or folded into the same one prompt and hoped for. Eliana structurally separates those concerns into independent, inspectable systems: one canonical event log as the single source of truth for "what happened," one shared context-assembly layer so every cognitive mode sees the same reality at different resolutions, exactly one LLM call on the critical path per turn, an independent off-path evaluator that is the *only* thing allowed to update memory or emotional state, deterministic routing and turn-taking wherever a rule can substitute for a model call, and a hard boundary between "an LLM decided what should happen" and "a separately-permissioned agent actually did it." None of this is aspirational — every mechanism named in this document is a specific function in a specific file, verified by reading it, not inferred from what the project says about itself.
