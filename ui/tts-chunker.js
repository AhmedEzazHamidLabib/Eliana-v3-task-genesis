/* ELIANA V-Model — speech-safe streaming chunker.
 *
 * Splits a token/delta stream of assistant text into speakable chunks so a TTS
 * provider (ElevenLabs) can start speaking sentence 1 while sentence 2 is still
 * being generated. NEVER splits token-by-token; breaks only at natural speakable
 * boundaries, with a bounded max-wait so a long run-on can't delay speech.
 *
 *   const c = createSpeechChunker();
 *   c.push("Yeah. I'm here");  c.take()  -> "Yeah."
 *                              c.take()  -> null   (rest not speakable yet)
 *   c.push(". What's going on?");        -> next take() -> "I'm here."  etc.
 *   c.flush() -> the remaining tail (call at end of stream)
 *
 * Loaded before ui/app.js; require()-able in Node for test_tts_chunker.js.
 */
(function (root) {
  "use strict";

  function createSpeechChunker(opts) {
    const o = opts || {};
    const SOFT = o.softChars != null ? o.softChars : 90;   // look for a clause break past here
    const HARD = o.hardChars != null ? o.hardChars : 220;  // force a word-boundary break past here
    const MIN  = o.minChars  != null ? o.minChars  : 12;   // never emit shorter than this
    // FIRST chunk only: tighter bounds so audio STARTS sooner and on a smaller
    // mp3 (the browser must download+decode the whole chunk-0 body before any
    // sound — measured 130-1300 ms, chunk-0-size dependent). Later chunks keep
    // the roomier defaults so speech stays natural.
    const F_SOFT = o.firstChunkSoftChars != null ? o.firstChunkSoftChars : SOFT;
    const F_HARD = o.firstChunkHardChars != null ? o.firstChunkHardChars : HARD;

    const SENTENCE_END = /[.!?…]+["')\]]*(?=\s|$)/;         // a completed sentence
    const CLAUSE_BREAK = /[;:—–,](?=\s)/;                   // a strong clause boundary

    let pending = "";
    let emitted = 0;                                        // chunks produced so far

    function take(force) {
      const r = _take(force);
      if (r !== null) emitted++;
      return r;
    }

    function _take(force) {
      const soft = emitted === 0 ? F_SOFT : SOFT;           // tighter for chunk 0
      const hard = emitted === 0 ? F_HARD : HARD;
      const s = pending;
      if (!s.trim()) return null;

      // 1. a completed sentence — always speakable
      const se = s.search(SENTENCE_END);
      if (se >= 0) {
        const m = s.slice(se).match(SENTENCE_END);
        const cut = se + m[0].length;
        const chunk = s.slice(0, cut).trim();
        if (chunk.length >= 1) { pending = s.slice(cut).replace(/^\s+/, ""); return chunk; }
      }
      // 2. a strong clause boundary, once we've accumulated a soft minimum
      if (s.length >= soft) {
        const cb = s.slice(0, hard).search(CLAUSE_BREAK);
        if (cb >= MIN) { pending = s.slice(cb + 1).replace(/^\s+/, ""); return s.slice(0, cb + 1).trim(); }
      }
      // 3. forced flush (max-wait elapsed / end of stream): emit the whole tail
      //    if it's short enough, else break at the last word boundary
      if (force && s.trim().length >= 1) {
        if (s.trim().length <= hard) { pending = ""; return s.trim(); }
        let br = s.lastIndexOf(" ", hard);
        if (br < MIN) br = hard;
        pending = s.slice(br).replace(/^\s+/, "");
        return s.slice(0, br).trim();
      }
      // 4. hard cap while still streaming: break at the last word boundary
      if (s.length >= hard) {
        let br = s.lastIndexOf(" ", hard);
        if (br < MIN) br = hard;
        pending = s.slice(br).replace(/^\s+/, "");
        return s.slice(0, br).trim();
      }
      return null;
    }

    return {
      push(text) { pending += (text || ""); },
      take,
      // pull every speakable chunk that's ready right now (force=true also
      // flushes a non-speakable tail as a final chunk)
      drain(force) { const out = []; let c; while ((c = take(force)) !== null) out.push(c); return out; },
      flush() { const t = pending.trim(); pending = ""; return t; },
      peek() { return pending; },
      get length() { return pending.length; },
    };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { createSpeechChunker };
  else root.createSpeechChunker = createSpeechChunker;
})(typeof window !== "undefined" ? window : globalThis);
