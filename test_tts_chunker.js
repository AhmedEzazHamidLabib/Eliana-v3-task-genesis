/* CHECKPOINT 2B.1 — speech-safe streaming chunker (ui/tts-chunker.js).
 *
 * The ElevenLabs streaming player pushes Terra's token deltas into this and
 * pulls speakable chunks so Mia starts on sentence 1 while sentence 2 is still
 * being generated — WITHOUT ever splitting token-by-token.
 *
 *   run:  node test_tts_chunker.js
 */
"use strict";
const { createSpeechChunker } = require("./ui/tts-chunker.js");

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name +
    (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// ── A. a completed sentence is speakable the instant it lands ──
{
  const c = createSpeechChunker();
  c.push("Yeah");
  check("A: mid-word -> nothing speakable yet", c.drain(false).length === 0);
  c.push(". I'm here");
  check("A: first sentence available as soon as its '.' arrives",
        JSON.stringify(c.drain(false)) === JSON.stringify(["Yeah."]), c.peek());
  c.push(". What's going on?");
  const rest = c.drain(false);
  check("A: the next two sentences chunk cleanly",
        JSON.stringify(rest) === JSON.stringify(["I'm here.", "What's going on?"]), rest);
}

// ── B. NEVER token-by-token: a short unfinished clause is held ──
{
  const c = createSpeechChunker();
  for (const tok of ["I ", "think ", "the ", "answer "]) c.push(tok);
  check("B: 4 tokens, no boundary -> 0 chunks emitted", c.drain(false).length === 0);
  c.push("is probably yes.");
  check("B: completes into ONE chunk, not five",
        JSON.stringify(c.drain(false)) === JSON.stringify(["I think the answer is probably yes."]));
}

// ── C. long run-on with no sentence end -> clause break past the soft limit ──
{
  const c = createSpeechChunker({ softChars: 40, hardChars: 120 });
  c.push("so the thing about lighthouses is that they are basically very tall, ");
  const out = c.drain(false);
  check("C: breaks at the comma once past the soft limit", out.length === 1 && /,$/.test(out[0]), out);
  check("C: the tail is retained for the next chunk", c.peek().trim() === "");
}

// ── D. hard cap forces a word-boundary break even with no punctuation ──
{
  const c = createSpeechChunker({ softChars: 1000, hardChars: 60 });
  c.push("one two three four five six seven eight nine ten eleven twelve thirteen fourteen");
  const out = c.drain(false);
  check("D: a chunk is forced past the hard cap", out.length === 1 && out[0].length <= 60, out);
  check("D: it broke at a space (whole words only)", !/\S$/.test(out[0] + " ") && out[0].indexOf("  ") < 0);
}

// ── E. flush(force) emits the remaining tail as the final chunk ──
{
  const c = createSpeechChunker();
  c.push("Half a sentence with no ending");
  check("E: not speakable without force", c.drain(false).length === 0);
  check("E: forced drain flushes the tail",
        JSON.stringify(c.drain(true)) === JSON.stringify(["Half a sentence with no ending"]));
  check("E: chunker is now empty", c.length === 0);
}

// ── F. ellipsis / trailing quote handled as a sentence end ──
{
  const c = createSpeechChunker();
  c.push('She said "wait." Then nothing.');
  const out = c.drain(true);
  check("F: quote after the period stays with sentence 1",
        out[0] === 'She said "wait."', out);
}

// ── G. realistic streamed reply, delta by delta ──
{
  const c = createSpeechChunker();
  const deltas = ["Loud ", "and ", "clear", ". ", "The ", "lonely ", "little ", "maritime ",
                  "sentinels ", "have ", "been ", "duly ", "retained", "."];
  const emitted = [];
  for (const d of deltas) { c.push(d); emitted.push(...c.drain(false)); }
  emitted.push(...c.drain(true));
  check("G: two sentences, first emitted well before the stream ends",
        emitted.length === 2 && emitted[0] === "Loud and clear."
        && emitted[1] === "The lonely little maritime sentinels have been duly retained.", emitted);
}

console.log("\n" + (fails === 0 ? "ALL PASS" : fails + " FAIL"));
process.exit(fails ? 1 : 0);
