/* ELIANA V-Model — MicSession: the browser-speech mic state machine.
 *
 * Loaded before ui/app.js (which wires it to the DOM + SpeechRecognition), and
 * require()-able in Node for test_voicefix.js (it has NO DOM dependency and its
 * timers are injectable).
 *
 * THREE explicitly separate concepts (bug #3 — "mic OFF must stay OFF"):
 *   micWanted    — the USER wants the mic armed. ONLY an explicit user action
 *                  (enableMic / disableMic / toggleMic / endTurnNow) changes it.
 *                  WS / server state, TTS completion, recognition `onend`, and
 *                  voice-engine changes MUST NEVER flip it.
 *   recognizing  — a SpeechRecognition session is running right now.
 *   ttsSpeaking  — Eliana's TTS audio is currently playing.
 *
 * Deterministic endpointing (bug #2 — "a short pause submits an unfinished
 * sentence"): SpeechRecognition.onend is NOT a semantic end-of-turn. Final
 * fragments accumulate in `buffer`; on `onend` we wait out `graceMs` of silence,
 * restarting recognition so resumed speech is appended to the SAME buffer. Only
 * if the silence persists is the turn submitted — exactly once (bug #7).
 */
(function (root) {
  "use strict";

  function createMicSession(deps) {
    const d = deps || {};
    const setTimer = d.setTimer || ((fn, ms) => setTimeout(fn, ms));
    const clearTimer = d.clearTimer || ((id) => clearTimeout(id));
    const graceMs = d.graceMs != null ? d.graceMs : 1000;

    const S = { micWanted: false, recognizing: false, ttsSpeaking: false };
    let buffer = "";           // accumulated FINAL transcript for the OPEN turn
    let interim = "";          // latest interim text (display only)
    let grace = null;          // pending "silence persisted -> submit" timer
    let submittedTurn = false; // the open turn already submitted (dup guard, #7)
    let submits = 0;           // test / telemetry counter

    const clearGrace = () => { if (grace != null) { clearTimer(grace); grace = null; } };
    const snap = () => ({
      micWanted: S.micWanted, recognizing: S.recognizing, ttsSpeaking: S.ttsSpeaking,
      buffering: !!buffer || grace != null, interim, buffer, submits,
    });
    const change = () => { if (d.onChange) d.onChange(snap()); };
    const canRun = () => S.micWanted && !S.recognizing && !S.ttsSpeaking;
    const maybeStart = () => { if (canRun() && d.startRecognition) d.startRecognition(); };
    const stopRecog = () => { S.recognizing = false; if (d.stopRecognition) d.stopRecognition(); };

    function submitOpenTurn() {
      clearGrace();
      const text = buffer.trim();
      buffer = ""; interim = "";
      if (text && !submittedTurn) {
        submittedTurn = true; submits++;
        if (d.submitTurn) d.submitTurn(text);
      }
      change();
    }

    const api = {
      snapshot: snap,
      get micWanted() { return S.micWanted; },
      get recognizing() { return S.recognizing; },
      get ttsSpeaking() { return S.ttsSpeaking; },

      // ── explicit user intent ───────────────────────────────────────────
      enableMic() {
        if (!S.micWanted) { S.micWanted = true; submittedTurn = false; }
        change(); maybeStart();
      },
      // OFF means OFF: stop now, cancel every pending restart/submit, drop the
      // half-spoken buffer, stay off until enableMic() is called again.
      disableMic() {
        S.micWanted = false;
        clearGrace();
        buffer = ""; interim = ""; submittedTurn = false;
        stopRecog();
        change();
      },
      toggleMic() { S.micWanted ? api.disableMic() : api.enableMic(); },
      // user explicitly ends the turn (press-hold release): submit what is
      // buffered NOW, skip the grace. keepArmed=false also disables the mic.
      endTurnNow(keepArmed) {
        submitOpenTurn();
        if (keepArmed) maybeStart(); else api.disableMic();
      },

      // ── SpeechRecognition lifecycle (wired to a live recog in the app) ──
      recognitionStarted() { S.recognizing = true; clearGrace(); change(); },
      recognitionResult(finalDelta, interimText) {
        interim = interimText || "";
        if (finalDelta && finalDelta.trim())
          buffer = (buffer ? buffer + " " : "") + finalDelta.trim();
        clearGrace();                        // still speaking — hold the turn open
        change();
      },
      recognitionEnded() {
        S.recognizing = false; interim = "";
        if (!S.micWanted) { buffer = ""; clearGrace(); change(); return; }
        if (buffer.trim()) {
          // NOT a semantic end-of-turn — wait out the silence grace, and restart
          // recognition so a resumed sentence lands in the SAME buffer.
          clearGrace();
          grace = setTimer(() => { grace = null; submitOpenTurn(); maybeStart(); }, graceMs);
          maybeStart();
        } else {
          maybeStart();                      // nothing said — keep armed
        }
        change();
      },
      recognitionError(err) {
        S.recognizing = false; interim = "";
        if (!S.micWanted) { buffer = ""; clearGrace(); change(); return; }
        if (buffer.trim()) {                  // don't lose already-final words on a blip
          clearGrace();
          grace = setTimer(() => { grace = null; submitOpenTurn(); maybeStart(); }, graceMs);
        }
        maybeStart();
        change();
      },

      // ── TTS lifecycle ──────────────────────────────────────────────────
      ttsStarted() {
        S.ttsSpeaking = true;
        if (S.recognizing) stopRecog();      // never transcribe Eliana's own voice
        change();
      },
      ttsEnded() {
        S.ttsSpeaking = false;
        submittedTurn = false;               // ready for the next spoken turn
        maybeStart();                        // resume listening ONLY if micWanted
        change();
      },

      _internals: () => ({ buffer, interim, grace, submittedTurn, submits }),  // test hook
    };
    return api;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { createMicSession };
  else root.createMicSession = createMicSession;
})(typeof window !== "undefined" ? window : globalThis);
