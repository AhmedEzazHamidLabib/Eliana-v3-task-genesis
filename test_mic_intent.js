/* CHECKPOINT 2B.1 — global microphone intent coordinator (ui/voice-intent.js).
 *
 *   run:  node test_mic_intent.js
 */
"use strict";
const { createVoiceIntent } = require("./ui/voice-intent.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name +
    (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

function rig(initialProvider) {
  const log = [];
  let provider = initialProvider;
  let hasSR = true;
  const vi = createVoiceIntent({
    getProvider: () => provider,
    hasSR: () => hasSR,
    startHume: () => log.push("startHume"),
    stopHume: () => log.push("stopHume"),
    enableSR: () => log.push("enableSR"),
    disableSR: () => log.push("disableSR"),
    onChange: () => log.push("change:" + (vi.wanted ? "on" : "off")),
  });
  return {
    vi, log,
    setProvider(p, engineChanged) { provider = p; vi.onProviderChange({ engineChanged }); },
    noSR() { hasSR = false; },
  };
}

// ── A. mic ON with ElevenLabs -> switch to Hume: Hume auto-starts ──
{
  const r = rig("elevenlabs");
  r.vi.set(true);
  check("A: ElevenLabs + mic ON -> enableSR", r.log.includes("enableSR"));
  r.log.length = 0;
  r.setProvider("hume", /*engineChanged*/ true);
  check("A: switch -> Hume auto-starts (no extra mic click)", r.log.includes("startHume"), r.log);
  check("A: browser SR is not (re)started for the Hume provider", !r.log.includes("enableSR"));
}

// ── B. mic ON with Hume -> switch to ElevenLabs: browser SR auto-starts ──
{
  const r = rig("hume");
  r.vi.set(true);
  check("B: Hume + mic ON -> startHume", r.log.includes("startHume"));
  r.log.length = 0;
  r.setProvider("elevenlabs", /*engineChanged*/ true);
  check("B: switch -> browser recognition auto-starts", r.log.includes("enableSR"), r.log);
  check("B: Hume is not restarted", !r.log.includes("startHume"));
}

// ── C. mic OFF -> switching providers starts NOTHING ──
{
  const r = rig("elevenlabs");
  check("C: intent starts off", r.vi.wanted === false);
  r.setProvider("hume", true);
  r.setProvider("elevenlabs", true);
  r.setProvider("off", true);
  check("C: no engine was ever started while the mic is off",
        !r.log.includes("startHume") && !r.log.includes("enableSR"), r.log);
}

// ── D. off<->elevenlabs share browser SR: a running recognition keeps going ──
{
  const r = rig("off");
  r.vi.set(true);
  check("D: Off + mic ON -> enableSR (SR available even with no spoken output)",
        r.log.filter(x => x === "enableSR").length === 1);
  r.log.length = 0;
  r.setProvider("elevenlabs", /*engineChanged*/ false);
  check("D: off -> elevenlabs does NOT stop/restart the running recognition",
        !r.log.includes("disableSR") && !r.log.includes("enableSR"), r.log);
}

// ── E. set(false) stops BOTH engines regardless of provider ──
{
  const r = rig("hume");
  r.vi.set(true);
  r.log.length = 0;
  r.vi.set(false);
  check("E: mic OFF -> stopHume + disableSR",
        r.log.includes("stopHume") && r.log.includes("disableSR"), r.log);
}

// ── F. re-arm: set(false) then set(true) restarts the current engine ──
{
  const r = rig("hume");
  r.vi.set(true); r.log.length = 0;
  r.vi.set(false); r.vi.set(true);
  check("F: re-arm restarts Hume", r.log.filter(x => x === "startHume").length === 1, r.log);
}

// ── G. rapid provider switches while mic ON do not stack engines ──
{
  const r = rig("elevenlabs");
  r.vi.set(true); r.log.length = 0;
  r.setProvider("hume", true);
  r.setProvider("elevenlabs", true);
  r.setProvider("hume", true);
  check("G: exactly one startHume per hume switch (guarded downstream too)",
        r.log.filter(x => x === "startHume").length === 2
        && r.log.filter(x => x === "enableSR").length === 1, r.log);
}

// ── H. no SpeechRecognition + non-Hume provider: intent stays but nothing starts ──
{
  const r = rig("elevenlabs");
  r.noSR();
  r.vi.set(true);
  check("H: no SR -> intent on, enableSR NOT called", r.vi.wanted === true && !r.log.includes("enableSR"));
}

console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
process.exit(fails ? 1 : 0);
