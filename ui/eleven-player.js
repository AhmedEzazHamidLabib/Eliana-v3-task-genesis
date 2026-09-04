/* ELIANA V-Model — ElevenLabs conversational streaming player.
 *
 * Terra text stream ─▶ speech-safe chunker ─▶ per-chunk POST /api/voice/tts
 *   ─▶ parallel decode ─▶ ORDERED, gapless WebAudio playback queue.
 *
 * ONE WebAudio graph, ONE active turn generation. First audio starts on the
 * first speakable phrase while the rest of the reply is still generating.
 *
 * SPEAKING is a TURN-level concept, not a chunk-level one: the turn is done
 * ONLY when Terra has ended AND the chunker is drained AND no TTS fetch is in
 * flight AND nothing is waiting to be scheduled AND no source is
 * scheduled/playing. A single BufferSource `onended` never settles the turn.
 *
 *   const p = createElevenPlayer({ fetch, AudioContext, createChunker,
 *     registerAssistantSpeech, endAssistantSpeech, setAudioLevel, onNote, log });
 *   p.setOnDone(fn);
 *   const g = p.startTurn();          // allocates + starts a generation
 *   p.pushText(g, deltaText); ...     // stream deltas
 *   p.endTurn(g);                     // Terra finished — flush the tail
 *   p.cancel("barge-in");             // stop everything (queue + fetches + sources)
 *   p.speakOneShot(fullText);         // greeting / any complete string
 *
 * Loaded before ui/app.js; require()-able in Node for test_eleven_queue.js
 * (inject a fake AudioContext + fetch + timers).
 */
(function (root) {
  "use strict";

  function createElevenPlayer(deps) {
    const d = deps || {};
    const fetchFn = d.fetch || ((...a) => root.fetch(...a));
    const AC = d.AudioContext || root.AudioContext || root.webkitAudioContext;
    const AbortCtrl = d.AbortController || root.AbortController;
    const registerAssistantSpeech = d.registerAssistantSpeech || (() => {});
    const endAssistantSpeech = d.endAssistantSpeech || (() => {});
    const setAudioLevel = d.setAudioLevel || (() => {});
    const onNote = d.onNote || (() => {});
    const onMark = d.onMark || (() => {});   // (name, meta) — first-audio latency trace
    const log = d.log || (() => {});
    const nowMs = () => (root.performance && root.performance.now
      ? root.performance.now() : Date.now());
    const setTimer = d.setTimer || ((fn, ms) => setTimeout(fn, ms));
    const clearTimer = d.clearTimer || ((id) => clearTimeout(id));
    const raf = d.raf || root.requestAnimationFrame || ((fn) => setTimer(fn, 16));
    const caf = d.caf || root.cancelAnimationFrame || ((id) => clearTimer(id));
    // Max wait before chunk 0 is force-emitted with no natural boundary yet.
    // Measured live: a natural sentence/clause boundary almost always lands
    // first (72-703 ms), so this only bites on a long run-on opener — 700 ms
    // keeps that case tolerable without ever splitting mid-phrase early.
    const FIRST_WAIT_MS = d.firstWaitMs != null ? d.firstWaitMs : 700;
    // chunk 0 gets tighter bounds (smaller mp3 => less to download+decode
    // before ANY sound); later chunks keep the roomy defaults.
    const CHUNK_OPTS = d.chunkOpts || { firstChunkSoftChars: 45, firstChunkHardChars: 130 };
    const ttsUrl = d.ttsUrl || "/api/voice/tts";
    const mkChunker = d.createChunker || root.createSpeechChunker || (() => {
      let p = "";
      return { push(t) { p += t || ""; },
        drain(f) { const t = p.trim(); p = ""; return f && t ? [t] : []; },
        flush() { const t = p.trim(); p = ""; return t; },
        peek() { return p; }, get length() { return p.length; } };
    });

    let replyGen = 0;
    let ctx = null, analyser = null, aBuf = null, ctxResumeErr = null;
    let chunker = mkChunker(CHUNK_OPTS);
    let curGen = -1, chunkIdx = 0, nextToSchedule = 0, playCursor = 0;
    let ended = false, speaking = false, levelRaf = 0, firstWaitTimer = null;
    let turnText = "";                  // the FULL assistant reply text this turn
    let lastError = null;
    let suspendWatch = 0;
    const decoded = new Map();          // idx -> { buf, text }
    const controllers = new Set();      // in-flight fetch AbortControllers
    const scheduled = new Set();        // BufferSources scheduled / playing
    const completed = new Set();        // chunk idx whose playback ended / was skipped
    let onDone = () => {};

    function ensureCtx() {
      if (!ctx || ctx.state === "closed") {
        ctx = new AC();
        ctxResumeErr = null;
        analyser = ctx.createAnalyser(); analyser.fftSize = 512;
        aBuf = new Float32Array(analyser.fftSize);
        analyser.connect(ctx.destination);
        playCursor = ctx.currentTime;   // a fresh context — never carry a stale cursor
        ctx.onstatechange = () => {
          if (ctx && ctx.state === "running" && curGen >= 0) {
            ctxResumeErr = null; scheduleReady(curGen);
          }
        };
      }
      if (ctx.state === "suspended") {
        try {
          const pr = ctx.resume();
          if (pr && pr.then) pr.then(() => { ctxResumeErr = null; })
            .catch((e) => { ctxResumeErr = String((e && e.message) || e); });
        } catch (e) { ctxResumeErr = String((e && e.message) || e); }
      }
      return ctx;
    }

    function armSuspendWatch(gen) {
      if (suspendWatch) return;
      suspendWatch = setTimer(() => {
        suspendWatch = 0;
        if (gen !== curGen || !speaking) return;
        if (ctx && ctx.state !== "running" && scheduled.size > 0) {
          lastError = "AudioContext stuck '" + ctx.state + "'"
            + (ctxResumeErr ? " (" + ctxResumeErr + ")" : "");
          onNote("⚠ ElevenLabs audio is blocked — the browser suspended the audio "
            + "context (autoplay policy). Click anywhere on the page, then speak again.");
          try { const pr = ctx.resume(); if (pr && pr.catch) pr.catch(() => {}); } catch (_) {}
          armSuspendWatch(gen);
        }
      }, 3000);
    }
    function clearSuspendWatch() { if (suspendWatch) { clearTimer(suspendWatch); suspendWatch = 0; } }

    function levelTick() {
      if (!speaking || !analyser) { setAudioLevel(0); levelRaf = 0; return; }
      try {
        analyser.getFloatTimeDomainData(aBuf);
        let s = 0; for (let i = 0; i < aBuf.length; i++) s += aBuf[i] * aBuf[i];
        setAudioLevel(Math.min(1, Math.sqrt(s / aBuf.length) * 2.4));
      } catch (_) {}
      levelRaf = raf(levelTick);
    }
    function clearFirstWait() { if (firstWaitTimer) { clearTimer(firstWaitTimer); firstWaitTimer = null; } }

    // 2B.7 — bounded TTS concurrency. Firing a fetch for EVERY chunk the moment
    // the chunker emits it put 8-13 simultaneous POST /api/voice/tts in flight,
    // which hit the ElevenLabs account concurrency limit and stalled (ReadError
    // after ~20 s, 5 s+ first-byte). chunk 0 is always dispatched immediately
    // (first-audio priority); the rest queue and run at most MAX_INFLIGHT at a
    // time, in order, so a small prefetch stays ahead of playback without
    // fanning out.
    // The in-flight limit gates the NETWORK request only (that is what the
    // ElevenLabs account concurrency limit cares about). The slot is released
    // as soon as the audio body is downloaded / the request fails — local
    // decode + scheduling are unbounded and never block the pipeline.
    const MAX_INFLIGHT = d.maxInflightTts != null ? d.maxInflightTts : 3;
    let ttsInFlight = 0;
    const synthQueue = [];   // [{gen, idx, text}] pending dispatch
    function _dispatch(job) {
      if (job.gen !== curGen) { pumpSynth(); return; }
      ttsInFlight++;
      let released = false;
      const releaseNet = () => {
        if (released) return;
        released = true;
        ttsInFlight = Math.max(0, ttsInFlight - 1);
        pumpSynth();
      };
      synth(job.gen, job.idx, job.text, releaseNet).catch(() => {}).finally(releaseNet);
    }
    function pumpSynth() {
      while (ttsInFlight < MAX_INFLIGHT && synthQueue.length) {
        _dispatch(synthQueue.shift());
      }
    }

    function drain(force) {
      for (const c of chunker.drain(force)) {
        clearFirstWait();
        const idx = chunkIdx++;
        if (idx === 0) onMark("chunk0_emitted", { chars: c.length });
        // chunk 0 jumps the queue (first-audio priority); the rest are ordered.
        if (idx === 0) _dispatch({ gen: curGen, idx, text: c });
        else { synthQueue.push({ gen: curGen, idx, text: c }); pumpSynth(); }
      }
    }

    async function synth(gen, idx, text, releaseNet) {
      releaseNet = releaseNet || (() => {});
      const ctrl = new AbortCtrl(); controllers.add(ctrl);
      let arr;
      if (idx === 0) onMark("chunk0_tts_fetch_start", { chars: text.length });
      try {
        const r = await fetchFn(ttsUrl, {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ text, turn_id: gen + "." + idx }), signal: ctrl.signal,
        });
        controllers.delete(ctrl);
        if (gen !== curGen) { releaseNet(); return; }
        if (idx === 0) onMark("chunk0_tts_response", { status: r.status });
        if (!r.ok) {
          let msg = "HTTP " + r.status;
          try { const j = await r.json(); if (j && j.error) msg = j.error; } catch (_) {}
          releaseNet();
          return chunkFail(gen, idx, msg);
        }
        arr = await r.arrayBuffer();
        if (idx === 0) onMark("chunk0_body_complete", { bytes: arr.byteLength });
        releaseNet();                       // network slot free — decode is local
      } catch (e) {
        controllers.delete(ctrl);
        releaseNet();
        if ((e && e.name === "AbortError") || gen !== curGen) return;
        return chunkFail(gen, idx, "request failed: " + ((e && e.message) || e));
      }
      if (gen !== curGen) return;
      let buf;
      try { buf = await ensureCtx().decodeAudioData(arr.slice ? arr.slice(0) : arr); }
      catch (e) { if (gen !== curGen) return; return chunkFail(gen, idx, "decode failed"); }
      if (gen !== curGen) return;
      if (idx === 0) onMark("chunk0_decoded", { seconds: +buf.duration.toFixed(2) });
      decoded.set(idx, { buf, text });
      scheduleReady(gen);
    }

    function chunkFail(gen, idx, msg) {
      if (gen !== curGen) return;
      lastError = "chunk " + idx + ": " + msg;
      if (idx === 0 && nextToSchedule === 0) {
        onNote("⚠ ElevenLabs voice error — " + msg
          + ". Spoken reply skipped; the text is unaffected.");
        cancel("first-chunk error");
        onDone();
        return;
      }
      log("chunk " + idx + " failed: " + msg + " (skipped)");
      decoded.set(idx, { buf: null, text: "" });
      scheduleReady(gen);
    }

    function scheduleReady(gen) {
      if (gen !== curGen) return;
      const c = ensureCtx();
      while (decoded.has(nextToSchedule)) {
        const { buf, text } = decoded.get(nextToSchedule);
        decoded.delete(nextToSchedule);
        const idx = nextToSchedule++;
        if (!buf) { completed.add(idx); maybeFinish(gen); continue; }   // skipped chunk
        const src = c.createBufferSource();
        src.buffer = buf; src.connect(analyser);
        const startAt = Math.max(c.currentTime + 0.02, playCursor);
        src.start(startAt);
        playCursor = startAt + buf.duration;
        src._idx = idx;
        scheduled.add(src);
        // register the CUMULATIVE turn text (not just this chunk) for the
        // self-echo guard as the chunk begins — the recognizer re-hears her
        // whole reply, so the guard must cover it all.
        const delayMs = Math.max(0, (startAt - c.currentTime) * 1000);
        const echoText = turnText || text;
        setTimer(() => {
          if (gen === curGen) { try { registerAssistantSpeech(echoText); } catch (_) {} }
        }, delayMs);
        if (idx === 0) {
          onMark("chunk0_scheduled", { queue_wait_ms: +delayMs.toFixed(0) });
          setTimer(() => { if (gen === curGen) onMark("first_audio", {}); }, delayMs);
        }
        if (!levelRaf) levelRaf = raf(levelTick);
        if (c.state !== "running") armSuspendWatch(gen);
        src.onended = () => { scheduled.delete(src); completed.add(src._idx); maybeFinish(gen); };
      }
      maybeFinish(gen);
    }

    function maybeFinish(gen) {
      if (gen !== curGen) return;
      // TURN-LEVEL completion. `nextToSchedule >= chunkIdx` is the key guard: a
      // chunk whose fetch has resolved but whose decode is still in flight is
      // NOT in `controllers` and NOT yet in `decoded` — it is only visible as
      // "requested (chunkIdx) but not yet consumed by the ordered queue
      // (nextToSchedule)". Without this the turn settled early and later chunks
      // "disappeared" (the real-hardware "only the first chunk speaks" bug).
      if (ended && chunker.length === 0 && controllers.size === 0
          && synthQueue.length === 0 && ttsInFlight === 0
          && nextToSchedule >= chunkIdx
          && decoded.size === 0 && scheduled.size === 0) {
        speaking = false;
        clearFirstWait();
        clearSuspendWatch();
        if (levelRaf) { caf(levelRaf); levelRaf = 0; }
        setAudioLevel(0);
        try { endAssistantSpeech(); } catch (_) {}
        curGen = -1;
        onDone();
      }
    }

    function cancel(why) {
      for (const ctrl of controllers) { try { ctrl.abort(); } catch (_) {} }
      controllers.clear();
      synthQueue.length = 0; ttsInFlight = 0;   // 2B.7 — drop queued TTS jobs
      for (const src of scheduled) { try { src.onended = null; src.stop(); } catch (_) {} }
      scheduled.clear();
      decoded.clear();
      completed.clear();
      clearFirstWait();
      clearSuspendWatch();
      if (levelRaf) { caf(levelRaf); levelRaf = 0; }
      if (speaking) { speaking = false; try { endAssistantSpeech(); } catch (_) {} }
      setAudioLevel(0);
      chunker = mkChunker(CHUNK_OPTS); chunkIdx = 0; nextToSchedule = 0; ended = false; curGen = -1; turnText = "";
      if (why) log("cancelled: " + why);
    }
    function releaseCtx() {
      cancel("release");
      if (ctx && ctx.state !== "closed") { try { ctx.close(); } catch (_) {} }
      ctx = null; analyser = null;
    }

    const api = {
      setOnDone(fn) { onDone = fn || (() => {}); },
      isSpeaking: () => speaking,
      gen: () => curGen,
      replyGen: () => replyGen,
      turnText: () => turnText,
      debug: () => ({
        generation: curGen, replyGen,
        generationEnded: ended, speaking,
        chunkerRemaining: (chunker.peek ? chunker.peek() : "").slice(0, 160),
        chunkerLength: chunker.length,
        chunksCreated: chunkIdx,
        ttsRequestsInFlight: controllers.size,
        ttsInFlight, ttsQueued: synthQueue.length, maxInflight: MAX_INFLIGHT,
        decodedIndexes: [...decoded.keys()].sort((a, b) => a - b),
        scheduledIndexes: [...scheduled].map(s => s._idx).sort((a, b) => a - b),
        currentlyPlaying: [...scheduled].map(s => s._idx).sort((a, b) => a - b)[0] ?? null,
        completedIndexes: [...completed].sort((a, b) => a - b),
        nextToSchedule, playCursor: +Number(playCursor).toFixed(3),
        audioContextState: ctx ? ctx.state : "none",
        audioContextResumeError: ctxResumeErr,
        lastError,
        turnChars: turnText.length,
      }),
      startTurn() {
        cancel("new turn");
        const g = ++replyGen;
        curGen = g; chunkIdx = 0; nextToSchedule = 0; ended = false;
        chunker = mkChunker(CHUNK_OPTS); speaking = true; turnText = ""; lastError = null;
        completed.clear();
        playCursor = ensureCtx().currentTime;
        return g;
      },
      pushText(gen, delta) {
        if (gen !== curGen) return;
        turnText += (delta || "");
        chunker.push(delta);
        if (chunkIdx === 0 && !firstWaitTimer && chunker.length > 0) {
          firstWaitTimer = setTimer(() => {
            firstWaitTimer = null;
            if (curGen === gen && chunkIdx === 0 && chunker.length >= 12) drain(true);
          }, FIRST_WAIT_MS);
        }
        drain(false);
      },
      endTurn(gen) {
        if (gen !== curGen) return;
        ended = true;
        drain(true);                     // flush every remaining speakable chunk
        const tail = (chunker.flush ? chunker.flush() : "").trim();
        if (tail) {
          clearFirstWait();
          const idx = chunkIdx++;
          if (idx === 0) { onMark("chunk0_emitted", { chars: tail.length }); _dispatch({ gen: curGen, idx, text: tail }); }
          else { synthQueue.push({ gen: curGen, idx, text: tail }); pumpSynth(); }
        }
        maybeFinish(gen);
      },
      speakOneShot(text) {
        const g = api.startTurn();
        api.pushText(g, text || "");
        api.endTurn(g);
        return g;
      },
      cancel, releaseCtx,
    };
    return api;
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { createElevenPlayer };
  else root.createElevenPlayer = createElevenPlayer;
})(typeof window !== "undefined" ? window : globalThis);
