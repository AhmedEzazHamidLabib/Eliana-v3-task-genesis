/* CHECKPOINT 2B.3 — the ONE authoritative voice-turn owner (ui/voice-owner.js).
 *
 * Hard invariants:
 *   - Hume selected  -> browser STT + ElevenLabs are BOTH forbidden
 *   - ElevenLabs selected -> Hume resources = zero
 *   - one turn can never have two output owners
 *
 *   run:  node test_voice_owner.js
 */
"use strict";
const { computeVoiceOwner } = require("./ui/voice-owner.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// ── HUME provider ────────────────────────────────────────────────────────────
{
  const live = computeVoiceOwner({ provider: "hume", micWantedByUser: true, ttsWanted: true,
    hasSR: true, humeRunning: true, elevenAvailable: true });
  check("hume live: input_owner == hume", live.input === "hume", live);
  check("hume live: output_owner == hume", live.output === "hume");
  check("hume live: browser SR forbidden", live.srShouldRun === false);
  check("hume live: ElevenLabs forbidden even though eleven is available", live.elevenAllowed === false);
}
{
  const starting = computeVoiceOwner({ provider: "hume", micWantedByUser: true, ttsWanted: true,
    hasSR: true, humeRunning: false, elevenAvailable: true });
  check("hume starting: input_owner == none (SR never fills in)", starting.input === "none", starting);
  check("hume starting: output_owner == off", starting.output === "off");
  check("hume starting: humeShouldRun (mic wanted)", starting.humeShouldRun === true);
  check("hume starting: browser SR still forbidden", starting.srShouldRun === false);
  check("hume starting: ElevenLabs still forbidden", starting.elevenAllowed === false);
}
{
  const micOff = computeVoiceOwner({ provider: "hume", micWantedByUser: false, ttsWanted: true,
    hasSR: true, humeRunning: true, elevenAvailable: true });
  check("hume mic off: input_owner == none", micOff.input === "none");
  check("hume mic off: humeShouldRun == false", micOff.humeShouldRun === false);
}

// ── ELEVENLABS provider ──────────────────────────────────────────────────────
{
  const el = computeVoiceOwner({ provider: "elevenlabs", micWantedByUser: true, ttsWanted: true,
    hasSR: true, humeRunning: true /* stale! */, elevenAvailable: true });
  check("elevenlabs: input_owner == browser_stt", el.input === "browser_stt", el);
  check("elevenlabs: output_owner == elevenlabs", el.output === "elevenlabs");
  check("elevenlabs: humeShouldRun == false (Hume resources = zero) even if a stale session reads running",
        el.humeShouldRun === false);
  check("elevenlabs: srShouldRun == true", el.srShouldRun === true);
  check("elevenlabs: elevenAllowed == true", el.elevenAllowed === true);
}
{
  const noTts = computeVoiceOwner({ provider: "elevenlabs", micWantedByUser: true, ttsWanted: false,
    hasSR: true, elevenAvailable: true });
  check("elevenlabs, spoken-replies off: output_owner == off", noTts.output === "off");
  check("elevenlabs, spoken-replies off: input still browser_stt", noTts.input === "browser_stt");
}
{
  const noKey = computeVoiceOwner({ provider: "elevenlabs", micWantedByUser: true, ttsWanted: true,
    hasSR: true, elevenAvailable: false });
  check("elevenlabs not configured: output_owner == off", noKey.output === "off");
}

// ── OFF provider ─────────────────────────────────────────────────────────────
{
  const off = computeVoiceOwner({ provider: "off", micWantedByUser: true, ttsWanted: true,
    hasSR: true, humeRunning: false, elevenAvailable: true });
  check("off: output_owner == off", off.output === "off");
  check("off: input_owner == browser_stt (STT allowed, no spoken reply)", off.input === "browser_stt");
  check("off: humeShouldRun == false", off.humeShouldRun === false);
  check("off: elevenAllowed == false", off.elevenAllowed === false);
}
{
  const off = computeVoiceOwner({ provider: "off", micWantedByUser: false, hasSR: true });
  check("off, mic off: input_owner == none", off.input === "none");
}

// ── corrupt / missing provider -> treated as off (loadProvider handles the
//    Hume default; the owner module is defensive) ──
{
  const c = computeVoiceOwner({ provider: "banana", micWantedByUser: true, hasSR: true });
  check("corrupt provider -> off semantics", c.provider === "off" && c.output === "off");
}

// ── one turn can never have two output owners ────────────────────────────────
for (const p of ["hume", "elevenlabs", "off"]) {
  for (const mic of [true, false]) {
    for (const run of [true, false]) {
      const o = computeVoiceOwner({ provider: p, micWantedByUser: mic, ttsWanted: true,
        hasSR: true, humeRunning: run, elevenAvailable: true });
      const outs = ["hume", "elevenlabs", "off"].filter(x => o.output === x);
      check(`single output owner (${p}/mic=${mic}/run=${run}) -> "${o.output}"`, outs.length === 1);
      if (o.provider === "hume") check(`  hume never allows eleven (${p}/mic=${mic}/run=${run})`, o.elevenAllowed === false);
      if (o.provider !== "hume") check(`  non-hume never wants Hume (${p}/mic=${mic}/run=${run})`, o.humeShouldRun === false);
    }
  }
}

console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
process.exit(fails ? 1 : 0);
