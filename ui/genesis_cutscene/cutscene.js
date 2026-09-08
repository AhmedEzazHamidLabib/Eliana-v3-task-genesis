// Genesis cutscene player — standalone client-side state machine.
//
// Data source: genesis_cutscene_data.json (generated from
// GENESIS_CUTSCENE_MASTER.md — see that file's meta.sourceDoc). This script
// never hand-encodes dialogue; it only reads sequence[].speaker/text at
// runtime, per meta.globalRules.renderableFields. devTitle/notes/stage/
// transition/bgAsset/textRefAsset strings are read for control/asset
// purposes only and are never rendered as player-visible text.
//
// Deliberately independent of ui/app.js: no shared WS, mic, or voice-
// ownership state. Player input stays disabled throughout (no text/voice
// input exists on this page at all).
(() => {
  "use strict";

  const stage = document.getElementById("stage");
  const bgLayer = document.getElementById("bg-layer");
  const dialogueCol = document.getElementById("dialogue-col");
  const advanceHint = document.getElementById("advance-hint");
  const missingBadge = document.getElementById("missing-badge");
  const tbcScreen = document.getElementById("tbc-screen");
  const loadingScreen = document.getElementById("loading-screen");
  const skipBtn = document.getElementById("skip-intro");

  let panels = [];
  let panelIndex = 0;
  let entryIndex = 0;
  let ready = false;
  let ended = false;

  function warnMissingBg(filename) {
    console.warn(`[genesis-cutscene] missing background asset: "${filename}" ` +
      `(expected in ui/genesis_cutscene/bg/) — showing fallback background and continuing.`);
    missingBadge.textContent = `missing background asset: ${filename}`;
    missingBadge.hidden = false;
  }

  function preloadImage(url) {
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => resolve(true);
      img.onerror = () => resolve(false);
      img.src = url;
    });
  }

  async function enterPanel(idx) {
    const panel = panels[idx];
    panelIndex = idx;
    entryIndex = 0;
    dialogueCol.innerHTML = "";
    missingBadge.hidden = true;

    const bgUrl = "bg/" + encodeURIComponent(panel.bgAsset);
    const ok = await preloadImage(bgUrl);
    if (ok) {
      bgLayer.classList.remove("fallback");
      bgLayer.style.backgroundImage = `url("${bgUrl}")`;
    } else {
      bgLayer.classList.add("fallback");
      bgLayer.style.backgroundImage = "none";
      warnMissingBg(panel.bgAsset);
    }

    stage.dataset.screen = "panel";
    advanceHint.hidden = false;
  }

  function revealNextEntry() {
    const panel = panels[panelIndex];
    const entry = panel.sequence[entryIndex];
    const speaker = String(entry.speaker || "").toUpperCase();
    const isGod = speaker === "GOD";

    const node = document.createElement("div");
    node.className = "line " + (isGod ? "line-god" : "line-eliana");
    node.innerHTML = isGod
      ? `<span class="line-label">GOD</span><span class="line-div"></span><span class="line-text"></span>`
      : `<span class="line-label">ELIANA</span><span class="line-box"><span class="line-text"></span></span>`;
    node.querySelector(".line-text").textContent = entry.text;

    dialogueCol.appendChild(node);
    dialogueCol.scrollTop = dialogueCol.scrollHeight;
    // rAF so the opacity/transform transition actually fires
    requestAnimationFrame(() => requestAnimationFrame(() => node.classList.add("in")));

    entryIndex++;
  }

  function showToBeContinued() {
    ended = true;
    advanceHint.hidden = true;
    tbcScreen.hidden = false;
    stage.dataset.screen = "end";
  }

  function returnToApp() {
    // Handoff: the cutscene ends INTO Eden mode, not back to a dead chat UI.
    // ?enter=eden is the ONLY change to the cutscene checkpoint — app.js reads
    // it on load, enters Eden mode, and strips the param. Everything else about
    // this player (panels, reveal/advance state machine, "TO BE CONTINUED"
    // screen) is untouched.
    window.location.href = "/?enter=eden";
  }

  function advance() {
    if (!ready) return;
    if (ended) { returnToApp(); return; }

    const panel = panels[panelIndex];
    if (entryIndex < panel.sequence.length) {
      revealNextEntry();
      return;
    }

    // Panel's sequence is exhausted. [endPanel]/[transition] are
    // non-renderable authoring metadata, not control-flow signals — every
    // panel advances the same way on the next click, per
    // meta.globalRules.defaultAdvance (this is also what makes panels
    // 12–15, whose transition field is null, behave correctly).
    if (panel.isFinalPanel) {
      showToBeContinued();
      return;
    }
    const nextIdx = panelIndex + 1;
    if (nextIdx < panels.length) {
      enterPanel(nextIdx);
    } else {
      // Safety net if isFinalPanel is ever missing from malformed data.
      showToBeContinued();
    }
  }

  stage.addEventListener("click", advance);
  window.addEventListener("keydown", (e) => {
    if (e.key !== " " && e.key !== "Enter") return;
    e.preventDefault();
    advance();
  });

  // Skip Intro — jump straight into Eden mode from any panel. Reuses
  // returnToApp() (the ?enter=eden handoff); stopPropagation so the click
  // doesn't also fall through to `stage`'s advance() listener.
  if (skipBtn) {
    skipBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      ended = true;              // guard against a trailing advance()
      returnToApp();
    });
  }

  async function boot() {
    let data;
    try {
      const res = await fetch("genesis_cutscene_data.json");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    } catch (err) {
      console.error("[genesis-cutscene] failed to load genesis_cutscene_data.json", err);
      loadingScreen.querySelector(".loading-text").textContent =
        "Couldn't load the cutscene script. Check the console for details.";
      return;
    }

    panels = Array.isArray(data.panels) ? data.panels : [];
    if (!panels.length) {
      console.error("[genesis-cutscene] genesis_cutscene_data.json has no panels[]");
      loadingScreen.querySelector(".loading-text").textContent =
        "The cutscene script has no panels.";
      return;
    }

    loadingScreen.hidden = true;
    ready = true;
    if (skipBtn) skipBtn.hidden = false;   // available from panel 1 onward
    await enterPanel(0);
  }

  boot();
})();
