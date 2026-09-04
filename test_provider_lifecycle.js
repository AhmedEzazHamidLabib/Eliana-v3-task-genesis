/* CHECKPOINT 2B.7 TASK 4 — ElevenLabs <-> Hume provider switching.
 *
 *  - mic-session.suspendHardware() releases the mic HARDWARE but NEVER touches
 *    the durable user intent S.micWanted (the "switch = mic off" bug).
 *  - voice-intent carries micWantedByUser across a hume<->elevenlabs<->hume
 *    round trip: it stays true and the right engine restarts each time.
 *  - HumeVoice.stop() then start() again works (restartable) — and reset()
 *    recovers a wedged state.  Repeated switches leak nothing.
 *
 *   run:  node test_provider_lifecycle.js
 */
"use strict";
const g = global; g.window = g;
if (typeof g.location === "undefined") g.location = { search: "" };
if (typeof g.localStorage === "undefined") g.localStorage = { getItem: () => null, setItem() {} };
g.requestAnimationFrame = g.requestAnimationFrame || ((fn) => setTimeout(fn, 16));
g.cancelAnimationFrame = g.cancelAnimationFrame || ((id) => clearTimeout(id));

const { createVoiceIntent } = require("./ui/voice-intent.js");
const { createMicSession } = require("./ui/mic-session.js");
const { HumeVoice } = require("./ui/hume-voice.js");

let fails = 0;
function check(name, cond, extra) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : ""));
}

// ═══ 1. suspendHardware keeps the intent ═══
{
  let recogRunning = false;
  const ms = createMicSession({
    graceMs: 10,
    startRecognition: () => { recogRunning = true; },
    stopRecognition: () => { recogRunning = false; },
    submitTurn: () => {},
    onChange: () => {},
    log: () => {},
  });
  ms.enableMic();
  ms.recognitionStarted();
  check("1: enableMic -> micWanted true", ms.micWanted === true);
  ms.suspendHardware();
  check("1: suspendHardware -> recognition stopped", recogRunning === false);
  check("1: suspendHardware -> micWanted STILL true (intent preserved)", ms.micWanted === true);
  ms.disableMic();
  check("1: disableMic -> micWanted false (explicit user off)", ms.micWanted === false);
}

// ═══ 2. voice-intent round trip hume -> elevenlabs -> hume -> elevenlabs -> hume ═══
{
  const log = [];
  let provider = "hume";
  const vi = createVoiceIntent({
    getProvider: () => provider,
    hasSR: () => true,
    startHume: () => log.push("startHume"),
    stopHume: () => log.push("stopHume"),
    enableSR: () => log.push("enableSR"),
    disableSR: () => log.push("disableSR"),
    onChange: () => {},
  });
  vi.set(true);
  check("2: hume + mic ON -> startHume", log.includes("startHume"));
  const seq = ["elevenlabs", "hume", "elevenlabs", "hume"];
  for (const p of seq) {
    log.length = 0;
    provider = p;
    vi.onProviderChange({ engineChanged: true });
    check("2: -> " + p + " : intent still ON", vi.wanted === true);
    check("2: -> " + p + " : " + (p === "hume" ? "startHume" : "enableSR"),
      log.includes(p === "hume" ? "startHume" : "enableSR"), log);
  }
  check("2: after the whole round trip, micWantedByUser === true", vi.wanted === true);
}

// ═══ 3. HumeVoice stop() -> start() is restartable; reset() recovers a wedge ═══
(async () => {
  const v = new HumeVoice();
  v.h = { onError: () => {}, onClose: () => {}, onPhase: () => {}, onLevel: () => {},
          onUser: () => {}, onPartial: () => {}, onAssistant: () => {}, onDegraded: () => {}, onMeta: () => {} };

  // stop() from a clean idle state must leave it restartable
  v.stop();
  check("3: after stop(), _closing is cleared (not stuck true)", v._closing === false, { closing: v._closing });
  check("3: after stop(), _starting is false", v._starting === false);
  check("3: after stop(), state is idle", v.state === "idle");
  check("3: after stop(), isRunning() false", v.isRunning() === false);

  // simulate a wedged half-start
  v._starting = true;
  v.state = "error";
  v.reset();
  check("3: reset() clears _starting", v._starting === false);
  check("3: reset() -> state idle", v.state === "idle");
  check("3: reset() -> restartable (guard would not early-return)",
        !(v.running || v._starting));

  // repeated stop/reset cycles never accumulate state
  for (let i = 0; i < 5; i++) { v.stop(); v.reset(); }
  check("3: 5x stop/reset -> still idle, not running, not starting",
        v.state === "idle" && !v.running && !v._starting);
  check("3: no leaked ws / mic / audioCtx handles",
        v.ws === null && v.micStream === null && v.audioCtx === null);

  // ═══ 4. TASK 8/9 — a LATE browser-SR onend after suspendHardware() must
  //         NOT auto-restart recognition (the real "competes with Hume's own
  //         getUserMedia" race this checkpoint found and closed) ═══
  {
    let startCount = 0;
    const ms2 = createMicSession({
      graceMs: 10,
      startRecognition: () => { startCount++; },
      stopRecognition: () => {},
      submitTurn: () => {},
      onChange: () => {},
      log: () => {},
    });
    ms2.enableMic();
    ms2.recognitionStarted();
    check("4: baseline — recognition running, mic wanted", ms2.micWanted === true);
    startCount = 0;
    // provider switch: stop the OLD engine's hardware (mic intent untouched)
    ms2.suspendHardware();
    check("4: suspendHardware -> snapshot reports suspended=true", ms2.snapshot().suspended === true);
    check("4: micWanted still true (intent preserved)", ms2.micWanted === true);
    // the browser's ACTUAL onend for the old recognition arrives LATE — after
    // suspendHardware() already ran (this is the real observed race: Chrome's
    // SpeechRecognition.onend can fire well after abort() is called)
    ms2.recognitionEnded();
    check("4: a LATE onend after suspendHardware() must NOT restart recognition",
          startCount === 0, `startRecognition called ${startCount} time(s)`);

    // now the OTHER provider (or the same one) is armed again -> must resume
    ms2.enableMic();
    check("4: enableMic() clears suspended", ms2.snapshot().suspended === false);
    check("4: enableMic() DOES (re)start recognition once armed", startCount === 1, startCount);
  }

  // ═══ 5. TASK 9 — full hume -> eleven -> hume production callback ORDER,
  //         including a delayed SpeechRecognition onend, never corrupts state.
  //         Mirrors ui/app.js setVoiceProvider(): the OUTGOING engine's
  //         hardware is stopped EXPLICITLY by the caller BEFORE
  //         voiceIntent.onProviderChange() starts the incoming one —
  //         voice-intent.js itself only ever STARTS an engine, never stops one. ═══
  {
    let humeStartCount = 0, srStartCount = 0;
    const ms3 = createMicSession({
      graceMs: 10,
      startRecognition: () => { srStartCount++; },
      stopRecognition: () => {},
      submitTurn: () => {},
      onChange: () => {},
      log: () => {},
    });
    let provider3 = "hume";
    const vi3 = createVoiceIntent({
      getProvider: () => provider3,
      hasSR: () => true,
      startHume: () => { humeStartCount++; },
      stopHume: () => {},
      enableSR: () => ms3.enableMic(),
      disableSR: () => ms3.suspendHardware(),
      onChange: () => {},
    });
    vi3.set(true);
    check("5: hume + mic on -> startHume", humeStartCount === 1);

    // switch to ElevenLabs (app.js: stop the outgoing engine, THEN onProviderChange)
    provider3 = "elevenlabs";
    vi3.onProviderChange({ engineChanged: true });
    check("5: -> elevenlabs: SR armed", srStartCount === 1 && ms3.snapshot().suspended === false);
    ms3.recognitionStarted();   // the browser actually starts the SR session

    // switch BACK to hume: app.js explicitly suspends the outgoing SR
    // hardware FIRST (this is what setVoiceProvider actually does), THEN
    // starts Hume via onProviderChange.
    ms3.suspendHardware();
    srStartCount = 0;
    provider3 = "hume";
    vi3.onProviderChange({ engineChanged: true });
    check("5: -> hume: humeStart called again", humeStartCount === 2);
    check("5: -> hume: SR left suspended", ms3.snapshot().suspended === true);

    // the OLD ElevenLabs-era SpeechRecognition's onend arrives LATE, after
    // Hume has already been asked to start (the exact production race)
    ms3.recognitionEnded();
    check("5: delayed SR onend after re-entering Hume -> no SR restart",
          srStartCount === 0, srStartCount);
    check("5: micWanted still true throughout the whole round trip", vi3.wanted === true);
  }

  console.log();
  console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
  process.exit(fails ? 1 : 0);
})();
