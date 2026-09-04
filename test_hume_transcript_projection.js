/* CHECKPOINT 2B.7 TASK 1 — the REAL Hume EVI transcript -> onUser boundary.
 *
 * 2B.6 wired projection to HUME_HANDLERS.onUser but the live EVI run still
 * showed NO `You · voice` bubble. This drives ui/hume-voice.js `_onEviMessage`
 * with the ACTUAL EVI websocket event shapes (not window.__humeHandlers direct
 * invocation) and asserts onUser fires EXACTLY ONCE per spoken turn, for BOTH:
 *   A. Hume sends a final (non-interim) user_message         -> onUser on it
 *   B. Hume streams ONLY interim user_message events, no final -> onUser is
 *      finalized when assistant_message / audio_output arrives (Eliana replying
 *      = the utterance is definitely complete)
 *   C. three sequential turns -> three onUser calls, distinct text, no dup
 *   D. a replayed user_message (reconnect) does NOT re-fire onUser for the turn
 *   E. bootstrap / prosody text never reaches onUser
 *
 *   run:  node test_hume_transcript_projection.js
 */
"use strict";
const g = global; g.window = g;
if (typeof g.location === "undefined") g.location = { search: "" };
if (typeof g.localStorage === "undefined") g.localStorage = { getItem: () => null, setItem() {} };

const { HumeVoice } = require("./ui/hume-voice.js");

let fails = 0;
function check(name, cond, extra) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : ""));
}

function mk() {
  const v = new HumeVoice();
  const got = { user: [], partial: [], assistant: [] };
  v.h = {
    onUser: (t) => got.user.push(t),
    onPartial: (t) => got.partial.push(t),
    onAssistant: (t) => got.assistant.push(t),
    onError: () => {}, onDegraded: () => {}, onClose: () => {}, onPhase: () => {},
    onLevel: () => {}, onMeta: () => {},
  };
  // no real socket/audio — just exercise the message handler
  v._flushPlayback = () => {};
  v._armNoAudioWatch = () => {};
  v._enqueueAudio = () => {};
  v._maybeFinishSpeaking = () => {};
  v._setState = (s) => { v.state = s; };
  const send = (obj) => v._onEviMessage({ data: JSON.stringify(obj) });
  return { v, got, send };
}

const U = (content, interim) => ({ type: "user_message", message: { content }, interim: !!interim });
const A = (content) => ({ type: "assistant_message", message: { content } });
const AUDIO = { type: "audio_output", data: "AAAA" };
const AEND = { type: "assistant_end" };

// ═══ A. final user_message ═══
{
  const { got, send } = mk();
  send(U("Hello, how are you today?", false));
  check("A: final user_message -> onUser once", got.user.length === 1, got.user);
  check("A: onUser got the clean transcript", got.user[0] === "Hello, how are you today?", got.user[0]);
  send(A("I'm good, thanks for asking."));
  check("A: assistant_message does NOT re-fire onUser", got.user.length === 1, got.user);
}

// ═══ B. interim-only, no final ═══
{
  const { got, send } = mk();
  send(U("what", true));
  send(U("what is the", true));
  send(U("what is the capital of France", true));
  check("B: interims -> onPartial, NOT onUser yet", got.user.length === 0 && got.partial.length >= 1, { u: got.user, p: got.partial });
  send(A("Paris."));
  check("B: assistant_message finalizes the interim -> onUser once", got.user.length === 1, got.user);
  check("B: onUser got the LAST interim (full utterance)",
        got.user[0] === "what is the capital of France", got.user[0]);
}

// ═══ B2. interim-only, finalized by first audio_output (no assistant_message text) ═══
{
  const { got, send } = mk();
  send(U("play some music", true));
  send(AUDIO);
  check("B2: audio_output finalizes the interim -> onUser once", got.user.length === 1, got.user);
  check("B2: correct text", got.user[0] === "play some music", got.user[0]);
}

// ═══ C. three sequential turns ═══
{
  const { got, send } = mk();
  const turns = ["Hello there.", "What's the weather like?", "Tell me a joke."];
  for (const t of turns) {
    send(U(t, false));
    send(A("(reply to: " + t + ")"));
    send(AEND);
  }
  check("C: exactly three onUser calls", got.user.length === 3, got.user);
  check("C: distinct, in order", JSON.stringify(got.user) === JSON.stringify(turns), got.user);
}

// ═══ D. replayed user_message within a turn ═══
{
  const { got, send } = mk();
  send(U("Do you remember me?", false));
  send(U("Do you remember me?", false));   // Hume re-delivers (reconnect / retry)
  check("D: a replayed final within the same turn -> onUser ONCE", got.user.length === 1, got.user);
  send(A("Of course I do."));
  send(AEND);
  send(U("Do you remember me?", false));   // NEW turn, same words -> allowed
  check("D: same words in a NEW turn -> onUser fires again", got.user.length === 2, got.user);
}

// ═══ E. bootstrap / prosody never reach onUser ═══
{
  const { got, send } = mk();
  send(U("Speak your greeting to the user.", false));
  check("E: bootstrap text -> no onUser", got.user.length === 0, got.user);
  send(U("that is wild {very slightly amused, calm}", false));
  check("E: prosody-tail stripped, onUser gets clean text",
        got.user.length === 1 && got.user[0] === "that is wild", got.user);
}

console.log();
console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
process.exit(fails ? 1 : 0);
