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
  let chatAbort = null;          // AbortController for the in-flight /api/chat
  // A barge-in (or an explicit stop) abandons the current turn's generation so
  // the next turn can start immediately. The abandoned SSE ends via AbortError;
  // its finally-block is generation-guarded so it can't touch the new turn.
  function cancelCurrentChat(why) {
    if (chatAbort) { try { chatAbort.abort(); } catch (_) {} chatAbort = null; }
    sending = false;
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
    if (sending) cancelCurrentChat("superseded by a new turn");  // barge-in / rapid send
    sending = true; $("#send-btn").style.opacity = ".4";
    const myAbort = new AbortController(); chatAbort = myAbort;
    const box = $("#transcript");

    const uNode = msgNode({ id: "opt-u", role: "user", text, source, status: "final", ts: null });
    uNode.dataset.optimistic = "1"; uNode.removeAttribute("data-id");
    box.appendChild(uNode);
    const sNode = msgNode({ id: "opt-a", role: "assistant", text: "", status: "streaming", ts: null });
    sNode.dataset.optimistic = "1"; sNode.removeAttribute("data-id");
    box.appendChild(sNode);
    const bodyTextNode = sNode.querySelector(".msg-body").childNodes[0];
    stickBottom(box);

    // Progressive spoken output: a voice turn whose OUTPUT owner is ElevenLabs
    // streams the reply text to elevenPlayer as it arrives, so Mia starts
    // speaking the first sentence while Terra is still generating the rest —
    // ONE semantic assistant turn, many transport TTS chunks.
    const streamToEleven = source === "voice" && voiceOutputMode() === "elevenlabs";
    const turnGen = streamToEleven ? ++replyGen : replyGen;
    if (streamToEleven) {
      elevenPlayer.startTurn(turnGen);
      micSession.ttsStarted();          // clean "her turn" handoff for the mic
      refreshVoicePill();
      app.dataset.phase = "speaking"; $("#tb-status").textContent = "Speaking"; pushAvatar("speaking");
    }

    let acc = "";
    try {
      const resp = await fetch("/api/chat", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ text, source }), signal: myAbort.signal,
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
          if (obj.delta) {
            acc += obj.delta; bodyTextNode.nodeValue = acc; stickBottom(box);
            if (streamToEleven) elevenPlayer.pushText(turnGen, obj.delta);
          }
        }
      }
    } catch (e) {
      if (!(e && e.name === "AbortError"))
        bodyTextNode.nodeValue = acc || "[connection lost — Eliana kept the turn; it will appear on refresh]";
    } finally {
      if (chatAbort === myAbort) { chatAbort = null; sending = false; $("#send-btn").style.opacity = ""; }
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
    else if (streamToEleven) elevenPlayer.endTurn(turnGen);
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
  function loadProvider() {
    try {
      const v = localStorage.getItem("eliana_voice_provider");
      if (PROVIDERS.includes(v)) return v;
    } catch (_) {}
    return "off";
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
    // a provider the user chose earlier but that is no longer configured -> Off
    if (voiceProvider === "hume" && !(humeOK && humeAvailable)) voiceProvider = "off";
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

    // 1. dispose the OUTGOING output; stop the OLD input engine only if the
    //    input engine actually changes (off<->elevenlabs share browser SR, so
    //    a running recognition just keeps going). `micWantedByUser` is untouched.
    if (prev === "elevenlabs") disposeEleven("provider switch");
    if (prev === "hume") {
      humeFellBack = false; humeDegraded = false;
      try { window.ElianaHumeVoice && window.ElianaHumeVoice.stop(); } catch (_) {}
    } else if (engineChanged && micSession) {
      micSession.disableMic();
    }

    // 2. adopt the new provider. Deliberately does NOT reset the per-session
    //    greeting guard — a provider switch must never generate an extra
    //    greeting (only a real New Session does, via session-id change).
    voiceProvider = next;
    try { localStorage.setItem("eliana_voice_provider", next); } catch (_) {}
    applyProviderState({ userInitiated });
    renderProviderSelector();

    // 3. carry the listening intent to the NEW input engine (starts Hume, or
    //    (re)starts browser SR, iff micWantedByUser). off<->elevenlabs with the
    //    mic already running is a no-op here.
    voiceIntent.onProviderChange({ engineChanged });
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

  // ── input state (distinct from output provider / assistantSpeaking) ──────
  //   off | starting | listening | error
  function inputState() {
    if (!micWantedByUser) return "off";
    if (voiceProvider === "hume") {
      const st = window.ElianaHumeVoice && window.ElianaHumeVoice.state;
      if (window.ElianaHumeVoice && window.ElianaHumeVoice.isRunning()) return "listening";
      if (st === "connecting") return "starting";
      if (st === "error" || humeFellBack || humeDegraded) return "error";
      return "starting";
    }
    if (!SR) return "error";
    const snap = micSession && micSession.snapshot ? micSession.snapshot() : {};
    if (snap.micStalled) return "error";
    if (snap.recognizing || snap.buffering) return "listening";
    return "starting";
  }
  window.__inputState = inputState;

  // The pill ALWAYS shows the real active provider + real input state.
  //   mic engaged: "HUME · LISTENING", "ELEVENLABS · LISTENING", "HUME · STARTING", "HUME · ERROR"
  //   mic off:     the output-provider label ("ElevenLabs", "Hume · idle", "voice off")
  function refreshVoicePill() {
    const txt = $("#voice-pill-text"), pill = $("#voice-pill");
    if (!txt) return;
    pill.classList.remove("hume-live", "hume-cfg", "eleven-live", "prov-off", "prov-degraded");
    const provName = { hume: "Hume", elevenlabs: "ElevenLabs", off: "Off" }[voiceProvider];
    const ist = inputState();
    let label, title, cls = "";

    if (micWantedByUser && voiceProvider !== "off") {
      const stName = { starting: "starting", listening: "listening", error: "error", off: "off" }[ist];
      label = provName + " · " + stName;
      cls = ist === "listening"
        ? (voiceProvider === "hume" ? "hume-live" : "eleven-live")
        : ist === "error" ? "prov-degraded" : "hume-cfg";
      title = ist === "error"
        ? (humeDegradedMsg || "Voice input error — see the note below the composer.")
        : ist === "starting" ? "Starting the microphone / session…"
        : (voiceProvider === "hume"
            ? "Live Hume EVI — real STT / VAD / prosody / wardrobe voice."
            : "Browser mic in, ElevenLabs (Mia) out. Key stays server-side.");
    } else if (voiceProvider === "hume") {
      if (humeDegraded) { label = "Hume ⚠"; cls = "prov-degraded"; title = humeDegradedMsg; }
      else if (humeFellBack) { label = "Hume ✕"; cls = "prov-degraded";
        title = "Hume EVI dropped. Tap the mic to reconnect, or pick ElevenLabs / Off."; }
      else { label = "Hume · idle"; cls = "hume-cfg"; title = "Hume selected. Tap the mic to open the session."; }
    } else if (voiceProvider === "elevenlabs") {
      label = elevenPlayer.isSpeaking() ? "ElevenLabs ▶" : "ElevenLabs";
      cls = elevenPlayer.isSpeaking() ? "eleven-live" : "hume-cfg";
      title = "Browser mic in, ElevenLabs (Mia) out. Tap the mic to talk.";
    } else {
      label = "voice off"; cls = "prov-off";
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
      reflectVoiceUI(); refreshVoicePill(); clearVoiceHint();
      try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
      postVoiceState({ engine: null });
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
      if (!micWantedByUser) { app.dataset.phase = "idle"; $("#phase-label").textContent = "idle"; setTextFlash($("#tb-status"), "Ready"); }
      postVoiceState({ engine: null, phase: micWantedByUser ? "listening" : "idle" });
    },
    onMeta() {},
  };

  // ── ONE Hume EVI session while the mic is wanted. Called by voiceIntent
  // (mic tap / provider switch). Guarded: a second call while running /
  // connecting / mid-start is a no-op. ──
  let humeBusy = false;   // re-entrancy guard around start()
  async function startHume() {
    if (voiceProvider !== "hume" || !humeOK) return;
    if (humeBusy || window.ElianaHumeVoice.isRunning()
        || window.ElianaHumeVoice.state === "connecting") return;
    humeBusy = true;
    humeFellBack = false; humeDegraded = false; humeDegradedMsg = "";
    // Hume owns mic + output — stand the browser SR session down and stop any
    // ElevenLabs playback so nothing runs alongside Hume.
    if (micSession) micSession.disableMic();
    disposeEleven("hume start");
    voiceEngine = "hume_evi_browser";
    $("#voice-note").textContent = "Starting Hume EVI (mic → session → listening)…";
    reflectVoiceUI(); refreshVoicePill();
    try { await window.ElianaHumeVoice.start(HUME_HANDLERS); }
    catch (e) { vlog("[hume] start threw:", e && e.message || e); }
    finally { humeBusy = false; reflectVoiceUI(); refreshVoicePill(); }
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
    keepListeningDuringTts: voiceProvider === "elevenlabs",  // barge-in during Mia playback
    startRecognition: _startRecognition,
    stopRecognition: _stopRecognition,
    submitTurn: (text) => {
      // a turn finalized while Eliana is still speaking (ElevenLabs) is a
      // genuine BARGE-IN — the self-echo guard already dropped pure echo, so
      // this is materially different speech: stop the old audio, submit it.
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

  // ══════════════ voice OUTPUT ownership — exactly one rendition ══════════════
  // "hume"       a LIVE Hume EVI session speaks the turn (audio_output frames).
  // "elevenlabs" POST /api/voice/tts streams Mia's audio, played via WebAudio.
  // "off"        nothing is spoken.
  // There is NO "browser_tts" production mode — browser speechSynthesis is never
  // a silent fallback (a dev-only helper is kept at the bottom of this file).
  function voiceOutputMode() {
    if (voiceProvider === "hume")
      return (humeOK && window.ElianaHumeVoice.isRunning()) ? "hume" : "off";
    if (voiceProvider === "elevenlabs")
      return (ttsWanted && elevenAvailable) ? "elevenlabs" : "off";
    return "off";
  }
  window.__voiceOutputMode = voiceOutputMode;   // debug / tests

  let replyGen = 0;                     // bumped once per assistant rendition (turn)

  // ══════════════ ElevenLabs conversational streaming player ══════════════
  // Terra text stream -> speech-safe chunker -> per-chunk /api/voice/tts ->
  // ordered, gapless WebAudio playback queue. One WebAudio graph; one active
  // turn generation. First audio starts on the FIRST speakable phrase, while
  // the rest is still being generated.
  const elevenPlayer = (() => {
    const FIRST_WAIT_MS = 1400;   // ceiling on time-to-first-chunk for a long run-on
    const mkChunker = window.createSpeechChunker || (() => {
      let p = ""; return { push(t) { p += t || ""; }, drain(f) { const t = p.trim(); p = ""; return f && t ? [t] : []; },
        flush() { const t = p.trim(); p = ""; return t; }, get length() { return p.length; } };
    });

    let ctx = null, analyser = null, aBuf = null;
    let chunker = mkChunker();
    let curGen = -1, chunkIdx = 0, nextToSchedule = 0, playCursor = 0;
    let ended = false, speaking = false, levelRaf = 0, firstWaitTimer = null;
    const decoded = new Map();          // idx -> { buf, text }
    const controllers = new Set();      // in-flight fetch AbortControllers
    const scheduled = new Set();        // BufferSources scheduled / playing
    let onDone = () => {};              // set by consumer

    function ensureCtx() {
      if (!ctx || ctx.state === "closed") {
        const AC = window.AudioContext || window.webkitAudioContext;
        ctx = new AC();
        analyser = ctx.createAnalyser(); analyser.fftSize = 512;
        aBuf = new Float32Array(analyser.fftSize);
        analyser.connect(ctx.destination);
      }
      if (ctx.state === "suspended") ctx.resume().catch(() => {});
      return ctx;
    }
    function levelTick() {
      if (!speaking || !analyser) { setAudioLevel(0); levelRaf = 0; return; }
      analyser.getFloatTimeDomainData(aBuf);
      let s = 0; for (let i = 0; i < aBuf.length; i++) s += aBuf[i] * aBuf[i];
      setAudioLevel(Math.min(1, Math.sqrt(s / aBuf.length) * 2.4));
      levelRaf = requestAnimationFrame(levelTick);
    }
    function clearFirstWait() { if (firstWaitTimer) { clearTimeout(firstWaitTimer); firstWaitTimer = null; } }

    function drain(force) {
      for (const c of chunker.drain(force)) { clearFirstWait(); synth(curGen, chunkIdx++, c); }
    }

    async function synth(gen, idx, text) {
      const ctrl = new AbortController(); controllers.add(ctrl);
      let arr;
      try {
        const r = await fetch("/api/voice/tts", {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ text, turn_id: gen + "." + idx }), signal: ctrl.signal,
        });
        controllers.delete(ctrl);
        if (gen !== curGen) return;
        if (!r.ok) {
          let msg = "HTTP " + r.status;
          try { const j = await r.json(); if (j && j.error) msg = j.error; } catch (_) {}
          return chunkFail(gen, idx, msg);
        }
        arr = await r.arrayBuffer();
      } catch (e) {
        controllers.delete(ctrl);
        if ((e && e.name === "AbortError") || gen !== curGen) return;
        return chunkFail(gen, idx, "request failed: " + (e && e.message || e));
      }
      if (gen !== curGen) return;
      let buf;
      try { buf = await ensureCtx().decodeAudioData(arr.slice(0)); }
      catch (e) { if (gen !== curGen) return; return chunkFail(gen, idx, "decode failed"); }
      if (gen !== curGen) return;
      decoded.set(idx, { buf, text });
      scheduleReady(gen);
    }
    function chunkFail(gen, idx, msg) {
      if (gen !== curGen) return;
      if (idx === 0 && nextToSchedule === 0) {
        // the very first chunk failed -> the user hears nothing; surface it
        $("#voice-note").textContent = "⚠ ElevenLabs voice error — " + msg
          + ". Spoken reply skipped; the text is unaffected. Pick another provider in Settings if this persists.";
        cancel("first-chunk error");
        onDone();
        return;
      }
      // a later chunk failed -> skip it, keep the ordered queue moving
      vlog("[eleven] chunk", idx, "failed:", msg, "(skipped)");
      decoded.set(idx, { buf: null, text: "" });
      scheduleReady(gen);
    }

    function scheduleReady(gen) {
      while (decoded.has(nextToSchedule)) {
        const { buf, text } = decoded.get(nextToSchedule);
        decoded.delete(nextToSchedule);
        const idx = nextToSchedule++;
        if (!buf) { maybeFinish(gen); continue; }          // skipped chunk
        const c = ensureCtx();
        const src = c.createBufferSource();
        src.buffer = buf; src.connect(analyser);
        const startAt = Math.max(c.currentTime + 0.02, playCursor);
        src.start(startAt);
        playCursor = startAt + buf.duration;
        scheduled.add(src);
        // register THIS spoken chunk for the self-echo guard, timed to when it
        // actually starts (registerAssistantSpeech merges consecutive calls).
        const delayMs = Math.max(0, (startAt - c.currentTime) * 1000);
        setTimeout(() => {
          if (gen === curGen) { try { window.ElianaVoiceText && window.ElianaVoiceText.registerAssistantSpeech(text); } catch (_) {} }
        }, delayMs);
        if (!levelRaf) levelRaf = requestAnimationFrame(levelTick);
        src.onended = () => { scheduled.delete(src); maybeFinish(gen); };
      }
      maybeFinish(gen);
    }
    function maybeFinish(gen) {
      if (gen !== curGen) return;
      if (ended && chunker.length === 0 && controllers.size === 0
          && decoded.size === 0 && scheduled.size === 0) {
        speaking = false;
        clearFirstWait();
        if (levelRaf) { cancelAnimationFrame(levelRaf); levelRaf = 0; }
        setAudioLevel(0);
        try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {}
        curGen = -1;
        onDone();
      }
    }

    function cancel(why) {
      for (const ctrl of controllers) { try { ctrl.abort(); } catch (_) {} }
      controllers.clear();
      for (const src of scheduled) { try { src.onended = null; src.stop(); } catch (_) {} }
      scheduled.clear();
      decoded.clear();
      clearFirstWait();
      if (levelRaf) { cancelAnimationFrame(levelRaf); levelRaf = 0; }
      if (speaking) { speaking = false; try { window.ElianaVoiceText && window.ElianaVoiceText.endAssistantSpeech(); } catch (_) {} }
      setAudioLevel(0);
      chunker = mkChunker(); chunkIdx = 0; nextToSchedule = 0; ended = false; curGen = -1;
      if (why) vlog("[eleven] cancelled:", why);
    }
    function releaseCtx() {
      cancel("release");
      if (ctx && ctx.state !== "closed") { try { ctx.close(); } catch (_) {} }
      ctx = null; analyser = null;
    }

    return {
      setOnDone(fn) { onDone = fn || (() => {}); },
      isSpeaking: () => speaking,
      gen: () => curGen,
      startTurn(gen) {
        cancel("new turn");
        curGen = gen; chunkIdx = 0; nextToSchedule = 0; ended = false;
        chunker = mkChunker(); speaking = true;
        playCursor = ensureCtx().currentTime;
      },
      pushText(gen, delta) {
        if (gen !== curGen) return;
        chunker.push(delta);
        // arm the first-audio ceiling on the FIRST text (not turn start — Terra's
        // TTFT would eat the budget). If no speakable boundary appears within
        // FIRST_WAIT_MS of text starting, force a word-bounded first chunk.
        if (chunkIdx === 0 && !firstWaitTimer && chunker.length > 0) {
          firstWaitTimer = setTimeout(() => {
            firstWaitTimer = null;
            if (curGen === gen && chunkIdx === 0 && chunker.length >= 12) drain(true);
          }, FIRST_WAIT_MS);
        }
        drain(false);
      },
      endTurn(gen) {
        if (gen !== curGen) return;
        ended = true;
        drain(true);              // flush the tail as a final chunk
        maybeFinish(gen);
      },
      speakOneShot(text) {        // greeting / any full-string case
        const g = ++replyGen;
        this.startTurn(g); this.pushText(g, text || ""); this.endTurn(g);
        return g;
      },
      cancel, releaseCtx,
    };
  })();

  // legacy name kept: fully stop ElevenLabs synthesis + playback (+ release the
  // AudioContext when we're no longer the ElevenLabs provider).
  function disposeEleven(why) {
    elevenPlayer.cancel(why);
    if (voiceProvider !== "elevenlabs") elevenPlayer.releaseCtx();
  }
  window.__disposeEleven = disposeEleven;
  window.__elevenState = () => ({ speaking: elevenPlayer.isSpeaking(), gen: replyGen,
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

  // initial load
  fetch("/api/state").then(r => r.json()).then(s => {
    if (!s.error) { LIVE_STATE = s; applyState(s); }
  }).catch(() => {});
})();
