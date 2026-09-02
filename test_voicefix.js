/* Regression tests — voicefix: browser mic ownership + endpointing.
 *
 * Unit-tests ui/mic-session.js (createMicSession) with a fake clock, covering:
 *   4. short pause + resumed speech -> ONE complete USER turn
 *   5. mic manually OFF stays OFF (WS state / TTS end / recog onend can't flip it)
 *   6. Spoken Replies can stay ON while the mic is OFF (independent concepts)
 *   7. no duplicate submission for one spoken turn
 *
 * Bootstrap / CLM boundary (cases 1/2/3) is test_voicefix.py.
 *   run:  node test_voicefix.js
 */
"use strict";
const { createMicSession } = require("./ui/mic-session.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// deterministic fake clock: timers fire only when we advance()
function makeClock() {
  let now = 0, seq = 1;
  const timers = new Map();
  return {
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

function harness(opts = {}) {
  const clock = makeClock();
  const log = { starts: 0, stops: 0, submits: [] };
  const s = createMicSession({
    graceMs: opts.graceMs != null ? opts.graceMs : 1000,
    setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    startRecognition: () => { log.starts++; },
    stopRecognition: () => { log.stops++; },
    submitTurn: (t) => log.submits.push(t),
  });
  return { s, clock, log };
}

// ═══════ 4. short pause + resumed speech -> ONE complete turn ═══════
{
  const { s, clock, log } = harness();
  s.enableMic();                       // user arms the mic
  check("4: enableMic starts recognition", log.starts === 1);
  s.recognitionStarted();
  s.recognitionResult("Do you think I'm doing the greeting test", "");
  s.recognitionEnded();                // a natural pause (SR.onend) — NOT end of turn
  check("4: onend after a pause does NOT submit", log.submits.length === 0);
  check("4: a grace timer is pending + recognition restarted", clock.pending() === 1 && log.starts === 2);

  clock.advance(600);                  // 0.6s of silence — still under the 1s grace
  check("4: still no submit mid-grace", log.submits.length === 0);

  s.recognitionStarted();              // the user resumed talking -> grace cancelled
  check("4: resumed speech cancels the pending submit", clock.pending() === 0);
  s.recognitionResult("just to test your patience?", "");
  s.recognitionEnded();
  clock.advance(1000);                 // now the silence really persists
  check("4: exactly ONE submit after the real silence", log.submits.length === 1, log.submits);
  check("4: the submitted turn is the WHOLE sentence (both fragments joined)",
        log.submits[0] === "Do you think I'm doing the greeting test just to test your patience?",
        log.submits[0]);
}

// ═══════ 5. mic manually OFF stays OFF ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("half a sentence", "");

  s.disableMic();                      // <-- explicit user OFF
  check("5: disableMic stops recognition + drops the buffer",
        log.stops === 1 && s.recognizing === false && s.micWanted === false);
  check("5: no pending restart / submit timer after OFF", clock.pending() === 0);

  const startsAtOff = log.starts;
  // things that previously flipped the mic back on must NOT now:
  s.recognitionEnded();                              // SR.onend arriving late
  s.ttsEnded();                                      // Eliana finished speaking
  s.snapshot();                                      // a WS state push / render
  clock.advance(5000);
  check("5: recognition.onend does NOT restart the mic while OFF", log.starts === startsAtOff);
  check("5: ttsEnded does NOT restart the mic while OFF", log.starts === startsAtOff);
  check("5: mic stays OFF until an explicit enableMic()", s.micWanted === false);
  check("5: no submission from the discarded half-sentence", log.submits.length === 0);

  s.enableMic();                       // the ONLY thing that re-arms it
  check("5: explicit enableMic re-arms + restarts recognition",
        s.micWanted === true && log.starts === startsAtOff + 1);
}

// ═══════ 6. Spoken Replies ON while mic OFF — independent ═══════
{
  // MicSession owns micWanted; ttsWanted lives in app.js and is not this unit's
  // concern. What MUST hold here: a TTS cycle (ttsStarted/ttsEnded) with the mic
  // OFF never arms the mic, and TTS state is tracked separately from mic intent.
  const { s, clock, log } = harness();
  check("6: fresh session — mic off, not speaking", s.micWanted === false && s.ttsSpeaking === false);
  s.ttsStarted();
  check("6: Eliana can speak (ttsSpeaking) with the mic OFF", s.ttsSpeaking === true && s.micWanted === false);
  s.ttsEnded();
  check("6: after Eliana speaks, mic is STILL off (no auto-arm)",
        s.ttsSpeaking === false && s.micWanted === false && log.starts === 0);

  // and with the mic ON, TTS pauses recognition then resumes it (turn-taking)
  s.enableMic(); s.recognitionStarted();
  s.ttsStarted();
  check("6: TTS starting stops the live recognition", s.recognizing === false && log.stops === 1);
  s.ttsEnded();
  check("6: TTS ending resumes recognition ONLY because micWanted is true",
        log.starts === 2 && s.micWanted === true);
}

// ═══════ 7. no duplicate submission for one spoken turn ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("open mafia please", "");
  s.recognitionEnded();
  clock.advance(1000);                 // grace fires -> submit #1
  check("7: one submit after grace", log.submits.length === 1);

  // late / duplicate events that used to double-submit:
  s.recognitionEnded();                // a second onend for the same activation
  clock.advance(2000);
  s.recognitionError("aborted");       // an error after the fact
  clock.advance(2000);
  check("7: still exactly one submit (dup guard holds)", log.submits.length === 1, log.submits);
  check("7: submits counter == 1", s.snapshot().submits === 1);

  // a genuinely NEW turn after Eliana replies is allowed
  s.ttsStarted(); s.ttsEnded();
  s.recognitionStarted();
  s.recognitionResult("thanks", "");
  s.recognitionEnded();
  clock.advance(1000);
  check("7: a new turn after the reply submits once more", log.submits.length === 2 && log.submits[1] === "thanks");
}

// ═══════ extra: endTurnNow (press-hold release) submits immediately + disables ═══════
{
  const { s, clock, log } = harness();
  s.enableMic(); s.recognitionStarted();
  s.recognitionResult("quick question", "");
  s.endTurnNow(false);                 // release: send now, no grace, mic off
  check("hold-release: submits immediately (no grace wait)", log.submits.length === 1 && log.submits[0] === "quick question");
  check("hold-release: mic ends up OFF", s.micWanted === false);
  clock.advance(3000);
  check("hold-release: no second submit", log.submits.length === 1);
}

console.log();
console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
process.exit(fails ? 1 : 0);
