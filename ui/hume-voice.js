/* ELIANA V-Model — browser Hume EVI voice client.
 *
 *   browser mic ──▶ AudioWorklet ──▶ linear16 PCM (base64)
 *              ──▶ wss://api.hume.ai/v0/evi/chat   (real Hume: STT / VAD /
 *                  endpointing / prosody / turn detection / TTS)
 *              ──▶ Hume calls our CLM  POST /hume/chat/completions  (mounted in
 *                  THIS ui process on the ONE shared Session + ElianaState)
 *              ──▶ executor.process_user_turn  ──▶  Terra
 *              ──▶ Hume synthesises the wardrobe voice
 *   audio_output frames ──▶ decode ──▶ gapless playback ──▶ AnalyserNode RMS
 *
 * This is a hand-rolled EVI websocket client (no Hume JS SDK bundle) — the
 * protocol is small and this keeps the UI dependency-free and fully inspectable.
 * The conversation itself is 100% the existing production path; Hume is only
 * transport + STT/TTS. `source:"voice"` is set on the CLM side.
 *
 * The browser NEVER sees a model or a prompt. It sends audio, shows transcripts,
 * plays audio, and reports phase / audio-level to the avatar.
 */
(function (global) {
  "use strict";

  const EVI_URL = "wss://api.hume.ai/v0/evi/chat";

  // Voice-pipeline diagnostics. Off by default; enable with `?vdebug` in the
  // URL (or `localStorage.eliana_vdebug = "1"`). Logs the RAW Hume ASR events
  // exactly as delivered — the upstream end of the transcript pipeline, used to
  // locate where a spoken word (e.g. profanity) is dropped. Never reconstructs
  // or alters anything; purely observational.
  let VDEBUG = false;
  try {
    VDEBUG = /[?&]vdebug\b/.test(location.search) || localStorage.getItem("eliana_vdebug") === "1";
  } catch (_) {}
  const vlog = (...a) => { if (VDEBUG) try { console.log("[VDEBUG]", ...a); } catch (_) {} };

  const supported = !!(
    global.WebSocket &&
    navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
    (global.AudioContext || global.webkitAudioContext)
  );

  // AudioWorklet processor (inlined as a blob so there is no extra asset).
  // Emits Float32 frames of `frameSize` samples at the context sample rate.
  const WORKLET_SRC = `
    class ElianaMicProcessor extends AudioWorkletProcessor {
      constructor(opts) {
        super();
        this.frameSize = (opts.processorOptions && opts.processorOptions.frameSize) || 2048;
        this._buf = new Float32Array(this.frameSize);
        this._n = 0;
      }
      process(inputs) {
        const ch = inputs[0] && inputs[0][0];
        if (!ch) return true;
        for (let i = 0; i < ch.length; i++) {
          this._buf[this._n++] = ch[i];
          if (this._n >= this.frameSize) {
            this.port.postMessage(this._buf.slice(0));
            this._n = 0;
          }
        }
        return true;
      }
    }
    registerProcessor("eliana-mic", ElianaMicProcessor);
  `;

  function f32ToInt16LE(f32) {
    const out = new Int16Array(f32.length);
    for (let i = 0; i < f32.length; i++) {
      let s = Math.max(-1, Math.min(1, f32[i]));
      out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return out;
  }
  function bytesToBase64(bytes) {
    let bin = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(bin);
  }
  function base64ToBytes(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  // Hume EVI injects a synthetic user turn to prompt the CLM greeting on
  // connect ("Speak your greeting to the user.") and emits it as a
  // `user_message` to clients too. It is PROTOCOL METADATA, never user speech —
  // it must never reach onUser/onPartial. Mirrors
  // eliana_history.strip_bootstrap (a browser file can't import that module;
  // kept in sync by hand — same pattern, same fix).
  //
  // 2B.8 root-cause fix: the old separator was a LITERAL `\s*[.!]?\s+` between
  // the control phrase and any glued-on real speech. Real Hume output can glue
  // them with NO space ("...the user.Hello.") or a comma ("...the user, Hello."),
  // which silently failed the WHOLE regex and let the entire glued string
  // (control text + real speech) through as if it were all real speech — the
  // live "canonical user turn = 'Speak your greeting to the user. Hello.'"
  // regression. The separator is now `[\s.,;:!?-]*` (zero or more of any mix)
  // so any gluing — or none — still isolates the real remainder. `\b` anchors
  // the phrase end so it can never eat into a real word.
  const BOOTSTRAP_PHRASES =
    "speak your greeting to the user|generate (?:a|your) greeting|greet the user|" +
    "begin the conversation|start the conversation|say hello to the user|" +
    "introduce yourself to the user";
  // The phrase end is anchored by a lookahead for a separator OR
  // end-of-string (NOT `\b` — `\b` silently fails right after a phrase ending
  // in punctuation, since neither side of that boundary is a word character;
  // mirrors eliana_history._BOOTSTRAP_PREFIX_RE, same fix).
  const BOOTSTRAP_PREFIX_RE = new RegExp(
    "^\\s*(?:please\\s+)?(?:" + BOOTSTRAP_PHRASES + ")(?:(?=[\\s.,;:!?-])|$)[\\s.,;:!?-]*", "i");
  // Mirrors eliana_history.strip_bootstrap — the control string is PROTOCOL
  // METADATA and must never reach onUser/onPartial, alone or prefixed.
  function stripBootstrap(text) {
    const t = (text || "").trim();
    const m = t.match(BOOTSTRAP_PREFIX_RE);
    if (m) return t.slice(m[0].length).trim();
    return t;
  }

  // A trailing vocal-affect annotation Hume can append to the transcript
  // ("...random. {very slightly bored, calm}" / "[Concentration: 0.19]").
  // METADATA — never user-visible, never canonical. Mirrors
  // eliana_history.strip_prosody_tail (backend has its own structured prosody
  // from models.prosody, so we just drop this).
  const PROSODY_TAIL_RE = /\s*[\{\[]([^{}\[\]\n]{1,220})[\}\]]\s*[.!?…]*\s*$/;
  const PROSODY_HINT_RE = /:\s*\d|=\s*\d|\b(?:calm|bored|focus\w*|concentrat\w*|interest\w*|excit\w*|anxi\w*|tired|amus\w*|confus\w*|content\w*|determin\w*|distress\w*|surprise\w*|joy|anger|angry|sad\w*|fear\w*|afraid|disgust\w*|nervous|awkward|doubt\w*|realization|contempt|pride|proud|relief|relieved|satisf\w*|desire|love|admiration|disappoint\w*|annoy\w*|irritat\w*|curious|curiosity|enthusias\w*|neutral|very slightly|slightly|somewhat|quite|extremely)\b/i;
  function stripProsody(text) {
    let t = (text || "").replace(/\s+$/, "");
    for (let i = 0; i < 3; i++) {
      const m = t.match(PROSODY_TAIL_RE);
      if (!m || !PROSODY_HINT_RE.test(m[1])) break;
      t = t.slice(0, m.index).replace(/\s+$/, "");
    }
    return t;
  }
  const cleanTranscript = (raw) => stripProsody(stripBootstrap(raw));

  // ── SELF-ECHO GUARD (temporal, conservative) ───────────────────────────────
  // Speakers + mic: the mic re-hears Eliana's own TTS/EVI output (browser AEC and
  // Hume server-side VAD are imperfect) and it gets transcribed as USER speech.
  // We keep a SHORT-LIVED reference to what Eliana ACTUALLY spoke and drop a
  // recognized fragment that matches it — but ONLY while her audio is playing and
  // for a brief tail after. Outside that window a deliberate repeat of her words
  // is accepted as genuine USER speech. Never permanent, never byte-equality.
  const ECHO = { entries: [], tailMs: 1600, minTokens: 2, maxEntries: 4, _nowOverride: null };
  const _now = () => (ECHO._nowOverride != null ? ECHO._nowOverride : Date.now());
  const _normEcho = (s) => (s || "").toLowerCase()
    .replace(/[‘’ʼ']/g, "")          // it's -> its (STT drops apostrophes)
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ").trim();
  const _tok = (s) => _normEcho(s).split(" ").filter(Boolean);
  function _lev1(a, b) {                            // token edit distance <= 1 ?
    if (a === b) return true;
    const la = a.length, lb = b.length;
    if (Math.abs(la - lb) > 1) return false;
    let i = 0, j = 0, edits = 0;
    while (i < la && j < lb) {
      if (a[i] === b[j]) { i++; j++; continue; }
      if (++edits > 1) return false;
      if (la > lb) i++; else if (lb > la) j++; else { i++; j++; }
    }
    return edits + (la - i) + (lb - j) <= 1;
  }
  const _tokEq = (a, b) => a === b || (a.length > 3 && b.length > 3 && _lev1(a, b));
  function _echoLeadLen(aTok, uTok) {   // leading uTok that echo a contiguous run of aTok
    let best = 0;
    for (let s = 0; s < aTok.length; s++) {
      let k = 0;
      while (s + k < aTok.length && k < uTok.length && _tokEq(aTok[s + k], uTok[k])) k++;
      if (k > best) best = k;
    }
    return best;
  }
  function registerAssistantSpeech(text) {
    const t = (text || "").trim();
    const tok = _tok(t);
    if (!tok.length) return;
    const last = ECHO.entries[ECHO.entries.length - 1];
    if (last && !last.endedAt) {
      const nt = _normEcho(t), nl = _normEcho(last.text);
      if (nt === nl || nt.startsWith(nl)) { last.text = t; last.tok = tok; return; }
    }
    ECHO.entries.push({ text: t, tok, startedAt: _now(), endedAt: null });
    while (ECHO.entries.length > ECHO.maxEntries) ECHO.entries.shift();
    vlog("[echo] register assistant speech:", JSON.stringify(t.slice(0, 80)));
  }
  function endAssistantSpeech() {
    for (const e of ECHO.entries) if (!e.endedAt) e.endedAt = _now();
  }
  function _activeEntries() {
    const n = _now();
    return ECHO.entries.filter(e => e.endedAt == null || (n - e.endedAt) < ECHO.tailMs);
  }
  function echoWindowActive() { return _activeEntries().length > 0; }
  // "" for a pure echo; the novel remainder for echo + real continuation;
  // the text unchanged when it is genuine USER speech (incl. a real barge-in).
  function stripSelfEcho(text) {
    const raw = (text || "").trim();
    if (!raw) return raw;
    const active = _activeEntries();
    if (!active.length) return raw;
    const uTok = _tok(raw);
    if (!uTok.length) return raw;
    let bestLead = 0, bestAlen = 0, bestPlaying = false;
    for (const e of active) {
      const lead = _echoLeadLen(e.tok, uTok);
      if (lead > bestLead) { bestLead = lead; bestAlen = e.tok.length; bestPlaying = e.endedAt == null; }
    }
    const fullEcho = bestLead === uTok.length
      && (bestLead >= ECHO.minTokens || (bestLead >= 1 && bestPlaying));
    const echoThenMore = bestLead >= ECHO.minTokens && bestLead >= Math.min(bestAlen, 4);
    if (!fullEcho && !echoThenMore) return raw;
    if (bestLead >= uTok.length) { vlog("[echo] dropped pure self-echo:", JSON.stringify(raw)); return ""; }
    // drop the first `bestLead` REAL words (skip pure-punctuation words so the
    // raw slice stays aligned with the normalized token count)
    const words = raw.split(/\s+/);
    let kept = 0, remainder = "";
    for (let i = 0; i < words.length; i++) {
      if (_normEcho(words[i])) {
        if (++kept === bestLead) { remainder = words.slice(i + 1).join(" "); break; }
      }
    }
    remainder = remainder.replace(/^[\s,.;:!?–-]+/, "").trim();
    vlog("[echo] stripped self-echo prefix:", JSON.stringify(raw), "->", JSON.stringify(remainder));
    return remainder;
  }

  // Is `text` substantially just a contiguous run of `reference` (Eliana's own
  // words)? Used by the ElevenLabs barge-in guard: while Mia is mid-reply the
  // browser recognizer routinely re-hears her audio (imperfect AEC on speakers)
  // and the per-chunk temporal self-echo windows can miss an ASR-mangled version
  // OR text from a chunk not yet started. This checks the WHOLE assistant turn
  // text so an echo can never be mistaken for a real barge-in that cancels the
  // remaining queue. A genuine barge-in has words that are NOT Eliana's, so its
  // longest contiguous echo run stays well under the 80% bar.
  function isEchoOf(text, reference) {
    const rTok = _tok(reference), cTok = _tok(text);
    if (cTok.length < 2 || rTok.length < 2) return false;
    let best = 0;
    for (let cs = 0; cs < cTok.length && cTok.length - cs > best; cs++) {
      for (let rs = 0; rs < rTok.length; rs++) {
        let k = 0;
        while (cs + k < cTok.length && rs + k < rTok.length && _tokEq(cTok[cs + k], rTok[rs + k])) k++;
        if (k > best) best = k;
      }
    }
    return best >= Math.max(2, Math.ceil(cTok.length * 0.8));
  }

  // FUZZY self-echo (2B.6 TASK 2). Live browser STT distorts Eliana's speaker
  // leakage badly enough that `isEchoOf`'s contiguous run misses it:
  //   assistant "you poke at continuity"  ->  STT "one in poker continuity"
  // (word substitution + filler insertion + reorder tolerance). This is a
  // CONSERVATIVE bag match, length-weighted so the short filler words STT sprays
  // in ("one", "in", "a", "the") barely count and the real content words
  // dominate. The CALLER MUST gate this to the echo-danger window (Eliana
  // speaking, or the ~1.6 s tail) — outside it, a deliberate repeat of her
  // words is genuine user speech and must pass. A genuinely different barge-in
  // ("No, stop. That's not what I meant.") shares ~no content tokens -> ~0.
  function isFuzzyEchoOf(text, reference) {
    const rTok = _tok(reference), cTok = _tok(text);
    if (cTok.length < 2 || cTok.length > 12 || rTok.length < 2) return false;
    if (isEchoOf(text, reference)) return true;   // exact/contiguous already caught
    const used = new Array(rTok.length).fill(false);
    let matchedLen = 0, totalLen = 0, contentMatches = 0;
    for (const c of cTok) {
      totalLen += c.length;
      for (let j = 0; j < rTok.length; j++) {
        if (!used[j] && _tokEq(c, rTok[j])) {
          used[j] = true; matchedLen += c.length;
          if (c.length >= 4) contentMatches++;
          break;
        }
      }
    }
    if (totalLen === 0) return false;
    const weighted = matchedLen / totalLen;
    // need most of the "weight" of the utterance to be Eliana's words AND at
    // least two real content words (not just shared stopwords).
    return weighted >= 0.62 && contentMatches >= 2;
  }

  // Shared with ui/app.js (browser Web Speech path) so BOTH voice engines strip
  // synthetic greeting-control text + trailing prosody annotations identically,
  // before anything reaches a preview / the utterance buffer / sendTurn / a
  // canonical USER commit. hume-voice.js loads before app.js (see index.html).
  // `voiceClean(raw)` runs the full ordered pipeline: bootstrap -> prosody ->
  // self-echo. `""` means "not novel USER speech — drop it".
  const voiceClean = (raw) => stripSelfEcho(cleanTranscript(raw));
  global.ElianaVoiceText = {
    cleanTranscript, stripBootstrap, stripProsody, voiceClean,
    stripSelfEcho, isEchoOf, isFuzzyEchoOf, registerAssistantSpeech, endAssistantSpeech, echoWindowActive,
    _echoConfig: ECHO,
  };

  class HumeVoice {
    constructor() {
      this.supported = supported;
      this.running = false;
      this._starting = false;       // guards start() between invocation and ws.onopen
      this.state = "idle";          // idle|connecting|listening|generating|speaking|error
      this.h = {};                  // handlers
      this.ws = null;
      this.micStream = null;
      this.audioCtx = null;
      this.workletNode = null;
      this.srcNode = null;
      this.playGain = null;
      this.analyser = null;
      this._analyserBuf = null;
      this._playCursor = 0;
      this._liveSources = new Set();
      this._assistantEnded = false;
      this._levelRaf = 0;
      this._closing = false;
      this.chatId = null;
      this.micOn = false;
      this.voiceName = null;
      // diagnostics: a finalized user_message with no audio_output within this
      // window means Hume's servers could not reach our Custom-LM URL / tunnel.
      this._noAudioWatch = 0;
      this._noAudioMs = 9000;
      this._sawAudioThisTurn = false;
      // 2B.7 TASK 1 — per-turn user-transcript projection state
      this._turnUserContent = "";
      this._turnUserContentRaw = "";
      this._turnUserEmitted = false;
      this._lastEmittedNorm = "";
      // startup watchdog: if we don't reach `listening` within this window, the
      // start attempt is declared failed at whatever `_stage` it reached (so it
      // can never hang forever leaving `_starting` stuck true).
      this._startWatch = 0;
      this._startMs = 12000;
      this._stage = "idle";
      this._epoch = 0;             // bumped on every teardown — voids an in-flight start()
      // ── mic-flow watchdog ─────────────────────────────────────────────────
      // After the session is established (chat_metadata) the browser mic frames
      // MUST start flowing to the worklet. If zero frames within _micFlowMs the
      // AudioContext is suspended / the mic is dead — the session is technically
      // up but UNUSABLE, so fail with an actionable message rather than sitting
      // silently at "listening". This is the real-hardware "sits at HUME ·
      // LISTENING forever, no user_message" case.
      this._micFlowWatch = 0;
      this._micFlowMs = 4000;
      this._micFramesSent = 0;
      // ── outbound mic-SIGNAL audit (secret-free; NEVER raw audio) ───────────
      // "frames sent" only proves the worklet fires. It does NOT prove the
      // frames carry real speech: a wrong input device, an OS-muted mic, AGC
      // off, or a broken graph all produce a steady stream of ~zero PCM ->
      // Hume's server VAD never fires -> no user_message (the Case-C hang).
      // These fields let the user's ONE live run distinguish "no frames"
      // (AudioContext) from "silent frames" (device) from "good frames, no
      // user_message" (Hume input-format / VAD).
      this._micRms = 0;           // RMS of the most recent outbound frame (0..1)
      this._micRmsMax = 0;        // loudest RMS seen this session
      this._micPeak = 0;          // loudest single sample seen this session (0..1)
      this._nonZeroMicFrames = 0; // frames whose RMS cleared a ~-50 dBFS floor
      this._bytesSentToHume = 0;  // total audio_input payload bytes actually sent
      this._micLevelLogAt = 0;    // VDEBUG 1 Hz throttle
      this._t0 = 0;                // start() wall-clock origin for stage timings
      this._diag = { connectedAt: 0, userMessages: 0, assistantMessages: 0,
                     audioChunks: 0, playbackStarts: 0, degradedFired: false, stage: "idle",
                     getUserMediaOk: null, liveTrackCount: 0, audioCtxState: "none",
                     workletAttached: false, tokenOk: null, wsReadyState: null,
                     wsOpenCount: 0, sessionSettingsSent: false, lastError: null,
                     // ── boundary proof + wall-clock (ms since start()) ──
                     stageTimes: {}, wsOpenMs: null, chatMetadataMs: null,
                     firstMicFrameMs: null, micFramesSent: 0,
                     firstUserMessageMs: null, firstAudioOutputMs: null };
    }

    // Compact, secret-free runtime snapshot — the exact failing boundary for the
    // stage tracker + the live counters. Surfaced through window.__voiceDebug().
    diagnostics() {
      return {
        ...this._diag,
        stage: this._stage, state: this.state, running: this.running, starting: this._starting,
        // the session is genuinely usable only when BOTH boundaries are proven
        readyForInput: !!(this.running && this._diag.chatMetadataMs != null && this._micFramesSent > 0),
        micFramesSent: this._micFramesSent,
        // outbound mic-signal audit — "frames flowing" vs "frames carry speech"
        micRms: +this._micRms.toFixed(4),
        micRmsMax: +this._micRmsMax.toFixed(4),
        micPeak: +this._micPeak.toFixed(3),
        nonZeroMicFrames: this._nonZeroMicFrames,
        bytesSentToHume: this._bytesSentToHume,
        micLikelySilent: this._micFramesSent > 20 && this._nonZeroMicFrames === 0,
        audioCtxState: this.audioCtx ? this.audioCtx.state : "none",
        audioCtxSampleRate: this.audioCtx ? this.audioCtx.sampleRate : null,
        wsReadyState: this.ws ? this.ws.readyState : null,
        liveTrackCount: this.micStream
          ? this.micStream.getAudioTracks().filter(t => t.readyState === "live").length : 0,
        micTrackStates: this.micStream
          ? this.micStream.getAudioTracks().map(t => t.readyState + (t.enabled ? "" : "/disabled")) : [],
        workletAttached: !!this.workletNode,
      };
    }

    _nowMs() {
      return (global.performance && global.performance.now)
        ? global.performance.now() : Date.now();
    }
    _mark(stage) {
      this._stage = stage; this._diag.stage = stage;
      if (this._t0 && this._diag.stageTimes[stage] == null) {
        this._diag.stageTimes[stage] = Math.round(this._nowMs() - this._t0);
      }
      // 2B.8 TASK 8 — ALWAYS visible (not gated behind ?vdebug): this is the
      // exact production diagnostic needed to find the FIRST failing real
      // stage on a live ElevenLabs->Hume re-entry. One short line per stage,
      // only during an actual start() attempt — negligible volume/cost.
      try { console.log("[HUME RESTART]", stage,
        this._diag.stageTimes[stage] != null ? "@" + this._diag.stageTimes[stage] + "ms" : ""); } catch (_) {}
    }
    _armMicFlowWatch(retried) {
      this._clearMicFlowWatch();
      this._micFlowWatch = setTimeout(() => {
        this._micFlowWatch = 0;
        if (this._closing || this._micFramesSent > 0) return;
        const st = this.audioCtx ? this.audioCtx.state : "none";
        // one recovery attempt: nudge a suspended context, then re-check
        if (st === "suspended" && !retried && this.audioCtx) {
          try {
            const pr = this.audioCtx.resume();
            if (pr && pr.catch) pr.catch(() => {});
          } catch (_) {}
          this._armMicFlowWatch(true);
          return;
        }
        this._fail("Hume session opened but microphone audio is NOT reaching it — "
          + "0 mic frames " + Math.round(this._micFlowMs * (retried ? 2 : 1) / 1000)
          + "s after the session was established (AudioContext is '" + st + "'). "
          + "Click anywhere on the page, then toggle the mic again.");
      }, this._micFlowMs);
    }
    _clearMicFlowWatch() {
      if (this._micFlowWatch) { clearTimeout(this._micFlowWatch); this._micFlowWatch = 0; }
    }
    // The session is genuinely usable ONLY once BOTH are true: Hume acknowledged
    // the session (chat_metadata) AND the browser is actually streaming mic
    // audio to it (first worklet frame). Only then is `running` true, only then
    // does the pill read "listening", only then does voiceOwner().input == "hume".
    _maybeEnterListening() {
      if (this.running || this._closing) return;
      if (this._diag.chatMetadataMs == null) return;
      if (this._micFramesSent <= 0) return;
      this._starting = false;
      this.running = true;
      this.micOn = true;
      this._diag.connectedAt = Date.now();
      this._clearStartWatch();
      this._clearMicFlowWatch();
      this._mark("listening");
      this._setState("listening");
      this._startLevelLoop();
      this._diagLog("ws_connected");
      this._listeningSinceMs = this._nowMs();
      this._noTranscriptNoteFired = false;
      try { navigator.sendBeacon &&
        navigator.sendBeacon("/api/voice/state",
          new Blob([JSON.stringify({ engine: "hume_evi_browser", mic_on: true, phase: "listening" })],
            { type: "application/json" })); } catch (_) {}
    }
    _armStartWatch() {
      this._clearStartWatch();
      this._startWatch = setTimeout(() => {
        this._startWatch = 0;
        if (this._closing || this.running) return;
        this._fail("Hume startup stalled at '" + this._stage + "' (no `listening` within "
          + Math.round(this._startMs / 1000) + "s)");
      }, this._startMs);
    }
    _clearStartWatch() {
      if (this._startWatch) { clearTimeout(this._startWatch); this._startWatch = 0; }
    }

    _diagLog(ev, extra) {
      this._diag[ev] = (this._diag[ev] || 0);
      try { if (VDEBUG) console.log("[hume-diag]", ev, extra === undefined ? "" : extra); } catch (_) {}
    }

    // 2B.7 TASK 1 — one-line marker for the REAL live Hume transcript-projection
    // boundary. Always on (one per turn, low volume). NEVER logs audio.
    _uiTx(event, raw, clean, projectionCalled, note) {
      try {
        console.log("[HUME UI TRANSCRIPT]",
          "event=" + event,
          "raw=" + JSON.stringify((raw || "").slice(0, 120)),
          "clean=" + JSON.stringify((clean || "").slice(0, 120)),
          "projection_called=" + !!projectionCalled,
          "note=" + (note || "none"));
      } catch (_) {}
    }

    // Emit the user's finalized utterance to the app exactly ONCE per turn.
    // Called from the final `user_message` (when Hume sends one) AND — as a
    // fallback for EVI configs that only stream interim `user_message` events —
    // from `assistant_message` / the first `audio_output` (Eliana replying
    // unambiguously means the user's utterance is complete). VIEW ONLY: the
    // app's onUser just projects a bubble; the canonical turn is made by the
    // mounted CLM regardless of this.
    _finalizeUserTranscript(via) {
      if (this._turnUserEmitted || !this._turnUserContent) return;
      this._turnUserEmitted = true;
      this._lastEmittedNorm = (this._turnUserContentRaw || "")
        .toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      this._uiTx(via, this._turnUserContentRaw, this._turnUserContent, true, "finalized via " + via);
      if (this._diag.firstUserMessageMs == null) {
        this._diag.firstUserMessageMs = this._t0 ? Math.round(this._nowMs() - this._t0) : null;
        this._mark("user_message");
      }
      this._diag.userMessages++;
      this._diagLog("user_message", this._turnUserContent.slice(0, 60));
      try { this.h.onUser && this.h.onUser(this._turnUserContent); } catch (_) {}
    }

    _resetUserTurn() {
      this._turnUserContent = "";
      this._turnUserContentRaw = "";
      this._turnUserEmitted = false;
      this._lastEmittedNorm = "";
    }

    _armNoAudioWatch() {
      this._clearNoAudioWatch();
      this._sawAudioThisTurn = false;
      this._noAudioWatch = setTimeout(() => {
        this._noAudioWatch = 0;
        if (this._closing || this._sawAudioThisTurn) return;
        this._diag.degradedFired = true;
        this._diagLog("degraded", "no audio_output " + this._noAudioMs + "ms after user_message");
        this.h.onDegraded && this.h.onDegraded(
          "Hume connected and heard you, but no audio came back within "
          + Math.round(this._noAudioMs / 1000) + "s — the Custom-LM URL / public tunnel "
          + "to /hume/chat/completions is the likely cause.");
      }, this._noAudioMs);
    }
    _clearNoAudioWatch() {
      if (this._noAudioWatch) { clearTimeout(this._noAudioWatch); this._noAudioWatch = 0; }
    }

    // handlers: { onPhase(p), onPartial(text), onUser(text), onAssistant(text),
    //             onLevel(rms 0..1), onError(msg), onDegraded(msg), onClose(), onMeta(info) }
    async start(handlers) {
      // ONE session. A second start() while a session is running OR still
      // connecting (ws not yet open) is a no-op — otherwise a fast double-tap
      // opens a second websocket / mic / AudioContext and Hume replays the
      // bootstrap greeting on each.
      if (this.running || this._starting) return;
      this._starting = true;
      this._epoch += 1;
      const epoch = this._epoch;
      // true once this attempt has been superseded (watchdog fired -> _fail ->
      // _teardown bumps _epoch) or the caller stopped it. Every await checks it
      // so a stage failure ALWAYS clears _starting and never continues a dead
      // attempt (§7 "each startup stage failure clears `_starting`").
      const dead = () => this._closing || epoch !== this._epoch;
      this.h = handlers || {};
      this._closing = false;
      this._t0 = this._nowMs();
      this._micFramesSent = 0;
      this._micRms = 0; this._micRmsMax = 0; this._micPeak = 0;
      this._nonZeroMicFrames = 0; this._bytesSentToHume = 0; this._micLevelLogAt = 0;
      this._noTranscriptNoteFired = false; this._listeningSinceMs = 0;
      this._diag.getUserMediaOk = null; this._diag.tokenOk = null;
      this._diag.workletAttached = false; this._diag.sessionSettingsSent = false;
      this._diag.lastError = null; this._diag.wsReadyState = null;
      this._diag.stageTimes = {}; this._diag.wsOpenMs = null;
      this._diag.chatMetadataMs = null; this._diag.firstMicFrameMs = null;
      this._diag.micFramesSent = 0; this._diag.firstUserMessageMs = null;
      this._diag.firstAudioOutputMs = null;
      this._mark("start");
      this._setState("connecting");
      this._armStartWatch();

      try {
        // ── AudioContext FIRST, synchronously, on the caller's fresh user
        // gesture. resume() is fire-and-forget: a suspended context still lets
        // getUserMedia / the worklet / audio_input run; playback of audio_output
        // is retried on the next gesture / the first frame. `await resume()` here
        // used to HANG when the transient gesture expired during a slow token
        // fetch — leaving `_starting` stuck true and Hume silently dead. ──
        this._mark("audiocontext");
        const AC = global.AudioContext || global.webkitAudioContext;
        this.audioCtx = new AC();
        this._diag.audioCtxState = this.audioCtx.state;
        this.audioCtx.resume().then(() => { this._diag.audioCtxState = this.audioCtx && this.audioCtx.state; })
          .catch(() => {});
        this.playGain = this.audioCtx.createGain();
        this.analyser = this.audioCtx.createAnalyser();
        this.analyser.fftSize = 512;
        this._analyserBuf = new Float32Array(this.analyser.fftSize);
        this.playGain.connect(this.analyser);
        this.analyser.connect(this.audioCtx.destination);
        this._playCursor = this.audioCtx.currentTime;

        // ── mic (also wants the fresh gesture) ──
        this._mark("getusermedia");
        const _gumConstraints = {
          audio: { echoCancellation: true, noiseSuppression: true,
                   autoGainControl: true, channelCount: 1 },
        };
        try {
          this.micStream = await navigator.mediaDevices.getUserMedia(_gumConstraints);
        } catch (e0) {
          // 2B.7 — on a provider switch (ElevenLabs -> Hume) the browser
          // SpeechRecognition mic is often still releasing; getUserMedia races
          // it and throws NotReadableError/AbortError. Retry ONCE after a short
          // beat before failing.
          const nm0 = (e0 && e0.name) || "";
          if (!dead() && (nm0 === "NotReadableError" || nm0 === "TrackStartError"
                          || nm0 === "AbortError")) {
            this._diagLog("getusermedia_retry", nm0);
            await new Promise(r => setTimeout(r, 350));
            if (dead()) { this._teardown(); return; }
          }
        }
        try {
          if (!this.micStream) {
            this.micStream = await navigator.mediaDevices.getUserMedia(_gumConstraints);
          }
        } catch (e) {
          this._diag.getUserMediaOk = false;
          const nm = (e && e.name) || "Error";
          const detail =
            nm === "NotAllowedError" || nm === "SecurityError"
              ? "permission denied — allow the mic for this site and try again"
            : nm === "NotFoundError" || nm === "DevicesNotFoundError"
              ? "no microphone device found"
            : nm === "NotReadableError" || nm === "TrackStartError"
              ? "the microphone is held by another application (close it and retry)"
            : nm === "OverconstrainedError"
              ? "no microphone satisfies the requested audio format"
            : "unavailable: " + (e && e.message || e);
          this._fail("microphone " + detail + " [" + nm + "]");
          return;
        }
        if (dead()) { this._teardown(); return; }
        this._diag.getUserMediaOk = true;
        this._mark("mic_stream");
        const liveTracks = this.micStream.getAudioTracks().filter(t => t.readyState === "live" && t.enabled);
        this._diag.liveTrackCount = liveTracks.length;
        if (!liveTracks.length) {
          this._fail("microphone produced no live audio track (tracks: "
            + JSON.stringify(this.micStream.getAudioTracks().map(t => t.readyState)) + ")");
          return;
        }

        // ── worklet mic pipeline ──
        this._mark("worklet");
        const sampleRate = this.audioCtx.sampleRate;
        try {
          const blobUrl = URL.createObjectURL(new Blob([WORKLET_SRC], { type: "application/javascript" }));
          await this.audioCtx.audioWorklet.addModule(blobUrl);
          URL.revokeObjectURL(blobUrl);
          if (dead()) { this._teardown(); return; }
          this.srcNode = this.audioCtx.createMediaStreamSource(this.micStream);
          this.workletNode = new AudioWorkletNode(this.audioCtx, "eliana-mic", {
            processorOptions: { frameSize: 2048 },
          });
          this.workletNode.port.onmessage = (ev) => this._onMicFrame(ev.data);
          this.srcNode.connect(this.workletNode);
          const sink = this.audioCtx.createGain();
          sink.gain.value = 0;
          this.workletNode.connect(sink);
          sink.connect(this.audioCtx.destination);
          this._diag.workletAttached = true;
        } catch (e) {
          this._fail("audio worklet failed: " + (e && e.message || e));
          return;
        }

        if (dead()) { this._teardown(); return; }

        // ── access token (secret stays server-side) ──
        this._mark("token");
        let info;
        try {
          const tr = await fetch("/api/voice/hume/token", { method: "POST" });
          info = await tr.json().catch(() => null);
          if (!tr.ok) throw new Error((info && info.error) || ("HTTP " + tr.status));
          if (!info || !info.access_token) throw new Error((info && info.error) || "no access token in response");
        } catch (e) {
          this._diag.tokenOk = false;
          this._fail("Hume token endpoint failed: " + (e && e.message || e));
          return;
        }
        if (dead()) { this._teardown(); return; }
        this._diag.tokenOk = true;
        this.voiceName = info.voice_name || null;

        // ── EVI websocket ──
        this._mark("websocket");
        const url = EVI_URL + "?access_token=" + encodeURIComponent(info.access_token)
          + (info.config_id ? "&config_id=" + encodeURIComponent(info.config_id) : "");
        try {
          this.ws = new WebSocket(url);
        } catch (e) {
          this._fail("websocket construct failed: " + (e && e.message || e));
          return;
        }
        this._wireSocket(info, Math.round(sampleRate));
      } catch (e) {
        this._fail("Hume start failed at '" + this._stage + "': " + (e && e.message || e));
      }
    }

    _wireSocket(info, sampleRate) {
      this.ws.onopen = () => {
        this._diag.wsReadyState = this.ws ? this.ws.readyState : null;
        if (this._closing) { try { this.ws.close(); } catch (_) {} return; }
        this._diag.wsOpenCount = (this._diag.wsOpenCount || 0) + 1;
        this._diag.wsOpenMs = this._t0 ? Math.round(this._nowMs() - this._t0) : null;
        this._mark("ws_open");
        // pin the wardrobe voice + declare the mic audio format. The mic frames
        // that follow are raw little-endian linear16 PCM at this exact rate,
        // `frameSize` (2048) samples per frame, mono, base64 in
        // {type:"audio_input", data:<b64>}. sample_rate == AudioContext.sampleRate
        // (no browser-side resample). This is the payload contract to audit
        // against Hume EVI's expected input if `user_message` never fires.
        const settings = {
          type: "session_settings",
          audio: { encoding: "linear16", sample_rate: sampleRate, channels: 1 },
          ...(info.voice_id ? { voice_id: info.voice_id } : {}),
        };
        this._send(settings);
        this._diag.sessionSettings = { encoding: "linear16", sample_rate: sampleRate,
          channels: 1, frame_samples: 2048, pcm: "int16le", transport: "base64 audio_input",
          has_voice_id: !!info.voice_id };
        try { if (VDEBUG) console.log("[hume-out] session_settings ->",
          JSON.stringify(this._diag.sessionSettings)); } catch (_) {}
        this._diag.sessionSettingsSent = true;
        this._mark("session_settings_sent");
        // NOT "listening" / running yet. The ws being open only means the socket
        // connected — it is NOT proof Hume established the session or that our
        // mic audio is reaching it. `_starting` stays true and `_startWatch`
        // stays armed until _maybeEnterListening() (chat_metadata + first mic
        // frame). Mic frames begin flowing now (_onMicFrame checks readyState).
        this._setState("connecting");
      };
      this.ws.onmessage = (ev) => this._onEviMessage(ev);
      this.ws.onerror = () => {
        this._diag.wsReadyState = this.ws ? this.ws.readyState : null;
        if (this._closing) return;
        // a ws error before `listening` is a start failure; after, a drop.
        if (!this.running) this._fail("Hume websocket error before the session opened");
        else this.h.onError && this.h.onError("Hume websocket error");
      };
      this.ws.onclose = (ev) => {
        this._diag.wsReadyState = this.ws ? this.ws.readyState : null;
        if (this._closing) return;
        if (!this.running) {
          this._fail("Hume websocket closed before opening"
            + (ev && ev.code ? " (code " + ev.code + (ev.reason ? " " + ev.reason : "") + ")" : ""));
          return;
        }
        this._teardown();
        this.h.onClose && this.h.onClose(ev && ev.code, ev && ev.reason);
      };
    }

    stop() {
      this._closing = true;
      try {
        this._postState({ engine: null, mic_on: false, phase: "idle" });
      } catch (_) {}
      this._teardown();
      this.h.onClose && this.h.onClose(1000, "client stop");
    }

    // 2B.7 — hard reset to a pristine restartable state. Called by startHume()
    // before a retry so a stuck `_starting` (a getUserMedia/await that never
    // settled and outran its watchdog) can never permanently wedge Hume.
    reset() {
      this._closing = false;
      this._teardown();
      this._starting = false;
      this._epoch += 1;
      this.state = "idle"; this._stage = "idle"; this._diag.stage = "idle";
      this._diag.lastError = null;
    }

    isRunning() { return this.running; }

    // ── mic → Hume ──
    // The worklet only calls this while the AudioContext is actually running, so
    // the FIRST frame is genuine proof the mic pipeline is alive (not just
    // "attached"). It gates entry to "listening".
    _onMicFrame(f32) {
      if (this._micFramesSent === 0) {
        // NOT a _mark() — mic frames flowing is orthogonal to the linear startup
        // stage (it can precede or follow chat_metadata). It IS the proof the
        // AudioContext is running and the mic is live.
        this._diag.firstMicFrameMs = this._t0 ? Math.round(this._nowMs() - this._t0) : null;
        this._diag.stageTimes.first_mic_frame = this._diag.firstMicFrameMs;
        try { if (VDEBUG) console.log("[hume-start] first mic frame @" + this._diag.firstMicFrameMs + "ms"); } catch (_) {}
        // opportunistic: the context may have been created suspended
        if (this.audioCtx && this.audioCtx.state === "suspended") {
          try { this.audioCtx.resume(); } catch (_) {}
        }
      }
      this._micFramesSent++;
      this._diag.micFramesSent = this._micFramesSent;

      // ── outbound signal audit (from the Float32 frame; NEVER logs samples) ──
      let sumSq = 0, peak = 0;
      for (let i = 0; i < f32.length; i++) {
        const v = f32[i]; sumSq += v * v;
        const a = v < 0 ? -v : v; if (a > peak) peak = a;
      }
      const rms = f32.length ? Math.sqrt(sumSq / f32.length) : 0;
      this._micRms = rms;
      if (rms > this._micRmsMax) this._micRmsMax = rms;
      if (peak > this._micPeak) this._micPeak = peak;
      if (rms > 0.003) this._nonZeroMicFrames++;          // ~ -50 dBFS floor
      if (VDEBUG) {
        const t = this._nowMs();
        if (t - this._micLevelLogAt > 1000) {
          this._micLevelLogAt = t;
          try { console.log("[hume-mic] rms=" + rms.toFixed(4) + " peak=" + peak.toFixed(3)
            + " frames=" + this._micFramesSent + " nonZero=" + this._nonZeroMicFrames
            + " bytesSent=" + this._bytesSentToHume
            + " ctx=" + (this.audioCtx ? this.audioCtx.state + "@" + this.audioCtx.sampleRate : "none")); } catch (_) {}
        }
      }

      if (!this.running) this._maybeEnterListening();
      if (!this.ws || this.ws.readyState !== 1) return;
      const i16 = f32ToInt16LE(f32);
      const bytes = new Uint8Array(i16.buffer);
      this._send({ type: "audio_input", data: bytesToBase64(bytes) });
      this._bytesSentToHume += bytes.length;

      // CASE C: we are listening, the mic has streamed a meaningful amount of
      // NON-SILENT audio to Hume (client-side VAD proxy), yet Hume has returned
      // NO user_message. Local audio reaches the socket but Hume is not
      // transcribing it -> almost always an input-format / EVI-config mismatch
      // (this path sends 48 kHz linear16; Hume's browser reference uses 16 kHz).
      // Fire ONE non-fatal note; the session stays up so a config fix takes
      // effect without a reconnect.
      if (this.running && !this._noTranscriptNoteFired
          && this._diag.firstUserMessageMs == null
          && this._nonZeroMicFrames >= 45 && this._micRmsMax > 0.05
          && this._nowMs() - (this._listeningSinceMs || 0) > 9000) {
        this._noTranscriptNoteFired = true;
        this._diag.lastError = "mic audio flowing (rms up to " + this._micRmsMax.toFixed(3)
          + ", " + this._nonZeroMicFrames + " non-silent frames) but NO Hume user_message";
        this._diagLog("no_transcript_despite_speech");
        this.h.onDegraded && this.h.onDegraded(
          "Your microphone is reaching Hume (audio level " + this._micRmsMax.toFixed(2)
          + ") but Hume has returned no transcript. This is almost always an EVI "
          + "audio-input format mismatch — this build sends "
          + (this.audioCtx ? this.audioCtx.sampleRate : "?") + " Hz linear16. "
          + "Check the EVI config's expected input / VAD, then reconnect.");
      }
    }

    // ── Hume → browser ──
    // 2B.8 TASK 1 — one concise record per INBOUND Hume websocket event, so a
    // real live run can prove exactly which stage the transcript reaches
    // (or doesn't). Never logs raw audio. `turn_tracker` is the per-turn
    // projection state at the moment this event arrived.
    _rxLog(m) {
      try {
        const hasText = !!(m && m.message && typeof m.message.content === "string" && m.message.content);
        const text = hasText ? m.message.content.slice(0, 80) : "";
        console.log("[HUME RX]",
          "type=" + (m && m.type),
          "interim=" + (m && "interim" in m ? !!m.interim : "null"),
          "has_user_text=" + hasText,
          "text=" + JSON.stringify(text),
          "turn_tracker=" + JSON.stringify({
            emitted: this._turnUserEmitted, pending: !!this._turnUserContent,
          }));
      } catch (_) {}
    }

    _onEviMessage(ev) {
      let m;
      try { m = JSON.parse(ev.data); } catch { return; }
      this._rxLog(m);
      switch (m.type) {
        case "chat_metadata":
          this.chatId = m.chat_id || null;
          if (this._diag.chatMetadataMs == null) {
            this._diag.chatMetadataMs = this._t0 ? Math.round(this._nowMs() - this._t0) : 0;
            this._mark("chat_metadata");
            this._diagLog("chat_metadata");
            this._armMicFlowWatch();       // now require mic frames within _micFlowMs
            this._maybeEnterListening();
          }
          this.h.onMeta && this.h.onMeta({ chat_id: m.chat_id, chat_group_id: m.chat_group_id });
          break;
        case "user_message": {
          const raw = (m.message && m.message.content) || "";
          const isFinal = !m.interim;
          // STAGE 1/2 — the raw Hume ASR transcript, verbatim, before any of our
          // handling. `interim:true` = a partial (stage 1); final = stage 2.
          vlog(isFinal ? "hume user_message FINAL (raw):" : "hume user_message PARTIAL (raw):",
               JSON.stringify(raw));
          const _rawNorm = (raw || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
          // If this turn's utterance was ALREADY emitted, a user_message with
          // the SAME text is a replay (reconnect / Hume retry) — ignore it.
          // DIFFERENT text after an emit means a new spoken turn started.
          if (this._turnUserEmitted) {
            if (_rawNorm && _rawNorm === (this._lastEmittedNorm || "")) {
              this._uiTx("user_message_replay", raw, "", false, "same as already-emitted turn — ignored");
              break;
            }
            this._resetUserTurn();
          }
          // bootstrap -> prosody -> self-echo. The self-echo strip here is
          // DISPLAY ONLY — Hume's servers call our CLM directly with their own
          // transcript, so the authoritative echo suppression is server-side in
          // eliana_voice._extract_user_turn. This just keeps the "You: …" hint clean.
          const cleaned = cleanTranscript(raw);
          const content = stripSelfEcho(cleaned);
          if (content !== raw.trim()) vlog("  -> after clean (bootstrap/prosody/echo):", JSON.stringify(content));
          if (content) {
            // latest interim OR final wins as the turn's user transcript
            this._turnUserContent = content;
            this._turnUserContentRaw = raw;
          }
          this._uiTx(isFinal ? "user_message_final" : "user_message_interim",
                     raw, content, false, content ? "stored" : "empty after clean");
          if (!isFinal) {
            if (content) this.h.onPartial && this.h.onPartial(content);
            break;
          }
          // final user_message: emit the projection now
          this.h.onPartial && this.h.onPartial("");
          this._finalizeUserTranscript("user_message_final");
          // a genuine new user turn — any audio still queued from the PREVIOUS
          // assistant turn is now stale; drop it so a late chunk can't play over
          // (or after) the new exchange.
          this._outputGen = (this._outputGen || 0) + 1;
          this._flushPlayback();
          this._assistantEnded = false;
          this._setState("generating");
          // start the "connected but silent" watchdog — cleared by audio_output
          this._armNoAudioWatch();
          break;
        }
        case "assistant_message": {
          const content = (m.message && m.message.content) || "";
          // Eliana replying => the user's utterance is DEFINITELY complete.
          // Fallback finalize for EVI configs that only stream interim
          // user_message events and never send a non-interim one.
          this._finalizeUserTranscript("assistant_message");
          if (content) {
            this._diag.assistantMessages++;
            this._diagLog("assistant_message", "(CLM reply reached Hume)");
            // register what Hume is ABOUT to speak, for the self-echo guard
            try { registerAssistantSpeech(content); } catch (_) {}
            this.h.onAssistant && this.h.onAssistant(content);
          }
          break;
        }
        case "audio_output":
          this._sawAudioThisTurn = true;
          this._clearNoAudioWatch();
          this._finalizeUserTranscript("audio_output");   // belt-and-braces fallback
          this._diag.audioChunks++;
          if (this._diag.firstAudioOutputMs == null) {
            this._diag.firstAudioOutputMs = this._t0 ? Math.round(this._nowMs() - this._t0) : null;
            this._mark("audio_output");
          }
          if (this.state !== "speaking") { this._setState("speaking"); this._diag.playbackStarts++; this._diagLog("playback_started"); }
          this._enqueueAudio(m.data, this._outputGen || 0);
          break;
        case "assistant_end":
          this._assistantEnded = true;
          this._clearNoAudioWatch();
          this._diagLog("assistant_end");
          this._resetUserTurn();      // turn over — next user_message is a new utterance
          try { endAssistantSpeech(); } catch (_) {}
          this._maybeFinishSpeaking();
          break;
        case "user_interruption":
          this._outputGen = (this._outputGen || 0) + 1;
          this._clearNoAudioWatch();
          this._resetUserTurn();      // the barge-in utterance is a fresh turn
          this._flushPlayback();
          try { endAssistantSpeech(); } catch (_) {}
          this._setState("listening");
          try { fetch("/api/voice/interruption", { method: "POST" }); } catch (_) {}
          break;
        case "error":
          this._clearNoAudioWatch();
          this._diag.lastError = "evi error: " + (m.message || m.code || "unknown");
          this._diagLog("hume_error", (m.message || m.code || "unknown"));
          this.h.onError && this.h.onError("Hume: " + (m.message || m.code || "unknown error"));
          break;
        default:
          break;   // tool_call / assistant_prosody / etc — not needed here
      }
    }

    async _enqueueAudio(b64, gen) {
      if (!b64 || !this.audioCtx) return;
      // stale: this chunk belongs to a turn that has since been superseded
      // (the user spoke again / interrupted). Never play it.
      if (gen != null && gen !== (this._outputGen || 0)) {
        vlog("[hume] dropped stale audio chunk gen", gen, "!=", this._outputGen);
        return;
      }
      let buf;
      try {
        const bytes = base64ToBytes(b64);
        buf = await this.audioCtx.decodeAudioData(bytes.buffer.slice(0));
      } catch (e) {
        // raw linear16 fallback (24k mono) if a chunk isn't WAV-wrapped
        try {
          const pcm = new Int16Array(base64ToBytes(b64).buffer);
          buf = this.audioCtx.createBuffer(1, pcm.length, 24000);
          const ch = buf.getChannelData(0);
          for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
        } catch (e2) { return; }
      }
      // re-check after the async decode — an interruption may have bumped the gen
      if (gen != null && gen !== (this._outputGen || 0)) return;
      const src = this.audioCtx.createBufferSource();
      src.buffer = buf;
      src._gen = gen;
      src.connect(this.playGain);
      const now = this.audioCtx.currentTime;
      const startAt = Math.max(now, this._playCursor);
      src.start(startAt);
      this._playCursor = startAt + buf.duration;
      this._liveSources.add(src);
      src.onended = () => {
        this._liveSources.delete(src);
        this._maybeFinishSpeaking();
      };
    }

    _flushPlayback() {
      for (const s of this._liveSources) { try { s.stop(); } catch (_) {} }
      this._liveSources.clear();
      this._playCursor = this.audioCtx ? this.audioCtx.currentTime : 0;
    }

    _maybeFinishSpeaking() {
      if (!this._assistantEnded) return;
      if (this._liveSources.size > 0) return;
      if (this.state === "speaking" || this.state === "generating") {
        const next = this.micOn ? "listening" : "idle";
        this._setState(next);
      }
    }

    // ── audio level → avatar ──
    _startLevelLoop() {
      cancelAnimationFrame(this._levelRaf);
      const tick = () => {
        if (!this.running) return;
        let rms = 0;
        if (this.analyser && this._liveSources.size > 0) {
          this.analyser.getFloatTimeDomainData(this._analyserBuf);
          let sum = 0;
          for (let i = 0; i < this._analyserBuf.length; i++) {
            const v = this._analyserBuf[i]; sum += v * v;
          }
          rms = Math.sqrt(sum / this._analyserBuf.length);
        }
        this.h.onLevel && this.h.onLevel(Math.min(1, rms * 2.2));
        this._levelRaf = requestAnimationFrame(tick);
      };
      this._levelRaf = requestAnimationFrame(tick);
    }

    _send(obj) {
      if (this.ws && this.ws.readyState === 1) {
        try { this.ws.send(JSON.stringify(obj)); } catch (_) {}
      }
    }
    _postState(patch) {
      try {
        fetch("/api/voice/state", {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify(patch), keepalive: true,
        });
      } catch (_) {}
    }
    _setState(s) {
      if (this.state === s) return;
      this.state = s;
      this.h.onPhase && this.h.onPhase(s);
      if (s === "listening" || s === "idle" || s === "speaking") {
        this._postState({ phase: s });
      }
    }
    _fail(msg) {
      this._diag.lastError = "[" + this._stage + "] " + msg;
      // 2B.8 TASK 8/9 — ALWAYS visible: the exact first-failed-stage + reason,
      // with elapsed ms, for a real live run without needing ?vdebug.
      try { console.log("[HUME RESTART] FAILED at stage=" + this._stage,
        "elapsed=" + (this._t0 ? Math.round(this._nowMs() - this._t0) : "?") + "ms",
        "reason=" + msg); } catch (_) {}
      this.state = "error";
      this.h.onError && this.h.onError(msg);
      this._teardown();
    }
    _teardown() {
      this.running = false;
      this._starting = false;
      this._epoch += 1;   // void any await still pending in a superseded start()
      this.micOn = false;
      this._micFramesSent = 0;
      this._micRms = 0;
      this._clearNoAudioWatch();
      this._clearStartWatch();
      this._clearMicFlowWatch();
      try { (global.cancelAnimationFrame || (() => {}))(this._levelRaf); } catch (_) {}
      this._levelRaf = 0;
      this.h.onLevel && this.h.onLevel(0);
      if (this.ws) {
        try { this.ws.onclose = null; this.ws.onerror = null; this.ws.close(); } catch (_) {}
        this.ws = null;
      }
      this._flushPlayback && this._flushPlayback();
      try { endAssistantSpeech(); } catch (_) {}
      if (this.workletNode) { try { this.workletNode.port.onmessage = null; this.workletNode.disconnect(); } catch (_) {} this.workletNode = null; }
      if (this.srcNode) { try { this.srcNode.disconnect(); } catch (_) {} this.srcNode = null; }
      if (this.micStream) { this.micStream.getTracks().forEach(t => { try { t.stop(); } catch (_) {} }); this.micStream = null; }
      if (this.audioCtx) { try { this.audioCtx.close(); } catch (_) {} this.audioCtx = null; }
      this.analyser = null; this.playGain = null; this._liveSources.clear();
      // teardown is COMPLETE — the object is idle and fully restartable. A
      // subsequent start() must never be blocked by a stale `_closing` from a
      // prior stop() (2B.7 "ElevenLabs -> Hume: Hume no longer works").
      this._closing = false;
      this._resetUserTurn && this._resetUserTurn();
      if (this.state !== "error") { this.state = "idle"; this._stage = "idle"; this._diag.stage = "idle"; }
    }
  }

  if (supported || typeof window !== "undefined") global.ElianaHumeVoice = new HumeVoice();

  // Node: expose the pure voice-text helpers (bootstrap / prosody / self-echo)
  // for test_selfecho.js, plus the HumeVoice class for test_hume_startup.js
  // (which injects fake browser globals to drive the startup stage machine).
  if (typeof module !== "undefined" && module.exports) {
    module.exports = Object.assign({}, global.ElianaVoiceText, { HumeVoice });
  }
})(typeof window !== "undefined" ? window : globalThis);
