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
g.AudioWorkletNode = function () { return { port: {}, connect() {}, disconnect() {} }; };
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
    else if (wsBehavior === "open") { ws.readyState = 1; ws.onopen && ws.onopen(); }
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

  // ── 5. full success path -> reaches 'listening', running, diag counters ──
  {
    wsBehavior = "open";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(10);
    const d = v.diagnostics();
    check("ok: stage == listening", d.stage === "listening", d.stage);
    check("ok: running == true", v.running === true);
    check("ok: _starting == false once open", v._starting === false);
    check("ok: wsOpenCount == 1", d.wsOpenCount === 1);
    check("ok: sessionSettingsSent", d.sessionSettingsSent === true);
    check("ok: getUserMediaOk + tokenOk + workletAttached", d.getUserMediaOk === true && d.tokenOk === true && d.workletAttached === true);
    check("ok: phases include listening", bag.phases.includes("listening"), bag.phases);
    v.stop();
  }

  // ── 6. retry after a failure works (a stuck _starting would block it) ──
  {
    micBehavior = "denied"; wsBehavior = "open"; tokenBehavior = "ok";
    const v = new HumeVoice(); const bag = { phases: [] };
    await v.start(handlers(bag)); await wait(5);
    check("retry: first attempt errored", v.state === "error" && v._starting === false);
    micBehavior = "ok";
    await v.start(handlers(bag)); await wait(10);
    check("retry: second attempt reaches listening", v.diagnostics().stage === "listening" && v.running === true);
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
