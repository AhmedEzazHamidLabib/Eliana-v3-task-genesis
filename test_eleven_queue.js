/* CHECKPOINT 2B.2 — ElevenLabs streaming player queue completion + state.
 *
 * Drives ui/eleven-player.js with a fake AudioContext / fetch / timers so the
 * whole per-chunk synth -> decode -> ordered playback -> TURN-level finish
 * pipeline is deterministic.
 *
 *   run:  node test_eleven_queue.js
 */
"use strict";
const { createElevenPlayer } = require("./ui/eleven-player.js");
const { createSpeechChunker } = require("./ui/tts-chunker.js");
const V = require("./ui/hume-voice.js");   // isEchoOf + registerAssistantSpeech

// The ui/app.js micSession `submitTurn` guard, in isolation: while the player is
// speaking, an incoming finalized transcript that isEchoOf(turnText) must NOT
// cancel the queue; a materially different one MUST.
function submitGuard(player, text) {
  if (player.isSpeaking() && V.isEchoOf(text, player.turnText())) return "kept";
  if (player.isSpeaking()) { player.cancel("barge-in"); return "barge-in"; }
  return "sent";
}

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name +
    (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}
const tick = () => new Promise((r) => setImmediate(r));
async function settle(n = 6) { for (let i = 0; i < n; i++) await tick(); }

function makeClock() {
  let now = 0, seq = 1;
  const timers = new Map();
  return {
    now: () => now,
    setTimer(fn, ms) { const id = seq++; timers.set(id, { at: now + ms, fn }); return id; },
    clearTimer(id) { timers.delete(id); },
    advance(ms) {
      now += ms;
      for (const [id, t] of [...timers.entries()].sort((a, b) => a[1].at - b[1].at))
        if (t.at <= now) { timers.delete(id); t.fn(); }
    },
  };
}

// A fake WebAudio graph whose decode + playback are driven explicitly by the test.
function harness(opts) {
  opts = opts || {};
  const clock = makeClock();
  const spies = { registered: [], ended: 0, level: [], notes: [], done: 0 };
  const sources = [];             // every BufferSource created (has _idx once scheduled)
  const decodeQueue = [];         // { idx, res }
  const synthCalls = [];          // { gen, idx, text }
  let ctxState = opts.state || "running";
  let ctxCount = 0, theCtx = null;

  function FakeAudioContext() {
    ctxCount++;
    const ctx = {
      get state() { return ctxState; },
      currentTime: 0,
      destination: {},
      onstatechange: null,
      createAnalyser: () => ({ fftSize: 0, connect() {}, getFloatTimeDomainData() {} }),
      createGain: () => ({ gain: {}, connect() {} }),
      createBufferSource() {
        const src = { buffer: null, _idx: null, _startAt: 0, _stopped: false, onended: null,
          connect() {}, start(t) { src._startAt = t; }, stop() { src._stopped = true; } };
        sources.push(src);
        return src;
      },
      decodeAudioData(arr) {
        return new Promise((res) => decodeQueue.push({ idx: arr && arr.__idx, res }));
      },
      resume() {
        if (opts.resumeBlocked) return Promise.reject(new Error("play() failed — autoplay"));
        ctxState = "running"; if (ctx.onstatechange) ctx.onstatechange(); return Promise.resolve();
      },
      close() { ctxState = "closed"; },
    };
    theCtx = ctx;
    return ctx;
  }

  const player = createElevenPlayer({
    AudioContext: FakeAudioContext,
    AbortController: global.AbortController,
    createChunker: createSpeechChunker,
    firstWaitMs: opts.firstWaitMs != null ? opts.firstWaitMs : 1400,
    setTimer: clock.setTimer, clearTimer: clock.clearTimer,
    raf: () => 0, caf: () => {},
    fetch: (url, init) => {
      const body = JSON.parse(init.body);
      const [g, i] = String(body.turn_id).split(".").map(Number);
      synthCalls.push({ gen: g, idx: i, text: body.text });
      if (init.signal && init.signal.aborted) {
        return Promise.reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
      }
      return Promise.resolve({
        ok: true, status: 200,
        json: () => Promise.resolve({}),
        arrayBuffer: () => Promise.resolve({ __idx: i }),   // carries idx for decode ordering
      });
    },
    registerAssistantSpeech: (t) => spies.registered.push(t),
    endAssistantSpeech: () => { spies.ended++; },
    setAudioLevel: (x) => spies.level.push(x),
    onNote: (m) => spies.notes.push(m),
    log: () => {},
  });
  player.setOnDone(() => { spies.done++; });

  return {
    player, clock, spies, sources, synthCalls,
    setCtxState(s) { ctxState = s; },
    resumeCtx() { opts.resumeBlocked = false; ctxState = "running"; if (theCtx && theCtx.onstatechange) theCtx.onstatechange(); },
    ctxCount: () => ctxCount,
    // resolve the pending decodeAudioData for chunk `idx` (order-independent)
    completeDecode(idx, dur = 1.0) {
      const e = decodeQueue.find((x) => x.idx === idx);
      if (!e) throw new Error("no pending decode for idx " + idx);
      decodeQueue.splice(decodeQueue.indexOf(e), 1);
      e.res({ duration: dur });
    },
    failDecode(idx) {
      const e = decodeQueue.find((x) => x.idx === idx);
      if (!e) throw new Error("no pending decode for idx " + idx);
      decodeQueue.splice(decodeQueue.indexOf(e), 1);
      e.res(Promise.reject(new Error("bad audio")));
    },
    pendingDecodes: () => decodeQueue.map((x) => x.idx),
    // simulate a scheduled BufferSource finishing playback
    endSource(idx) {
      const s = sources.find((x) => x._idx === idx && x.onended && !x._stopped);
      if (!s) throw new Error("no live source for idx " + idx);
      const cb = s.onended; s.onended = null; cb();
    },
    scheduledIdx: () => sources.filter((s) => s.onended && !s._stopped).map((s) => s._idx),
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// 1. ONE chunk — starts, plays, finishes exactly once
(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "Eighty-one.");
  h.player.endTurn(g);
  await settle();
  check("1 chunk: one TTS request", h.synthCalls.length === 1, h.synthCalls);
  check("1 chunk: speaking before playback ends", h.player.isSpeaking() === true);
  h.completeDecode(0);
  await settle();
  h.clock.advance(50);          // fire the echo-register timer
  check("1 chunk: source scheduled", h.scheduledIdx().includes(0));
  check("1 chunk: not finished until the source ends", h.spies.done === 0);
  h.endSource(0);
  await settle();
  check("1 chunk: finished once after the source ended", h.spies.done === 1 && h.player.isSpeaking() === false);
  check("1 chunk: endAssistantSpeech fired once (turn level)", h.spies.ended === 1);
})();

// ─────────────────────────────────────────────────────────────────────────────
// 2. 3+ chunks, in-order decode — ordered playback, single finish
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "First sentence here. Second sentence follows. ");
  h.player.pushText(g, "And a third one to close.");
  h.player.endTurn(g);
  await settle();
  check("3ch: three TTS requests", h.synthCalls.length === 3, h.synthCalls.map(c => c.text));
  for (const i of [0, 1, 2]) { h.completeDecode(i); await settle(); }
  h.clock.advance(50);
  check("3ch: all three scheduled in order", JSON.stringify(h.scheduledIdx()) === "[0,1,2]", h.scheduledIdx());
  check("3ch: no early finish while sources are live", h.spies.done === 0);
  h.endSource(0); h.endSource(1); await settle();
  check("3ch: still speaking with chunk 2 live", h.player.isSpeaking() === true && h.spies.done === 0);
  h.endSource(2); await settle();
  check("3ch: finished exactly once after the LAST source", h.spies.done === 1);
}, 40);

// ─────────────────────────────────────────────────────────────────────────────
// 3. OUT-OF-ORDER decode completion — playback stays ordered
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "Alpha one here. Bravo two here. Charlie three here.");
  h.player.endTurn(g);
  await settle();
  check("ooo: 3 requests", h.synthCalls.length === 3);
  h.completeDecode(2); await settle();
  check("ooo: chunk 2 decoded first does NOT play before 0/1", h.scheduledIdx().length === 0, h.scheduledIdx());
  h.completeDecode(0); await settle();
  h.clock.advance(50);
  check("ooo: chunk 0 plays as soon as it is ready", JSON.stringify(h.scheduledIdx()) === "[0]");
  h.completeDecode(1); await settle();
  h.clock.advance(50);
  check("ooo: 1 then the already-decoded 2 flush in order", JSON.stringify(h.scheduledIdx()) === "[0,1,2]", h.scheduledIdx());
  h.endSource(0); h.endSource(1); h.endSource(2); await settle();
  check("ooo: finished once, full order preserved", h.spies.done === 1);
}, 80);

// ─────────────────────────────────────────────────────────────────────────────
// 4. FINAL FORCED TAIL — a reply with no terminal punctuation still speaks fully
setTimeout(async () => {
  for (const [label, reply] of [
    ["period",   "One. Two. Three."],
    ["none",     "just a short thought with no ending"],
    ["dash",     "I was going to say — then I stopped —"],
    ["quote",    'She said "that is fine."'],
    ["shortphrase", "Sentence one is here. ok"],
  ]) {
    const h = harness();
    const g = h.player.startTurn();
    // stream it in two arbitrary halves
    const mid = Math.floor(reply.length / 2);
    h.player.pushText(g, reply.slice(0, mid));
    h.player.pushText(g, reply.slice(mid));
    h.player.endTurn(g);
    await settle();
    const spoken = h.synthCalls.map(c => c.text).join(" ").replace(/\s+/g, " ").trim();
    const want = reply.replace(/\s+/g, " ").trim();
    check("tail[" + label + "]: spoken concatenation == full reply", spoken === want, { spoken, want });
  }
}, 120);

// ─────────────────────────────────────────────────────────────────────────────
// 5. FIRST source ends while later chunks are still synthesizing — NO settle
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "Ready sentence here. Pending sentence follows later.");
  // do NOT endTurn yet — Terra still generating
  await settle();
  h.completeDecode(0); await settle();
  h.clock.advance(50);
  h.endSource(0); await settle();
  check("mid: chunk 0 finished but turn NOT settled (Terra still going)",
        h.spies.done === 0 && h.player.isSpeaking() === true);
  h.player.endTurn(g);
  await settle();
  h.completeDecode(1); await settle();
  h.clock.advance(50);
  h.endSource(1); await settle();
  check("mid: settles only after endTurn + the last chunk", h.spies.done === 1);
}, 160);

// ─────────────────────────────────────────────────────────────────────────────
// 6. AudioContext SUSPENDED then resumed — chunks still play, no lost audio
setTimeout(async () => {
  const h = harness({ state: "suspended", resumeBlocked: true });
  const g = h.player.startTurn();
  h.player.pushText(g, "Hello there. This is the second part.");
  h.player.endTurn(g);
  await settle();
  h.completeDecode(0); h.completeDecode(1); await settle();
  h.clock.advance(50);
  check("suspend: sources are scheduled even while suspended", h.scheduledIdx().length === 2, h.scheduledIdx());
  check("suspend: not falsely finished while audio is blocked", h.spies.done === 0);
  h.clock.advance(3100);   // suspend watchdog fires
  check("suspend: a note is surfaced about blocked audio",
        h.spies.notes.some(n => /suspend|autoplay|blocked/i.test(n)), h.spies.notes);
  // user clicks the page -> context resumes; the schedule loop re-enters
  h.resumeCtx();
  await settle();
  h.endSource(0); h.endSource(1); await settle();
  check("suspend: turn completes once the context resumes and sources finish", h.spies.done === 1);
}, 220);

// ─────────────────────────────────────────────────────────────────────────────
// 7. NO EARLY SETTLE — onDone fires exactly once across a whole turn
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "S1 here now. S2 here now. S3 here now. S4 here now.");
  h.player.endTurn(g);
  await settle();
  for (const i of [0, 1, 2, 3]) { h.completeDecode(i); await settle(); }
  h.clock.advance(50);
  h.endSource(0); await settle(); check("early: not done after chunk 0", h.spies.done === 0);
  h.endSource(1); await settle(); check("early: not done after chunk 1", h.spies.done === 0);
  h.endSource(2); await settle(); check("early: not done after chunk 2", h.spies.done === 0);
  h.endSource(3); await settle();
  check("early: done EXACTLY once at the end", h.spies.done === 1);
}, 280);

// ─────────────────────────────────────────────────────────────────────────────
// 8. real BARGE-IN cancels the whole queue (current + queued + in-flight)
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "One sentence. Two sentence. Three sentence. Four sentence.");
  h.player.endTurn(g);
  await settle();
  h.completeDecode(0); await settle(); h.clock.advance(50);
  check("barge: chunk 0 playing, 1-3 still synthesizing", h.scheduledIdx().length === 1);
  h.player.cancel("barge-in");
  await settle();
  check("barge: not speaking after cancel", h.player.isSpeaking() === false);
  check("barge: every scheduled source stopped", h.sources.every(s => s._stopped || !s.onended));
  check("barge: onDone NOT called by a cancel", h.spies.done === 0);
  // decodes that land AFTER the cancel must not schedule anything
  h.completeDecode(1); h.completeDecode(2); await settle();
  check("barge: post-cancel decode does not resurrect playback", h.scheduledIdx().length === 0);
}, 340);

// ─────────────────────────────────────────────────────────────────────────────
// 9. provider switch (cancel) mid-turn — same clean stop
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "First here now. Second here now.");
  await settle();
  h.completeDecode(0); await settle(); h.clock.advance(50);
  h.player.cancel("provider switch");
  await settle();
  check("switch: queue fully cancelled", h.player.isSpeaking() === false && h.player.gen() === -1);
  // a brand new turn works cleanly afterwards
  const g2 = h.player.startTurn();
  check("switch: a fresh turn gets a new generation", g2 === g + 1);
  h.player.pushText(g2, "Brand new sentence.");
  h.player.endTurn(g2);
  await settle();
  h.completeDecode(0); await settle(); h.clock.advance(50);
  h.endSource(0); await settle();
  check("switch: the new turn completes normally", h.spies.done === 1);
}, 400);

// ─────────────────────────────────────────────────────────────────────────────
// 10. a MIDDLE chunk that fails to decode is skipped; the turn still completes
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "Good one here now. Bad one here now. Last one here now.");
  h.player.endTurn(g);
  await settle();
  check("skip: 3 requests", h.synthCalls.length === 3);
  h.completeDecode(0); await settle(); h.clock.advance(50);
  h.failDecode(1); await settle();                 // chunk 1 audio is unusable
  check("skip: chunk 0 scheduled, chunk 1 skipped (not scheduled)",
        h.scheduledIdx().includes(0) && !h.scheduledIdx().includes(1));
  h.completeDecode(2); await settle(); h.clock.advance(50);
  check("skip: chunk 2 schedules right after the skipped 1", h.scheduledIdx().includes(2));
  h.endSource(0); h.endSource(2); await settle();
  check("skip: the turn still finishes exactly once", h.spies.done === 1);
  check("skip: no early settle happened before the end", h.spies.done === 1);
}, 460);

// ─────────────────────────────────────────────────────────────────────────────
// 11. pure self-echo during playback does NOT cancel the queue; a real
//     barge-in DOES (the ui/app.js submitTurn guard, in isolation)
setTimeout(async () => {
  const h = harness();
  const g = h.player.startTurn();
  h.player.pushText(g, "Nine times nine is eighty-one. That is a perfect square.");
  h.player.endTurn(g);
  await settle();
  h.completeDecode(0); await settle(); h.clock.advance(50);
  check("guard: player is speaking with a queue", h.player.isSpeaking() && h.synthCalls.length === 2);
  const r1 = submitGuard(h.player, "nine times nine is eighty one");
  check("guard: pure chunk-0 echo is KEPT (queue continues)", r1 === "kept" && h.player.isSpeaking(), r1);
  const r2 = submitGuard(h.player, "that is a perfect square");
  check("guard: echo of a later chunk is KEPT too", r2 === "kept" && h.player.isSpeaking());
  const r3 = submitGuard(h.player, "wait stop that is completely wrong");
  check("guard: a real barge-in CANCELS the whole queue", r3 === "barge-in" && !h.player.isSpeaking(), r3);
}, 520);

// ─────────────────────────────────────────────────────────────────────────────
setTimeout(() => {
  console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
  process.exit(fails ? 1 : 0);
}, 800);
