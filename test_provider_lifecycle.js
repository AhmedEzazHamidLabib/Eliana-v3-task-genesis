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

  console.log();
  console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
  process.exit(fails ? 1 : 0);
})();
