/* ELIANA V-Model — MicSession: the browser-speech mic state machine.
 *
 * Loaded before ui/app.js (which wires it to the DOM + SpeechRecognition), and
 * require()-able in Node for test_voicefix.js (it has NO DOM dependency and its
 * timers + clock are injectable).
 *
 * THREE explicitly separate concepts (bug #3 — "mic OFF must stay OFF"):
 *   micWanted    — the USER wants the mic armed. ONLY an explicit user action
 *                  (enableMic / disableMic / toggleMic / endTurnNow) changes it.
 *                  WS / server state, TTS completion, recognition `onend`, and
 *                  voice-engine changes MUST NEVER flip it.
 *   recognizing  — a SpeechRecognition session is running right now.
 *   ttsSpeaking  — Eliana's TTS audio is currently playing.
 *
 * ENDPOINTING = TRANSCRIPT STABILITY + SILENCE, never recognition lifecycle.
 * `SpeechRecognition.onend` / `isFinal` / an engine restart are NOT semantic
 * end-of-turn signals and MUST NOT drive submission — Chrome frequently keeps a
 * `continuous:false` session alive delivering only INTERIM results and never
 * fires `onend` (or fires it with no final), which is exactly the "pending
 * transcript hangs forever" bug. Instead:
 *
 *   - every SpeechRecognition result updates the candidate = buffer + interim;
 *   - whenever the NORMALIZED candidate actually CHANGES, we (re)start a
 *     ~graceMs silence timer and remember the change time;
 *   - the SAME normalized candidate arriving again does NOT touch the timer
 *     (so a stream of identical partial callbacks can't hold a turn open — #10);
 *   - a recognition restart / `onend` does NOT touch the timer either;
 *   - when the timer fires with a non-empty candidate, we finalize it and
 *     submit exactly once (#7), promoting interim text to final even if the
 *     browser never sent an `isFinal` for it;
 *   - a genuine `isFinal` is used when it comes, but is never required.
 *
 * `utteranceGenerationId` (gen) voids a stale silence-timer callback after a
 * submit / disable / new utterance so a late fire can't double-submit.
 */
(function (root) {
  "use strict";

  function createMicSession(deps) {
    const d = deps || {};
    const setTimer = d.setTimer || ((fn, ms) => setTimeout(fn, ms));
    const clearTimer = d.clearTimer || ((id) => clearTimeout(id));
    const now = d.now || (() => Date.now());
    const graceMs = d.graceMs != null ? d.graceMs : 1000;
    const sanitize = d.sanitize || ((s) => s || "");
    const log = d.log || (() => {});
    // When true, recognition briefly STOPS as Eliana starts speaking (clean
    // "her turn" handoff + skip the loudest echo) then quietly RESUMES after
    // `ttsResumeMs` so the user can barge in. The self-echo guard (sanitize)
    // drops residual echo; materially different speech finalizes as a normal
    // turn. Default false preserves the strict 05a45db "never transcribe
    // Eliana's own voice" behaviour (recognition stays off for the whole reply).
    let listenDuringTts = !!d.keepListeningDuringTts;
    const ttsResumeMs = d.ttsResumeMs != null ? d.ttsResumeMs : 550;
    let ttsResumeTimer = null;

    // `suspended` (2B.8 TASK 9): the hardware was stopped for a PROVIDER
    // SWITCH, not by user intent — `micWanted` is deliberately left
    // untouched (see suspendHardware()). Real bug this closes: a browser
    // SpeechRecognition `onend` can arrive LATE (after suspendHardware() was
    // already called, sometimes after the NEW provider has started acquiring
    // the mic) — recognitionEnded() used to see `micWanted` still true and
    // call maybeStart(), which creates a brand-new SpeechRecognition and
    // calls getUserMedia — directly competing with Hume's own getUserMedia
    // for the microphone device during a switch. `suspended` gates
    // maybeStart() shut until enableMic() (the new engine's own start path)
    // explicitly clears it.
    const S = { micWanted: false, recognizing: false, ttsSpeaking: false, suspended: false };
    let buffer = "";              // accumulated FINAL transcript for the OPEN turn
    let interim = "";             // latest interim tail (promoted to final on silence)
    let candidateNorm = "";       // normalized (buffer+interim) as of the last real CHANGE
    let lastChangeAt = 0;         // timestamp of that change
    let silence = null;           // pending "silence persisted -> finalize" timer
    let submittedTurn = false;    // the open turn already submitted (dup guard, #7)
    let submits = 0;              // test / telemetry counter
    let gen = 0;                  // utteranceGenerationId — bumped to void stale timers
    let activation = 0;           // SpeechRecognition activation counter
    let submittedInActivation = -1;
    // restart backoff — a SpeechRecognition that ends/errors immediately with no
    // result (mic permission denied / no device / a flaky engine) would otherwise
    // spin: start -> onerror -> maybeStart -> start ... After a few hollow starts
    // we cool down instead of hammering the engine.
    const HOLLOW_MS = 400, MAX_HOLLOW = 4, COOLDOWN_MS = 5000;
    let startedAt = 0;
    let gotResultThisActivation = false;
    let hollowStarts = 0;
    let cooldownUntil = 0;
    let cooldownTimer = null;

    const norm = (s) =>
      (s || "").toLowerCase().replace(/\s+/g, " ").replace(/[.,!?;:…]+$/g, "").trim();

    // Join two transcript pieces, collapsing any overlap. When a
    // `continuous:false` session ends mid-utterance and restarts, the new
    // session frequently re-hears the last word(s) — a naive append would
    // duplicate ("...the ocean the ocean and its depth"). Merge on the longest
    // word-suffix of `a` that is a word-prefix of `b`.
    function mergeText(a, b) {
      a = (a || "").trim(); b = (b || "").trim();
      if (!a) return b;
      if (!b) return a;
      const na = norm(a), nb = norm(b);
      if (na === nb || na.endsWith(nb)) return a;      // b already contained at the tail
      if (nb.startsWith(na)) return b;                 // b is a superset from the start
      const wa = na.split(" "), wb = nb.split(" ");
      const max = Math.min(wa.length, wb.length);
      for (let k = max; k > 0; k--) {
        if (wa.slice(-k).join(" ") === wb.slice(0, k).join(" ")) {
          const tail = b.split(/\s+/).slice(k).join(" ");
          return tail ? a + " " + tail : a;
        }
      }
      return a + " " + b;
    }

    const candidate = () => mergeText(buffer, interim);

    // A SpeechRecognition session that ends (continuous:false) discards any
    // interim it never marked final. That interim IS real recognized speech, so
    // fold it into the buffer before the engine cycles — otherwise a
    // mid-sentence pause silently drops the first half of the utterance.
    function promoteInterim(why) {
      const it = interim.trim();
      interim = "";
      if (!it) return;
      const merged = mergeText(buffer, it);
      if (merged === buffer) return;                   // nothing new
      buffer = merged;
      log("interim.promoted", { why, buffer });
    }

    const clearSilence = (why) => {
      if (silence != null) { clearTimer(silence); silence = null; log("silence.clear", { why }); }
    };
    const armSilence = (why) => {
      clearSilence("rearm");
      const g = gen;
      lastChangeAt = now();
      silence = setTimer(() => {
        silence = null;
        if (g !== gen) { log("silence.fire.stale", { g, gen }); return; }
        log("silence.fire", { candidate: candidate() });
        finalize("silence");
      }, graceMs);
      log("silence.arm", { why, graceMs, candidate: candidate() });
    };

    const snap = () => ({
      micWanted: S.micWanted, recognizing: S.recognizing, ttsSpeaking: S.ttsSpeaking,
      suspended: S.suspended,             // 2B.8 — hardware suspended for a provider switch
      buffering: !!candidate() || silence != null, interim, buffer, submits,
      micStalled: now() < cooldownUntil,
      everStarted: activation > 0,        // a recognition session has run at least once
    });
    const change = () => { if (d.onChange) d.onChange(snap()); };
    const canRun = () => S.micWanted && !S.suspended && !S.recognizing
      && (listenDuringTts || !S.ttsSpeaking) && now() >= cooldownUntil;
    const maybeStart = () => { if (canRun() && d.startRecognition) { log("recog.start"); d.startRecognition(); } };
    const stopRecog = () => { S.recognizing = false; if (d.stopRecognition) d.stopRecognition(); };

    // Called when a recognition activation ends. If it produced no result and
    // barely lasted, it was hollow (mic unavailable / flaky). Too many in a row
    // -> cool down instead of hammering start(); a timer retries after the cooldown.
    function accountForCycle() {
      const dur = now() - startedAt;
      if (gotResultThisActivation || dur >= HOLLOW_MS) { hollowStarts = 0; return; }
      hollowStarts++;
      if (hollowStarts >= MAX_HOLLOW) {
        hollowStarts = 0;
        cooldownUntil = now() + COOLDOWN_MS;
        log("recog.backoff", { cooldownMs: COOLDOWN_MS, why: "repeated hollow starts — mic unavailable?" });
        if (cooldownTimer != null) clearTimer(cooldownTimer);
        cooldownTimer = setTimer(() => { cooldownTimer = null; if (S.micWanted && !S.recognizing) { change(); maybeStart(); } }, COOLDOWN_MS);
        change();
      }
    }

    // record buffer/interim, then (re)arm the silence timer IFF the meaningful
    // transcript actually changed. This is the ONLY place the silence clock moves.
    function noteTranscript(fd, it) {
      const cand = candidate();
      if (!cand) { log("transcript.empty"); return; }
      const n = norm(cand);
      if (n === candidateNorm) { log("transcript.unchanged", { candidate: cand }); return; }
      candidateNorm = n;
      log("transcript.changed", { fd, it, candidate: cand });
      armSilence("transcript changed");
    }

    function finalize(reason) {
      clearSilence("finalize");
      const text = sanitize(candidate()).trim();
      buffer = ""; interim = ""; candidateNorm = "";
      if (!text) { log("finalize.blocked", { reason, why: "empty candidate" }); change(); return; }
      if (submittedTurn) { log("finalize.blocked", { reason, why: "already submitted this turn" }); change(); return; }
      submittedTurn = true; submittedInActivation = activation; submits++; gen++;
      log("finalize.submit", { reason, text, submits });
      if (d.submitTurn) d.submitTurn(text);
      change();
    }

    const api = {
      snapshot: snap,
      get micWanted() { return S.micWanted; },
      get recognizing() { return S.recognizing; },
      get ttsSpeaking() { return S.ttsSpeaking; },

      // ── explicit user intent ───────────────────────────────────────────
      enableMic() {
        S.suspended = false;   // always re-arm, even if micWanted was already true
        if (!S.micWanted) {
          S.micWanted = true;
          submittedTurn = false; buffer = ""; interim = ""; candidateNorm = "";
          hollowStarts = 0; cooldownUntil = 0;   // explicit user intent clears any backoff
          if (cooldownTimer != null) { clearTimer(cooldownTimer); cooldownTimer = null; }
          log("enableMic");
        }
        change(); maybeStart();
      },
      // OFF means OFF: stop now, void every pending restart/submit, drop the
      // half-spoken buffer, stay off until enableMic() is called again.
      disableMic() {
        S.micWanted = false;
        clearSilence("disableMic"); gen++;
        buffer = ""; interim = ""; candidateNorm = ""; submittedTurn = false;
        hollowStarts = 0; cooldownUntil = 0;
        if (cooldownTimer != null) { clearTimer(cooldownTimer); cooldownTimer = null; }
        if (ttsResumeTimer != null) { clearTimer(ttsResumeTimer); ttsResumeTimer = null; }
        stopRecog();
        log("disableMic");
        change();
      },
      toggleMic() { S.micWanted ? api.disableMic() : api.enableMic(); },
      // 2B.7 — stop the SpeechRecognition HARDWARE (release the mic) WITHOUT
      // touching the durable user intent `S.micWanted`. Used on a provider
      // switch: switching engines must not read as "the user turned the mic
      // off". The new engine restarts input from the preserved intent.
      // 2B.8: also sets `suspended` (see the field comment above) — a LATE
      // onend arriving after this call must NOT auto-restart recognition and
      // race a new provider's getUserMedia for the microphone. Cleared by
      // enableMic() when the (possibly same) engine is next armed.
      suspendHardware() {
        S.suspended = true;
        clearSilence("suspendHardware"); gen++;
        buffer = ""; interim = ""; candidateNorm = ""; submittedTurn = false;
        if (ttsResumeTimer != null) { clearTimer(ttsResumeTimer); ttsResumeTimer = null; }
        stopRecog();
        log("suspendHardware", { micWanted: S.micWanted });
        change();
      },
      // user explicitly ends the turn (press-hold release): submit what is
      // buffered NOW, skip the grace. keepArmed=false also disables the mic.
      endTurnNow(keepArmed) {
        log("endTurnNow", { keepArmed: !!keepArmed });
        finalize("user");
        if (keepArmed) maybeStart(); else api.disableMic();
      },

      // ── SpeechRecognition lifecycle (wired to a live recog in the app) ──
      // A NEW activation after a completed submit is the ONLY thing that clears
      // the dup guard — trailing echo finals on the SAME activation are ignored.
      recognitionStarted() {
        S.recognizing = true;
        activation++;
        startedAt = now();
        gotResultThisActivation = false;
        if (submittedTurn && activation !== submittedInActivation) {
          submittedTurn = false; buffer = ""; interim = ""; candidateNorm = "";
          log("recog.started.newTurn", { activation });
        } else {
          log("recog.started", { activation });
        }
        // deliberately does NOT touch the silence timer — an engine restart is
        // not new speech (mid-utterance restart must keep counting down).
        change();
      },
      recognitionResult(finalDelta, interimText) {
        if (!S.micWanted) { log("result.ignored", { why: "mic off" }); return; }
        if (submittedTurn) { log("result.ignored", { why: "echo on submitted activation" }); return; }
        const fd = sanitize((finalDelta || "").trim());
        const it = sanitize((interimText || "").trim());
        // a genuine result — even one filtered to "" — means the engine is alive
        if (finalDelta || interimText) { gotResultThisActivation = true; hollowStarts = 0; }
        if (fd) buffer = mergeText(buffer, fd);   // merge (not append) — the engine may re-hear
        interim = it;
        noteTranscript(fd, it);
        change();
      },
      recognitionEnded() {
        S.recognizing = false;
        if (!S.micWanted) { buffer = ""; interim = ""; candidateNorm = ""; clearSilence("mic off"); log("recog.ended.off"); change(); return; }
        // The engine cycled. Keep buffer / candidateNorm / the silence timer
        // exactly as they are (NOT a semantic event) — but fold the about-to-be-
        // discarded interim into the buffer so a mid-sentence pause keeps the
        // first half. Only arm a timer if we have pending text and none is
        // running (a final delivered right at end).
        promoteInterim("onend");
        if (candidate() && silence == null && !submittedTurn) armSilence("onend with pending text");
        log("recog.ended", { candidate: candidate(), silencePending: silence != null });
        accountForCycle();
        maybeStart();
        change();
      },
      recognitionError(err) {
        S.recognizing = false;
        if (!S.micWanted) { buffer = ""; interim = ""; candidateNorm = ""; clearSilence("mic off"); change(); return; }
        promoteInterim("onerror");
        if (candidate() && silence == null && !submittedTurn) armSilence("onerror with pending text");
        log("recog.error", { err, candidate: candidate() });
        // a hard permission/no-device error is definitive — don't retry-spin
        if (err === "not-allowed" || err === "service-not-allowed" || err === "audio-capture") {
          cooldownUntil = now() + COOLDOWN_MS * 6;
          hollowStarts = 0;
          log("recog.error.fatal", { err, cooldownMs: COOLDOWN_MS * 6 });
        } else {
          accountForCycle();
        }
        maybeStart();
        change();
      },

      // ── TTS lifecycle ──────────────────────────────────────────────────
      ttsStarted() {
        S.ttsSpeaking = true;
        // Always stop recognition the instant Eliana starts speaking — a clean
        // "her turn" handoff, and it skips the loudest first-syllable echo.
        if (S.recognizing) stopRecog();
        if (ttsResumeTimer != null) { clearTimer(ttsResumeTimer); ttsResumeTimer = null; }
        if (listenDuringTts) {
          // ...then quietly resume a short moment later so the user CAN barge in
          // (the self-echo guard drops residual echo of what she's saying).
          const g = gen;
          ttsResumeTimer = setTimer(() => {
            ttsResumeTimer = null;
            if (g === gen && S.ttsSpeaking && S.micWanted) maybeStart();
          }, ttsResumeMs);
        }
        log("tts.started", { listenDuringTts });
        change();
      },
      // runtime toggle — the provider selector flips this when switching to /
      // away from ElevenLabs (barge-in) vs Hume / Off.
      setListenDuringTts(b) {
        listenDuringTts = !!b;
        if (b && S.ttsSpeaking && S.micWanted && !S.recognizing) maybeStart();
        else if (!b) {
          if (ttsResumeTimer != null) { clearTimer(ttsResumeTimer); ttsResumeTimer = null; }
          if (S.ttsSpeaking && S.recognizing) stopRecog();
        }
        log("tts.listenDuringTts", { listenDuringTts });
      },
      ttsEnded() {
        S.ttsSpeaking = false;
        submittedTurn = false;               // ready for the next spoken turn
        if (ttsResumeTimer != null) { clearTimer(ttsResumeTimer); ttsResumeTimer = null; }
        log("tts.ended");
        maybeStart();                        // resume listening ONLY if micWanted
        change();
      },

      // test / debug hook
      _internals: () => ({ buffer, interim, candidateNorm, silence, submittedTurn, submits, gen, activation, lastChangeAt,
                           hollowStarts, cooldownUntil, cooldownTimer, gotResultThisActivation, listenDuringTts,
                           ttsResumeTimer }),
    };
    return api;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { createMicSession };
  else root.createMicSession = createMicSession;
})(typeof window !== "undefined" ? window : globalThis);
