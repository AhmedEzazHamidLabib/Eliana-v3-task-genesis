/* Regression tests — voicefix: browser mic ownership + transcript-stability endpointing.
 *
 * Unit-tests ui/mic-session.js (createMicSession) with a fake clock. Endpointing
 * is driven by TRANSCRIPT STABILITY + SILENCE, never by SpeechRecognition.onend /
 * isFinal / an engine restart.
 *
 *   A. interim-only transcript that never gets an isFinal / onend still submits
 *      after ~1s of silence  (the "pending preview hangs forever" bug)
 *   B. repeated identical partial callbacks cannot hold a turn pending forever  (#10)
 *   C. a 0.5-0.8s mid-sentence pause stays ONE turn                              (#9)
 *   D. mic manually OFF stays OFF (WS state / TTS end / recog onend can't flip it) (#3)
 *   E. Spoken Replies ON while mic OFF — independent concepts                    (#6)
 *   F. no duplicate submission for one spoken turn; a new turn after the reply
 *      submits once more                                                        (#7,#8)
 *   G. endTurnNow (press-hold release) submits immediately, no grace
 *   H. greeting-control text / prosody annotations are stripped before submit   (#11)
 *
 * Bootstrap / CLM boundary (server side) is test_voicefix.py.
 *   run:  node test_voicefix.js
 */
"use strict";
const { createMicSession } = require("./ui/mic-session.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// deterministic fake clock: timers fire only when we advance(); now() tracks it.
function makeClock() {
  let now = 0, seq = 1;
  const timers = new Map();
  return {
    now: () => now,
    setTimer(fn, ms) { const id = seq++; timers.set(id, { at: now + ms, fn }); return id; },
    clearTimer(id) { timers.delete(id); },
    advance(ms) {
      now += ms;
      for (const [id, t] of [...timers.entries()].sort((a, b) => a[1].at - b[1].at)) {
        if (t.at <= now) { timers.delete(id); t.fn(); }
      }
    },
    pending() { return timers.size; },
  };
}

// tiny stand-in for ui/hume-voice.js cleanTranscript (bootstrap + prosody strip)
const BOOT = /^\s*(?:please\s+)?(?:speak your greeting to the user|say hello to the user|greet the user)\s*[.!]?\s*/i;
const sanitize = (s) => (s || "").replace(BOOT, "").replace(/\s*\{[^{}]*\b(?:calm|bored|slightly)\b[^{}]*\}\s*[.!?]*\s*$/i, "").trim();

function harness(opts = {}) {
  const clock = makeClock();
  const log = { starts: 0, stops: 0, submits: [] };
  const s = createMicSession({
    graceMs: opts.graceMs != null ? opts.graceMs : 1000,
    setTimer: clock.setTimer, clearTimer: clock.clearTimer, now: clock.now,
    sanitize: opts.sanitize,
    startRecognition: () => { log.starts++; },
    stopRecognition: () => { log.stops++; },
    submitTurn: (t) => log.submits.push(t),
  });
  return { s, clock, log };
}

// ═══════ A. interim-only, no isFinal, no onend -> still submits on silence ═══════
{
  const { s, clock, log } = harness();
  s.enableMic();
  check("A: enableMic starts recognition", log.starts === 1);
  s.recognitionStarted();
  // Chrome delivers the whole utterance as INTERIM text and never marks it final
  s.recognitionResult("", "Hello, how are you today?");
  check("A: a silence timer is armed on the transcript change", clock.pending() === 1);
  check("A: nothing submitted yet", log.submits.length === 0);
  // NO onend, NO isFinal — just silence
  clock.advance(1000);
  check("A: after ~1s of silence the interim candidate is submitted exactly once",
        log.submits.length === 1 && log.submits[0] === "Hello, how are you today?", log.submits);
  check("A: recognition was never required to stop", log.stops === 0);
}

// ═══════ B. repeated identical partials can't hold it open forever (#10) ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("", "Hello how are you today");
  for (let i = 0; i < 20; i++) {
    clock.advance(200);                       // 4s total, well past the grace
    s.recognitionResult("", "Hello how are you today");   // SAME normalized text again
  }
  check("B: identical partials do NOT keep restarting the silence timer -> it fired",
        log.submits.length === 1, log.submits);
  check("B: the submit is the stable candidate", log.submits[0] === "Hello how are you today");
}

// ═══════ C. a 0.5-0.8s mid-sentence pause stays ONE turn (#9) ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("Do you think I'm doing the greeting test", "");
  clock.advance(500);                         // 0.5s pause — Chrome ends the session
  s.recognitionEnded();
  check("C: onend mid-utterance does NOT submit", log.submits.length === 0);
  check("C: the silence timer keeps counting (not reset by onend)", clock.pending() === 1);
  check("C: recognition auto-restarts", log.starts === 2);
  s.recognitionStarted();                     // fresh engine session
  check("C: an engine restart does NOT reset the silence clock", clock.pending() === 1);
  clock.advance(300);                         // 0.8s total since last speech — user resumes now
  s.recognitionResult("just to test your patience?", "");
  check("C: resumed speech re-arms the silence timer", clock.pending() === 1 && log.submits.length === 0);
  clock.advance(1000);
  check("C: ONE submit, the WHOLE sentence joined", log.submits.length === 1
        && log.submits[0] === "Do you think I'm doing the greeting test just to test your patience?", log.submits);
}

// ═══════ C2. mid-sentence pause where the first half was INTERIM only ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("", "What is the capital");   // interim, never finalized
  clock.advance(600);
  s.recognitionEnded();                              // engine ends -> interim folded into buffer
  s.recognitionStarted();
  s.recognitionResult("of France", "");              // resumed speech, new session
  clock.advance(1000);
  check("C2: the interim first half is NOT lost across the pause", log.submits.length === 1
        && log.submits[0] === "What is the capital of France", log.submits);
}

// ═══════ C3. engine restart re-hears words -> no duplication ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("", "tell me about the ocean");
  s.recognitionEnded();                              // interim -> buffer
  s.recognitionStarted();
  s.recognitionResult("", "the ocean and how deep it goes");   // re-heard "the ocean" + continued
  clock.advance(1000);
  check("C3: overlap merged, not duplicated", log.submits.length === 1
        && log.submits[0] === "tell me about the ocean and how deep it goes", log.submits);
}

// ═══════ D. mic manually OFF stays OFF (#3) ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("half a sentence", "");
  s.disableMic();                             // explicit user OFF
  check("D: disableMic stops recognition + drops the buffer + kills timers",
        log.stops === 1 && s.recognizing === false && s.micWanted === false && clock.pending() === 0);
  const startsAtOff = log.starts;
  s.recognitionEnded();                       // late onend
  s.recognitionResult("more words", "");      // late result
  s.ttsEnded();                               // Eliana finished speaking
  s.snapshot();                               // a WS render
  clock.advance(5000);
  check("D: nothing restarts the mic while OFF", log.starts === startsAtOff);
  check("D: no submission from the discarded half-sentence", log.submits.length === 0);
  check("D: mic stays OFF until an explicit enableMic()", s.micWanted === false);
  s.enableMic();
  check("D: explicit enableMic re-arms + restarts recognition",
        s.micWanted === true && log.starts === startsAtOff + 1);
}

// ═══════ E. Spoken Replies ON while mic OFF — independent (#6) ═══════
{
  const { s, clock, log } = harness();
  s.ttsStarted();
  check("E: Eliana can speak with the mic OFF", s.ttsSpeaking === true && s.micWanted === false);
  s.ttsEnded();
  check("E: after Eliana speaks, mic is STILL off (no auto-arm)",
        s.ttsSpeaking === false && s.micWanted === false && log.starts === 0);
  s.enableMic(); s.recognitionStarted();
  s.ttsStarted();
  check("E: TTS starting stops the live recognition", s.recognizing === false && log.stops === 1);
  s.ttsEnded();
  check("E: TTS ending resumes recognition ONLY because micWanted is true",
        log.starts === 2 && s.micWanted === true);
}

// ═══════ F. no dup submit; a new turn after the reply submits again (#7,#8) ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("open mafia please", "");
  clock.advance(1000);                        // silence -> submit #1
  check("F: one submit after the silence grace", log.submits.length === 1);

  s.recognitionResult("open mafia please", "");   // trailing echo, same activation
  s.recognitionEnded();
  s.recognitionError("aborted");
  clock.advance(3000);
  check("F: trailing echo on the same activation is ignored (still one submit)",
        log.submits.length === 1, log.submits);

  // Eliana replies, then the user speaks again WITHOUT toggling the mic
  s.ttsStarted(); s.ttsEnded();
  s.recognitionStarted();                     // fresh activation
  s.recognitionResult("thanks", "");
  clock.advance(1000);
  check("F: a new sentence after the reply submits once more (mic never toggled)",
        log.submits.length === 2 && log.submits[1] === "thanks", log.submits);
}

// ═══════ G. endTurnNow (press-hold release) — immediate, no grace ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("quick question", "");
  s.endTurnNow(false);
  check("G: submits immediately, no grace wait", log.submits.length === 1 && log.submits[0] === "quick question");
  check("G: mic ends up OFF", s.micWanted === false);
  clock.advance(3000);
  check("G: no second submit", log.submits.length === 1);
}

// ═══════ H. greeting-control text / prosody stripped before submit (#11) ═══════
{
  const { s, clock, log } = harness({ sanitize });
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("", "Speak your greeting to the user. Hello, how are you? {slightly calm}");
  clock.advance(1000);
  check("H: bootstrap prefix + prosody tail removed, only real speech submitted",
        log.submits.length === 1 && log.submits[0] === "Hello, how are you?", log.submits);

  // pure control text alone -> nothing submitted
  const h2 = harness({ sanitize });
  h2.s.enableMic(); h2.s.recognitionStarted();
  h2.s.recognitionResult("", "Speak your greeting to the user.");
  h2.clock.advance(2000);
  check("H: pure control text alone never submits", h2.log.submits.length === 0, h2.log.submits);
}

// ═══════ I. restart backoff — a mic that can't start must not spin forever ═══════
{
  const { s, clock, log } = harness();
  s.enableMic();
  // simulate SpeechRecognition that ends immediately with no result, 6 times
  for (let i = 0; i < 6; i++) { s.recognitionStarted(); s.recognitionEnded(); }
  const startsBefore = log.starts;
  check("I: after ~4 hollow starts the engine stops being hammered",
        s._internals().cooldownUntil > clock.now(), s._internals());
  clock.advance(200);
  s.recognitionEnded();                       // stray late event during cooldown
  check("I: no restart during the cooldown", log.starts === startsBefore, { before: startsBefore, after: log.starts });
  clock.advance(5000);                        // cooldown elapses -> one retry
  check("I: exactly one retry after the cooldown", log.starts === startsBefore + 1);

  // a hard permission error backs off HARD and an explicit enableMic clears it
  s.recognitionStarted(); s.recognitionError("not-allowed");
  check("I: 'not-allowed' -> long cooldown, no immediate restart",
        s._internals().cooldownUntil > clock.now() + 10000);
  s.disableMic(); s.enableMic();
  check("I: explicit re-enable clears the backoff and starts again",
        s._internals().cooldownUntil === 0 && log.starts >= startsBefore + 2);
}

// ═══════ J. a real result resets the hollow-start counter ═══════
{
  const { s, clock, log } = harness();
  s.enableMic();
  s.recognitionStarted(); s.recognitionEnded();   // hollow 1
  s.recognitionStarted(); s.recognitionEnded();   // hollow 2
  s.recognitionStarted(); s.recognitionResult("", "actual speech"); clock.advance(50); s.recognitionEnded();
  s.recognitionStarted(); s.recognitionEnded();   // hollow 1 again (counter was reset)
  check("J: a real result resets the hollow counter (no premature cooldown)",
        s._internals().cooldownUntil <= clock.now(), s._internals());
}

console.log();
console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
process.exit(fails ? 1 : 0);
