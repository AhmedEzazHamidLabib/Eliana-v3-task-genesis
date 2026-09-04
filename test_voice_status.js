/* CHECKPOINT 2B.2 §6 — the voice pill: INPUT state and OUTPUT state must not
 * overwrite one another. A recognizer restarting ("starting") while Eliana is
 * audibly speaking must NEVER relabel the pill "· starting".
 *
 *   run:  node test_voice_status.js
 */
"use strict";
const { voicePill } = require("./ui/voice-status.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// ── the real-hardware bug: ELEVENLABS · STARTING while global status = Speaking ──
{
  const p = voicePill({ provider: "elevenlabs", micWanted: true, input: "starting", output: "speaking" });
  check("eleven speaking + recognizer 'starting' -> pill says speaking, NOT starting",
        p.label === "ElevenLabs · speaking" && p.kind === "output", p);
}
{
  const p = voicePill({ provider: "elevenlabs", micWanted: true, input: "listening", output: "speaking" });
  check("eleven speaking + recognizer listening -> still 'speaking'", p.label === "ElevenLabs · speaking");
}
{
  const p = voicePill({ provider: "elevenlabs", micWanted: true, input: "starting", output: "generating" });
  check("eleven generating (pre-first-audio) -> 'responding', not 'starting'",
        p.label === "ElevenLabs · responding" && p.kind === "output", p);
}

// ── mic engaged, Eliana idle -> INPUT state drives the pill ──
{
  const p = voicePill({ provider: "elevenlabs", micWanted: true, input: "listening", output: "idle" });
  check("mic listening, output idle -> 'ElevenLabs · listening'", p.label === "ElevenLabs · listening" && p.kind === "input");
}
{
  const p = voicePill({ provider: "hume", micWanted: true, input: "starting", output: "idle" });
  check("hume connecting -> 'Hume · starting'", p.label === "Hume · starting" && p.cls === "hume-cfg");
}
{
  const p = voicePill({ provider: "hume", micWanted: true, input: "error", output: "error" });
  check("hume input error -> 'Hume · error' (input kind, output not masking it)",
        p.label === "Hume · error" && p.kind === "input", p);
}

// ── mic off ──
{
  const p = voicePill({ provider: "elevenlabs", micWanted: false, input: "off", output: "idle" });
  check("mic off, eleven -> 'ElevenLabs' idle label", p.label === "ElevenLabs" && p.kind === "idle");
}
{
  const p = voicePill({ provider: "elevenlabs", micWanted: false, input: "off", output: "speaking" });
  check("mic off but Eliana still speaking a reply -> 'ElevenLabs · speaking'",
        p.label === "ElevenLabs · speaking" && p.kind === "output", p);
}
{
  const p = voicePill({ provider: "hume", micWanted: false, input: "off", output: "idle" });
  check("mic off, hume -> 'Hume · idle'", p.label === "Hume · idle");
}
{
  const p = voicePill({ provider: "hume", micWanted: false, input: "off", output: "error" });
  check("mic off, hume dropped -> 'Hume ✕'", p.label === "Hume ✕" && p.cls === "prov-degraded");
}
{
  const p = voicePill({ provider: "off", micWanted: false, input: "off", output: "off" });
  check("provider off -> 'voice off'", p.label === "voice off" && p.cls === "prov-off");
}
{
  // provider off never claims to speak even if a stale output value leaks in
  const p = voicePill({ provider: "off", micWanted: true, input: "listening", output: "speaking" });
  check("provider off ignores everything -> 'voice off'", p.label === "voice off");
}

console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
process.exit(fails ? 1 : 0);
