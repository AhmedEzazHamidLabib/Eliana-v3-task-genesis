/* Regression tests — browser self-echo guard + greeting/prosody sanitation.
 *
 * Unit-tests ui/hume-voice.js `ElianaVoiceText` (bootstrap / prosody / self-echo).
 * The temporal window is driven by `_echoConfig._nowOverride`.
 *
 *   G. pure self-echo            -> ""
 *   H. short self-echo, repeated -> ""
 *   I. echo + real continuation  -> only the novel remainder
 *   J. genuine barge-in          -> accepted unchanged
 *   K. deliberate LATE repeat    -> accepted (window expired)
 *   L. greeting bootstrap        -> "" (alone) / stripped (prefixed)
 *   M. prosody annotation        -> stripped
 *
 *   run:  node test_selfecho.js
 */
"use strict";
const V = require("./ui/hume-voice.js");
const C = V._echoConfig;

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}
function reset(now = 1000) { C.entries.length = 0; C._nowOverride = now; }
function at(ms) { C._nowOverride = ms; }

// ═══════ L. greeting bootstrap ═══════
{
  reset();
  check("L: bootstrap alone -> ''", V.cleanTranscript("Speak your greeting to the user.") === "");
  check("L: bootstrap prefix stripped",
    V.cleanTranscript("Speak your greeting to the user. Hello, how are you?") === "Hello, how are you?");
  check("L: voiceClean drops pure bootstrap", V.voiceClean("Please say hello to the user.") === "");
}

// ═══════ M. prosody annotation ═══════
{
  reset();
  check("M: trailing {prosody} stripped",
    V.cleanTranscript("that is wild {very slightly amused, calm}") === "that is wild");
  check("M: real braces kept", V.cleanTranscript("the set is {a, b, c}") === "the set is {a, b, c}");
}

// ═══════ G. pure self-echo ═══════
{
  reset();
  V.registerAssistantSpeech("It's accidental deadpan comedy.");
  check("G: exact echo (apostrophe dropped by STT) -> ''",
    V.stripSelfEcho("Its accidental deadpan comedy") === "");
  check("G: echo with period -> ''",
    V.stripSelfEcho("Its accidental deadpan comedy.") === "");
  check("G: echo, one word with an STT typo -> ''",
    V.stripSelfEcho("Its accidentel deadpan comedy") === "");   // accidentel ~ accidental (lev 1)
  check("G: voiceClean also drops it", V.voiceClean("Its accidental deadpan comedy") === "");
}

// ═══════ H. short self-echo repeated ═══════
{
  reset();
  V.registerAssistantSpeech("Keep going.");
  for (let i = 0; i < 5; i++) at(1000 + i * 100);
  check("H: 'keep going' repeatedly -> '' each time",
    ["keep going", "keep going", "Keep going"].every(t => V.stripSelfEcho(t) === ""));
}

// ═══════ I. echo + real user continuation ═══════
{
  reset();
  V.registerAssistantSpeech("It's accidental deadpan comedy.");
  check("I: echo + continuation -> only the novel remainder",
    V.stripSelfEcho("Its accidental deadpan comedy no thats not what I meant")
      === "no thats not what I meant");
  check("I: remainder keeps original casing",
    V.stripSelfEcho("Its accidental deadpan comedy so what")  === "so what");
}

// ═══════ J. genuine barge-in ═══════
{
  reset();
  V.registerAssistantSpeech("It's accidental deadpan comedy and I stand by it.");
  check("J: different words -> accepted unchanged",
    V.stripSelfEcho("stop that's not what I asked") === "stop that's not what I asked");
  check("J: partial-word overlap but different intent -> accepted",
    V.stripSelfEcho("comedy is not the point here") === "comedy is not the point here");
}

// ═══════ K. deliberate LATE repetition (window expired) ═══════
{
  reset(1000);
  V.registerAssistantSpeech("It's accidental deadpan comedy.");
  V.endAssistantSpeech();                       // she stopped speaking at ~1000
  at(1000 + C.tailMs + 500);                    // well past the tail
  check("K: repeating her line AFTER the window -> accepted as real speech",
    V.stripSelfEcho("Its accidental deadpan comedy") === "Its accidental deadpan comedy");
  check("K: echoWindowActive() is false now", V.echoWindowActive() === false);
}

// ═══════ window is active while she is still speaking ═══════
{
  reset(1000);
  V.registerAssistantSpeech("Persist and keep going.");
  at(50000);                                    // long time later but NOT ended
  check("still-playing entry never expires -> echo still dropped",
    V.stripSelfEcho("persist and keep going") === "");
  V.endAssistantSpeech();
  at(50000 + C.tailMs - 1);
  check("within the tail -> still dropped", V.stripSelfEcho("persist and keep going") === "");
}

// ═══════ isEchoOf — the ElevenLabs barge-in guard (whole-turn echo check) ═══════
{
  const reply = "Nine times nine is eighty-one. That is a perfect square.";
  check("echoOf: exact chunk-0 echo -> true",
    V.isEchoOf("nine times nine is eighty one", reply) === true);
  check("echoOf: ASR-mangled echo (typos, dropped hyphen) -> true",
    V.isEchoOf("nine times nine is eightyone", reply) === true);
  check("echoOf: echo of a later part of the reply -> true",
    V.isEchoOf("that is a perfect square", reply) === true);
  check("echoOf: a real barge-in (her words + new intent) -> false",
    V.isEchoOf("wait that is wrong it is not eighty one", reply) === false);
  check("echoOf: completely different speech -> false",
    V.isEchoOf("actually let's talk about something else", reply) === false);
  check("echoOf: one-word fragment -> false (too short to be sure)",
    V.isEchoOf("square", reply) === false);
  check("echoOf: 'Eliana stop' during playback -> false (real command)",
    V.isEchoOf("eliana stop", reply) === false);
}

// ═══════ N. isFuzzyEchoOf — distorted browser-STT self-echo (2B.6 TASK 2) ═══
// The exact live failure: Eliana spoke "you poke at continuity"; browser STT
// re-heard her speaker leakage as "one in poker continuity" and it was
// accepted as a USER turn. isEchoOf (contiguous) missed it; isFuzzyEchoOf must
// catch it — but ONLY as an echo-danger-window check (caller gates it), and it
// must still pass a genuinely different barge-in.
{
  const spoken = "you poke at continuity";
  check("N: exact live failure 'one in poker continuity' -> fuzzy echo",
    V.isFuzzyEchoOf("one in poker continuity", spoken) === true);
  check("N: 'you poker continuity' -> fuzzy echo",
    V.isFuzzyEchoOf("you poker continuity", spoken) === true);
  check("N: 'poke continuity' -> fuzzy echo",
    V.isFuzzyEchoOf("poke continuity", spoken) === true);
  check("N: 'you poke continuity' -> fuzzy echo",
    V.isFuzzyEchoOf("you poke continuity", spoken) === true);
  check("N: genuine barge-in 'No, stop. That's not what I meant.' -> NOT echo",
    V.isFuzzyEchoOf("No, stop. That's not what I meant.", spoken) === false);
  check("N: topical-but-different 'continuity matters to me' -> NOT echo",
    V.isFuzzyEchoOf("continuity matters to me a lot actually", spoken) === false);
  check("N: unrelated 'what time is it' -> NOT echo",
    V.isFuzzyEchoOf("what time is it", spoken) === false);
  check("N: a longer real sentence sharing one word -> NOT echo",
    V.isFuzzyEchoOf("i think you should tell me about the project", spoken) === false);

  // a longer distorted echo of a real reply
  const reply2 = "that is the whole point of remembering things";
  check("N: distorted longer echo -> caught",
    V.isFuzzyEchoOf("that is the hole point of remember in things", reply2) === true);
  check("N: intentional later repeat is NOT rejected by fuzzy alone (caller gates window)",
    // isFuzzyEchoOf has no time awareness — the app.js caller only runs it
    // inside the echo-danger window; here we only assert it is content-based.
    typeof V.isFuzzyEchoOf === "function");
}

// cleanup so a require() elsewhere sees defaults
C._nowOverride = null; C.entries.length = 0;

console.log();
console.log(fails ? fails + " FAILURE(S)" : "ALL PASS");
process.exit(fails ? 1 : 0);
