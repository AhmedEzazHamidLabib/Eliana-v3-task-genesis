/* VideoPortraitRenderer + the compose-then-react expression gate (ui/avatar.js).
 *
 * Injects a fake DOM so the renderer can be driven without a browser: <video>
 * elements report load success/failure on demand, so we can prove the pieces
 * that actually matter operationally —
 *   - a missing / unplayable neutral loop makes init() THROW, which is what
 *     lets AvatarViewport fall back to the still portrait that ships today
 *   - a state with no authored loop falls back to neutral instead of blanking
 *   - a state change cross-fades on the BACK layer and only swaps once the new
 *     clip can paint, so a switch never flashes black
 *   - reduced motion genuinely pauses playback rather than just slowing it
 *   - the expression gate holds her face while she is working and releases it
 *     when she settles, so she never changes expression mid-sentence
 *
 *   run:  node test_avatar_video.js
 */
"use strict";

let fails = 0;
function check(name, cond, detail) {
  if (!cond) fails++;
  console.log((cond ? "PASS " : "FAIL ") + name
    + (!cond && detail !== undefined ? "   [" + JSON.stringify(detail) + "]" : ""));
}

// ── fake DOM ────────────────────────────────────────────────────────────────
// Only what ui/avatar.js touches. `loadable` decides which srcs resolve.
let loadable = () => true;
const created = [];

function makeEl(tag) {
  const el = {
    tagName: String(tag).toUpperCase(),
    className: "", style: {}, dataset: {}, children: [],
    _listeners: {},
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    append(...cs) { cs.forEach(c => this.appendChild(c)); },
    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
    remove() { if (this.parentNode) this.parentNode.removeChild(this); },
    setAttribute(k, v) { this[k] = v; },
    removeAttribute(k) { delete this[k]; },
    addEventListener(t, fn) { (this._listeners[t] = this._listeners[t] || []).push(fn); },
    removeEventListener(t, fn) {
      this._listeners[t] = (this._listeners[t] || []).filter(f => f !== fn);
    },
    _fire(t) { (this._listeners[t] || []).slice().forEach(fn => fn()); },
  };
  if (el.tagName === "VIDEO") {
    el.paused = true;
    el.canPlayType = () => "probably";
    el.play = function () { this.paused = false; return Promise.resolve(); };
    el.pause = function () { this.paused = true; };
    el.load = function () {
      const src = this.src;
      // resolve on the next tick, like a real media element
      setTimeout(() => {
        if (this.src !== src) return;                  // superseded
        this._fire(loadable(src) ? "loadeddata" : "error");
      }, 0);
    };
    created.push(el);
  }
  return el;
}

global.window = global;
global.document = { createElement: makeEl };
global.location = { search: "" };
global.performance = { now: () => Date.now() };
global.requestAnimationFrame = () => 0;
global.cancelAnimationFrame = () => {};
// ImagePortraitRenderer probes its PNG with `new Image()` before mounting —
// needed for the fallback-chain check at the end.
global.Image = function () {
  setTimeout(() => { this.naturalWidth = 1056; this.naturalHeight = 1489; this.onload && this.onload(); }, 0);
};

// ui/avatar.js attaches itself to the global rather than exporting, the same
// way the browser loads it.
require("./ui/avatar.js");
const A = global.window.ElianaAvatar;

const tick = () => new Promise(r => setTimeout(r, 5));

const MANIFEST = {
  kind: "video-portrait",
  asset: "/ui/avatar/eliana_base.png",
  video_portrait: {
    base: "/ui/avatar/video/",
    states: { neutral: "neutral.webm", sharp: "sharp.webm", warm: "warm.webm" },
  },
};

(async () => {
  // ── 1. emotion bucketing ──────────────────────────────────────────────────
  console.log("=== emotion → visual state ===");
  check("joy and amusement share a face", A.stateFor("joy", 1) === A.stateFor("amusement", 1));
  check("irritation / anger / disgust share a face",
    A.stateFor("irritation", 1) === "sharp" && A.stateFor("anger", 1) === "sharp"
    && A.stateFor("disgust", 1) === "sharp");
  check("a weak emotion reads as composed, not as that emotion",
    A.stateFor("anger", 0.1) === "neutral");
  check("an unknown emotion never breaks the renderer", A.stateFor("wat", 1) === "neutral");
  check("every emotion the backend can send has a bucket",
    ["joy", "sadness", "anger", "fear", "disgust", "surprise", "amusement", "affection",
     "irritation", "curiosity", "anxiety", "embarrassment", "guilt", "pride", "boredom",
     "tenderness"].every(e => A.EMOTION_STATE[e]));

  // ── 2. init fails loudly when the neutral loop is unusable ────────────────
  console.log("\n=== init / fallback ===");
  {
    const r = new A.VideoPortraitRenderer({ video_portrait: { base: "/v/", states: {} } });
    let threw = null;
    try { await r.init(makeEl("div")); } catch (e) { threw = e.message; }
    check("no neutral loop declared -> init throws (viewport falls back to the still)",
      threw && /neutral/.test(threw), threw);
  }
  {
    loadable = () => false;
    const r = new A.VideoPortraitRenderer(MANIFEST);
    const mount = makeEl("div");
    let threw = null;
    try { await r.init(mount); } catch (e) { threw = e.message; }
    check("neutral loop that will not load -> init throws", threw !== null, threw);
    check("  and it leaves the mount clean for the fallback renderer",
      mount.children.length === 0, mount.children.length);
    loadable = () => true;
  }

  // ── 3. a good boot ────────────────────────────────────────────────────────
  const r = new A.VideoPortraitRenderer(MANIFEST);
  const mount = makeEl("div");
  await r.init(mount);
  const root = mount.children[0];
  const fig = root.children[0];
  check("mounts .avatar-portrait", root.className === "avatar-portrait");
  check("the transformed node is a wrapper, so both loops move as one frame",
    fig.className.includes("ap-figure") && fig.className.includes("ap-figure-video"));
  check("  two video layers inside it to cross-fade between", fig.children.length === 2);
  check("  the rim / shade / cool overlays are still built",
    root.children.slice(1).map(c => c.className).join(",") === "ap-shade,ap-cool,ap-rim");
  check("starts on neutral, playing", r.state === "neutral" && r.layers[0].paused === false);
  check("  front layer visible, back layer hidden",
    r.layers[0].style.opacity === "1" && r.layers[1].style.opacity !== "1");

  // ── 4. cross-fade ─────────────────────────────────────────────────────────
  console.log("\n=== state cross-fade ===");
  const settled = { expression: "anger", expressionIntensity: 0.9, composure: 1, phase: "idle" };
  r.frame(settled);
  check("the incoming clip loads on the BACK layer, front still showing",
    r.state === "neutral" && r.pendingState === "sharp", { state: r.state, pending: r.pendingState });
  await tick();
  check("once it can paint, the layers swap", r.state === "sharp" && r.front === 1);
  check("  new layer visible, old one faded out",
    r.layers[1].style.opacity === "1" && r.layers[0].style.opacity === "0");
  check("  and it is playing", r.layers[1].paused === false);

  r.frame({ expression: "pride", expressionIntensity: 0.9, composure: 1, phase: "idle" });
  await tick();
  check("a state with no authored loop falls back to neutral, never blank",
    r.state === "neutral", r.state);

  // ── 5. reduced motion ─────────────────────────────────────────────────────
  console.log("\n=== reduced motion ===");
  r.setReducedMotion(true);
  check("reduced motion PAUSES playback (a paused frame is the poster)",
    r.layers.every(v => v.paused === true));
  r.setReducedMotion(false);
  check("  and resumes it when switched back", r.layers[r.front].paused === false);

  // ── 6. narrative-mode still override ──────────────────────────────────────
  console.log("\n=== narrative portrait override ===");
  r.setPortrait("/ui/avatar/eliana_genesis.png");
  check("a still override is laid over the loop and pauses it",
    r.stillEl !== null && r.layers.every(v => v.paused === true));
  r.setPortrait(null);
  check("  passing null lifts it and playback resumes",
    r.stillEl === null && r.layers[r.front].paused === false);

  // ── 7. the compose-then-react gate ────────────────────────────────────────
  // Her committed affect only lands AFTER a reply finishes, so mid-turn the
  // emotion on hand belongs to the previous exchange. The gate must hold her
  // current face until she settles.
  console.log("\n=== compose-then-react ===");
  const c = new A.AvatarController(null);
  const run = (n) => { for (let i = 0; i < n; i++) c.update(0.016); return c.update(0.016); };
  c.setState({ phase: "idle", expression: "amusement", expression_intensity: 0.9, dynamics: {} });
  const idle = run(400);
  check("idle: composure is full, so expression changes are allowed",
    idle.composure > 0.8 && idle.expressionIntensity > 0.8, idle.composure);
  c.setState({ phase: "speaking", expression: "amusement", expression_intensity: 0.9, dynamics: {} });
  const speaking = run(400);
  check("speaking: composure drops, so her face is HELD (no mid-sentence change)",
    speaking.composure < 0.8, speaking.composure);
  c.setState({ phase: "thinking", expression: "irritation", expression_intensity: 0.8, dynamics: {} });
  check("thinking: still held", run(200).composure < 0.8);
  c.setState({ phase: "idle", expression: "irritation", expression_intensity: 0.8, dynamics: {} });
  const done = run(400);
  check("settles back to full once the turn is over, and the new face lands",
    done.composure > 0.8 && A.stateFor(done.expression, done.expressionIntensity) === "sharp",
    { composure: done.composure, expr: done.expression });

  // the gate must not regress the existing renderers
  check("pose still carries every channel the flat + svg renderers read",
    ["headYaw", "headPitch", "headRoll", "headTx", "headTy", "gazeX", "gazeY", "eyeOpen",
     "eyeOpenL", "eyeOpenR", "browRaise", "browFurrow", "browAsym", "mouthOpen", "mouthCurve",
     "mouthAsym", "breath", "sway", "audioLevel", "rim", "shade", "coolLight", "warmthGlow",
     "energy", "tension", "phase", "reducedMotion"].every(k => k in done));

  // ── 8. the viewport fallback chain, end to end ────────────────────────────
  // The reason init() throws rather than limping along: asking for video when
  // no loops exist must land on the flat portrait that ships today, NOT on the
  // procedural SVG stand-in.
  console.log("\n=== viewport fallback chain ===");
  {
    loadable = () => false;                       // no playable loops
    const mount = makeEl("div");
    const vp = new A.AvatarViewport(mount, {
      renderer: "video",
      manifest: { ...MANIFEST, video_portrait: { base: "/ui/avatar/video/", states: {} } },
    });
    await vp._ready;
    check("?renderer=video with no loops falls back to the REAL flat portrait",
      vp.renderer instanceof A.ImagePortraitRenderer, vp.rendererName);
    check("  not to the procedural placeholder",
      vp.isPlaceholder === false, vp.rendererName);
    check("  and it reports itself as a fallback", vp._fallback === true);
    vp.stop();
    loadable = () => true;
  }
  {
    const mount = makeEl("div");
    const vp = new A.AvatarViewport(mount, { renderer: "video", manifest: MANIFEST });
    await vp._ready;
    check("with loops present, video is what actually runs",
      vp.renderer instanceof A.VideoPortraitRenderer, vp.rendererName);
    check("  and it is not flagged as a fallback", vp._fallback === false);
    vp.stop();
  }

  console.log("\n" + (fails ? fails + " FAILURE(S)" : "ALL PASS"));
  process.exit(fails ? 1 : 0);
})();
