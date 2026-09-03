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
  const setAudioLevel = (x) => { if (viewport) viewport.setAudioLevel(x); };
  (async function bootAvatar() {
    let manifest = null;
    try { manifest = await fetch(window.ElianaAvatarManifestURL || "/ui/avatar/manifest.json").then(r => r.json()); }
    catch { /* AvatarViewport falls back to its built-in default manifest */ }
    viewport = new window.ElianaAvatar.AvatarViewport($("#avatar-stage"), { manifest });
    await viewport._ready;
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
      TASK_FAST: "Task", GREETING: "Conversation" }[r] || cap(String(r || "conversation")));
  }
  function setTextFlash(el, text) {
    if (el.textContent === text) return;
    el.textContent = text;
    el.classList.remove("mode-flash"); void el.offsetWidth; el.classList.add("mode-flash");
  }

  function applyState(s) {
    if (!s || s.error) return;
    const it = s.interaction || {};
    setTextFlash($("#tb-mode"), routeName((s.cognition && s.cognition.mode) || "CONVERSATIONAL"));
    if (!micSpeaking()) {
      app.dataset.phase = it.phase || "idle";
      $("#phase-label").textContent = it.phase || "idle";
      setTextFlash($("#tb-status"), ({ idle: "Ready", listening: "Listening", routing: "Routing",
        thinking: "Thinking", generating: "Responding", speaking: "Speaking" }[it.phase] || cap(it.phase || "ready")));
    }
    const rt = s.runtime || {};
    if (rt.conversational_model) {
      const cm = rt.conversational_model;
      $("#model-pill-text").textContent = `${(cm.provider || "").toUpperCase()} · ${cm.model || ""}`;
      // full text as a tooltip so a narrow, ellipsis-truncated pill stays legible
      $("#model-pill").title = `Conversational model — ${cm.provider || "?"} / ${cm.model || "?"}`
        + (cm.alias ? ` (${cm.alias})` : "");
      $("#badge-name").textContent = cm.alias || "eliana";
    }
    // The browser client OWNS its own mic + spoken-replies intent for this
    // session. WS state (another client, or a stale server _LIVE) is ADVISORY
    // and must NEVER flip them — an explicit user mic-off has to stay off
    // (bug #3). No `micWanted = it.voice_mic_on` here, deliberately.
    reflectVoiceUI();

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
      // the canonical turn has arrived — retire ALL optimistic bubbles of this
      // role (the text path's sendTurn pair; never more than one in practice)
      box.querySelectorAll(`.msg.${m.role}[data-optimistic="1"]`).forEach(n => n.remove());
      // a canonical USER turn means the spoken utterance is now on screen —
      // drop the Hume "You: …" hint line.
      if (m.role === "user" && voicePending) clearVoiceHint();
      box.appendChild(msgNode(m));
    }
    stickBottom(box);
  }
  function msgNode(m) {
    const div = document.createElement("div");
    div.className = `msg ${m.role}` + (m.inspectable ? " inspectable" : "")
      + (m.status === "streaming" ? " streaming" : "");
    div.dataset.id = m.id;
    const src = m.source ? `<span class="src">${esc(m.source)}</span>` : "";
    const mode = (m.mode && m.mode !== "CONVERSATIONAL" && m.mode !== "GREETING")
      ? `<span class="mode ${esc(m.mode)}">${esc(m.mode)}</span>` : "";
    const intr = m.interrupted ? `<span class="interrupted-tag">interrupted</span>` : "";
    const body = document.createElement("div");
    body.className = "msg-body";
    body.dataset.streaming = m.status === "streaming" ? "1" : "0";
    body.appendChild(document.createTextNode(m.text || ""));
    const ts = document.createElement("span"); ts.className = "ts"; ts.textContent = clock(m.ts);
    body.appendChild(ts);
    div.innerHTML = `<div class="msg-meta">${m.role === "user" ? "You" : "Eliana"} ${src} ${mode} ${intr}</div>`;
    div.appendChild(body);
    if (m.inspectable) div.onclick = () => openInspector(m.id);
    return div;
  }
  function stickBottom(box) {
    if (box.scrollHeight - box.scrollTop - box.clientHeight < 200) box.scrollTop = box.scrollHeight;
  }

  // ─────────────────────────── chat (SSE) ───────────────────────────
  let sending = false;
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
    if (sending || !text) return;
    sending = true; $("#send-btn").style.opacity = ".4";
    const box = $("#transcript");

    const uNode = msgNode({ id: "opt-u", role: "user", text, source, status: "final", ts: null });
    uNode.dataset.optimistic = "1"; uNode.removeAttribute("data-id");
    box.appendChild(uNode);
    const sNode = msgNode({ id: "opt-a", role: "assistant", text: "", status: "streaming", ts: null });
    sNode.dataset.optimistic = "1"; sNode.removeAttribute("data-id");
    box.appendChild(sNode);
    const bodyTextNode = sNode.querySelector(".msg-body").childNodes[0];
    stickBottom(box);

    let acc = "";
    try {
      const resp = await fetch("/api/chat", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ text, source }),
      });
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
          if (obj.delta) { acc += obj.delta; bodyTextNode.nodeValue = acc; stickBottom(box); }
        }
      }
    } catch {
      bodyTextNode.nodeValue = acc || "[connection lost — Eliana kept the turn; it will appear on refresh]";
    } finally {
      sending = false; $("#send-btn").style.opacity = "";
      sNode.classList.remove("streaming");
      sNode.querySelector(".msg-body").dataset.streaming = "0";
      // safety net: if the canonical turn never arrives via WS, drop the
      // optimistic pair after a grace period so nothing lingers.
      setTimeout(() => {
        $$("#transcript .msg[data-optimistic='1']").forEach(n => {
          if (n === uNode || n === sNode) n.remove();
        });
      }, 8000);
    }

    // A voice turn that reached /api/chat means the browser-STT path is the input
    // (Hume drives its own turns and never comes through here). speakReply() picks
    // the OUTPUT owner and no-ops if Hume owns it — so it can never double-speak.
    if (source === "voice") speakReply(acc);
    return acc;
  }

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
  // Two engines, one conversation. Both send audio/transcript into the SAME
  // executor.process_user_turn production path on the ONE shared Session +
  // ElianaState; only the modality tag ("voice") differs.
  //   • "hume_evi_browser"  — real Hume EVI (STT / VAD / prosody / wardrobe
  //     voice). Mic → Hume → the CLM mounted in THIS process (/hume) → Terra →
  //     Hume voice → browser playback. Driven by ui/hume-voice.js.
  //   • "browser_webspeech" — fallback: SpeechRecognition + speechSynthesis,
  //     one mic activation = one finalized utterance = one canonical turn,
  //     routed through /api/chat {source:"voice"}.
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const micBtn = $("#mic-btn"), micToggle = $("#mic-toggle"), ttsToggle = $("#tts-toggle");
  const partial = $("#partial-transcript");

  // spoken-replies (TTS) is INDEPENDENT of the mic — Eliana speaks whenever
  // this is on, whether or not the mic is armed (bug #3). Client-owned; the
  // server never flips it.
  let ttsWanted = true;

  let voiceEngine = "browser_webspeech";   // resolved by initVoiceEngine()
  let humeFellBack = false;                 // a live Hume session dropped -> browser fallback is now speaking

  // MicSession — the ONE place browser-speech mic state lives (three separate
  // concepts: micWanted / recognizing / ttsSpeaking) + deterministic silence-
  // grace endpointing. Defined in ui/mic-session.js so it is unit-testable in
  // Node (test_voicefix.js). This file wires it to the DOM + SpeechRecognition.
  const createMicSession = window.createMicSession;
  const humeOK = !!(window.ElianaHumeVoice && window.ElianaHumeVoice.supported);

  async function initVoiceEngine() {
    let b = null;
    try { b = await fetch("/api/voice/backend").then(r => r.json()); } catch {}
    const humeAvail = !!(b && b.hume && b.hume.available);
    voiceEngine = (humeOK && humeAvail) ? "hume_evi_browser" : "browser_webspeech";
    if (voiceEngine === "browser_webspeech" && !SR) {
      micBtn.disabled = true; micToggle.disabled = true;
      micBtn.title = micToggle.title = "No voice engine available in this browser";
      $("#voice-note").textContent = humeAvail
        ? "Hume voice needs a Chromium browser with Web Audio + microphone permission."
        : "Voice input needs Chrome/Edge. Text works everywhere.";
    } else if (voiceEngine === "hume_evi_browser") {
      $("#voice-note").textContent =
        "Voice: real Hume EVI (STT, prosody, wardrobe voice). Tap the mic to start a session.";
    } else {
      $("#voice-note").textContent = humeAvail
        ? "Voice: browser speech (Hume EVI available but not started — tap mic)."
        : "Voice: browser speech engine (fallback — Hume not configured).";
    }
    refreshVoicePill();
  }

  function refreshVoicePill() {
    const txt = $("#voice-pill-text"), pill = $("#voice-pill");
    if (!txt) return;
    // short label (the pill is self-evidently the voice engine; the full story
    // is in the tooltip). Keeps the top-bar control cluster narrow enough to
    // never crowd the session / settings icons out.
    const running = humeOK && window.ElianaHumeVoice.isRunning();
    if (running) {
      humeFellBack = false;
      txt.textContent = "Hume EVI"; pill.classList.add("hume-live"); pill.classList.remove("hume-cfg");
    } else if (humeFellBack) {
      txt.textContent = "browser · Hume ↓"; pill.classList.add("hume-cfg"); pill.classList.remove("hume-live");
    } else if (voiceEngine === "hume_evi_browser") {
      txt.textContent = "Hume · idle"; pill.classList.add("hume-cfg"); pill.classList.remove("hume-live");
    } else {
      txt.textContent = "browser"; pill.classList.remove("hume-live", "hume-cfg");
    }
    pill.title = running
      ? "Live Hume EVI session — real STT / VAD / prosody / wardrobe voice; turns run through the in-process CLM on the shared Eliana session."
      : humeFellBack
        ? "Hume EVI dropped mid-session — voice output is browser speech now. Tap the mic to reconnect Hume."
      : voiceEngine === "hume_evi_browser"
        ? "Hume EVI is configured and wired. Tap the mic to open a voice session."
        : "Browser speech engine (fallback). The CLI Hume path (executor.py --voice) is separate.";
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
      vlog("onUser (finalized transcript into the CLM/hint path):", JSON.stringify(text));
      voicePending = true;
      setVoiceHint("You: " + text);
      if (voiceHintTimer) clearTimeout(voiceHintTimer);
      voiceHintTimer = setTimeout(clearVoiceHint, 12000);
    },
    // Eliana's reply is spoken by Hume (audio_output). Register the text for the
    // self-echo guard; no text bubble here — the canonical WS push renders it.
    onAssistant(text) { try { window.ElianaVoiceText && window.ElianaVoiceText.registerAssistantSpeech(text); } catch (_) {} },
    onLevel(rms) { setAudioLevel(rms); },
    // Hume dropped mid-session. Make the fallback VISIBLE — never let a broken
    // Hume connection hide behind browser speech while the UI still says Hume.
    onError(msg) {
      humeFellBack = true;
      $("#voice-note").textContent = "⚠ Hume EVI error — " + msg
        + (SR ? ". Voice output has fallen back to browser speech (tap the mic to retry Hume)."
              : ". No browser fallback in this browser.");
      voiceEngine = SR ? "browser_webspeech" : "hume_evi_browser";
      reflectVoiceUI(); refreshVoicePill(); clearVoiceHint();
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      postVoiceState({ engine: voiceEngine === "browser_webspeech" ? "browser_webspeech" : null, mic_on: false });
    },
    onClose(code, reason) {
      const unexpected = code && code !== 1000;
      if (unexpected) {
        humeFellBack = true;
        $("#voice-note").textContent = "⚠ Hume EVI disconnected (" + code
          + (reason ? " " + reason : "") + "). "
          + (SR ? "Voice output is now browser speech — tap the mic to reconnect Hume." : "");
        voiceEngine = SR ? "browser_webspeech" : "hume_evi_browser";
      }
      clearVoiceHint();
      reflectVoiceUI(); refreshVoicePill(); setAudioLevel(0);
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      app.dataset.phase = "idle"; $("#phase-label").textContent = "idle";
      setTextFlash($("#tb-status"), "Ready");
      postVoiceState({ engine: null, mic_on: false, phase: "idle" });
    },
    onMeta() {},
  };

  // ── ONE Hume EVI session per "voice on". Opening it establishes the session;
  // Hume then runs continuous VAD, so subsequent mic-button presses do NOT
  // reconnect (that replayed the greeting). Stopping is an explicit action on
  // the top-bar mic toggle, or leaving the page. ──
  let humeBusy = false;   // re-entrancy guard around start()/stop()
  async function startHume() {
    if (humeBusy || window.ElianaHumeVoice.isRunning()) return;
    humeBusy = true;
    // Hume owns BOTH mic and output for this session — make sure the browser
    // Web-Speech mic session is fully stood down so it can't also capture the
    // mic, submit to /api/chat, or run speechSynthesis alongside Hume.
    if (micSession && micSession.micWanted) micSession.disableMic();
    voiceEngine = "hume_evi_browser";
    reflectVoiceUI();
    $("#voice-note").textContent = "Connecting to Hume EVI…";
    try { await window.ElianaHumeVoice.start(HUME_HANDLERS); }
    finally { humeBusy = false; reflectVoiceUI(); refreshVoicePill(); }
  }
  function stopHume() {
    if (humeBusy) return;
    if (window.ElianaHumeVoice.isRunning() || window.ElianaHumeVoice.state === "connecting") {
      window.ElianaHumeVoice.stop();
    }
    reflectVoiceUI(); refreshVoicePill();
  }
  // the composer mic: START the session; while it's live, a press is a no-op
  // (Hume is already listening — just speak).
  function micButtonHume() {
    if (window.ElianaHumeVoice.isRunning() || window.ElianaHumeVoice.state === "connecting") {
      $("#voice-note").textContent = "Hume voice is live — it's always listening. Just speak.";
      return;
    }
    startHume();
  }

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
    const hume = voiceEngine === "hume_evi_browser";
    const micOn = hume
      ? !!(humeOK && (window.ElianaHumeVoice.isRunning() || window.ElianaHumeVoice.state === "connecting"))
      : !!(micSession && micSession.micWanted);
    micToggle.classList.toggle("on", micOn);
    ttsToggle.classList.toggle("on", ttsWanted);
    $("#bs-voice").textContent = micOn ? "On" : "Off";
    $("#bs-voice").className = micOn ? "bs-on" : "bs-off";
    $("#bs-tts").textContent = ttsWanted ? "On" : "Off";
    $("#bs-tts").className = ttsWanted ? "bs-on" : "bs-off";
    if (!hume) micBtn.classList.toggle("recording", !!(micSession && micSession.recognizing));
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
    r.onend   = () => { if (recog === r) recog = null; micSession.recognitionEnded(); };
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
    graceMs: 1000,                    // silence grace before a spoken turn submits — tune here
    startRecognition: _startRecognition,
    stopRecognition: _stopRecognition,
    submitTurn: (text) => { vlog("[mic] SUBMIT ->", JSON.stringify(text)); sendTurn(text, "voice"); },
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
      if (s.micStalled && voiceEngine === "browser_webspeech") {
        $("#voice-note").textContent = "⚠ Microphone unavailable (permission denied or no device). "
          + "Grant mic access and tap the mic again.";
      }
      reflectVoiceUI();
      postVoiceState({
        mic_on: s.micWanted,
        phase: s.ttsSpeaking ? "speaking"
             : (s.recognizing || s.micWanted) ? "listening" : "idle",
      });
    },
  });
  window.__micSession = micSession;   // debug handle

  // mic button. Hume mode: a plain toggle (Hume runs a continuous session with
  // its own VAD). Web Speech mode: press-and-hold to talk, or tap to toggle armed.
  let holdTimer = null, wasHold = false;
  micBtn.addEventListener("pointerdown", (e) => {
    if (voiceEngine === "hume_evi_browser") return;
    e.preventDefault(); wasHold = false;
    holdTimer = setTimeout(() => { wasHold = true; micSession.enableMic(); }, 180);
  });
  window.addEventListener("pointerup", () => {
    if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
    if (wasHold) { wasHold = false; micSession.endTurnNow(false); }  // release = send now + mic off
  });
  micBtn.addEventListener("click", () => {
    if (voiceEngine === "hume_evi_browser") { micButtonHume(); return; }
    if (wasHold) { wasHold = false; return; }
    micSession.toggleMic();          // tap = toggle armed; OFF discards a half-spoken buffer
  });
  micToggle.addEventListener("click", () => {
    if (voiceEngine === "hume_evi_browser") {
      // the top-bar mic icon is the explicit session on/off switch
      if (window.ElianaHumeVoice.isRunning() || window.ElianaHumeVoice.state === "connecting") stopHume();
      else startHume();
      return;
    }
    micSession.toggleMic();
  });
  ttsToggle.addEventListener("click", () => {
    ttsWanted = !ttsWanted; reflectVoiceUI(); postVoiceState({ tts_on: ttsWanted });
    if (!ttsWanted && "speechSynthesis" in window) speechSynthesis.cancel();
  });

  // TTS — frontend OWNS the SPEAKING -> listening/idle transition (only it knows
  // when the audio actually finished). Backend phase is advisory. Spoken replies
  // are INDEPENDENT of the mic: this runs whenever `ttsWanted`, and only the
  // FINAL `micSession.ttsEnded()` decides whether to resume listening — which it
  // does iff the user still wants the mic on (bug #3). Web-Speech voice turns
  // only.
  // ── voice OUTPUT ownership ─────────────────────────────────────────────────
  // Exactly ONE provider speaks a given assistant turn. If a healthy Hume EVI
  // session is live it owns output (it speaks via audio_output frames); the
  // browser speechSynthesis fallback then MUST stay silent for that turn.
  function voiceOutputMode() {
    if (voiceEngine === "hume_evi_browser" && humeOK && window.ElianaHumeVoice.isRunning())
      return "hume";
    return ttsWanted ? "browser_tts" : "off";
  }
  window.__voiceOutputMode = voiceOutputMode;   // debug

  function speakReply(text) {
    text = (text || "").trim();
    const mode = voiceOutputMode();
    if (mode !== "browser_tts") {
      // Hume owns this turn (or Spoken Replies is off). Do NOT run browser TTS —
      // that is the "another/fallback voice speaks instead" bug. Just settle the
      // phase so the UI doesn't stick on "Speaking".
      vlog("[voice] speakReply -> no browser TTS; output owner =", mode);
      micSession.ttsEnded();
      const next = micSession.micWanted ? "listening" : "idle";
      app.dataset.phase = mode === "hume" ? app.dataset.phase : next;
      if (mode !== "hume") { $("#tb-status").textContent = next === "listening" ? "Listening" : "Ready"; pushAvatar(); }
      return;
    }
    // browser TTS owns it — register what she is about to say for the self-echo
    // guard (mic re-hearing speechSynthesis output).
    try { window.ElianaVoiceText && window.ElianaVoiceText.registerAssistantSpeech(text); } catch (_) {}
    // mark TTS active up front so no recognition restart races the audio.
    micSession.ttsStarted();
    let resolved = false, raf = 0;
    const done = () => {
      if (resolved) return;
      resolved = true;
      cancelAnimationFrame(raf); setAudioLevel(0);
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      micSession.ttsEnded();      // clears ttsSpeaking; resumes listening IFF micWanted
      const next = micSession.micWanted ? "listening" : "idle";
      app.dataset.phase = next;
      $("#tb-status").textContent = next === "listening" ? "Listening" : "Ready";
      pushAvatar();
    };
    // ALWAYS resolve the SPEAKING phase after a bounded window, even if the
    // speech engine drops onstart/onend/onerror (or has no installed voices).
    const cap = Math.min(60000, 2000 + text.length * 60);
    setTimeout(done, cap);

    if (!ttsWanted || !("speechSynthesis" in window) || !text || !speechSynthesis.getVoices().length) {
      // no usable TTS — hold "speaking" briefly so the transition reads, then resolve
      app.dataset.phase = "speaking"; $("#tb-status").textContent = "Speaking";
      pushAvatar("speaking");
      setTimeout(done, Math.min(6000, 900 + text.length * 22));
      return;
    }
    try { speechSynthesis.cancel(); } catch {}
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 1.03; u.pitch = 1.0;
    let env = 0.2;
    const pump = () => {
      if (resolved) { setAudioLevel(0); return; }
      env = Math.max(0.14, env * 0.8 + (Math.random() - 0.5) * 0.08);
      setAudioLevel(env);
      raf = requestAnimationFrame(pump);
    };
    u.onstart = () => { app.dataset.phase = "speaking";
      $("#tb-status").textContent = "Speaking"; pushAvatar("speaking"); pump(); };
    u.onboundary = () => { env = 0.95; };
    u.onerror = done;
    u.onend = done;
    speechSynthesis.speak(u);
  }
  reflectVoiceUI();

  // ─────────────────────────── inspector (INLINE, right column) ───────────────────────────
  let inspData = null, inspTab = "STATE";

  async function openInspector(turnId, tab) {
    selectedTurn = turnId;
    inspecting = true;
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
    const last = [...$$("#transcript .msg.assistant.inspectable")].pop();
    if (last) openInspector(last.dataset.id, nav);
    else { setSideNav(nav); app.dataset.inspect = "1"; inspecting = true;
      $("#insp-body").innerHTML = `<div class="insp-empty">no inspectable Eliana turn yet — say something first.</div>`;
      $("#insp-sub").textContent = "—"; }
  }));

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

  // initial load
  fetch("/api/state").then(r => r.json()).then(s => {
    if (!s.error) { LIVE_STATE = s; applyState(s); }
  }).catch(() => {});
})();
