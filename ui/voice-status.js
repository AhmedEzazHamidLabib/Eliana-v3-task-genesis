/* ELIANA V-Model — voice status-pill label logic (pure).
 *
 * INPUT state (mic / recognizer) and OUTPUT state (what Eliana's voice is doing)
 * are computed independently in ui/app.js; this decides what the ONE pill shows
 * from both, so a recognizer restart can never make the pill read "· starting"
 * while Eliana is audibly speaking (CHECKPOINT 2B.2 §6).
 *
 *   voicePill({ provider:"elevenlabs", micWanted:true,
 *               input:"starting", output:"speaking" })
 *     -> { label: "ElevenLabs · speaking", cls: "eleven-live", kind: "output" }
 *
 * require()-able in Node for test_voice_status.js.
 */
(function (root) {
  "use strict";

  const PROV = { hume: "Hume", elevenlabs: "ElevenLabs", off: "Off" };

  // provider: "hume" | "elevenlabs" | "off"
  // micWanted: boolean (the user's global listening intent)
  // input:  "off" | "starting" | "listening" | "error"
  // output: "off" | "idle" | "generating" | "speaking" | "error"
  function voicePill({ provider, micWanted, input, output }) {
    const name = PROV[provider] || "Off";

    // 1. OUTPUT wins whenever Eliana is producing speech — a recognizer cycling
    //    in the background must not relabel the pill.
    if (provider !== "off" && (output === "speaking" || output === "generating")) {
      return {
        kind: "output",
        label: name + " · " + (output === "speaking" ? "speaking" : "responding"),
        cls: provider === "hume" ? "hume-live" : "eleven-live",
      };
    }

    // 2. mic engaged, Eliana not speaking -> INPUT state.
    if (micWanted && provider !== "off") {
      const word = { starting: "starting", listening: "listening", error: "error", off: "off" }[input] || "starting";
      return {
        kind: "input",
        label: name + " · " + word,
        cls: input === "listening" ? (provider === "hume" ? "hume-live" : "eleven-live")
          : input === "error" ? "prov-degraded" : "hume-cfg",
      };
    }

    // 3. idle — provider-only label.
    if (provider === "hume") {
      if (output === "error") return { kind: "output", label: "Hume ✕", cls: "prov-degraded" };
      return { kind: "idle", label: "Hume · idle", cls: "hume-cfg" };
    }
    if (provider === "elevenlabs") {
      if (output === "error") return { kind: "output", label: "ElevenLabs ✕", cls: "prov-degraded" };
      return { kind: "idle", label: "ElevenLabs", cls: "hume-cfg" };
    }
    return { kind: "idle", label: "voice off", cls: "prov-off" };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { voicePill };
  else root.voicePill = voicePill;
})(typeof window !== "undefined" ? window : globalThis);
