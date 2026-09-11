/* ELIANA V-Model — frontend controller.
 *   WS /ws (live state)  ·  POST /api/chat (SSE token stream)
 *   GET /api/turn/{id}/inspect (historical inspection, rendered INLINE in the
 *   right column — never an overlay)  ·  POST /api/voice/{partial,state}
 * The avatar is driven ONLY through the ElianaAvatar viewport + avatar_state,
 * and it stays LIVE at all times, including while inspecting a past turn. */
(function () {
  "use strict";
  // voice-pipeline diagnostics — `?vdebug` (or localStorage.eliana_vdebug="1").
  // Logs the transcript at the UI stages (spoken hint + canonical render) so a
  // dropped spoken word can be traced end to end alongside hume-voice.js.
  let VDEBUG = false;
  try { VDEBUG = /[?&]vdebug\b/.test(location.search) || localStorage.getItem("eliana_vdebug") === "1"; } catch (_) {}
  const vlog = (...a) => { if (VDEBUG) try { console.log("[VDEBUG]", ...a); } catch (_) {} };
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const fmt = (x, d = 2) => (x == null || Number.isNaN(+x) ? "–" : Number(x).toFixed(d));
  const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
  const esc = (s) => (s == null ? "" : String(s).replace(/[&<>]/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])));
  const clock = (iso) => { try { const d = iso ? new Date(iso) : new Date();
    return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); } catch { return ""; } };

  const DIM_LABEL = {
    valence: "valence", arousal: "arousal", dominance: "dominance",
    engagement: "engagement", cognitive_load: "cog. load", certainty: "certainty",
    social_warmth: "warmth", social_closeness: "closeness", trust_safety: "trust / safety",
    respect_regard: "respect / regard", conflict: "conflict", self_assurance: "assurance",
    pride_satisfaction: "pride", guilt_regret: "guilt", approach_withdrawal: "approach",
    playfulness: "playful", vulnerability: "vulnerable",
  };
  const RADAR_DIMS = ["valence", "arousal", "dominance", "engagement", "warmth", "certainty"];
  const RADAR_KEY = { warmth: "social_warmth" }; // display label -> real dim key
  const RADAR_SHORT = { valence: "VAL", arousal: "ARO", dominance: "DOM",
    engagement: "ENG", warmth: "WRM", certainty: "CRT" };
  const SENS = ["phi", "empathy", "social_signal", "humor", "agi", "response_quality"];
  // User-facing labels. Internal keys stay `phi` / `agi` (evaluator schema,
  // persisted state, avatar_state contract are unchanged); this is display only.
  // Debug/inspector views (kv() on sensitivities_at_generation) still show raw keys.
  const SENS_LABEL = { phi: "Coherence", empathy: "Empathy", social_signal: "Social signal",
    humor: "Humor", agi: "AGI", response_quality: "Response quality" };
  const REL_DIMS = ["social_warmth", "trust_safety", "social_closeness", "respect_regard", "conflict"];
  // the 10-dimension EARNED-score ledger (story architecture §5) — separate
  // from the momentary affect dims above; this one does not decay.
  const LEDGER_LABEL = {
    trust: "trust", respect: "respect", curiosity: "curiosity", attraction: "attraction",
    intellectual_affinity: "intellectual", emotional_affinity: "emotional",
    consistency: "consistency", vulnerability: "their openness",
    conflict_recovery: "conflict repair", shared_future_desire: "shared future",
  };
  const EMO_ICON = {
    joy: "☺", amusement: "☺", affection: "♥", tenderness: "♥", curiosity: "?", pride: "★",
    surprise: "!", sadness: "☹", anger: "✖", irritation: "▲", disgust: "✖", fear: "△",
    anxiety: "△", boredom: "–", guilt: "◔", embarrassment: "◔", neutral: "·",
  };

  const app = $("#app");

  // ── avatar boot: fetch the manifest (declares the real base portrait +
  // the future rig layers), then mount the renderer into the stage div.
  // AvatarController is renderer-independent; the flat renderer simply
  // ignores pose channels a baked image cannot honour. ──
  let viewport = null;
  let pendingAvatarState = null;
  let EDEN_PORTRAIT = "/ui/avatar/eliana_genesis.png";  // overridden from manifest.variants.eden
  const setAudioLevel = (x) => { if (viewport) viewport.setAudioLevel(x); };
  (async function bootAvatar() {
    let manifest = null;
    try { manifest = await fetch(window.ElianaAvatarManifestURL || "/ui/avatar/manifest.json").then(r => r.json()); }
    catch { /* AvatarViewport falls back to its built-in default manifest */ }
    try {
      const ev = manifest && manifest.variants && manifest.variants.eden;
      if (ev && ev.asset) EDEN_PORTRAIT = ev.asset;
    } catch { /* keep default */ }
    viewport = new window.ElianaAvatar.AvatarViewport($("#avatar-stage"), { manifest });
    await viewport._ready;
    // a state push may have set edenActive before the avatar finished booting —
    // apply the Eden portrait now that the renderer is mounted.
    if (edenActive && viewport.setPortrait) viewport.setPortrait(EDEN_PORTRAIT);
    $("#settings-renderer").textContent = viewport.rendererName;
    // tag: "" once a real rig is in — "base portrait" for the flat asset —
    // "placeholder" while the procedural stand-in is on screen.
    const tag = $("#asset-tag"), label = viewport.assetTag;
    tag.textContent = label || "";
    tag.hidden = !label || viewport.isRigged;
    tag.title = viewport.isPlaceholder
      ? "Procedural stand-in on screen — real artwork failed to load (see console)."
      : "Real Eliana base artwork — a flat portrait. Independent facial rigging is a later stage (see ui/avatar/manifest.json § future_rig_layers).";
    if (pendingAvatarState) { viewport.setState(pendingAvatarState); pendingAvatarState = null; }
  })();

  let LIVE_STATE = null;
  let knownSessionId = null;      // last session id we've seen (greeting trigger)
  let profileSig = null;          // change-signature for the open Personality Profile
  let inspecting = false;         // true while the right column shows a past turn
  let selectedTurn = null;
  const rendered = new Set();     // canonical ids already in the transcript
  let micSession = null;          // browser-speech mic coordinator (created in the VOICE section)
  const micSpeaking = () => !!(micSession && micSession.ttsSpeaking);
  const micRecognizing = () => !!(micSession && micSession.recognizing);

  // avatar phase is ALWAYS live, independent of inspection / streaming
  let localPhase = "idle";       // client-authoritative during voice TTS
  function pushAvatar(phaseOverride) {
    const s = LIVE_STATE && LIVE_STATE.avatar_state;
    if (!s) return;
    const ph = phaseOverride || avatarPhase((LIVE_STATE.interaction || {}).phase || "idle");
    const payload = { ...s, phase: ph };
    if (viewport) viewport.setState(payload); else pendingAvatarState = payload;
  }
  function avatarPhase(ph) {
    if (["idle", "listening", "thinking", "speaking"].includes(ph)) return ph;
    if (ph === "generating" || ph === "routing") return "thinking";
    return "idle";
  }

  // ─────────────────────────── WebSocket ───────────────────────────
  let ws, wsRetry = 0;
  function connectWS() {
    ws = new WebSocket(`ws://${location.host}/ws`);
    ws.onopen = () => { wsRetry = 0; };
    ws.onmessage = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch { return; }
      if (m.kind === "state") { LIVE_STATE = m.payload; applyState(m.payload); }
      else if (m.kind === "phase") { applyPhase(m.payload); }
      else if (m.kind === "evaluator" && !inspecting) renderEvaluator(m.payload);
    };
    ws.onclose = () => { wsRetry = Math.min(wsRetry + 1, 6); setTimeout(connectWS, 400 * wsRetry); };
    ws.onerror = () => ws.close();
  }
  connectWS();
  setInterval(async () => {
    if (ws && ws.readyState === 1) return;
    try { const s = await (await fetch("/api/state")).json();
      if (!s.error) { LIVE_STATE = s; applyState(s); } } catch {}
  }, 2500);

  // ─────────────────────────── state → DOM ───────────────────────────
  function applyPhase(p) {
    if (!p) return;
    if (LIVE_STATE) { LIVE_STATE.interaction = LIVE_STATE.interaction || {}; LIVE_STATE.interaction.phase = p.phase; }
    const shown = micSpeaking() ? "speaking" : p.phase;
    app.dataset.phase = shown || "idle";
    $("#phase-label").textContent = shown || "idle";
    setTextFlash($("#tb-status"), ({ idle: "Ready", listening: "Listening", routing: "Routing",
      thinking: "Thinking", generating: "Responding", speaking: "Speaking" }[shown] || cap(shown)));
    if (p.route) setTextFlash($("#tb-mode"), routeName(p.route));
    pushAvatar(micSpeaking() ? "speaking" : null);
  }
  function routeName(r) {
    return ({ CONVERSATIONAL: "Conversation", THINKING: "Thinking", TASK: "Task",
      TASK_FAST: "Task", GREETING: "Conversation", EDEN: "Eden" }[r] || cap(String(r || "conversation")));
  }

  // ── Genesis scene (the persistent post-Panel-16 gameplay scene) ──
  // ONE flattened hero image (beat1_scene.png — both figures + environment,
  // composited by the generator: one light, real shadows, no seam). It is
  // rendered through the SAME AvatarViewport / ImagePortraitRenderer the normal
  // chat portrait uses, so the idle "breathing" (subtle whole-image scale +
  // drift) is literally the eliana_base.png treatment pointed here — no
  // separate per-character animation. Story/relationship BEAT just selects the
  // image; a future beat2_scene.png swaps in via this config alone. NOTHING
  // here touches emotion/affect — moment-to-moment performance is a separate
  // future system.
  const GENESIS_ASSET_BASE = "/ui/genesis_game_assets";
  const GENESIS_BEATS = {
    beat1: { scene: GENESIS_ASSET_BASE + "/characters/beat1_scene.png" },
  };
  let currentBeat = "beat1";
  // Static HUD flavour text (no simulation). Swapped per beat/scene later.
  const GENESIS_SCENE_META = { chapter: "GENESIS", daytime: "Day 1 · Morning", place: "The Riverbank" };
  const _reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  let genesisAvatar = null;           // AvatarViewport over the hero image (lazy)
  let genesisApplied = null;          // last beat key pointed at the renderer

  async function genesisEnsureAvatar() {
    if (genesisAvatar) return genesisAvatar;
    const mount = $("#g-scene");
    if (!mount || !window.ElianaAvatar) return null;
    genesisAvatar = new window.ElianaAvatar.AvatarViewport(mount, {
      renderer: "image-portrait",
      manifest: { kind: "image-portrait", placeholder: false, rigged: false,
                  asset: GENESIS_BEATS[currentBeat].scene },
    });
    try { await genesisAvatar._ready; } catch { /* AvatarViewport falls back internally */ }
    genesisAvatar.setReducedMotion(_reduceMotion);
    genesisAvatar.setState({ phase: "idle", expression: "neutral" });   // pure idle — no affect wiring
    genesisApplied = currentBeat;
    return genesisAvatar;
  }

  async function genesisWireBeat(beatKey) {
    const beat = GENESIS_BEATS[beatKey]; if (!beat) return;
    const av = await genesisEnsureAvatar();
    if (av && av.setPortrait && genesisApplied !== beatKey) {
      av.setPortrait(beat.scene);
      genesisApplied = beatKey;
    }
    const t = (id, v) => { const el = $(id); if (el) el.textContent = v; };
    t("#g-hud-chapter", GENESIS_SCENE_META.chapter);
    t("#g-hud-daytime", GENESIS_SCENE_META.daytime);
    t("#g-hud-place",   GENESIS_SCENE_META.place);
  }

  let edenActive = null;   // last-applied active flag
  async function edenEnter() {
    try { await fetch("/api/eden/enter", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" }); }
    catch (e) { console.warn("[eden] enter failed", e); }
  }
  async function edenExit() {
    try { await fetch("/api/eden/exit", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" }); }
    catch (e) { console.warn("[eden] exit failed", e); }
  }
  function applyEden(s) {
    const eden = (s && s.eden) || {};
    const active = !!eden.active;
    if (active !== edenActive) {
      edenActive = active;
      app.dataset.eden = active ? "1" : "";
      const xb = $("#eden-exit"); if (xb) xb.hidden = !active;
      const pt = $("#panels-toggle"); if (pt) pt.hidden = !active;
      if (active) {
        genesisWireBeat(currentBeat).then(() => { if (genesisAvatar) genesisAvatar.start(); });
        applyPanelsCollapsed(edenPanelsCollapsed());   // restore last choice
      } else {
        delete app.dataset.edenPanels;
        if (genesisAvatar) genesisAvatar.stop();       // no RAF while the scene is off-screen
      }
      // the avatar stage is hidden in the scene; restore its portrait on exit
      if (viewport && viewport.setPortrait) viewport.setPortrait(null);
      const inp = $("#input");
      if (inp) inp.placeholder = active ? "Say something…" : "Message Eliana…";
      // the visible message set just changed (pre-Eden turns hidden on enter,
      // shown again on exit) — snap the scroll so the newest turn stays in view.
      const _box = $("#transcript"); if (_box) stickBottom(_box);
    }
    // side-nav entry. Three states:
    //   no Eden session yet   -> only "Get to know Eliana" (plays the cutscene)
    //   Eden session exists    -> "Return to Eden" (primary, resumes) +
    //                             "Replay intro" (secondary, replays cutscene)
    //   currently in Eden      -> primary hidden (there's a header "Leave Eden");
    //                             "Replay intro" stays available
    const link = $("#onboarding-entry");
    const replay = $("#onboarding-replay");
    if (link) {
      if (eden.exists) {
        link.dataset.resume = "1";
        link.removeAttribute("href");
        link.title = "Resume your in-progress Eden conversation";
        link.innerHTML = `<span class="sn-ico">&#10022;</span>Return to Eden`;
        link.hidden = !!active;   // pointless while already in Eden
      } else {
        delete link.dataset.resume;
        link.setAttribute("href", "/ui/genesis_cutscene/cutscene.html");
        link.title = "Play the Genesis prologue";
        link.innerHTML = `<span class="sn-ico">&#10022;</span>Get to know Eliana`;
        link.hidden = false;
      }
    }
    if (replay) replay.hidden = !eden.exists;
  }
  // resume click: enter Eden in place rather than replaying the cutscene
  document.addEventListener("click", (e) => {
    const link = e.target.closest && e.target.closest("#onboarding-entry");
    if (link && link.dataset.resume === "1") { e.preventDefault(); edenEnter(); }
  });
  { const xb = $("#eden-exit"); if (xb) xb.addEventListener("click", edenExit); }
  { const gl = $("#g-leave"); if (gl) gl.addEventListener("click", edenExit); }

  // ── state-panel collapse (Genesis) — pure CSS show/hide; renderPanels()
  // keeps running so the data stays live. Choice persists across reloads.
  // The scene uses the #g-panel-tab edge tab; the dashboard uses #panels-toggle.
  // Both drive the same #app[data-eden-panels] state. ──
  function edenPanelsCollapsed() {
    try { return localStorage.getItem("eden-panels-collapsed") === "1"; } catch { return false; }
  }
  function applyPanelsCollapsed(collapsed) {
    app.dataset.edenPanels = collapsed ? "hidden" : "shown";
    const pt = $("#panels-toggle");
    if (pt) pt.textContent = collapsed ? "Show panel" : "Hide panel";
  }
  function togglePanelsCollapsed() {
    const next = app.dataset.edenPanels !== "hidden";
    try { localStorage.setItem("eden-panels-collapsed", next ? "1" : "0"); } catch {}
    applyPanelsCollapsed(next);
  }
  { const pt = $("#panels-toggle"); if (pt) pt.addEventListener("click", togglePanelsCollapsed); }
  { const tab = $("#g-panel-tab"); if (tab) tab.addEventListener("click", togglePanelsCollapsed); }
  function setTextFlash(el, text) {
    if (el.textContent === text) return;
    el.textContent = text;
    el.classList.remove("mode-flash"); void el.offsetWidth; el.classList.add("mode-flash");
  }

  // Eden beat objective (item 4) — a small HUD line: the player-visible
  // objective + turn count + resolved state. Eliana is aware of this; it is not
  // a covert quest tracker.
  function applyEdenBeat(s) {
    const box = $("#g-objective"); if (!box) return;
    const b = s && s.eden && s.eden.active && s.eden.beat;
    if (!b) { box.hidden = true; return; }
    box.hidden = false;
    box.dataset.status = b.status || "open";
    const cnt = $("#g-obj-count"), txt = $("#g-obj-text");
    if (b.status === "met" || b.status === "failed") {
      if (cnt) cnt.textContent = b.status === "met" ? "· done" : "· ended";
      if (txt) txt.textContent = b.resolution || (b.status === "met" ? "Objective met." : "Scene ended.");
    } else {
      if (cnt) cnt.textContent = `· ${Math.min(b.turns_used || 0, b.turn_budget || 12)}/${b.turn_budget || 12}`;
      if (txt) txt.textContent = b.player_objective || "";
    }
  }

  function applyState(s) {
    if (!s || s.error) return;
    const it = s.interaction || {};
    applyEden(s);
    applyEdenBeat(s);
    setTextFlash($("#tb-mode"), routeName((s.cognition && s.cognition.mode) || "CONVERSATIONAL"));
    if (!micSpeaking()) {
      app.dataset.phase = it.phase || "idle";
      $("#phase-label").textContent = it.phase || "idle";
      setTextFlash($("#tb-status"), ({ idle: "Ready", listening: "Listening", routing: "Routing",
        thinking: "Thinking", generating: "Responding", speaking: "Speaking" }[it.phase] || cap(it.phase || "ready")));
    }
    const rt = s.runtime || {};
    // Show the model the LAST turn ACTUALLY ran on (rt.active_model) — the
    // voice/text split + Eden preset resolve per-turn, so the global
    // conversational_model() is only the voice default. Falls back to the
    // Eden/global model before the first turn.
    const cm = rt.active_model
      || ((s.eden && s.eden.active && rt.eden_model) ? rt.eden_model : rt.conversational_model);
    if (cm) {
      $("#model-pill-text").textContent = `${(cm.provider || "").toUpperCase()} · ${cm.model || ""}`;
      const _kind = cm.eden ? "Eden generator" : (cm.source === "text" || cm.source === "typed")
        ? "Text generator" : "Voice generator";
      // full text as a tooltip so a narrow, ellipsis-truncated pill stays legible
      $("#model-pill").title = `${_kind} — ${cm.provider || "?"} / ${cm.model || "?"}`
        + (cm.alias ? ` (${cm.alias})` : "");
      $("#badge-name").textContent = cm.alias || "eliana";
    }
    // The browser client OWNS its own mic + spoken-replies intent for this
    // session. WS state (another client, or a stale server _LIVE) is ADVISORY
    // and must NEVER flip them — an explicit user mic-off has to stay off
    // (bug #3). No `micWanted = it.voice_mic_on` here, deliberately.
    reflectVoiceUI(); refreshVoicePill();

    // a NEW conversational session (End Session & Start New / Clear All) -> one
    // fresh spoken greeting from the active provider, if spoken replies are on.
    const sid = s.session && s.session.id;
    if (sid && sid !== knownSessionId) {
      knownSessionId = sid;
      maybeSpeakGreeting();
    }
    // keep an open Personality Profile fresh after evaluator / consolidation /
    // session changes (turn count or eval version moved).
    const evv = s.evaluation && s.evaluation.last && s.evaluation.last.committed_turn_version;
    const psig = `${sid}|${(s.session && s.session.canonical_turns) || 0}|${evv}`;
    if (app.dataset.view === "profile" && psig !== profileSig) { profileSig = psig; openProfile(); }

    pushAvatar(micSpeaking() ? "speaking" : null);

    if (!inspecting) renderPanels(s);
    renderTranscript(s.conversation || []);
    // partial transcript (voice) near the input
    const pt = $("#partial-transcript");
    if (it.partial_transcript && micRecognizing()) { pt.hidden = false; pt.textContent = it.partial_transcript; }
  }

  // ── right panels (LIVE) ──
  function emoRows(elId, view, redPrimary) {
    const items = [];
    if (view.primary) items.push([view.primary, view.primary_intensity, "PRIMARY"]);
    (view.secondary || []).slice(0, 2).forEach((x, i) =>
      items.push([x.name, x.intensity, i === 0 ? "SECONDARY" : "TERTIARY"]));
    const el = $(elId);
    if (!items.length) { el.innerHTML = `<div class="emo-empty">no read yet</div>`; return; }
    el.innerHTML = items.map(([name, val, rank], i) => `
      <div class="emo-row">
        <span class="emo-ico">${EMO_ICON[name] || "·"}</span>
        <span class="emo-name ${i ? "sub" : ""}">${esc(cap(name))}
          <span class="emo-rank"> ${rank}</span></span>
        <span class="emo-val ${i ? "sub" : ""} ${redPrimary && i === 0 ? "red" : ""}">${fmt(val)}</span>
      </div>`).join("");
  }

  function radar(svgId, dims, color) {
    const svg = $(svgId);
    const cx = 86, cy = 66, R = 36, n = RADAR_DIMS.length;
    const pt = (i, r) => {
      const a = -Math.PI / 2 + i * 2 * Math.PI / n;
      return [cx + Math.cos(a) * r, cy + Math.sin(a) * r];
    };
    let g = "";
    for (const rr of [0.33, 0.66, 1]) {
      const p = RADAR_DIMS.map((_, i) => pt(i, R * rr).join(",")).join(" ");
      g += `<polygon points="${p}" fill="none" stroke="rgba(201,162,75,0.22)" stroke-width="0.8"/>`;
    }
    for (let i = 0; i < n; i++) { const [x, y] = pt(i, R);
      g += `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="rgba(201,162,75,0.16)" stroke-width="0.8"/>`; }
    const vals = RADAR_DIMS.map(d => {
      const k = RADAR_KEY[d] || d;
      return Math.max(0.02, Math.min(1, (dims[k] == null ? 0.5 : dims[k])));
    });
    const poly = vals.map((v, i) => pt(i, R * v).join(",")).join(" ");
    g += `<polygon points="${poly}" fill="${color}33" stroke="${color}" stroke-width="1.4"/>`;
    vals.forEach((v, i) => { const [x, y] = pt(i, R * v);
      g += `<circle cx="${x}" cy="${y}" r="1.6" fill="${color}"/>`; });
    RADAR_DIMS.forEach((d, i) => { const [x, y] = pt(i, R + 10);
      g += `<text x="${x}" y="${y}" fill="rgba(163,154,134,0.9)" font-size="7"
        text-anchor="middle" dominant-baseline="middle"
        font-family="Georgia, serif" letter-spacing="0.3">${RADAR_SHORT[d] || d}</text>`; });
    svg.innerHTML = g;
  }

  function renderPanels(s) {
    const el = s.affect.eliana.emotions, us = s.user_detection.emotions;
    emoRows("#el-emotions", el, false);
    emoRows("#us-emotions", us, true);
    radar("#el-radar", s.affect.eliana.dimensions, "#c9a24b");
    radar("#us-radar", s.user_detection.dimensions, "#c56b5c");

    const sc = s.cognition.sensitivities, sb = s.cognition.sensitivities_static_baseline;
    $("#sens-grid").innerHTML = SENS.map(k => {
      const v = sc[k] ?? sb[k], dl = v - (sb[k] ?? v);
      const d = Math.abs(dl) >= 0.005 ? `<span class="d">${dl > 0 ? "▲" : "▼"}${Math.abs(dl).toFixed(2)}</span>` : "";
      return `<div class="sens-row"><div class="sens-top"><span class="sens-k">${SENS_LABEL[k]}</span>
        <span class="sens-v">${fmt(v)}${d}</span></div>
        <div class="sens-track"><span class="sens-fill knob" style="width:${v * 100}%"></span></div></div>`;
    }).join("");

    const rd = s.relationship.dimensions;
    $("#rel-bars").innerHTML = REL_DIMS.map(k =>
      `<div class="mb-row"><span class="mb-k">${DIM_LABEL[k]}</span>
        <span class="mb-track"><span class="mb-fill" style="width:${(rd[k] ?? .5) * 100}%"></span></span>
        <span class="mb-v">${fmt(rd[k])}</span></div>`).join("");

    renderRelationshipLedger(s.relationship_ledger);

    const entries = (s.relationship.entries || []).slice(-4);
    const rp = $("#panel-rel-entries");
    if (entries.length) { rp.hidden = false;
      $("#rel-entries").innerHTML = entries.map(e =>
        `<div class="rel-entry"><span class="rk">${esc(e.kind || "note")}</span>${esc(e.text)}</div>`).join("");
    } else rp.hidden = true;

    const vp = $("#panel-voice");
    if (s.voice_evidence && s.voice_evidence.scores) {
      vp.hidden = false;
      $("#voice-scores").innerHTML = Object.entries(s.voice_evidence.scores).slice(0, 4)
        .map(([k, v]) => `<span>${esc(cap(k))}<b>${fmt(v)}</b></span>`).join("");
    } else vp.hidden = true;

    renderEvaluator(s.evaluation, s.session);
  }

  function renderRelationshipLedger(L) {
    const panel = $("#panel-rel-ledger");
    if (!panel) return;
    if (!L || !L.dimensions || !Object.keys(L.dimensions).length) { panel.hidden = true; return; }
    panel.hidden = false;
    const base = L.baseline ?? 0.12;
    $("#rel-headline").textContent = (L.headline == null) ? "—" : fmt(L.headline);
    if (L.label) $("#rel-ledger-caption").textContent = L.label;
    const d = L.dimensions;
    const groups = (L.groups && L.groups.length) ? L.groups : [{ name: "", keys: Object.keys(d) }];
    $("#rel-ledger-groups").innerHTML = groups.map(g => {
      const rows = g.keys.map(k => {
        const v = d[k] ?? base;
        const moved = Math.abs(v - base) >= 0.02;
        return `<div class="mb-row${moved ? " moved" : ""}"><span class="mb-k">${LEDGER_LABEL[k] || k}</span>
          <span class="mb-track"><span class="mb-fill" style="width:${v * 100}%"></span></span>
          <span class="mb-v">${fmt(v)}</span></div>`;
      }).join("");
      return (g.name ? `<div class="rel-group-h">${esc(g.name)}</div>` : "") + rows;
    }).join("");
  }

  function renderEvaluator(e, session) {
    if (!e) return;
    $("#eval-dot").className = "eval-dot " + (e.status || "idle");
    const tag = $("#eval-tag");
    tag.textContent = cap(e.status || "idle");
    tag.className = "panel-tag" + (e.status === "completed" ? " live" : "");
    const turnN = session ? Math.ceil(session.canonical_turns / 2) : "";
    $("#eval-turn").textContent = e.status === "running" ? `Turn ${turnN} · evaluating…`
      : e.last ? `Turn ${turnN} · scored` : "—";
    const fb = e.last && e.last.next_turn_feedback;
    $("#eval-feedback").textContent = fb ? `“${fb}”` : "";
  }

  // ─────────────────────────── transcript ───────────────────────────
  function renderTranscript(conv) {
    const box = $("#transcript");
    for (const m of conv) {
      // The Eden prologue turns (mode EDEN_PROLOGUE, committed at the
      // ?enter=eden handoff) prime the model's context only — never rendered.
      if (m.mode === "EDEN_PROLOGUE") { rendered.add(m.id); continue; }
      if (rendered.has(m.id)) {
        // a canonical turn already shown — keep its inspectability current
        if (m.inspectable) {
          const n = box.querySelector(`.msg[data-id="${m.id}"]`);
          if (n && !n.classList.contains("inspectable")) {
            n.classList.add("inspectable"); n.onclick = () => openInspector(m.id);
          }
        }
        continue;
      }
      rendered.add(m.id);
      if (VDEBUG && m.role === "user")   // STAGE 6 — canonical text as rendered
        vlog("canonical user turn rendered:", JSON.stringify(m.text), "id=" + m.id);
      // the canonical turn has arrived — retire the optimistic bubble(s) it
      // replaces. Text-path bubbles (sendTurn pair) always retire. Hume turns
      // are strictly sequential (one utterance at a time, no pipelining), so a
      // canonical USER turn retires the OLDEST-seq unretired Hume projection —
      // by exact text if it matches, else FIFO (covers ASR/prosody drift
      // between the browser transcript and the CLM's own transcript).
      const _canonNorm = (m.text || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      box.querySelectorAll(`.msg.${m.role}[data-optimistic="1"]:not([data-hume-proj])`)
        .forEach(n => n.remove());
      if (m.role === "user") {
        const projs = [...box.querySelectorAll('.msg.user[data-hume-proj="1"]')]
          .sort((a, b) => (+a.dataset.humeSeq || 0) - (+b.dataset.humeSeq || 0));
        let retired = null;
        const exact = projs.find(n =>
          (n.dataset.humeText || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim() === _canonNorm);
        if (exact) retired = exact;
        else if (projs.length) retired = projs[0];   // FIFO
        // 2B.8 TASK 1 — [HUME PROJECT RETIRE]: always logged for a canonical
        // USER turn, including the case where NO projection existed to retire
        // (proves the projection never inserted in the first place — a live
        // signal distinguishing "never fired" from "fired then got replaced").
        try {
          console.log("[HUME PROJECT RETIRE]",
            "projection=" + JSON.stringify(retired ? (retired.dataset.humeText || "").slice(0, 100) : null),
            "canonical_match=" + JSON.stringify((m.text || "").slice(0, 100)),
            "reason=" + (retired ? (exact ? "canonical_text_match" : "fifo_canonical_user_turn")
                                  : "no_projection_present"));
        } catch (_) {}
        if (retired) retired.remove();
      }
      // a canonical USER turn means the spoken utterance is now on screen —
      // drop the Hume "You: …" hint line.
      if (m.role === "user" && voicePending) clearVoiceHint();
      box.appendChild(msgNode(m));
    }
    stickBottom(box);
  }
  function msgNode(m) {
    const isEden = m.mode === "EDEN";
    const div = document.createElement("div");
    div.className = `msg ${m.role}` + (m.inspectable ? " inspectable" : "")
      + (m.status === "streaming" ? " streaming" : "") + (isEden ? " msg-eden" : "");
    div.dataset.id = m.id;
    const src = m.source ? `<span class="src">${esc(m.source)}</span>` : "";
    // Eden turns get an explicit inline marker (not just the header mode chip)
    // so a mixed scrollback is unambiguous about which Eliana is speaking.
    const mode = isEden
      ? `<span class="mode EDEN" title="In-character — Eden mode">Eden</span>`
      : (m.mode && m.mode !== "CONVERSATIONAL" && m.mode !== "GREETING")
        ? `<span class="mode ${esc(m.mode)}">${esc(m.mode)}</span>` : "";
    const intr = m.interrupted ? `<span class="interrupted-tag">interrupted</span>` : "";
    const body = document.createElement("div");
    body.className = "msg-body";
    body.dataset.streaming = m.status === "streaming" ? "1" : "0";
    body.appendChild(document.createTextNode(m.text || ""));
    const ts = document.createElement("span"); ts.className = "ts"; ts.textContent = clock(m.ts);
    body.appendChild(ts);
    const who = m.role === "user"
      ? (isEden ? "You <span class='as-adam'>· as Adam</span>" : "You")
      : (isEden ? "Eliana <span class='in-eden'>· in Eden</span>" : "Eliana");
    div.innerHTML = `<div class="msg-meta">${who} ${src} ${mode} ${intr}</div>`;
    div.appendChild(body);
    if (m.inspectable) div.onclick = () => openInspector(m.id);
    return div;
  }
  function stickBottom(box) {
    if (box.scrollHeight - box.scrollTop - box.clientHeight < 200) box.scrollTop = box.scrollHeight;
  }

  // ─────────────────────────── chat (SSE) ───────────────────────────
  let sending = false;
  let chatAbort = null;          // AbortController for the in-flight /api/chat
  let chatSource = null;         // "voice" | "text" — source of the in-flight turn
  // A barge-in (or an explicit stop) abandons the current turn's generation so
  // the next turn can start immediately. The abandoned SSE ends via AbortError;
  // its finally-block is generation-guarded so it can't touch the new turn.
  // For a VOICE turn we also tell the server to DROP the abandoned generation
  // (§12) so its detachable pump can't later commit a full stale assistant turn
  // to canonical history AFTER the replacement reply.
  function cancelCurrentChat(why) {
    const wasVoice = chatSource === "voice" && sending;
    if (chatAbort) { try { chatAbort.abort(); } catch (_) {} chatAbort = null; }
    sending = false;
    if (wasVoice) {
      try {
        const body = new Blob([JSON.stringify({ reason: why || "barge-in" })], { type: "application/json" });
        if (navigator.sendBeacon) navigator.sendBeacon("/api/voice/interrupt", body);
        else fetch("/api/voice/interrupt", { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ reason: why || "barge-in" }), keepalive: true }).catch(() => {});
      } catch (_) {}
    }
    if (why) vlog("[chat] cancelled current turn:", why);
  }
  window.__cancelCurrentChat = cancelCurrentChat;

  async function sendTurn(text, source) {
    text = (text || "").trim();
    // last-line defense: a voice turn must never carry greeting-control text, a
    // prosody annotation, or Eliana's own speaker echo into /api/chat / canonical.
    if (source === "voice" && window.ElianaVoiceText) {
      const V = window.ElianaVoiceText;
      const cleaned = ((V.voiceClean ? V.voiceClean(text) : V.cleanTranscript(text)) || "").trim();
      if (cleaned !== text) vlog("[mic] sendTurn cleaned:", JSON.stringify(text), "->", JSON.stringify(cleaned));
      text = cleaned;
    }
    if (!text) return;
    // HARD OWNERSHIP: when Hume is the provider it owns the whole turn (mic ->
    // Hume STT -> Hume's servers call /hume/chat/completions). A browser voice
    // turn hitting /api/chat here is architecturally invalid and would wrongly
    // pull in ElevenLabs — drop it. (Typed turns are always fine.)
    if (source === "voice" && voiceProvider === "hume") {
      logVoiceOwner(null, "REJECTED browser voice turn (Hume owns input via CLM)");
      vlog("[VOICE OWNER] dropped browser voice turn under Hume:", JSON.stringify(text));
      return;
    }
    if (sending) cancelCurrentChat("superseded by a new turn");  // barge-in / rapid send
    sending = true; chatSource = source; $("#send-btn").style.opacity = ".4";
    if (source === "voice") logVoiceOwner(null, "browser voice turn -> /api/chat");
    const myAbort = new AbortController(); chatAbort = myAbort;
    const box = $("#transcript");

    // Tag optimistic bubbles EDEN while an Eden turn is in flight so the
    // #app[data-eden="1"] .msg:not(.msg-eden) display:none rule doesn't hide
    // the user's own message + Eliana's streaming reply before the canonical
    // (mode="EDEN") turn lands and replaces them.
    const _optMode = edenActive ? "EDEN" : undefined;
    const uNode = msgNode({ id: "opt-u", role: "user", text, source, status: "final", ts: null, mode: _optMode });
    uNode.dataset.optimistic = "1"; uNode.removeAttribute("data-id");
    box.appendChild(uNode);
    const sNode = msgNode({ id: "opt-a", role: "assistant", text: "", status: "streaming", ts: null, mode: _optMode });
    sNode.dataset.optimistic = "1"; sNode.removeAttribute("data-id");
    box.appendChild(sNode);
    const bodyTextNode = sNode.querySelector(".msg-body").childNodes[0];
    stickBottom(box);

    // Progressive spoken output: a voice turn whose OUTPUT owner is ElevenLabs
    // streams the reply text to elevenPlayer as it arrives, so Mia starts
    // speaking the first sentence while Terra is still generating the rest —
    // ONE semantic assistant turn, many transport TTS chunks.
    const streamToEleven = source === "voice" && voiceOutputMode() === "elevenlabs";
    let turnGen = -1;
    if (streamToEleven) {
      vtStart(text);            // wall-clock 0 = utterance_finalized (this call)
      vtMark("utterance_finalized", {});
      turnGen = elevenPlayer.startTurn();
      micSession.ttsStarted();          // clean "her turn" handoff for the mic
      refreshVoicePill();
      app.dataset.phase = "speaking"; $("#tb-status").textContent = "Speaking"; pushAvatar("speaking");
    }

    let acc = "";
    try {
      if (streamToEleven) vtMark("api_fetch_started", {});
      const resp = await fetch("/api/chat", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ text, source }), signal: myAbort.signal,
      });
      if (streamToEleven) vtMark("api_response_headers", {});   // fetch() resolved = HEADERS, not body
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n"); buf = parts.pop();
        for (const p of parts) {
          const line = p.split("\n").find(l => l.startsWith("data: "));
          if (!line) continue;
          const data = line.slice(6);
          if (data === "[DONE]") continue;
          let obj; try { obj = JSON.parse(data); } catch { continue; }
          if (obj.delta) {
            if (streamToEleven) vtMark("first_sse_delta", {});
            acc += obj.delta; bodyTextNode.nodeValue = acc; stickBottom(box);
            if (streamToEleven) elevenPlayer.pushText(turnGen, obj.delta);
          }
          if (obj.done && streamToEleven) {
            vtMark("chat_done", {});
            if (voiceTiming) voiceTiming.server_ms = obj.server_ms || null;
          }
        }
      }
    } catch (e) {
      if (!(e && e.name === "AbortError"))
        bodyTextNode.nodeValue = acc || "[connection lost — Eliana kept the turn; it will appear on refresh]";
    } finally {
      if (chatAbort === myAbort) { chatAbort = null; sending = false; chatSource = null; $("#send-btn").style.opacity = ""; }
      sNode.classList.remove("streaming");
      sNode.querySelector(".msg-body").dataset.streaming = "0";
      setTimeout(() => {
        $$("#transcript .msg[data-optimistic='1']").forEach(n => {
          if (n === uNode || n === sNode) n.remove();
        });
      }, 8000);
    }

    // was this turn superseded (barge-in / new send) while we were streaming?
    const superseded = myAbort.signal.aborted || (streamToEleven && elevenPlayer.gen() !== turnGen);
    // A voice turn reached /api/chat -> the browser-STT path is the input (Hume
    // drives its own turns). Route the OUTPUT: ElevenLabs finishes the stream,
    // Hume/Off just settles the phase.
    if (superseded) { /* the new turn owns the player + phase now */ }
    else if (streamToEleven) { if (voiceTiming) voiceTiming.chars = acc.length; elevenPlayer.endTurn(turnGen); }
    else if (source === "voice") speakReply(acc);
    return acc;
  }
  window.__sendTurn = sendTurn;   // debug / acceptance harness (same path as the composer / mic)

  // input
  const input = $("#input");
  input.addEventListener("input", () => {
    input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 172) + "px";
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); fireText(); }
  });
  $("#send-btn").addEventListener("click", fireText);
  function fireText() {
    const t = input.value.trim(); if (!t) return;
    input.value = ""; input.style.height = "auto";
    sendTurn(t, "text");
  }

  // ══════════════════════════ VOICE ══════════════════════════
  // ONE semantic Eliana. The user picks a VOICE OUTPUT PROVIDER; input and
  // output follow from that choice. No hidden provider switching, no silent
  // browser-speechSynthesis fallback.
  //
  //   voiceProvider = "hume"       Hume EVI owns mic + STT + VAD + prosody +
  //                                interruption + Hume TTS. Turns run through
  //                                the in-process CLM (/hume). ui/hume-voice.js.
  //                 = "elevenlabs" browser SpeechRecognition -> mic-session.js
  //                                endpointing -> /api/chat -> Eliana ->
  //                                POST /api/voice/tts (Mia) -> WebAudio playback.
  //                 = "off"        no spoken output. Text works; the mic is
  //                                still available for browser STT if enabled.
  //
  // The two never run at once. Switching disposes the previous provider's
  // sockets / mic / AudioContext / pending audio BEFORE activating the next.
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const micBtn = $("#mic-btn"), micToggle = $("#mic-toggle"), ttsToggle = $("#tts-toggle");
  const partial = $("#partial-transcript");

  // spoken-replies (TTS) is INDEPENDENT of the mic — Eliana speaks whenever
  // this is on AND a spoken provider is selected. Client-owned.
  let ttsWanted = true;

  const PROVIDERS = ["hume", "elevenlabs", "off"];
  // Hume is the DEFAULT voice provider — historically the smoothest / lowest-
  // latency working voice path. An EXPLICIT saved choice (hume | elevenlabs |
  // off) is always preserved across reloads / session rotation; only a
  // missing / invalid / corrupt value falls back to Hume.
  function loadProvider() {
    try {
      const v = localStorage.getItem("eliana_voice_provider");
      if (PROVIDERS.includes(v)) return v;           // explicit user choice -> preserved
    } catch (_) {}
    return "hume";                                    // fresh / corrupt / missing -> Hume
  }
  let voiceProvider = loadProvider();      // user choice — survives session rotation
  let humeAvailable = false;               // from /api/voice/backend
  let elevenAvailable = false;             // from /api/voice/backend

  // voiceEngine is DERIVED from the provider: Hume owns input under "hume",
  // browser SpeechRecognition under "elevenlabs" / "off".
  let voiceEngine = voiceProvider === "hume" ? "hume_evi_browser" : "browser_webspeech";
  let humeFellBack = false;                 // a live Hume session dropped (output now OFF, not a silent fallback)
  let humeDegraded = false, humeDegradedMsg = "";   // connected but no audio came back (tunnel suspect)
  let greetedSession = null;                // session id we've already requested a greeting for

  // ONE authoritative semantic user intent — independent of provider / engine.
  //   true  -> the user wants Eliana continuously listening
  //   false -> no input engine should be listening
  // It is NOT persisted (per-session) and survives a provider switch: switching
  // stops the old input engine and starts the new one iff this is still true.
  let micWantedByUser = false;

  // MicSession — the ONE place browser-speech mic state lives (three separate
  // concepts: micWanted / recognizing / ttsSpeaking) + deterministic silence-
  // grace endpointing. Defined in ui/mic-session.js so it is unit-testable in
  // Node (test_voicefix.js). This file wires it to the DOM + SpeechRecognition.
  const createMicSession = window.createMicSession;
  const humeOK = !!(window.ElianaHumeVoice && window.ElianaHumeVoice.supported);

  async function initVoiceEngine() {
    let b = null;
    try { b = await fetch("/api/voice/backend").then(r => r.json()); } catch {}
    humeAvailable = !!(b && b.providers && b.providers.hume && b.providers.hume.available) || !!(b && b.hume && b.hume.available);
    elevenAvailable = !!(b && b.providers && b.providers.elevenlabs && b.providers.elevenlabs.available);
    // Hume is the default, but if it isn't actually configured/supported here we
    // can't select it — fall to a WORKING provider WITHOUT persisting the change
    // (so Hume comes back automatically once it's configured, and an explicit
    // saved elevenlabs/off choice is never touched).
    if (voiceProvider === "hume" && !(humeOK && humeAvailable)) {
      voiceProvider = elevenAvailable ? "elevenlabs" : "off";
    }
    if (voiceProvider === "elevenlabs" && !elevenAvailable) voiceProvider = "off";
    renderProviderSelector();
    applyProviderState({ userInitiated: false });
  }

  function renderProviderSelector() {
    const seg = $("#voice-provider-seg"); if (!seg) return;
    seg.querySelectorAll(".seg-btn").forEach(b => {
      const p = b.dataset.prov;
      b.classList.toggle("active", p === voiceProvider);
      const unavail = (p === "hume" && !(humeOK && humeAvailable)) ||
                      (p === "elevenlabs" && !elevenAvailable);
      b.disabled = unavail;
      b.title = unavail
        ? (p === "hume" ? "Hume EVI not configured / not supported in this browser"
                        : "ElevenLabs not configured (server keys missing)")
        : "";
    });
    const note = $("#voice-provider-note");
    if (note) note.textContent = {
      hume: "Hume EVI owns mic, STT, prosody and voice. Tap the mic to open the session.",
      elevenlabs: "Browser mic → Eliana → ElevenLabs (Mia). Key stays server-side.",
      off: "No spoken replies. Text and browser voice input still work.",
    }[voiceProvider] || "";
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("#voice-provider-seg .seg-btn");
    if (b && !b.disabled) setVoiceProvider(b.dataset.prov);
  });

  // One spoken greeting per conversational SESSION, by the active provider, iff
  // spoken replies are on. The SERVER latch (state.greeting_emitted) is
  // authoritative — /api/voice/greeting returns {skipped:true} otherwise — so a
  // provider switch / reconnect / mic toggle can never produce an extra one.
  let greetingInFlight = false;
  async function maybeSpeakGreeting() {
    const sid = LIVE_STATE && LIVE_STATE.session && LIVE_STATE.session.id;
    if (!sid || greetingInFlight) return;
    if (greetedSession === sid) return;
    if (voiceProvider === "off" || !ttsWanted) return;
    if (voiceProvider === "hume") return;   // Hume greets via its own EVI bootstrap
    if (voiceProvider === "elevenlabs" && !elevenAvailable) return;
    if (LIVE_STATE.session.greeting_emitted) { greetedSession = sid; return; }
    greetedSession = sid; greetingInFlight = true;
    let acc = "";
    try {
      const resp = await fetch("/api/voice/greeting", { method: "POST" });
      const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = "";
      while (true) {
        const { value, done } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n"); buf = parts.pop();
        for (const p of parts) {
          const line = p.split("\n").find(l => l.startsWith("data: "));
          if (!line) continue;
          const d = line.slice(6); if (d === "[DONE]") continue;
          let o; try { o = JSON.parse(d); } catch { continue; }
          if (o.skipped) { return; }
          if (o.delta) acc += o.delta;
          if (o.done && o.text) acc = o.text;
        }
      }
    } catch (e) { vlog("[greeting] failed:", e && e.message || e); return; }
    finally { greetingInFlight = false; }
    if (acc.trim() && voiceOutputMode() === "elevenlabs") {
      micSession.ttsStarted();
      app.dataset.phase = "speaking"; $("#tb-status").textContent = "Speaking"; pushAvatar("speaking");
      elevenPlayer.speakOneShot(acc);
      refreshVoicePill();
    }
  }
  window.__maybeSpeakGreeting = maybeSpeakGreeting;

  // Apply the CURRENT voiceProvider: set the derived engine, tell the server,
  // update every visible surface. Disposal of the OLD provider is done by
  // setVoiceProvider before this runs.
  function applyProviderState({ userInitiated }) {
    voiceEngine = voiceProvider === "hume" ? "hume_evi_browser" : "browser_webspeech";
    micSession && micSession.setListenDuringTts(voiceProvider === "elevenlabs");
    const noSR = !SR;
    if (voiceProvider === "off") {
      $("#voice-note").textContent = noSR
        ? "Spoken replies off. Voice input needs Chrome/Edge; text works everywhere."
        : "Spoken replies off. Text works normally; tap the mic for voice input (no spoken reply).";
    } else if (voiceProvider === "elevenlabs") {
      $("#voice-note").textContent = noSR
        ? "ElevenLabs (Mia) will speak replies, but voice INPUT needs Chrome/Edge."
        : "Voice: browser mic in, ElevenLabs (Mia) out. Tap the mic and talk.";
    } else { // hume
      $("#voice-note").textContent = noSR
        ? "Hume EVI needs a Chromium browser with Web Audio + microphone permission."
        : "Voice: Hume EVI (real STT / prosody / wardrobe voice). Tap the mic to open a session.";
    }
    micBtn.disabled = micToggle.disabled = (noSR && voiceProvider !== "hume") || (voiceProvider === "hume" && !humeOK);
    reflectVoiceUI(); refreshVoicePill();
    postVoiceState({ provider: voiceProvider, tts_on: ttsWanted,
                     engine: voiceEngine, mic_on: micWantedByUser });
  }

  // THE provider switch. Disposes the outgoing provider fully, then activates
  // the incoming one — and carries `micWantedByUser` to the new input engine so
  // the user never has to re-click the mic just because the provider changed.
  async function setVoiceProvider(next, { userInitiated = true } = {}) {
    if (!PROVIDERS.includes(next)) return;
    const prev = voiceProvider;
    if (next === prev) { renderProviderSelector(); return; }

    const engineChanged = (prev === "hume") !== (next === "hume");
    const sw = (stage, extra) => { try { console.log("[HUME SWITCH]", prev + "->" + next,
      "stage=" + stage + (extra ? " " + JSON.stringify(extra) : "")); } catch (_) {} };
    sw("begin", { micWantedByUser, engineChanged });

    // 1. dispose the OUTGOING provider fully, then stop everything the INCOMING
    //    provider forbids — as HARDWARE stops only. `micWantedByUser` (the ONE
    //    durable intent, in voiceIntent) is NEVER touched by a provider switch.
    if (prev === "elevenlabs") { disposeEleven("provider switch"); sw("disposed_eleven"); }
    if (prev === "hume") {
      humeFellBack = false; humeDegraded = false;
      try { window.ElianaHumeVoice && window.ElianaHumeVoice.stop(); } catch (_) {}
      sw("stopped_hume");
    }
    if (next === "hume") {
      // Hume forbids browser SR AND ElevenLabs. suspendHardware() releases the
      // mic WITHOUT clearing the user's intent (disableMic() would clear it —
      // that was the 2B.7 "switch = mic off" bug).
      if (micSession) micSession.suspendHardware();
      disposeEleven("switch to Hume");
      sw("suspended_sr_and_eleven");
    } else if (engineChanged && micSession) {
      // hume -> elevenlabs/off: stop the old SR; the new engine's SR is
      // (re)started by voiceIntent.onProviderChange below from the intent.
      micSession.suspendHardware();
    }
    logVoiceOwner(null, `provider switch ${prev} -> ${next}`);

    // 2. adopt the new provider. Deliberately does NOT reset the per-session
    //    greeting guard — a provider switch must never generate an extra
    //    greeting (only a real New Session does, via session-id change).
    voiceProvider = next;
    try { localStorage.setItem("eliana_voice_provider", next); } catch (_) {}
    applyProviderState({ userInitiated });
    renderProviderSelector();

    // 3. carry the listening intent to the NEW input engine. Switching TO Hume,
    //    give the browser SR mic a beat to actually release before Hume calls
    //    getUserMedia (SpeechRecognition.stop() frees the device asynchronously;
    //    Hume grabbing it too soon -> NotReadableError -> HUME · ERROR — the
    //    2B.7 "ElevenLabs -> Hume breaks Hume" bug).
    if (next === "hume" && micWantedByUser) {
      await new Promise(r => setTimeout(r, 250));
      sw("mic_release_wait_done");
    }
    voiceIntent.onProviderChange({ engineChanged });
    sw("intent_reapplied", { humeRunning: !!(window.ElianaHumeVoice && window.ElianaHumeVoice.isRunning()),
                             humeState: window.ElianaHumeVoice && window.ElianaHumeVoice.state });
  }
  window.__setVoiceProvider = setVoiceProvider;   // debug / tests

  // ── global mic intent (ui/voice-intent.js) ───────────────────────────────
  const voiceIntent = (window.createVoiceIntent || (() => {
    // tiny inert fallback if the module failed to load
    let w = false;
    return { get wanted() { return w; }, set(x) { w = !!x; }, toggle() { w = !w; },
             onProviderChange() {}, snapshot() { return { micWantedByUser: w }; } };
  }))({
    getProvider: () => voiceProvider,
    hasSR: () => !!SR,
    startHume: () => startHume(),
    stopHume: () => { try { window.ElianaHumeVoice && window.ElianaHumeVoice.stop(); } catch (_) {} },
    enableSR: () => { if (micSession) micSession.enableMic(); },
    disableSR: () => { if (micSession) micSession.disableMic(); },
    onChange: () => {
      micWantedByUser = voiceIntent.wanted;
      if (!micWantedByUser) { humeFellBack = false; humeDegraded = false; humeDegradedMsg = ""; }
      reflectVoiceUI(); refreshVoicePill();
      postVoiceState({ mic_on: micWantedByUser });
    },
  });

  function setMicIntent(want) { voiceIntent.set(want); }
  function toggleMicIntent() {
    // if the mic is WANTED but the engine is in error, a tap RETRIES it (rather
    // than toggling the intent off) — the only way to recover without a reload.
    if (micWantedByUser && voiceProvider !== "off" && inputState() === "error") {
      humeFellBack = false; humeDegraded = false; humeDegradedMsg = "";
      $("#voice-note").textContent = "Retrying voice input…";
      voiceIntent.set(false); voiceIntent.set(true);   // clean re-arm of the current engine
      return;
    }
    voiceIntent.toggle();
  }
  window.__setMicIntent = setMicIntent;
  window.__voiceIntent = voiceIntent;

  // ── INPUT state — the microphone / recognizer only. Completely separate from
  // OUTPUT (what Eliana is doing) and from the provider choice.
  //   off | starting | listening | error
  function inputState() {
    if (!micWantedByUser) return "off";
    if (voiceProvider === "hume") {
      const H = window.ElianaHumeVoice;
      const st = H && H.state;
      if (H && H.isRunning()) return "listening";
      if (st === "error" || humeFellBack || humeDegraded) return "error";
      if (st === "connecting" || (H && H.diagnostics && H.diagnostics().starting)) return "starting";
      return "starting";
    }
    if (!SR) return "error";
    const snap = micSession && micSession.snapshot ? micSession.snapshot() : {};
    if (snap.micStalled) return "error";
    // browser SpeechRecognition starts in well under a second and cycles
    // continuously; a transient gap between cycles, or the deliberate pause
    // while Eliana speaks, is NOT "starting" — the listening INTENT is held.
    if (snap.recognizing || snap.buffering || snap.ttsSpeaking) return "listening";
    return snap.everStarted ? "listening" : "starting";
  }
  window.__inputState = inputState;

  // ── OUTPUT state — what Eliana's voice is doing. Separate from INPUT so a
  // recognizer restart can never overwrite "speaking".
  //   off | idle | generating | speaking | error
  function outputState() {
    if (voiceProvider === "off") return "off";
    if (voiceProvider === "hume") {
      const H = window.ElianaHumeVoice;
      if (humeFellBack || humeDegraded || (H && H.state === "error")) return "error";
      if (!(H && H.isRunning())) return "idle";
      if (H.state === "speaking") return "speaking";
      if (H.state === "generating") return "generating";
      return "idle";
    }
    // elevenlabs
    if (elevenPlayer.isSpeaking()) return "speaking";
    if (sending && chatSource === "voice") return "generating";
    const d = elevenPlayer.debug ? elevenPlayer.debug() : {};
    if (d.lastError) return "error";
    return "idle";
  }
  window.__outputState = outputState;

  // The pill shows the real active provider + real state. OUTPUT wins the label
  // whenever Eliana is generating/speaking (a recognizer restart must never make
  // it read "· starting" while she is audibly talking — §6); otherwise it shows
  // INPUT state when the mic is engaged.
  function refreshVoicePill() {
    const txt = $("#voice-pill-text"), pill = $("#voice-pill");
    if (!txt) return;
    pill.classList.remove("hume-live", "hume-cfg", "eleven-live", "prov-off", "prov-degraded");
    const ist = inputState(), ost = outputState();
    // pure label/cls decision — OUTPUT wins while Eliana speaks (ui/voice-status.js)
    const { label, cls, kind } = window.voicePill({
      provider: voiceProvider, micWanted: micWantedByUser, input: ist, output: ost,
    });
    let title;
    if (kind === "output") {
      title = ost === "speaking" ? "Eliana is speaking."
        : ost === "generating" ? "Eliana is generating a reply."
        : (humeDegradedMsg || "Hume EVI dropped. Tap the mic to reconnect, or pick ElevenLabs / Off.");
    } else if (kind === "input") {
      title = ist === "error"
        ? (humeDegradedMsg || "Voice input error — see the note below the composer.")
        : ist === "starting" ? "Starting the microphone / session…"
        : (voiceProvider === "hume"
            ? "Live Hume EVI — real STT / VAD / prosody / wardrobe voice."
            : "Browser mic in, ElevenLabs (Mia) out. Key stays server-side.");
    } else if (voiceProvider === "hume") {
      title = humeDegraded ? humeDegradedMsg
        : "Hume selected. Tap the mic to open the session.";
    } else if (voiceProvider === "elevenlabs") {
      title = "Browser mic in, ElevenLabs (Mia) out. Tap the mic to talk.";
    } else {
      title = "Spoken replies off. Text + (optional) browser voice input still work.";
    }
    txt.textContent = label; if (cls) pill.classList.add(cls); pill.title = title;
  }

  // ── Hume voice transcript ownership ──
  // The Hume path renders NO free-floating optimistic bubbles. Hume events and
  // the canonical WS `state` push arrive on independent timelines, so an
  // optimistic bubble + the canonical bubble routinely raced and BOTH stayed
  // visible. Canonical history is the single source of truth for voice bubbles
  // (one canonical turn -> exactly one bubble, always). The only pre-canonical
  // feedback is a lightweight status line in #partial-transcript (not a .msg
  // node), cleared by renderTranscript() the moment the canonical user turn
  // lands. Bootstrap/control text is filtered upstream in hume-voice.js and
  // never reaches these handlers.
  let voicePending = false;   // a spoken utterance is awaiting its canonical turn
  let voiceHintTimer = null;
  function setVoiceHint(text) {
    const pt = $("#partial-transcript");
    if (text) { pt.hidden = false; pt.textContent = text; }
    else { pt.hidden = true; pt.textContent = ""; }
  }
  function clearVoiceHint() {
    voicePending = false;
    if (voiceHintTimer) { clearTimeout(voiceHintTimer); voiceHintTimer = null; }
    setVoiceHint("");
  }

  // 2B.6 TASK 1 — project a Hume-transcribed user_message into the visible
  // transcript. The mounted CLM (/hume/chat/completions) has ALREADY created
  // the canonical semantic turn for this utterance; this is PURE VIEW. It must
  // never call /api/chat, run cognition again, or create a second canonical
  // turn. The projected bubble carries data-optimistic="1" so renderTranscript
  // retires it the instant the canonical `You · voice` turn lands (one utterance
  // -> exactly one visible bubble). If that canonical turn never renders (the
  // pre-2B.6 bug), the projection stays so the user still sees what was heard.
  let lastHumeUserText = "", lastHumeUserAt = 0, humeProjSeq = 0;
  const _humeNorm = (s) => (s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  // Returns {result: "inserted"|"deduped", reason} — the caller logs
  // [HUME PROJECT] (2B.8 TASK 1: proof of which stage the transcript reaches).
  function projectHumeUserBubble(text) {
    const clean = (text || "").trim();
    if (!clean) return { result: "skipped", reason: "empty" };
    const box = $("#transcript");
    if (!box) return { result: "skipped", reason: "no #transcript container in DOM" };
    const cn = _humeNorm(clean);
    // never double-project the SAME utterance. Match is EXACT normalized only
    // (a prefix/startsWith match wrongly suppressed a later turn that happened
    // to share an opening — 2B.7 bug). A canonical user bubble already carrying
    // this exact text also suppresses (the WS push beat us).
    for (const n of box.querySelectorAll(".msg.user")) {
      const bodyText = n.querySelector(".msg-body")?.firstChild?.textContent || "";
      if (_humeNorm(n.dataset.humeText || bodyText) === cn) {
        return { result: "deduped", reason: "already on screen (projection or canonical)" };
      }
    }
    const node = msgNode({ id: "hume-proj-" + Date.now() + "-" + (++humeProjSeq),
                           role: "user", text: clean, source: "voice", status: "final", ts: null,
                           mode: edenActive ? "EDEN" : undefined });
    node.dataset.optimistic = "1";
    node.dataset.humeProj = "1";
    node.dataset.humeSeq = String(humeProjSeq);
    node.dataset.humeText = clean;
    box.appendChild(node);
    stickBottom(box);
    return { result: "inserted", reason: "seq=" + humeProjSeq };
  }

  const HUME_HANDLERS = {
    onPhase(p) {
      const label = { connecting: "Connecting", listening: "Listening", generating: "Responding",
        speaking: "Speaking", idle: "Ready", error: "Voice error" }[p] || cap(p);
      const av = { connecting: "thinking", listening: "listening", generating: "thinking",
        speaking: "speaking", idle: "idle", error: "idle" }[p] || "idle";
      localPhase = av;
      app.dataset.phase = av;
      $("#phase-label").textContent = av;
      setTextFlash($("#tb-status"), label);
      pushAvatar(av);
      refreshVoicePill();
    },
    // interim STT while the user is still speaking
    onPartial(text) { if (!voicePending) setVoiceHint(text); },
    // finalized user utterance — canonical turn is on its way; show a hint only.
    // renderTranscript() clears it when the canonical user turn lands; this
    // timer is the safety net if that turn never arrives (suppressed request,
    // backend error) so the line can't linger past the exchange.
    onUser(text) {
      // hume-voice.js already strips bootstrap/prosody/echo before calling us;
      // re-run the shared cleaner here as defense in depth so a projected
      // bubble can never show control text or a prosody tail.
      const V = window.ElianaVoiceText;
      const clean = ((V && V.cleanTranscript ? V.cleanTranscript(text) : (text || "")) || "").trim();
      logVoiceOwner(null, "Hume user_message -> Hume calls /hume/chat/completions");
      // 2B.8 TASK 1 — [HUME PROJECT]: proof of what happened at THIS boundary,
      // for the exact same real EVI event path (never a synthetic re-derivation).
      const logProject = (attempt, result, reason) => {
        try {
          console.log("[HUME PROJECT]", "source_event=onUser",
            "clean=" + JSON.stringify(clean.slice(0, 100)),
            "attempt=" + (attempt ? "yes" : "no"), "result=" + result,
            "reason=" + reason);
        } catch (_) {}
      };
      if (!clean) { logProject(false, "skipped", "empty after cleanTranscript"); return; }
      // dedup a replayed user_message (reconnect / partial->final / state replay)
      const now = Date.now();
      if (clean === lastHumeUserText && (now - lastHumeUserAt) < 20000) {
        logProject(false, "skipped", "replay_guard (same text within 20s)");
        return;
      }
      lastHumeUserText = clean; lastHumeUserAt = now;
      voicePending = true;
      setVoiceHint("");                    // the real bubble replaces the interim hint
      const { result, reason } = projectHumeUserBubble(clean);   // VIEW ONLY
      logProject(true, result, reason);
      if (voiceHintTimer) clearTimeout(voiceHintTimer);
      voiceHintTimer = setTimeout(() => { voicePending = false; }, 15000);
    },
    // Eliana's reply is spoken by Hume (audio_output). Register the text for the
    // self-echo guard; no text bubble here — the canonical WS push renders it.
    onAssistant(text) { try { window.ElianaVoiceText && window.ElianaVoiceText.registerAssistantSpeech(text); } catch (_) {} },
    onLevel(rms) { setAudioLevel(rms); },
    // Hume connected + heard the user but no audio_output arrived within the
    // watchdog window -> the Custom-LM tunnel is the suspect, not the browser.
    onDegraded(msg) {
      humeDegraded = true; humeDegradedMsg = msg;
      $("#voice-note").textContent = "⚠ " + msg
        + " Nothing is being spoken. Check the Hume dashboard config's Custom-LM URL / tunnel, "
        + "or switch to ElevenLabs in Settings.";
      refreshVoicePill(); clearVoiceHint(); setAudioLevel(0);
      app.dataset.phase = "idle"; setTextFlash($("#tb-status"), "Ready");
    },
    // Hume errored/dropped. NO silent fallback to another spoken provider —
    // spoken output goes OFF and the failure is shown.
    onError(msg) {
      humeFellBack = true; humeDegraded = false;
      // the intent (micWantedByUser) is UNCHANGED — the pill now reads
      // "Hume · error" and a mic tap RETRIES. NO silent fallback, NO auto-reconnect.
      $("#voice-note").textContent = "⚠ Hume EVI error — " + msg
        + ". Tap the mic to retry, or pick ElevenLabs / Off in Settings.";
      // an errored engine is neither speaking nor listening — settle the phase
      // (the pill + note carry the error; the mic intent is unchanged so a tap
      // retries).
      app.dataset.phase = "idle"; $("#phase-label").textContent = "idle";
      setTextFlash($("#tb-status"), "Ready"); setAudioLevel(0); pushAvatar("idle");
      reflectVoiceUI(); refreshVoicePill(); clearVoiceHint();
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      postVoiceState({ engine: null, phase: "idle" });
    },
    onClose(code, reason) {
      if (code && code !== 1000) {
        humeFellBack = true; humeDegraded = false;
        $("#voice-note").textContent = "⚠ Hume EVI disconnected (" + code
          + (reason ? " " + reason : "") + "). Tap the mic to reconnect, "
          + "or choose ElevenLabs / Off in Settings.";
      }
      clearVoiceHint();
      reflectVoiceUI(); refreshVoicePill(); setAudioLevel(0);
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      // a clean stop OR a drop: the engine is not running, so settle the phase.
      // (On a drop the mic intent is still on — a tap reconnects.)
      app.dataset.phase = "idle"; $("#phase-label").textContent = "idle";
      setTextFlash($("#tb-status"), "Ready"); pushAvatar("idle");
      postVoiceState({ engine: null, phase: "idle" });
    },
    onMeta() {},
  };

  // ── ONE Hume EVI session while the mic is wanted. Called by voiceIntent
  // (mic tap / provider switch). Guarded: a second call while running /
  // connecting / mid-start is a no-op. ──
  let humeBusy = false;   // re-entrancy guard around start()
  async function startHume() {
    if (voiceProvider !== "hume" || !humeOK) return;
    const H = window.ElianaHumeVoice;
    if (humeBusy || H.isRunning() || H.state === "connecting") return;
    // a prior attempt left the engine in error (or a stuck starting state) —
    // hard-reset before retrying so it can never permanently wedge (2B.7).
    if (H.state === "error" || H.state === "idle" && H._starting) {
      try { console.log("[HUME SWITCH] pre-start reset from state=" + H.state); H.reset(); } catch (_) {}
    }
    humeBusy = true;
    humeFellBack = false; humeDegraded = false; humeDegradedMsg = "";
    // Hume owns mic + output — stand the browser SR session down (HARDWARE only,
    // keep the user's mic intent) and stop any ElevenLabs playback.
    if (micSession) micSession.suspendHardware();
    disposeEleven("hume start");
    voiceEngine = "hume_evi_browser";
    $("#voice-note").textContent = "Starting Hume EVI (mic → session → listening)…";
    reflectVoiceUI(); refreshVoicePill();
    try { await window.ElianaHumeVoice.start(HUME_HANDLERS); }
    catch (e) { vlog("[hume] start threw:", e && e.message || e); }
    finally { humeBusy = false; reflectVoiceUI(); refreshVoicePill(); }
  }
  // debug / acceptance harness: drive the Hume transcript-projection path
  // without a live mic. `window.__humeHandlers.onUser("...")` projects a
  // You·voice bubble exactly as a real Hume user_message would.
  window.__humeHandlers = HUME_HANDLERS;

  function postVoiceState(patch) {
    try {
      if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/voice/state", new Blob([JSON.stringify(patch)], { type: "application/json" }));
      } else {
        fetch("/api/voice/state", { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify(patch), keepalive: true }).catch(() => {});
      }
    } catch {}
  }
  function postPartial(text, listening) {
    try {
      fetch("/api/voice/partial", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ text, listening }) }).catch(() => {});
    } catch {}
  }

  function reflectVoiceUI() {
    const ist = inputState();                    // off | starting | listening | error
    const micOn = micWantedByUser && voiceProvider !== "off";
    const spokenOn = ttsWanted && voiceProvider !== "off";
    micToggle.classList.toggle("on", micOn);
    micToggle.classList.toggle("starting", micOn && ist === "starting");
    micToggle.classList.toggle("err", micOn && ist === "error");
    ttsToggle.classList.toggle("on", spokenOn);
    ttsToggle.title = voiceProvider === "off"
      ? "Spoken replies (choose a provider in Settings)" : "Spoken replies (TTS)";
    const bsv = $("#bs-voice");
    bsv.textContent = !micOn ? "Off"
      : ist === "listening" ? "Listening" : ist === "error" ? "Error" : "Starting…";
    bsv.className = !micOn ? "bs-off" : ist === "error" ? "bs-err" : "bs-on";
    $("#bs-tts").textContent = spokenOn ? "On" : "Off";
    $("#bs-tts").className = spokenOn ? "bs-on" : "bs-off";
    const tv = $("#bs-tts-voice");
    if (tv) { tv.textContent = { hume: "Hume", elevenlabs: "Mia", off: "—" }[voiceProvider];
      tv.className = voiceProvider === "off" ? "bs-off" : "bs-on"; }
    micBtn.classList.toggle("recording",
      voiceProvider === "hume" ? ist === "listening" : !!(micSession && micSession.recognizing));
  }

  // ── Web-Speech recognition: (re)created per activation; MicSession decides
  // WHEN one runs. This layer only translates SR events into session hooks. ──
  let recog = null;
  function _startRecognition() {
    if (!SR || recog) return;
    const r = new SR();
    recog = r;
    r.lang = "en-US"; r.interimResults = true;
    r.continuous = false; r.maxAlternatives = 1;
    r.onstart = () => micSession.recognitionStarted();
    r.onresult = (e) => {
      let finalDelta = "", interimText = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        if (res.isFinal) finalDelta += res[0].transcript;
        else interimText += res[0].transcript;
      }
      micSession.recognitionResult(finalDelta, interimText);
    };
    r.onerror = (ev) => { if (recog === r) recog = null; micSession.recognitionError(ev && ev.error); };
    r.onend   = () => {
      // 2B.8 TASK 8 — stage 03 of a Hume re-entry: proves WHEN the browser
      // actually released the SpeechRecognition session (it can lag behind
      // our own suspendHardware() call by an observable amount — the real
      // race getUserMedia can lose against). Cheap; only fires per activation.
      console.log("[HUME RESTART] 03 browser SR onend observed");
      if (recog === r) recog = null; micSession.recognitionEnded();
    };
    try { r.start(); } catch { if (recog === r) recog = null; }
  }
  function _stopRecognition() {
    const r = recog; recog = null;
    if (!r) return;
    // abort with EVERY handler detached — after an explicit stop, no stray
    // onend/onresult/onerror can flip MicSession state back.
    try { r.onstart = r.onresult = r.onerror = r.onend = null; r.abort(); } catch {}
  }

  // The ordered voice-text pipeline, applied to EVERY recognized fragment before
  // it reaches the preview / utterance buffer / sendTurn / a canonical commit:
  //   raw  ->  strip greeting-control text  ->  strip prosody annotation
  //        ->  strip Eliana's own speaker echo (temporal, only while/just after
  //            she is speaking)  ->  keep meaningful NOVEL user speech
  // Shared with the Hume path (ui/hume-voice.js `voiceClean`). "" => drop it.
  const sanitizeVoiceText = (s) => {
    try {
      const V = window.ElianaVoiceText;
      if (!V) return s || "";
      return (V.voiceClean ? V.voiceClean(s) : V.cleanTranscript(s)) ?? (s || "");
    } catch (_) { return s || ""; }
  };

  micSession = createMicSession({
    graceMs: 1500,                    // silence grace before a spoken turn submits — tune here
                                       // (2026-09-05: 1000ms was cutting off live turns early —
                                       // "Can you.", "I want to talk about." — mid-sentence
                                       // pauses were eating most of the budget before the real
                                       // end-of-turn silence even started; bumped to 1500ms)
    keepListeningDuringTts: voiceProvider === "elevenlabs",  // barge-in during Mia playback
    startRecognition: _startRecognition,
    stopRecognition: _stopRecognition,
    submitTurn: (text) => {
      // HARD OWNERSHIP: browser SpeechRecognition must never submit a turn when
      // Hume is the provider — Hume owns the input path. (Recognition should not
      // even be running here; this is the last line of defense against a race.)
      if (voiceProvider === "hume") {
        logVoiceOwner(null, "browser STT submit BLOCKED (Hume owns input)");
        try { micSession.disableMic(); } catch (_) {}
        return;
      }
      // A turn finalized while Eliana is still speaking (ElevenLabs) is EITHER a
      // genuine barge-in OR her own audio the recognizer re-heard (imperfect AEC
      // on speakers). The per-chunk temporal self-echo windows can miss an
      // ASR-mangled version, so check the WHOLE assistant turn text here: if the
      // candidate is substantially just a contiguous run of Eliana's own words,
      // it is echo — DROP it and keep the queue playing. Only materially
      // different speech is a real barge-in that cancels the queue.
      const V = window.ElianaVoiceText;
      // echo-danger window = Mia currently speaking, OR the brief tail right
      // after a spoken segment (the recognizer keeps re-hearing leakage for a
      // moment). Only inside this window do we run the fuzzy distorted-echo
      // check — outside it, a deliberate repeat of Eliana's words is real
      // user speech and must pass (2B.6 TASK 2 / Sequence E).
      const echoDanger = elevenPlayer.isSpeaking()
        || (V && V.echoWindowActive && V.echoWindowActive());
      if (echoDanger && V) {
        const ref = (elevenPlayer.turnText && elevenPlayer.turnText()) || "";
        const isEcho = (V.isEchoOf && V.isEchoOf(text, ref))
          || (V.isFuzzyEchoOf && V.isFuzzyEchoOf(text, ref));
        if (isEcho) {
          vlog("[mic] assistant self-echo (distorted) in echo-danger window — NOT a barge-in:", JSON.stringify(text));
          return;
        }
      }
      if (elevenPlayer.isSpeaking()) {
        vlog("[mic] barge-in during ElevenLabs playback — cancelling queue + in-flight TTS");
        elevenPlayer.cancel("barge-in");
      }
      vlog("[mic] SUBMIT ->", JSON.stringify(text)); sendTurn(text, "voice");
    },
    sanitize: sanitizeVoiceText,
    log: (ev, data) => vlog("[mic]", ev, data === undefined ? "" : data),
    onChange: (s) => {
      const show = ((s.buffer ? s.buffer + " " : "") + (s.interim || "")).trim();
      if (s.recognizing || s.buffering) {
        partial.hidden = false; partial.textContent = show || "…";
        postPartial(show, true);
      } else {
        partial.hidden = true; partial.textContent = "";
        postPartial("", false);
      }
      if (s.micStalled && voiceProvider !== "hume" && micWantedByUser) {
        $("#voice-note").textContent = "⚠ Microphone unavailable (permission denied or no device). "
          + "Grant mic access for this site, then tap the mic again.";
      }
      reflectVoiceUI(); refreshVoicePill();
      postVoiceState({
        mic_on: micWantedByUser,
        phase: s.ttsSpeaking ? "speaking"
             : (s.recognizing || micWantedByUser) ? "listening" : "idle",
      });
    },
  });
  window.__micSession = micSession;   // debug handle

  // Both mic controls TOGGLE the ONE global listening intent; the active input
  // engine (Hume EVI or browser SR) follows. Continuous listening — the user
  // speaks whenever they want. Press-and-hold on the composer mic is a
  // convenience: hold to talk, release submits and stays armed.
  let micDownAt = 0, micHeld = false;
  micBtn.addEventListener("pointerdown", () => {
    micDownAt = Date.now(); micHeld = false;
    if (voiceProvider !== "hume" && SR) {
      setTimeout(() => {
        if (micDownAt && Date.now() - micDownAt >= 200 && !micHeld) { micHeld = true; setMicIntent(true); }
      }, 210);
    }
  });
  window.addEventListener("pointerup", () => {
    if (!micDownAt) return;
    const wasHeld = micHeld;
    micDownAt = 0; micHeld = false;
    if (wasHeld) { try { micSession.endTurnNow(true); } catch (_) {} }  // hold-talk-release: submit, stay armed
    else toggleMicIntent();                                            // a tap
  });
  micToggle.addEventListener("click", () => toggleMicIntent());
  ttsToggle.addEventListener("click", () => {
    ttsWanted = !ttsWanted;
    if (!ttsWanted) { disposeEleven("tts off"); try { window.speechSynthesis && speechSynthesis.cancel(); } catch (_) {} }
    reflectVoiceUI(); refreshVoicePill(); postVoiceState({ tts_on: ttsWanted });
  });

  // ══════════════ THE authoritative voice-turn owner ══════════════
  // ONE source of truth for input_owner + output_owner, from the provider
  // choice + REAL engine state (ui/voice-owner.js). Every gate reads this — no
  // decorative UI value ever decides who owns a turn.
  //   provider hume       -> input/output = hume;  browser STT + ElevenLabs FORBIDDEN
  //   provider elevenlabs  -> input = browser_stt;  output = elevenlabs;  Hume = zero
  //   provider off         -> output = off
  function voiceOwner() {
    return window.computeVoiceOwner({
      provider: voiceProvider,
      micWantedByUser,
      ttsWanted,
      hasSR: !!SR,
      humeRunning: !!(humeOK && window.ElianaHumeVoice && window.ElianaHumeVoice.isRunning()),
      humeFellBack, humeDegraded,
      elevenAvailable,
      humeAvailable: humeOK && humeAvailable,
    });
  }
  window.__voiceOwner = voiceOwner;

  // legacy name — the OUTPUT owner only. "hume" | "elevenlabs" | "off".
  // There is NO "browser_tts" production mode (browser speechSynthesis is never
  // a silent fallback; a dev-only helper is kept at the bottom of this file).
  function voiceOutputMode() { return voiceOwner().output; }
  window.__voiceOutputMode = voiceOutputMode;   // debug / tests

  // One concise, secret-free ownership line per voice turn — console + a server
  // [VOICE OWNER] log line so a turn's real input/output owner is unambiguous.
  function logVoiceOwner(turnId, note) {
    const o = voiceOwner();
    const H = window.ElianaHumeVoice;
    const rec = {
      turn_id: turnId || null, note: note || null,
      provider: o.provider, input_owner: o.input, output_owner: o.output,
      mic_wanted: micWantedByUser,
      hume_running: !!(H && H.isRunning()), hume_state: H && H.state,
      browser_stt_running: !!(micSession && micSession.recognizing),
      eleven_speaking: elevenPlayer.isSpeaking(),
    };
    try { console.log("[VOICE OWNER]", JSON.stringify(rec)); } catch (_) {}
    try {
      const body = new Blob([JSON.stringify(rec)], { type: "application/json" });
      if (navigator.sendBeacon) navigator.sendBeacon("/api/voice/owner", body);
      else fetch("/api/voice/owner", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify(rec), keepalive: true }).catch(() => {});
    } catch (_) {}
    return rec;
  }
  window.__logVoiceOwner = logVoiceOwner;

  // ══════════════ ElevenLabs conversational streaming player ══════════════
  // Terra text stream -> speech-safe chunker -> per-chunk /api/voice/tts ->
  // ordered, gapless WebAudio playback. ONE turn generation; SPEAKING is a
  // TURN-level concept (done only when Terra ended + chunker drained + no fetch
  // in flight + nothing to schedule + no source playing). Implemented in
  // ui/eleven-player.js — dependency-injected so test_eleven_queue.js drives it
  // with a fake AudioContext + fetch + timers.
  // ── ONE real ElevenLabs voice turn, wall-clock reconciled. `window.__voiceTiming()`
  // prints the compact FIRST-AUDIO breakdown the moment audio starts. No guessing:
  //   utterance finalized -> submit -> /api/chat response -> first Terra delta
  //   -> chunk0 emitted (chunker boundary) -> TTS fetch -> first byte / body
  //   -> decode -> schedule -> ACTUAL playback start.
  const _perf = () => (window.performance && performance.now ? performance.now() : Date.now());
  let voiceTiming = null;   // the in-progress / last-completed turn timeline
  function vtMark(name, meta) {
    if (!voiceTiming) return;
    if (voiceTiming.marks[name] == null) voiceTiming.marks[name] = +( _perf() - voiceTiming.t0 ).toFixed(1);
    if (meta && Object.keys(meta).length) voiceTiming.meta[name] = meta;
    if (name === "first_audio") vtFinish();
  }
  function vtStart(text, finalizedAtPerf) {
    voiceTiming = {
      t0: finalizedAtPerf != null ? finalizedAtPerf : _perf(),
      startedWall: new Date().toISOString(),
      utterance: (text || "").slice(0, 80), chars: null,
      marks: {}, meta: {}, server_ms: null, done: false,
    };
  }
  // 2B.7 — unambiguous monotonic anchors. Every mark is ms since
  // utterance_finalized (=0). `abs` = absolute marks; `intervals` = adjacent
  // deltas that must reconcile with the abs timeline. Client marks measure
  // exactly what their names say (api_response_headers = fetch() resolution =
  // HEADERS, NOT the first SSE token); server marks come from the SSE `done`.
  function vtBreakdown() {
    if (!voiceTiming) return null;
    const m = voiceTiming.marks, s = voiceTiming.server_ms || {};
    const at = (k) => (m[k] != null ? +m[k].toFixed(0) : null);
    const seg = (a, b) => (m[a] != null && m[b] != null) ? +(m[b] - m[a]).toFixed(0) : null;
    const CH = "chunk0_";
    const abs = {
      utterance_finalized: 0,
      api_fetch_started: at("api_fetch_started"),
      api_response_headers: at("api_response_headers"),
      first_sse_delta: at("first_sse_delta"),
      chunk0_emitted: at("chunk0_emitted"),
      tts_fetch_started: at(CH + "tts_fetch_start"),
      tts_headers: at(CH + "tts_response"),
      tts_body_complete: at(CH + "body_complete"),
      decode_complete: at(CH + "decoded"),
      chunk0_scheduled: at(CH + "scheduled"),
      playback_started: at("first_audio"),
    };
    const intervals = {
      "utterance_finalized -> api_fetch_started":     seg("utterance_finalized", "api_fetch_started"),
      "api_fetch_started -> api_response_headers":    seg("api_fetch_started", "api_response_headers"),
      "api_response_headers -> first_sse_delta":      seg("api_response_headers", "first_sse_delta"),
      "first_sse_delta -> chunk0_emitted":            seg("first_sse_delta", "chunk0_emitted"),
      "chunk0_emitted -> tts_fetch_started":          seg("chunk0_emitted", CH + "tts_fetch_start"),
      "tts_fetch_started -> tts_headers":             seg(CH + "tts_fetch_start", CH + "tts_response"),
      "tts_headers -> tts_body_complete":             seg(CH + "tts_response", CH + "body_complete"),
      "tts_body_complete -> decode_complete":         seg(CH + "body_complete", CH + "decoded"),
      "decode_complete -> chunk0_scheduled":          seg(CH + "decoded", CH + "scheduled"),
      "chunk0_scheduled -> playback_started":         seg(CH + "scheduled", "first_audio"),
    };
    const server = {
      "req_recv -> stream handler start":   s.req_recv_to_stream_start ?? null,
      "req_recv -> first SSE delta":        s.req_recv_to_first_delta ?? null,
      "  of which pre-generation total":    s.pre_generation_total ?? null,
      "  of which query embedding":         s.query_embedding ?? null,
      "  of which final LLM TTFT":          s.final_llm_ttft ?? null,
      "  of which ctx pool queue wait":     s.ctx_pool_queue_wait ?? null,
      "  of which prompt-assembly pool wait": s.pa_pool_queue_wait ?? null,
      "  of which event-loop lag (worst)":  s.event_loop_lag_max_pregen ?? null,
    };
    // reconcile: client (api_response_headers -> first_sse_delta) should ≈
    // server (req_recv -> first SSE delta), within network slop.
    const clientHdrToDelta = intervals["api_response_headers -> first_sse_delta"];
    const svrRecvToDelta = s.req_recv_to_first_delta;
    const reconcile = (clientHdrToDelta != null && svrRecvToDelta != null)
      ? { client_headers_to_delta: clientHdrToDelta, server_recv_to_delta: svrRecvToDelta,
          delta: +(clientHdrToDelta - svrRecvToDelta).toFixed(0),
          ok: Math.abs(clientHdrToDelta - svrRecvToDelta) < 800 }
      : null;
    return { abs, intervals, server, reconcile,
             total_to_first_audio: at("first_audio") };
  }
  function vtFinish() {
    if (!voiceTiming || voiceTiming._audioLogged) return;
    voiceTiming._audioLogged = true;
    voiceTiming.breakdown = vtBreakdown();
    voiceTiming.generation_still_running_at_first_audio =
      (voiceTiming.marks.first_audio != null && voiceTiming.marks.chat_done == null);
    try { console.log("[VOICE TIMING] first-audio breakdown (ms):\n"
      + JSON.stringify(voiceTiming.breakdown, null, 2)
      + "\ngeneration still running at first audio: "
      + voiceTiming.generation_still_running_at_first_audio); } catch (_) {}
    try {
      navigator.sendBeacon && navigator.sendBeacon("/api/voice/owner",
        new Blob([JSON.stringify({ note: "eleven first-audio timing",
          breakdown: voiceTiming.breakdown, meta: voiceTiming.meta,
          gen_running_at_first_audio: voiceTiming.generation_still_running_at_first_audio })],
          { type: "application/json" }));
    } catch (_) {}
  }
  window.__voiceTiming = () => (voiceTiming
    ? { ...voiceTiming, breakdown: vtBreakdown() } : null);  // always fresh (server_ms may land after first_audio)
  window.__voiceTimingString = () => JSON.stringify(window.__voiceTiming(), null, 2);

  const elevenPlayer = window.createElevenPlayer({
    fetch: (...a) => fetch(...a),
    AudioContext: window.AudioContext || window.webkitAudioContext,
    createChunker: window.createSpeechChunker,
    registerAssistantSpeech: (t) => {
      try { window.ElianaVoiceText && window.ElianaVoiceText.registerAssistantSpeech(t); } catch (_) {}
    },
    endAssistantSpeech: () => {
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
    },
    setAudioLevel,
    onNote: (msg) => { const n = $("#voice-note"); if (n) n.textContent = msg; },
    onMark: vtMark,
    log: (m) => vlog("[eleven]", m),
  });

  // legacy name kept: fully stop ElevenLabs synthesis + playback (+ release the
  // AudioContext when we're no longer the ElevenLabs provider).
  function disposeEleven(why) {
    elevenPlayer.cancel(why);
    if (voiceProvider !== "elevenlabs") elevenPlayer.releaseCtx();
  }
  window.__disposeEleven = disposeEleven;
  window.__elevenState = () => ({ speaking: elevenPlayer.isSpeaking(), gen: elevenPlayer.replyGen(),
                                  playerGen: elevenPlayer.gen() });

  // resolve the SPEAKING -> listening/idle phase after any spoken rendition
  function settleAfterSpeak() {
    micSession.ttsEnded();                  // clears ttsSpeaking; resumes listening iff micWanted
    if (elevenPlayer.isSpeaking()) return;  // still playing a later chunk
    const next = micSession.micWanted ? "listening" : "idle";
    app.dataset.phase = next;
    $("#tb-status").textContent = next === "listening" ? "Listening" : "Ready";
    refreshVoicePill(); pushAvatar();
  }
  elevenPlayer.setOnDone(settleAfterSpeak);

  // Called by sendTurn() for a Hume-provider or Off voice turn (ElevenLabs is
  // handled progressively inside sendTurn via elevenPlayer). NEVER speechSynthesis.
  function speakReply(text) {
    const mode = voiceOutputMode();
    if (mode === "elevenlabs") { elevenPlayer.speakOneShot(text); return; }
    vlog("[voice] speakReply -> no local TTS; output owner =", mode);
    settleAfterSpeak();
  }
  window.__speakReply = speakReply;

  // ── ONE DevTools command for a full, secret-free voice snapshot ──
  // Real-hardware debugging: `window.__voiceDebug()` in the browser console.
  // No API keys / tokens / prompts — runtime state only.
  window.__voiceDebug = function () {
    const H = window.ElianaHumeVoice;
    const hd = (H && H.diagnostics && H.diagnostics()) || {};
    return {
      voice: {
        selectedProvider: voiceProvider,
        micWantedByUser,
        owner: voiceOwner(),                 // { provider, input, output, humeShouldRun, srShouldRun, elevenAllowed }
        inputState: inputState(),
        outputState: outputState(),
        assistantSpeaking: outputState() === "speaking",
        activeAssistantGeneration: elevenPlayer.replyGen(),
        activeOutputProvider: voiceOutputMode(),
        browserSttRunning: !!(micSession && micSession.recognizing),
        humeFellBack, humeDegraded, humeDegradedMsg,
        ttsWanted,
        engine: voiceEngine,
        phase: app.dataset.phase,
      },
      hume: {
        startupStage: hd.stage,
        state: hd.state, running: hd.running, starting: hd.starting,
        readyForInput: hd.readyForInput,        // running + chat_metadata + mic frames flowing
        getUserMedia: hd.getUserMediaOk,
        liveMicTracks: hd.liveTrackCount, micTrackStates: hd.micTrackStates,
        audioContext: hd.audioCtxState, audioContextSampleRate: hd.audioCtxSampleRate,
        workletAttached: hd.workletAttached,
        micFramesSent: hd.micFramesSent,        // 0 here + running => AudioContext suspended
        // does the outbound mic actually carry speech? (0 frames = AudioContext;
        // frames but micRmsMax ~0 / micLikelySilent = wrong device / OS-muted;
        // real levels but no user_message = Hume input-format / VAD)
        micRms: hd.micRms, micRmsMax: hd.micRmsMax, micPeak: hd.micPeak,
        nonZeroMicFrames: hd.nonZeroMicFrames, bytesSentToHume: hd.bytesSentToHume,
        micLikelySilent: hd.micLikelySilent,
        outboundAudioContract: hd.sessionSettings,
        tokenOk: hd.tokenOk,
        websocketReadyState: hd.wsReadyState,   // 0 CONNECTING · 1 OPEN · 2 CLOSING · 3 CLOSED
        wsOpenCount: hd.wsOpenCount,
        sessionSettingsSent: hd.sessionSettingsSent,
        userMessages: hd.userMessages,
        assistantMessages: hd.assistantMessages,
        audioOutputChunks: hd.audioChunks,
        playbackStarts: hd.playbackStarts,
        degradedFired: hd.degradedFired,
        lastError: hd.lastError,
        // wall-clock (ms since start()) for every boundary — the exact timeline
        stageTimes: hd.stageTimes,
        boundaries_ms: {
          ws_open: hd.wsOpenMs, chat_metadata: hd.chatMetadataMs,
          first_mic_frame: hd.firstMicFrameMs, first_user_message: hd.firstUserMessageMs,
          first_audio_output: hd.firstAudioOutputMs,
        },
      },
      elevenlabs: elevenPlayer.debug(),
    };
  };
  window.__voiceDebugString = () => JSON.stringify(window.__voiceDebug(), null, 2);

  // DEV-ONLY: browser speechSynthesis. NOT wired into any production path
  // (see CHECKPOINT 2B — no silent browser-TTS fallback). Kept for local
  // debugging via window.__devBrowserSpeak("...").
  window.__devBrowserSpeak = function (text) {
    if (!("speechSynthesis" in window)) return;
    try { speechSynthesis.cancel(); } catch (_) {}
    speechSynthesis.speak(new SpeechSynthesisUtterance((text || "").trim()));
  };

  reflectVoiceUI();

  // ─────────────────────────── inspector (INLINE, right column) ───────────────────────────
  let inspData = null, inspTab = "STATE";

  async function openInspector(turnId, tab) {
    selectedTurn = turnId;
    inspecting = true;
    delete app.dataset.view;
    app.dataset.inspect = "1";
    $$(".msg.selected").forEach(n => n.classList.remove("selected"));
    const node = $(`#transcript .msg[data-id="${turnId}"]`);
    if (node) node.classList.add("selected");
    setSideNav(tab || "STATE");
    $("#insp-body").innerHTML = `<div class="insp-empty">loading capture…</div>`;
    $("#insp-sub").textContent = "loading…";
    try { inspData = await (await fetch(`/api/turn/${encodeURIComponent(turnId)}/inspect`)).json(); }
    catch { inspData = { error: "failed to load" }; }
    $("#insp-sub").textContent = inspData.error ? inspData.error
      : `${inspData.route || "?"} · ${inspData.source || "?"} · ${esc((inspData.user_text || "").slice(0, 54))}`;
    setInspTab(tab || inspTab);
  }
  function returnToLive() {
    inspecting = false;
    delete app.dataset.inspect;
    delete app.dataset.view;
    selectedTurn = null;
    $$(".msg.selected").forEach(n => n.classList.remove("selected"));
    setSideNav("live");
    if (LIVE_STATE) renderPanels(LIVE_STATE);
  }
  $("#return-live").addEventListener("click", returnToLive);
  $$(".insp-tab").forEach(b => b.addEventListener("click", () => setInspTab(b.dataset.tab)));
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && inspecting) returnToLive(); });

  function setInspTab(tab) {
    inspTab = tab;
    $$(".insp-tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tab));
    const body = $("#insp-body");
    if (!inspData || inspData.error) {
      body.innerHTML = `<div class="insp-empty">${esc((inspData && inspData.error) || "no data")}</div>`; return;
    }
    const t = (inspData.tabs || {})[tab] || {};
    body.innerHTML = (INSP[tab] || ((x) => code(x)))(t);
  }
  function kv(o) {
    return `<div class="insp-kv">` + Object.entries(o).map(([k, v]) =>
      `<span class="ik">${esc(k)}</span><span class="iv">${typeof v === "object" ? "" : esc(v)}</span>`).join("") + `</div>`;
  }
  function dims(d) {
    if (!d) return `<div class="insp-note">not captured</div>`;
    return `<div class="aff-grid">` + Object.entries(d).map(([k, v]) =>
      `<div class="aff-row"><span>${DIM_LABEL[k] || k}</span><span class="v">${fmt(v)}</span></div>`).join("") + `</div>`;
  }
  const emoLine = (e) => !e ? "none" : (Object.entries(e).map(([k, v]) => `${k} ${fmt(v)}`).join(" · ") || "none");
  const code = (o) => `<pre class="code">${esc(typeof o === "string" ? o : JSON.stringify(o, null, 2))}</pre>`;
  const sec = (h, inner) => `<div class="insp-section"><h4>${esc(h)}</h4>${inner}</div>`;

  const INSP = {
    STATE(t) {
      const ea = t.eliana_affect_at_generation || {}, ua = t.user_affect_at_generation || {};
      return `${sec("Mode", `<span class="pill">${esc(t.mode || "?")}</span>`)}
        ${sec("USER 17D · at generation time", dims(ua.dimensions) + `<div class="insp-note">emotions: ${esc(emoLine(ua.emotions))}</div>`)}
        ${sec("ELIANA 17D · at generation time", dims(ea.dimensions) + `<div class="insp-note">emotions: ${esc(emoLine(ea.emotions))}</div>`)}
        ${sec("Sensitivities · at generation time", t.sensitivities_at_generation ? kv(t.sensitivities_at_generation) : `<div class="insp-note">not captured</div>`)}
        ${sec("Relationship dims · at generation time", t.relationship_at_generation ? kv(t.relationship_at_generation) : `<div class="insp-note">not captured</div>`)}
        <div class="insp-note">${esc(t.note || "")}</div>`;
    },
    CONTEXT(t) {
      return sec("Canonical history handed to generation", code(t.canonical_history_used || []))
        + sec("Retrieved memories", code(t.retrieved_memories || []))
        + sec("User model", code(t.user_model || []))
        + sec("Relationship memory", code(t.relationship_memory || []))
        + sec("Eliana self-model", code(t.self_model || []))
        + sec("Pending threads", code(t.pending_threads || []))
        + sec("Narrative", code(t.narrative || "(none)"))
        + sec("Previous evaluator feedback", code(t.previous_evaluator_feedback || "(none)"))
        + sec("Prosody (voice turns)", code(t.prosody || "(none)"));
    },
    PROMPT(t) {
      if (t.note) return `<div class="insp-empty">${esc(t.note)}</div>`;
      return sec("", kv({ provider: t.provider, model: t.model, sdk_method: t.sdk_method, kind: t.kind }))
        + sec("System prompt (exact, as sent)", code(t.system_prompt || "(none)"))
        + sec("Messages (exact provider payload)", code(t.messages || []))
        + sec("Parameters", code(t.parameters || {}))
        + sec("Raw request JSON (secret-scrubbed)", code(t.raw_request_json || {}))
        + sec("Raw return", code(t.raw_return || "(none)"));
    },
    EVALUATOR(t) {
      if (t.status === "not_run_or_pending") return `<div class="insp-empty">${esc(t.note)}</div>`;
      const ac = t.affect_commit; let badge = "";
      if (ac && ac.committed && ac.committed.applied === false) badge = `<span class="pill stale">rejected: ${esc((ac.committed.reason) || "stale")}</span>`;
      else if (ac && ac.committed && ac.committed.applied) badge = `<span class="pill ok">committed</span>`;
      return sec("", kv({ status: t.status, provider: t.provider, model: t.model, completed_at: t.completed_at }))
        + sec("Exact evaluator request", code(t.exact_request || {}))
        + sec("Raw evaluator return", code(t.raw_return || t.raw_return_text || "(none)"))
        + sec("Parsed result", code(t.parsed_result || {}))
        + sec("Proposed affect / sensitivity updates", code(t.proposed_affect_update || {}))
        + sec("Affect commit — stale-write check " + badge, code(t.affect_commit || "(none)"))
        + sec("next_turn_feedback", code(t.next_turn_feedback || "(none)")
            + `<div class="insp-note">committed as _last_evaluation: ${String(t.evaluation_committed_as_last)}</div>`);
    },
    RUNTIME: (t) => code(t),
  };

  // ── side nav ──
  function setSideNav(which) {
    $$(".sn-btn").forEach(b => b.classList.toggle("active",
      (which === "live" && b.dataset.nav === "live") || b.dataset.nav === which));
  }
  $$(".sn-btn").forEach(b => b.addEventListener("click", () => {
    const nav = b.dataset.nav;
    if (nav === "live") { returnToLive(); return; }
    if (nav === "profile") { openProfile(); return; }
    const last = [...$$("#transcript .msg.assistant.inspectable")].pop();
    if (last) openInspector(last.dataset.id, nav);
    else { setSideNav(nav); delete app.dataset.view; app.dataset.inspect = "1"; inspecting = true;
      $("#insp-body").innerHTML = `<div class="insp-empty">no inspectable Eliana turn yet — say something first.</div>`;
      $("#insp-sub").textContent = "—"; }
  }));

  // ── Personality Profile — read-only view over the live memory stores ──
  const PROF_GROUPS = [
    ["user", "User", "What Eliana currently believes about you — traits, preferences, communication tendencies."],
    ["relationship", "Relationship", "Norms, running jokes, unresolved disagreements, trust, shared events."],
    ["eliana_self", "Eliana · self", "Eliana's own judgments, preferences, boundaries, commitments, changes of mind."],
    ["relevant_memories", "Relevant memories", "The most established / important atomic memories feeding the profile."],
  ];
  function profRow(e) {
    const meta = [];
    if (e.strength) meta.push(`<span class="prof-strength ${esc(e.strength)}">${esc(e.strength)}</span>`);
    if (e.stability && e.stability !== e.strength) meta.push(esc(e.stability));
    if (e.kind) meta.push(esc(e.kind));
    if (e.confidence != null) meta.push(`conf ${fmt(e.confidence)}`);
    if (e.observation_count) meta.push(`×${e.observation_count} obs`);
    if (e.contradiction_count) meta.push(`${e.contradiction_count} contra`);
    if (e.source_turn_count) meta.push(`${e.source_turn_count} src`);
    if (e.importance != null && e.observation_count == null) meta.push(`imp ${fmt(e.importance)}`);
    return `<div class="prof-row"><div class="prof-text">${esc(e.text || "")}</div>
      <div class="prof-meta">${meta.join(" · ")}</div></div>`;
  }
  async function openProfile() {
    inspecting = true; app.dataset.view = "profile"; delete app.dataset.inspect;
    setSideNav("profile");
    $("#prof-body").innerHTML = `<div class="insp-empty">loading profile…</div>`;
    let p; try { p = await (await fetch("/api/personality-profile")).json(); }
    catch { p = { error: "failed to load" }; }
    if (!p || p.error) { $("#prof-body").innerHTML = `<div class="insp-empty">${esc((p && p.error) || "no data")}</div>`; return; }
    const c = p.counts || {};
    $("#prof-sub").textContent =
      `read-only · ${c.user_model || 0} user · ${c.relationship || 0} rel · ${c.self_model || 0} self · ${c.memories || 0} mem`;
    let html = `<div class="insp-note">${esc(p.note || "")}</div>`;
    for (const [key, title, blurb] of PROF_GROUPS) {
      const rows = p[key] || [];
      html += `<div class="insp-section"><h4>${esc(title)} <span class="prof-count">${rows.length}</span></h4>
        <div class="insp-note">${esc(blurb)}</div>`;
      html += rows.length ? rows.map(profRow).join("")
        : `<div class="prof-empty">nothing active in this group yet</div>`;
      html += `</div>`;
    }
    if ((p.open_threads || []).length) {
      html += `<div class="insp-section"><h4>Open threads <span class="prof-count">${p.open_threads.length}</span></h4>`
        + p.open_threads.map(t => `<div class="prof-row"><div class="prof-text">${esc(t.topic)}</div>
          <div class="prof-meta">${esc(t.status)} · imp ${fmt(t.importance)}${t.source_turn_count ? " · " + t.source_turn_count + " src" : ""}</div></div>`).join("")
        + `</div>`;
    }
    if ((p.narrative || "").trim())
      html += `<div class="insp-section"><h4>Narrative</h4><div class="prof-narr">${esc(p.narrative)}</div></div>`;
    $("#prof-body").innerHTML = html;
  }
  $("#prof-return-live").addEventListener("click", returnToLive);

  // settings popover (reduce motion + renderer readout)
  const settingsToggle = $("#settings-toggle"), settingsPop = $("#settings-pop");
  settingsToggle.addEventListener("click", (e) => {
    e.stopPropagation(); settingsPop.hidden = !settingsPop.hidden; sessionPop.hidden = true;
  });
  document.addEventListener("click", (e) => {
    if (!settingsPop.hidden && !settingsPop.contains(e.target) && e.target !== settingsToggle) settingsPop.hidden = true;
  });

  // ─────────────── Session / Data menu ───────────────
  const sessionToggle = $("#session-toggle"), sessionPop = $("#session-pop");
  const spNote = $("#sp-note"), spBtns = $$(".sp-btn");
  sessionToggle.addEventListener("click", (e) => {
    e.stopPropagation();
    sessionPop.hidden = !sessionPop.hidden; settingsPop.hidden = true;
    if (!sessionPop.hidden) refreshSessionLine();
  });
  document.addEventListener("click", (e) => {
    if (!sessionPop.hidden && !sessionPop.contains(e.target) && e.target !== sessionToggle) sessionPop.hidden = true;
  });
  function refreshSessionLine() {
    const s = (LIVE_STATE && LIVE_STATE.session) || {};
    const c = s.store_counts || {};
    $("#sp-session-line").textContent =
      `session ${(s.id || "?").slice(0, 12)} · ${s.canonical_turns || 0} turns` +
      (c.memories != null ? ` · ${c.memories} memories` : "");
  }
  function setSpNote(text, cls) { spNote.textContent = text || ""; spNote.className = "sp-note" + (cls ? " " + cls : ""); }
  function clearLocalTranscript() {
    const box = $("#transcript");
    box.querySelectorAll(".msg").forEach(n => n.remove());
    rendered.clear();
    clearVoiceHint && clearVoiceHint();
    if (micSession && micSession.micWanted) micSession.disableMic();
  }
  async function sessionAction(act) {
    let url, body = null, confirmMsg = null;
    if (act === "new") { url = "/api/session/new"; }
    else if (act === "clear") {
      url = "/api/session/clear";
      confirmMsg = "Wipe the current session?\n\nThis discards the current conversation " +
                   "without learning from it — no consolidation runs and no session capsule " +
                   "is written. Long-term memory and archived sessions are untouched.";
    } else if (act === "clear-memories") {
      url = "/api/data/clear-memories"; body = { confirm: "CLEAR MEMORIES" };
      confirmMsg = "Delete ALL of Eliana's long-term memory, user model, self model, " +
                   "relationship model, narrative and pending threads?\n\nThe current " +
                   "conversation and canonical history are kept. This cannot be undone.";
    } else if (act === "clear-all") {
      url = "/api/data/clear-all"; body = { confirm: "DELETE EVERYTHING" };
      confirmMsg = "Permanently delete EVERYTHING Eliana stores — canonical history, " +
                   "all memory, user & self model, relationship, narrative, pending " +
                   "threads, session capsules, affect state.\n\nThis is irreversible.";
    } else return;

    if (confirmMsg && !window.confirm(confirmMsg)) return;
    if (act === "clear-all") {
      const typed = window.prompt('Second confirmation. Type  I AM SURE  to permanently delete all stored Eliana data:');
      if ((typed || "").trim().toUpperCase() !== "I AM SURE") { setSpNote("cancelled", "err"); return; }
      body.confirm2 = "I AM SURE";
    }

    spBtns.forEach(b => b.disabled = true);
    setSpNote(act === "new" ? "consolidating & starting a new session…" : "working…", "busy");
    try {
      const r = await fetch(url, {
        method: "POST", headers: { "content-type": "application/json" },
        body: body ? JSON.stringify(body) : "{}",
      });
      const j = await r.json();
      if (!r.ok || j.error) { setSpNote(j.error || ("failed (" + r.status + ")"), "err"); return; }
      clearLocalTranscript();
      LIVE_STATE = null;
      if (act === "new") {
        const c = j.consolidation || {};
        setSpNote(`new session · consolidation: ${c.op_count || 0} change(s)` +
          (c.capsule_ok ? " + capsule" : "") + (c.error || c.call_error ? " (consolidation had an error — memory untouched)" : ""), "ok");
      } else if (act === "clear") {
        setSpNote(`cleared ${j.turns_discarded || 0} turn(s) · memory untouched`, "ok");
      } else if (act === "clear-memories") {
        setSpNote(`removed ${(j.removed || []).length} store file(s)`, "ok");
      } else {
        setSpNote(`all stored data cleared · fresh session ${(j.new_session || "").slice(0, 12)}`, "ok");
      }
      try { const s = await (await fetch("/api/state")).json(); if (!s.error) { LIVE_STATE = s; applyState(s); } } catch {}
      refreshSessionLine();
    } catch (e) {
      setSpNote("request failed — " + (e && e.message || e), "err");
    } finally {
      spBtns.forEach(b => b.disabled = false);
    }
  }
  spBtns.forEach(b => b.addEventListener("click", () => sessionAction(b.dataset.act)));

  // voice backend indicator + engine selection — honest about which engine is live
  initVoiceEngine();
  // stop any live Hume EVI session cleanly if the tab goes away
  window.addEventListener("beforeunload", () => {
    if (humeOK && (window.ElianaHumeVoice.isRunning()
        || window.ElianaHumeVoice.state === "connecting")) {
      try { window.ElianaHumeVoice.stop(); } catch {}
    }
  });

  // reduced motion
  const rm = $("#reduced-motion-toggle");
  const prefersRM = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  rm.checked = prefersRM;
  const setReducedMotion = (b) => { if (viewport) viewport.setReducedMotion(b); else pendingReducedMotion = b; };
  let pendingReducedMotion = prefersRM;
  setReducedMotion(prefersRM);
  rm.addEventListener("change", () => setReducedMotion(rm.checked));

  // top-bar mini waveform
  (function waveLoop() {
    const c = $("#tb-wave"), g = c.getContext("2d");
    const W = c.width, H = c.height; let t = 0;
    (function frame() {
      t += 0.08; g.clearRect(0, 0, W, H);
      const ph = app.dataset.phase;
      const amp = ph === "speaking" ? 0.9 : ph === "listening" ? 0.5 : ph === "thinking" ? 0.25 : 0.08;
      g.strokeStyle = "rgba(201,162,75,0.7)"; g.lineWidth = 1.4; g.beginPath();
      for (let x = 0; x < W; x++) {
        const y = H / 2 + Math.sin(x * 0.16 + t) * (H * 0.34) * amp
          * (0.5 + 0.5 * Math.sin(x * 0.03 + t * 0.7));
        x ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.stroke();
      requestAnimationFrame(frame);
    })();
  })();

  // voice-evidence panel waveform
  (function veLoop() {
    const c = $("#voice-wave"); if (!c) return;
    const g = c.getContext("2d"); let t = 0;
    (function frame() {
      const rect = c.getBoundingClientRect();
      if (rect.width && c.width !== Math.floor(rect.width)) c.width = Math.floor(rect.width);
      const W = c.width, H = c.height; t += 0.12; g.clearRect(0, 0, W, H);
      const active = !$("#panel-voice").hidden;
      g.fillStyle = "rgba(201,162,75,0.5)";
      for (let x = 2; x < W; x += 4) {
        const h = active ? (2 + Math.abs(Math.sin(x * 0.3 + t)) * (H - 6)) : 2;
        g.fillRect(x, (H - h) / 2, 2, h);
      }
      requestAnimationFrame(frame);
    })();
  })();

  // cutscene -> Eden handoff: cutscene.js navigates to /?enter=eden. Enter
  // Eden mode, then strip the param so a reload doesn't re-trigger it.
  (function edenHandoff() {
    try {
      const q = new URLSearchParams(location.search);
      if (q.get("enter") === "eden") {
        edenEnter();
        history.replaceState({}, "", location.pathname);
      }
    } catch { /* ignore */ }
  })();

  // initial load
  fetch("/api/state").then(r => r.json()).then(s => {
    if (!s.error) { LIVE_STATE = s; applyState(s); }
  }).catch(() => {});
})();
