/* CHECKPOINT 2B — mic-session `keepListeningDuringTts` (barge-in during ElevenLabs).
 *
 * The default (false) preserves the 05a45db invariant: recognition STOPS while
 * Eliana speaks so the mic never transcribes her own voice (self-echo is then a
 * non-issue for the browser-webspeech-only path). The ElevenLabs provider sets
 * it TRUE so the user can barge in; the self-echo guard (tested in
 * test_selfecho.js) drops pure echo, and materially different speech finalizes
 * as a normal turn.
 *
 *   run:  node test_voice_listen_during_tts.js
 */
"use strict";
const { createMicSession } = require("./ui/mic-session.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name +
    (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

function makeClock() {
  let now = 0, seq = 1;
  const timers = new Map();
  return {
    now: () => now,
    setTimer(fn, ms) { const id = seq++; timers.set(id, { at: now + ms, fn }); return id; },
    clearTimer(id) { timers.delete(id); },
    advance(ms) {
      now += ms;
      for (const [id, t] of [...timers.entries()].sort((a, b) => a[1].at - b[1].at))
        if (t.at <= now) { timers.delete(id); t.fn(); }
    },
  };
}

function harness(keepListeningDuringTts) {
  const clock = makeClock();
  const log = { starts: 0, stops: 0, submits: [] };
  const s = createMicSession({
    graceMs: 1000, keepListeningDuringTts, ttsResumeMs: 550,
    setTimer: clock.setTimer, clearTimer: clock.clearTimer, now: clock.now,
    startRecognition: () => { log.starts++; },
    stopRecognition: () => { log.stops++; },
    submitTurn: (t) => log.submits.push(t),
  });
  return { s, clock, log };
}

// ═══════ default (false) — strict 05a45db behaviour preserved ═══════
{
  const { s, clock, log } = harness(false);
  s.enableMic(); s.recognitionStarted();
  check("default: listenDuringTts is false", s._internals().listenDuringTts === false);
  s.ttsStarted();
  check("default: TTS start STOPS the live recognition", log.stops === 1 && s.recognizing === false);
  clock.advance(2000);
  check("default: recognition NEVER restarts while Eliana speaks", log.starts === 1);
  s.ttsEnded();
  check("default: recognition resumes only after TTS (mic still wanted)", log.starts === 2);
}

// ═══════ keepListeningDuringTts:true — clean handoff, then barge-in window ═══════
{
  const { s, clock, log } = harness(true);
  s.enableMic(); s.recognitionStarted();
  s.ttsStarted();
  check("eleven: TTS start STILL stops recognition immediately (clean handoff, skip loud echo)",
        log.stops === 1 && s.recognizing === false);
  clock.advance(300);
  check("eleven: recognition does NOT resume in the first ~300ms", log.starts === 1);
  clock.advance(400);   // past ttsResumeMs=550
  check("eleven: recognition QUIETLY resumes ~550ms in (barge-in window)", log.starts === 2);
  s.recognitionStarted();
  // a genuine barge-in: materially different speech finalizes while she's speaking
  s.recognitionResult("", "actually wait, change the topic");
  clock.advance(1000);
  check("eleven: barge-in speech submits as a normal turn during playback",
        log.submits.length === 1 && log.submits[0] === "actually wait, change the topic", log.submits);
  s.ttsEnded();
  check("eleven: ttsEnded still clears the speaking flag", s.ttsSpeaking === false);
}

// ═══════ ttsEnded before the resume timer fires — no stale restart ═══════
{
  const { s, clock, log } = harness(true);
  s.enableMic(); s.recognitionStarted();
  s.ttsStarted();
  clock.advance(200);              // short reply — ends before ttsResumeMs
  s.ttsEnded();
  const startsAfterEnd = log.starts;
  clock.advance(1000);             // the stale resume timer must NOT fire now
  check("eleven: a resume timer scheduled before ttsEnded does not double-start",
        log.starts === startsAfterEnd);
}

// ═══════ runtime toggle — provider switch flips it ═══════
{
  const { s, clock, log } = harness(false);
  s.enableMic(); s.recognitionStarted();
  s.ttsStarted();
  check("switch: recognition stopped (started false)", log.stops === 1);
  s.setListenDuringTts(true);
  check("switch->eleven: recognition restarts to allow barge-in", log.starts === 2);
  s.recognitionStarted();                        // the engine's onstart fires
  s.setListenDuringTts(false);
  check("switch->hume/off: recognition stops again", log.stops === 2);
  s.ttsEnded();
}

// ═══════ mic OFF still wins over listenDuringTts ═══════
{
  const { s, clock, log } = harness(true);
  s.enableMic(); s.recognitionStarted();
  s.disableMic();
  s.ttsStarted();
  clock.advance(200);
  check("mic OFF: no recognition even with listenDuringTts=true",
        log.starts === 1 && s.recognizing === false);
  s.recognitionResult("", "she is speaking and I am off");
  clock.advance(1200);
  check("mic OFF: nothing submitted", log.submits.length === 0);
}

console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
process.exit(fails ? 1 : 0);
