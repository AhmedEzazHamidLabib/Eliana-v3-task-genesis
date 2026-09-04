/* CHECKPOINT 2B.2 — Hume EVI browser startup stage machine (ui/hume-voice.js).
 *
 * Injects fake browser globals to drive HumeVoice.start() through each stage:
 *   start -> audiocontext -> getusermedia -> mic_stream -> worklet -> token
 *         -> websocket -> ws_open -> session_settings_sent -> listening
 * Asserts: the correct stage is recorded on failure, EVERY failure clears
 * `_starting` (so a retry works), the watchdog voids an in-flight attempt, and
 * diagnostics() exposes the boundary without secrets.
 *
 *   run:  node test_hume_startup.js
 */
"use strict";

// ── fake browser environment ────────────────────────────────────────────────
const g = global;
g.window = g;
let micBehavior = "ok";          // ok | denied | notfound | dead-track
let tokenBehavior = "ok";        // ok | http500 | network
let wsBehavior = "open";         // open | close-before-open | throw
let tokenDelayMs = 0;
const deferred = [];

function FakeAudioContext() {
  return {
    state: "running", sampleRate: 48000, currentTime: 0, destination: {},
    resume: () => Promise.resolve(),
    createGain: () => ({ gain: {}, connect() {} }),
    createAnalyser: () => ({ fftSize: 0, connect() {}, getFloatTimeDomainData() {} }),
    createMediaStreamSource: () => ({ connect() {} }),
    audioWorklet: { addModule: () => Promise.resolve() },
    close() {},
  };
}
g.AudioContext = FakeAudioContext;
let workletEmitsFrames = true;   // false => AudioContext-suspended-like (no mic frames)
let workletFrameAmp = 0;          // 0 => silent frames; >0 => non-silent (speech-like)
g.AudioWorkletNode = function () {
  const port = {};
  // model the real worklet: once _onMicFrame is wired, deliver frames
  Object.defineProperty(port, "onmessage", {
    configurable: true,
    set(fn) {
      port._fn = fn;
      if (fn && workletEmitsFrames) {
        port._t = setInterval(() => {
          if (!port._fn) return;
          const buf = new Float32Array(2048);
          if (workletFrameAmp > 0) {
            for (let i = 0; i < buf.length; i++) buf[i] = workletFrameAmp * Math.sin(i * 0.2);
          }
          port._fn({ data: buf });
        }, 2);
      }
    },
    get() { return port._fn; },
  });
  return { port, connect() {}, disconnect() { if (port._t) clearInterval(port._t); } };
};
g.performance = g.performance || { now: () => Date.now() };
g.URL = { createObjectURL: () => "blob:x", revokeObjectURL() {} };
g.Blob = function () {};
g.btoa = (s) => Buffer.from(s, "binary").toString("base64");
g.atob = (s) => Buffer.from(s, "base64").toString("binary");
g.requestAnimationFrame = g.requestAnimationFrame || ((fn) => setTimeout(fn, 16));
g.cancelAnimationFrame = g.cancelAnimationFrame || ((id) => clearTimeout(id));

Object.defineProperty(g, "navigator", {
  configurable: true,
  value: {
    sendBeacon: () => true,
    mediaDevices: {
      getUserMedia: () => {
        if (micBehavior === "denied") return Promise.reject(Object.assign(new Error("no"), { name: "NotAllowedError" }));
        if (micBehavior === "notfound") return Promise.reject(Object.assign(new Error("no dev"), { name: "NotFoundError" }));
        const live = micBehavior !== "dead-track";
        return Promise.resolve({
          getAudioTracks: () => [{ readyState: live ? "live" : "ended", enabled: true, stop() {} }],
          getTracks: () => [{ stop() {} }],
        });
      },
    },
  },
});

g.fetch = (url) => {
  if (String(url).includes("/api/voice/hume/token")) {
    return new Promise((resolve, reject) => {
      const fire = () => {
        if (tokenBehavior === "network") return reject(new Error("getaddrinfo failed"));
        if (tokenBehavior === "http500")
          return resolve({ ok: false, status: 500, json: () => Promise.resolve({ error: "boom" }) });
        resolve({ ok: true, status: 200, json: () => Promise.resolve({ access_token: "TESTTOKEN", config_id: "cfg" }) });
      };
      if (tokenDelayMs > 0) deferred.push(fire); else fire();
    });
  }
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
};

let lastWS = null;
g.WebSocket = function (url) {
  if (wsBehavior === "throw") throw new Error("bad url");
  const ws = { url, readyState: 0, onopen: null, onclose: null, onerror: null, onmessage: null,
    send() {}, close() { ws.readyState = 3; } };
  lastWS = ws;
  setTimeout(() => {
    if (wsBehavior === "close-before-open") { ws.readyState = 3; ws.onclose && ws.onclose({ code: 1006, reason: "no route" }); }
    else if (wsBehavior === "open" || wsBehavior === "open-no-metadata") {
      ws.readyState = 1; ws.onopen && ws.onopen();
      // real Hume sends chat_metadata as the first message once the session is
      // established — that is what promotes the client to "listening".
      if (wsBehavior === "open") {
        setTimeout(() => ws.onmessage && ws.onmessage({
          data: JSON.stringify({ type: "chat_metadata", chat_id: "c1", chat_group_id: "g1" }),
        }), 2);
      }
    }
  }, 1);
  return ws;
};

const { HumeVoice } = require("./ui/hume-voice.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
function handlers(bag) {
  return {
    onPhase: (p) => bag.phases.push(p),
    onError: (m) => { bag.error = m; },
    onClose: () => { bag.closed = true; },
    onLevel() {}, onPartial() {}, onUser() {}, onAssistant() {}, onMeta() {}, onDegraded() {},
  };
}

(async () => {
  // ── 1. getUserMedia denied -> fail at 'getusermedia', _starting cleared ──
  {
    micBehavior = "denied"; tokenBehavior = "ok"; wsBehavior = "open";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(5);
    const d = v.diagnostics();
    check("denied: stage == getusermedia", d.stage === "getusermedia", d.stage);
    check("denied: state == error", v.state === "error");
    check("denied: _starting cleared", v._starting === false);
    check("denied: getUserMediaOk == false", d.getUserMediaOk === false);
    check("denied: error mentions permission", /permission denied/i.test(bag.error || ""), bag.error);
    check("denied: lastError records the boundary", /getusermedia/.test(d.lastError || ""), d.lastError);
  }

  // ── 2. no live audio track -> fail at 'mic_stream' ──
  {
    micBehavior = "dead-track";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(5);
    check("dead-track: stage == mic_stream", v.diagnostics().stage === "mic_stream", v.diagnostics().stage);
    check("dead-track: _starting cleared", v._starting === false);
  }

  // ── 3. token endpoint HTTP 500 -> fail at 'token', _starting cleared ──
  {
    micBehavior = "ok"; tokenBehavior = "http500";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(5);
    const d = v.diagnostics();
    check("token500: stage == token", d.stage === "token", d.stage);
    check("token500: tokenOk == false", d.tokenOk === false);
    check("token500: _starting cleared", v._starting === false);
    check("token500: error has no secret, mentions token", /token/i.test(bag.error || "") && !/TESTTOKEN/.test(bag.error || ""));
  }

  // ── 4. websocket closes before opening -> fail, _starting cleared ──
  {
    tokenBehavior = "ok"; wsBehavior = "close-before-open";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(10);
    check("ws-close: stage == websocket", v.diagnostics().stage === "websocket", v.diagnostics().stage);
    check("ws-close: _starting cleared after a pre-open close", v._starting === false);
    check("ws-close: running == false", v.running === false);
    check("ws-close: error names the close code", /1006/.test(bag.error || ""), bag.error);
  }

  // ── 5. full success path -> reaches 'listening' ONLY after chat_metadata +
  //      real mic frames; running, diag boundary timeline populated ──
  {
    wsBehavior = "open"; workletEmitsFrames = true;
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(40);
    const d = v.diagnostics();
    check("ok: stage == listening", d.stage === "listening", d.stage);
    check("ok: running == true", v.running === true);
    check("ok: readyForInput == true", d.readyForInput === true);
    check("ok: _starting == false once listening", v._starting === false);
    check("ok: wsOpenCount == 1", d.wsOpenCount === 1);
    check("ok: sessionSettingsSent", d.sessionSettingsSent === true);
    check("ok: chatMetadata + mic frames recorded",
      d.chatMetadataMs != null && d.micFramesSent > 0 && d.firstMicFrameMs != null,
      { cm: d.chatMetadataMs, frames: d.micFramesSent });
    check("ok: getUserMediaOk + tokenOk + workletAttached", d.getUserMediaOk === true && d.tokenOk === true && d.workletAttached === true);
    check("ok: phases include listening", bag.phases.includes("listening"), bag.phases);
    check("ok: stageTimes has ws_open + chat_metadata + listening",
      d.stageTimes.ws_open != null && d.stageTimes.chat_metadata != null && d.stageTimes.listening != null,
      d.stageTimes);
    v.stop();
  }

  // ── 6. retry after a failure works (a stuck _starting would block it) ──
  {
    micBehavior = "denied"; wsBehavior = "open"; tokenBehavior = "ok"; workletEmitsFrames = true;
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(5);
    check("retry: first attempt errored", v.state === "error" && v._starting === false);
    micBehavior = "ok";
    await v.start(handlers(bag)); await wait(40);
    check("retry: second attempt reaches listening", v.diagnostics().stage === "listening" && v.running === true);
    v.stop();
  }

  // ── 8. ws opens but Hume never sends chat_metadata -> startup watchdog fails
  //      at 'session_settings_sent'; NOT running, NOT "listening" ──
  {
    wsBehavior = "open-no-metadata"; workletEmitsFrames = true; micBehavior = "ok"; tokenBehavior = "ok";
    const v = new HumeVoice(); v._startMs = 40;
    const bag = { phases: [] };
    v.start(handlers(bag));
    await wait(80);
    const d = v.diagnostics();
    check("no-metadata: not running", v.running === false);
    check("no-metadata: state == error", v.state === "error");
    check("no-metadata: stalled at session_settings_sent", d.stage === "session_settings_sent", d.stage);
    check("no-metadata: never announced 'listening'", !bag.phases.includes("listening"), bag.phases);
    check("no-metadata: _starting cleared", v._starting === false);
  }

  // ── 9. chat_metadata arrives but NO mic frames flow (AudioContext suspended
  //      on real hardware) -> mic-flow watchdog fails; NOT "listening" ──
  {
    wsBehavior = "open"; workletEmitsFrames = false; micBehavior = "ok"; tokenBehavior = "ok";
    const v = new HumeVoice(); v._micFlowMs = 30;
    const bag = { phases: [] };
    await v.start(handlers(bag));
    await wait(80);
    const d = v.diagnostics();
    check("no-mic-flow: not running", v.running === false);
    check("no-mic-flow: state == error", v.state === "error");
    check("no-mic-flow: reached chat_metadata but stalled there", d.chatMetadataMs != null && d.stage === "chat_metadata", { cm: d.chatMetadataMs, stage: d.stage });
    check("no-mic-flow: 0 mic frames recorded", d.micFramesSent === 0);
    check("no-mic-flow: error mentions the mic / AudioContext", /microphone audio is NOT reaching|AudioContext/i.test(bag.error || ""), bag.error);
    check("no-mic-flow: never announced 'listening'", !bag.phases.includes("listening"), bag.phases);
    workletEmitsFrames = true;
  }

  // ── 10. mic-signal audit: non-silent outbound frames register RMS/peak/
  //       nonZero/bytes; micLikelySilent is false. (frames pumped directly for
  //       determinism — Node timers are too coarse to accumulate reliably) ──
  {
    wsBehavior = "open"; workletEmitsFrames = false; micBehavior = "ok"; tokenBehavior = "ok";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(20);
    const speech = new Float32Array(2048);
    for (let i = 0; i < speech.length; i++) speech[i] = 0.3 * Math.sin(i * 0.2);
    for (let k = 0; k < 30; k++) v._onMicFrame(speech);
    const d = v.diagnostics();
    check("mic-signal: reached listening", d.stage === "listening" && v.running === true, d.stage);
    check("mic-signal: micRmsMax > 0.05", d.micRmsMax > 0.05, d.micRmsMax);
    check("mic-signal: nonZeroMicFrames == 30", d.nonZeroMicFrames === 30, d.nonZeroMicFrames);
    check("mic-signal: bytesSentToHume == 30*4096", d.bytesSentToHume === 30 * 4096, d.bytesSentToHume);
    check("mic-signal: micLikelySilent == false", d.micLikelySilent === false);
    check("mic-signal: outboundAudioContract declares linear16 + rate",
      !!d.sessionSettings && d.sessionSettings.encoding === "linear16"
      && d.sessionSettings.sample_rate === 48000 && d.sessionSettings.pcm === "int16le",
      d.sessionSettings);
    v.stop();
  }

  // ── 11. silent outbound frames (wrong device / OS-muted): frames flow, RMS
  //       stays ~0, micLikelySilent goes true ──
  {
    wsBehavior = "open"; workletEmitsFrames = false; micBehavior = "ok"; tokenBehavior = "ok";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(20);
    const silent = new Float32Array(2048);   // all zeros
    for (let k = 0; k < 25; k++) v._onMicFrame(silent);
    const d = v.diagnostics();
    check("silent-mic: reached listening (frames DO flow)", v.running === true, d.stage);
    check("silent-mic: micFramesSent == 25", d.micFramesSent === 25, d.micFramesSent);
    check("silent-mic: nonZeroMicFrames == 0", d.nonZeroMicFrames === 0, d.nonZeroMicFrames);
    check("silent-mic: micRmsMax == 0", d.micRmsMax === 0, d.micRmsMax);
    check("silent-mic: micLikelySilent == true", d.micLikelySilent === true);
    v.stop();
  }

  // ── 7. startup watchdog: a stall past _startMs fails at the stalled stage
  //      and an in-flight token fetch that lands later is voided (no ws) ──
  {
    micBehavior = "ok"; tokenBehavior = "ok"; wsBehavior = "open";
    tokenDelayMs = 1;                       // hold the token response
    const v = new HumeVoice(); v._startMs = 40;
    const bag = { phases: [] };
    v.start(handlers(bag));                 // don't await — it's mid-token
    await wait(70);                          // watchdog (40ms) fires while token is held
    check("watchdog: failed at the stalled stage (token)", v.diagnostics().stage === "token", v.diagnostics().stage);
    check("watchdog: _starting cleared by the watchdog", v._starting === false);
    check("watchdog: state == error", v.state === "error");
    const wsBefore = lastWS;
    deferred.forEach((fn) => fn()); deferred.length = 0;   // token finally resolves
    await wait(10);
    check("watchdog: the stale continuation did NOT open a websocket", lastWS === wsBefore);
    check("watchdog: still not running", v.running === false);
    tokenDelayMs = 0;
  }

  console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
  process.exit(fails ? 1 : 0);
})();
