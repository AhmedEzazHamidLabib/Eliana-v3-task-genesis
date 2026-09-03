/* ELIANA V-Model — global microphone intent coordinator.
 *
 * ONE authoritative semantic user intent — `micWantedByUser` — independent of
 * which voice provider / input engine is active. Provider switching preserves
 * it: switching stops the old input engine and starts the new one iff the
 * intent is still on. The user never re-clicks the mic just because the
 * provider changed.
 *
 *   const vi = createVoiceIntent({
 *     getProvider: () => "hume" | "elevenlabs" | "off",
 *     hasSR:       () => !!window.SpeechRecognition,      // browser STT available?
 *     startHume:   () => {...},   // open the Hume EVI session (idempotent)
 *     stopHume:    () => {...},   // dispose the Hume EVI session
 *     enableSR:    () => {...},   // micSession.enableMic()
 *     disableSR:   () => {...},   // micSession.disableMic()
 *     onChange:    (state) => {}, // re-render UI
 *   });
 *   vi.set(true) / vi.toggle() / vi.onProviderChange({engineChanged})
 *
 * Loaded before ui/app.js; require()-able in Node for test_mic_intent.js.
 */
(function (root) {
  "use strict";

  function createVoiceIntent(d) {
    d = d || {};
    const getProvider = d.getProvider || (() => "off");
    const hasSR = d.hasSR || (() => true);
    const startHume = d.startHume || (() => {});
    const stopHume = d.stopHume || (() => {});
    const enableSR = d.enableSR || (() => {});
    const disableSR = d.disableSR || (() => {});
    const onChange = d.onChange || (() => {});

    let micWantedByUser = false;

    // route the CURRENT intent to the CURRENT input engine (safe any time)
    function apply() {
      if (!micWantedByUser) return;
      if (getProvider() === "hume") startHume();
      else if (hasSR()) enableSR();
      // provider "off" or no SR: intent stays on but nothing can listen
    }

    function stopAll() {
      stopHume();
      disableSR();
    }

    const api = {
      get wanted() { return micWantedByUser; },

      set(want) {
        want = !!want;
        if (want === micWantedByUser) {
          if (want) apply();               // re-assert (e.g. after an error)
          onChange(api.snapshot());
          return;
        }
        micWantedByUser = want;
        if (want) apply(); else stopAll();
        onChange(api.snapshot());
      },

      toggle() { api.set(!micWantedByUser); },

      // called by setVoiceProvider AFTER the provider has changed. The caller
      // has already disposed the outgoing output; here we (re)start the input
      // engine for the new provider iff the intent is still on AND the input
      // engine actually changed. `engineChanged` is false for off<->elevenlabs
      // (both use browser SR) so a running recognition just keeps going.
      onProviderChange(opts) {
        opts = opts || {};
        if (micWantedByUser && opts.engineChanged) apply();
        onChange(api.snapshot());
      },

      snapshot() { return { micWantedByUser, provider: getProvider() }; },
    };
    return api;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { createVoiceIntent };
  else root.createVoiceIntent = createVoiceIntent;
})(typeof window !== "undefined" ? window : globalThis);
