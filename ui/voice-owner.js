/* ELIANA V-Model — the ONE authoritative voice-turn owner (pure).
 *
 * Every live voice turn has exactly one input owner and one output owner,
 * derived ONLY from the user's provider choice + real engine state — never
 * from decorative UI. The hard invariants (CHECKPOINT 2B.3):
 *
 *   provider == "hume"
 *     -> input  = "hume"  (only while the Hume session is actually running)
 *     -> output = "hume"  (only while running)
 *     -> browser SpeechRecognition MUST NOT run or submit a turn
 *     -> ElevenLabs MUST NOT be invoked
 *
 *   provider == "elevenlabs"
 *     -> input  = "browser_stt"
 *     -> output = "elevenlabs"
 *     -> Hume resources = zero
 *
 *   provider == "off"
 *     -> input  = "browser_stt" (STT still allowed; no spoken reply)
 *     -> output = "off"
 *
 * `computeVoiceOwner(state)` returns { provider, input, output, humeShouldRun,
 * srShouldRun, elevenAllowed }. It is the single source of truth every gate in
 * ui/app.js reads.
 *
 * require()-able in Node for test_voice_owner.js.
 */
(function (root) {
  "use strict";

  function computeVoiceOwner(s) {
    s = s || {};
    const provider = (s.provider === "hume" || s.provider === "elevenlabs") ? s.provider : "off";
    const micWanted = !!s.micWantedByUser;
    const hasSR = !!s.hasSR;

    if (provider === "hume") {
      const live = !!s.humeRunning;
      return {
        provider: "hume",
        // Hume owns input ONLY when its session is genuinely live. When it is
        // starting / errored, input is "none" — browser SR never fills in.
        input: (micWanted && live) ? "hume" : "none",
        output: live ? "hume" : "off",
        humeShouldRun: micWanted,     // we want a Hume session iff the mic is wanted
        srShouldRun: false,           // NEVER browser SpeechRecognition under Hume
        elevenAllowed: false,         // NEVER ElevenLabs under Hume
      };
    }

    if (provider === "elevenlabs") {
      return {
        provider: "elevenlabs",
        input: (micWanted && hasSR) ? "browser_stt" : "none",
        output: (!!s.ttsWanted && !!s.elevenAvailable) ? "elevenlabs" : "off",
        humeShouldRun: false,
        srShouldRun: micWanted && hasSR,
        elevenAllowed: true,
      };
    }

    // off — the mic can still capture (browser STT) for a text turn, but nothing speaks
    return {
      provider: "off",
      input: (micWanted && hasSR) ? "browser_stt" : "none",
      output: "off",
      humeShouldRun: false,
      srShouldRun: micWanted && hasSR,
      elevenAllowed: false,
    };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { computeVoiceOwner };
  else root.computeVoiceOwner = computeVoiceOwner;
})(typeof window !== "undefined" ? window : globalThis);
