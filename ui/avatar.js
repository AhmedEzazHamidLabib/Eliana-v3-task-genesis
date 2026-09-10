/* ELIANA V-Model avatar — renderer-independent behaviour + asset renderers.
 *
 *   Eliana cognitive state (backend)
 *        ↓  avatar_state  (renderer-agnostic)
 *   AvatarController        smooths → continuous numeric `pose`
 *        ↓  frame(pose)
 *   AvatarRenderer          ImagePortraitRenderer (default, REAL flat art)
 *                           | LayeredSvgRenderer  (?renderer=svg    — procedural rig stand-in)
 *                           | CanvasNoirRenderer  (?renderer=canvas — debug)
 *        ↓
 *   Eliana asset (flat portrait now; layered / rigged later)
 *
 * The rest of the app talks ONLY to AvatarViewport + the avatar_state contract.
 * Traditional emotion → expression base pose; 17D dynamics → motion character.
 *
 * ASSET STATUS: ui/avatar/eliana_base.png is the REAL Eliana base artwork — a
 * single FLAT portrait (not a rig). ImagePortraitRenderer displays it and
 * animates ONLY whole-figure motion (breathing, sway, parallax, state-dependent
 * warm rim light / depth). It deliberately does NOT draw eyes / mouth / brows /
 * blinks over the face — a flat photo cannot be facially rigged without damage.
 * AvatarController still emits the full pose vocabulary (gaze, lids, brows,
 * mouth, visemes…); this renderer simply ignores the channels a baked image
 * cannot honour. When proper layered artwork exists, swap in LayeredSvgRenderer
 * (or a Live2D / glTF renderer) against the SAME pose contract — see
 * ui/avatar/manifest.json § future_rig_layers. The procedural
 * buildElianaPlaceholderSVG() stays as ?renderer=svg / crash fallback.
 */
(function (global) {
  "use strict";

  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x == null ? 0 : x));
  const lerp = (a, b, t) => a + (b - a) * t;
  const approach = (cur, to, tau, dt) => (tau <= 0 ? to : lerp(cur, to, 1 - Math.exp(-dt / tau)));
  // 3-term incommensurate-frequency sum, ≈ [-1,1] — cheap value-noise so the
  // idle drift never visibly loops (A1). f sets the base rate; p are phases.
  const noise3 = (t, f, p) =>
      Math.sin(t * f + p[0]) * 0.5
    + Math.sin(t * f * 0.37 + p[1]) * 0.32
    + Math.sin(t * f * 0.211 + p[2]) * 0.18;
  const SVGNS = "http://www.w3.org/2000/svg";

  // ── expression base poses ──────────────────────────────────────────────
  // browRaise -1..1 · browFurrow 0..1 · mouthCurve -1..1 · mouthAsym -1..1
  // eyeOpen 0..1.3 · lidTension 0..1 · tiltBias -1..1 · pitchBias -1..1
  const EXPR = {
    neutral:       { browRaise: 0.00, browFurrow: 0.00, mouthCurve: 0.04, mouthAsym: 0.00, eyeOpen: 1.00, lidTension: 0.06, tiltBias: 0.00, pitchBias: 0.00 },
    amusement:     { browRaise: 0.16, browFurrow: 0.00, mouthCurve: 0.52, mouthAsym: 0.28, eyeOpen: 0.92, lidTension: 0.14, tiltBias: 0.28, pitchBias: 0.02 },
    joy:           { browRaise: 0.22, browFurrow: 0.00, mouthCurve: 0.66, mouthAsym: 0.10, eyeOpen: 0.95, lidTension: 0.08, tiltBias: 0.12, pitchBias: 0.03 },
    curiosity:     { browRaise: 0.38, browFurrow: 0.04, mouthCurve: 0.14, mouthAsym: 0.12, eyeOpen: 1.08, lidTension: 0.00, tiltBias: 0.22, pitchBias: -0.04 },
    surprise:      { browRaise: 0.62, browFurrow: 0.00, mouthCurve: 0.16, mouthAsym: 0.00, eyeOpen: 1.20, lidTension: 0.00, tiltBias: 0.00, pitchBias: -0.02 },
    affection:     { browRaise: 0.06, browFurrow: 0.00, mouthCurve: 0.32, mouthAsym: 0.05, eyeOpen: 0.85, lidTension: 0.26, tiltBias: 0.14, pitchBias: 0.05 },
    tenderness:    { browRaise: 0.05, browFurrow: 0.00, mouthCurve: 0.34, mouthAsym: 0.00, eyeOpen: 0.82, lidTension: 0.30, tiltBias: 0.10, pitchBias: 0.06 },
    pride:         { browRaise: 0.06, browFurrow: 0.00, mouthCurve: 0.24, mouthAsym: 0.05, eyeOpen: 0.93, lidTension: 0.10, tiltBias: -0.04, pitchBias: 0.12 },
    irritation:    { browRaise: -0.10, browFurrow: 0.40, mouthCurve: -0.16, mouthAsym: 0.10, eyeOpen: 0.90, lidTension: 0.36, tiltBias: -0.04, pitchBias: -0.01 },
    anger:         { browRaise: -0.22, browFurrow: 0.70, mouthCurve: -0.22, mouthAsym: 0.00, eyeOpen: 1.04, lidTension: 0.50, tiltBias: 0.00, pitchBias: 0.02 },
    disgust:       { browRaise: -0.08, browFurrow: 0.34, mouthCurve: -0.24, mouthAsym: 0.22, eyeOpen: 0.86, lidTension: 0.40, tiltBias: 0.05, pitchBias: -0.01 },
    sadness:       { browRaise: -0.14, browFurrow: 0.18, mouthCurve: -0.32, mouthAsym: 0.00, eyeOpen: 0.80, lidTension: 0.22, tiltBias: -0.06, pitchBias: -0.10 },
    guilt:         { browRaise: -0.10, browFurrow: 0.16, mouthCurve: -0.20, mouthAsym: 0.00, eyeOpen: 0.76, lidTension: 0.26, tiltBias: -0.05, pitchBias: -0.12 },
    boredom:       { browRaise: -0.05, browFurrow: 0.04, mouthCurve: -0.10, mouthAsym: 0.12, eyeOpen: 0.72, lidTension: 0.34, tiltBias: 0.14, pitchBias: -0.02 },
    fear:          { browRaise: 0.48, browFurrow: 0.22, mouthCurve: -0.12, mouthAsym: 0.00, eyeOpen: 1.15, lidTension: 0.10, tiltBias: 0.00, pitchBias: -0.04 },
    anxiety:       { browRaise: 0.30, browFurrow: 0.26, mouthCurve: -0.14, mouthAsym: 0.06, eyeOpen: 1.05, lidTension: 0.16, tiltBias: 0.04, pitchBias: -0.03 },
    embarrassment: { browRaise: 0.10, browFurrow: 0.10, mouthCurve: 0.12, mouthAsym: 0.16, eyeOpen: 0.80, lidTension: 0.22, tiltBias: 0.10, pitchBias: -0.06 },
    curiosity_low: { browRaise: 0.22, browFurrow: 0.02, mouthCurve: 0.08, mouthAsym: 0.05, eyeOpen: 1.02, lidTension: 0.02, tiltBias: 0.12, pitchBias: -0.02 },
  };
  const baseFor = (n) => EXPR[n] || EXPR.neutral;

  // ── emotion → visual state ────────────────────────────────────────────────
  // The 16 emotions in eliana_affect are finer-grained than any set of hand-made
  // assets can be, and several are visually indistinguishable on a face anyway
  // (joy and amusement; irritation, anger and disgust). A renderer that selects
  // WHOLE assets per emotion — video loops, a sprite set, a Live2D expression —
  // buckets them here rather than each inventing its own mapping. Renderers that
  // pose a face numerically ignore this and keep using EXPR.
  const EMOTION_STATE = {
    neutral: "neutral",
    affection: "warm", tenderness: "warm",
    joy: "amused", amusement: "amused",
    curiosity: "curious", surprise: "curious",
    pride: "proud",
    irritation: "sharp", anger: "sharp", disgust: "sharp",
    sadness: "subdued", guilt: "subdued", boredom: "subdued",
    fear: "unsettled", anxiety: "unsettled", embarrassment: "unsettled",
  };
  // Below this she reads as composed rather than as any particular emotion. Same
  // number the backend uses to decide `expression` is worth naming at all
  // (eliana_ui._avatar_state_from), so the two agree on when a face is "neutral".
  const STATE_MIN_INTENSITY = 0.18;

  function stateFor(expression, intensity) {
    if (intensity != null && intensity < STATE_MIN_INTENSITY) return "neutral";
    return EMOTION_STATE[expression] || "neutral";
  }

  // ── per-phase posture signature (A2) ── whole-figure only, eased on a phase
  // change so it never snaps. tx: + leans toward the side she attends to
  // (matches the listening/speaking gaze bias); - turns away/inward.
  // ty: + = settle down at rest · - = lift/lean toward the user.
  // roll: small tilt. breathRate/settleMul/amp scale the A1 motion by state.
  const PH = {
    idle:      { tx:  0.00, ty:  0.03, roll:  0.00, breathRate: 1.00, settleMul: 1.10, amp: 1.00 },
    listening: { tx:  0.14, ty: -0.10, roll:  0.05, breathRate: 1.06, settleMul: 0.70, amp: 1.14 },
    thinking:  { tx: -0.12, ty:  0.07, roll: -0.05, breathRate: 1.00, settleMul: 2.30, amp: 0.50 },
    speaking:  { tx:  0.04, ty: -0.05, roll:  0.02, breathRate: 1.05, settleMul: 0.85, amp: 1.22 },
  };
  const phFor = (n) => PH[n] || PH.idle;

  // ── AvatarController — the renderer-independent behavioural layer ────────
  class AvatarController {
    constructor(renderer) {
      this.renderer = renderer || null;
      this.reducedMotion = false;
      this.target = {
        phase: "idle", expression: "neutral", intensity: 0,
        dyn: { energy: .35, warmth: .5, confidence: .5, tension: .2,
               playfulness: .4, vulnerability: .3, engagement: .55, valence: .55 },
      };
      this.s = JSON.parse(JSON.stringify(this.target));
      this.exprBase = { ...EXPR.neutral };
      // ── composure (A5) ── Eliana's committed affect only lands AFTER a reply
      // finishes (eliana_conversational.finalize_turn -> commit_from_evaluation
      // runs off-path), so while she is thinking and speaking about turn N she
      // is still carrying turn N-1's emotion. Rather than wear a confidently
      // stale face, she composes: expression intensity eases down while she
      // works and returns to full once she is idle again — which is also when
      // the fresh snapshot has arrived. Reads as the exchange landing on her.
      // Pure presentation; no cognition or backend contract is involved.
      this.composure = 1;
      this.audio = 0; this.audioSm = 0;
      this.t = 0;
      this.blink = 0; this.nextBlink = 1.5 + Math.random() * 3;
      this.breathPhase = Math.random();   // don't start every session mid-inhale
      this.gaze = { x: 0, y: 0, tx: 0, ty: 0, nextShift: 0 };
      this.headBob = 0;
      // postural "settle" (A1, cadence raised in A3) — a transient weight-shift
      // every ~8–24s (× per-phase settleMul): the target (tx/ty/tr) jumps then
      // decays to 0 while the value (x/y/r) eases toward it → a smooth ~5–7s
      // bump rather than a step.
      this.settle = { x: 0, y: 0, r: 0, tx: 0, ty: 0, tr: 0, next: 5 + Math.random() * 7 };
      // smoothed per-phase posture (A2) — eased toward PH[phase] every frame
      this.php = { ...PH.idle };
      this.pose = null;
    }
    setRenderer(r) { this.renderer = r; }
    setState(a) {
      if (!a) return;
      const t = this.target;
      t.phase = a.phase || "idle";
      t.expression = a.expression || "neutral";
      t.intensity = clamp(a.expression_intensity ?? 0);
      const d = a.dynamics || {}, td = t.dyn;
      for (const k of Object.keys(td)) if (typeof d[k] === "number") td[k] = clamp(d[k]);
    }
    setAudioLevel(x) { this.audio = clamp(x || 0); }
    setReducedMotion(b) { this.reducedMotion = !!b; }

    update(dt) {
      dt = Math.min(dt, 0.05); this.t += dt;
      const rm = this.reducedMotion, s = this.s, t = this.target;

      s.intensity = approach(s.intensity, t.intensity, rm ? 0.12 : 0.5, dt);
      // damp expression while she is working, restore it when she settles
      const composureTarget = (t.phase === "thinking" || t.phase === "speaking") ? 0.45 : 1;
      this.composure = approach(this.composure, composureTarget, rm ? 0.2 : 0.9, dt);
      for (const k of Object.keys(s.dyn))
        s.dyn[k] = approach(s.dyn[k], t.dyn[k], (k === "energy" || k === "tension") ? 0.6 : 1.15, dt);
      const wantBase = baseFor(t.expression), blendTau = rm ? 0.15 : 0.55;
      for (const k of Object.keys(this.exprBase))
        this.exprBase[k] = approach(this.exprBase[k], wantBase[k], blendTau, dt);
      s.phase = t.phase;
      this.audioSm = approach(this.audioSm, this.audio, 0.05, dt);

      // ── per-phase posture (A2) ── ease the whole PH signature so a phase
      // change reads as a move into a posture, not a jump.
      const wantPh = phFor(s.phase);
      for (const k in this.php)
        this.php[k] = approach(this.php[k], wantPh[k], rm ? 0.2 : 0.7, dt);
      const php = this.php;

      const dyn = s.dyn, energy = dyn.energy;
      let motionScale = rm ? 0.12 : lerp(0.55, 1.35, energy) * lerp(1, 0.5, dyn.tension);
      if (!rm) motionScale *= php.amp;

      // ── postural settle (A1) ── an occasional slow weight-shift — the cue
      // that most reads as a living person rather than a loop.
      if (rm) {
        this.settle.x = this.settle.y = this.settle.r = 0;
        this.settle.tx = this.settle.ty = this.settle.tr = 0;
      } else {
        this.settle.next -= dt;
        if (this.settle.next <= 0) {
          const reach = lerp(0.55, 1.25, energy) * lerp(1, 0.55, dyn.tension) * php.amp;
          this.settle.tx = (Math.random() * 2 - 1) * 0.64 * reach;
          this.settle.ty = (Math.random() * 2 - 1) * 0.40 * reach;
          this.settle.tr = (Math.random() * 2 - 1) * 0.50 * reach;
          // cadence: alert states shift more often, thinking holds a pose
          this.settle.next = lerp(17, 8.5, energy) * (0.7 + Math.random() * 0.9) * php.settleMul;
        }
        this.settle.tx = approach(this.settle.tx, 0, 3.5, dt);
        this.settle.ty = approach(this.settle.ty, 0, 3.5, dt);
        this.settle.tr = approach(this.settle.tr, 0, 3.5, dt);
      }
      this.settle.x = approach(this.settle.x, this.settle.tx, 0.9, dt);
      this.settle.y = approach(this.settle.y, this.settle.ty, 0.9, dt);
      this.settle.r = approach(this.settle.r, this.settle.tr, 1.1, dt);

      // blink — natural, randomised, kept even under reduced motion
      this.nextBlink -= dt;
      if (this.nextBlink <= 0) {
        this.blink = 1;
        this.nextBlink = lerp(5.0, 2.2, energy) * (0.55 + Math.random() * 1.0);
        if (s.phase === "thinking") this.nextBlink *= 1.7;
      }
      this.blink = Math.max(0, this.blink - dt * (this.blink > 0 ? 8.5 : 0));

      // gaze target by phase (+ subtle wander)
      let gx = 0, gy = 0, drift = 1;
      if (s.phase === "listening") { gx = 0.04; gy = 0.05; drift = 0.14; }
      else if (s.phase === "thinking") { gx = 0.42; gy = -0.44; drift = 0.05; }
      else if (s.phase === "speaking") { gx = 0.04; gy = -0.02; drift = 0.32; }
      gy += dyn.vulnerability * 0.16 - dyn.engagement * 0.04;

      this.gaze.nextShift -= dt;
      if (this.gaze.nextShift <= 0 && !rm) {
        const amp = drift * lerp(0.05, 0.30, energy);
        this.gaze.tx = clamp(gx + (Math.random() * 2 - 1) * amp, -0.5, 0.5);
        this.gaze.ty = clamp(gy + (Math.random() * 2 - 1) * amp * 0.7, -0.4, 0.4);
        this.gaze.nextShift = lerp(2.8, 0.8, energy) * (0.5 + Math.random());
        if (s.phase === "thinking") { this.gaze.tx = gx; this.gaze.ty = gy; this.gaze.nextShift = 2.6; }
      } else if (rm) { this.gaze.tx = gx; this.gaze.ty = gy; }
      this.gaze.x = approach(this.gaze.x, this.gaze.tx, s.phase === "listening" ? 0.16 : 0.42, dt);
      this.gaze.y = approach(this.gaze.y, this.gaze.ty, 0.42, dt);

      const bobT = (s.phase === "speaking" && !rm)
        ? Math.sin(this.t * 5.2) * 0.09 * (0.4 + this.audioSm) * lerp(0.6, 1.15, dyn.playfulness) : 0;
      this.headBob = approach(this.headBob, bobT, 0.08, dt);

      // ── breathing (A6) ── A sine was the tell. Real breathing is not
      // symmetric: inhale is quick and active (~40% of the cycle), exhale is
      // slower and passive (~45%), and there is a short pause at the bottom
      // before the next one. A sine spends equal time going up and down and
      // never rests, which is why the old curve read as a machine even at the
      // right rate. This is that shape instead — the rate is unchanged
      // (bRate 1.30 ≈ 0.21 Hz ≈ 12 breaths/min, which was already correct).
      const bRate = (s.phase === "thinking" ? 0.85 : 1.30) * php.breathRate * lerp(0.90, 1.20, energy);
      const bEnv = 0.80 + 0.20 * Math.sin(this.t * 0.19 + 0.6);   // ~0.03 Hz depth drift
      this.breathPhase = (this.breathPhase + dt * bRate / (2 * Math.PI)) % 1;
      const bp = this.breathPhase;
      // 0 at rest, 1 at full inhale; raised-cosine on each leg so there is no
      // corner at the turnaround.
      const bCurve = bp < 0.40 ? 0.5 - 0.5 * Math.cos(Math.PI * (bp / 0.40))
                   : bp < 0.85 ? 0.5 + 0.5 * Math.cos(Math.PI * ((bp - 0.40) / 0.45))
                   : 0;
      const breath = rm ? 0.5 : 0.5 + bEnv * (bCurve - 0.5) * 0.88;
      // ── non-repeating idle drift (A1) ── 3-term incommensurate noise ──
      const sway = rm ? 0 : noise3(this.t, 0.55, [0, 1.7, 4.1]) * 0.044 * motionScale;
      const microNod = rm ? 0 : noise3(this.t, 0.63, [0.5, 2.9, 5.3]) * 0.022 * motionScale;

      const b = this.exprBase;
      // effective intensity — what she is actually showing right now, after the
      // composure damping above. Drives every facial channel AND the expression
      // a video/rig renderer selects, so both stay in step.
      const effIntensity = clamp(s.intensity * this.composure);
      const inten = 0.35 + 0.65 * effIntensity;
      const warmth = dyn.warmth, tension = dyn.tension, conf = dyn.confidence;

      const mouthOpen = s.phase === "speaking"
        ? clamp(0.10 + this.audioSm * 0.9)
        : clamp(Math.max(0, b.mouthCurve) * 0.05 + (b.eyeOpen > 1.14 ? 0.14 : 0));
      const attentiveBrow = s.phase === "listening" ? 0.1 : 0;
      const thinkFurrow = s.phase === "thinking" ? 0.1 : 0;
      const eyeOpenBase = clamp(b.eyeOpen - tension * 0.08 - dyn.vulnerability * 0.05
                                - (s.phase === "thinking" ? 0.05 : 0), 0.12, 1.3);

      const pose = {
        headYaw:   clamp(this.gaze.x * 0.55 + sway, -1, 1),
        headPitch: clamp(-(b.pitchBias) * inten + conf * 0.09 - dyn.vulnerability * 0.10
                          + this.headBob + microNod
                          + (s.phase === "listening" ? 0.05 : 0)
                          + (s.phase === "thinking" ? -0.04 : 0), -1, 1),
        headRoll:  clamp(b.tiltBias * inten * lerp(0.5, 1.25, dyn.playfulness)
                          + Math.sin(this.t * 0.5) * 0.02 * motionScale
                          + this.settle.r * 0.8 + php.roll, -1, 1),
        headTx:    clamp(this.gaze.x * 0.20 + sway * 1.4 + this.settle.x * 1.1
                          + php.tx * 0.9, -1, 1),
        headTy:    clamp((breath - 0.5) * 0.5 + this.headBob * 0.7 - dyn.vulnerability * 0.06
                          + this.settle.y * 0.8 + php.ty * 0.8, -1, 1),
        gazeX: this.gaze.x, gazeY: this.gaze.y,
        eyeOpen: eyeOpenBase * (1 - this.blink),
        eyeOpenL: eyeOpenBase * (1 - this.blink),
        eyeOpenR: eyeOpenBase * (1 - this.blink),
        lidTension: clamp(b.lidTension * inten + tension * 0.14 - warmth * 0.09),
        browRaise: clamp(b.browRaise * inten + attentiveBrow - dyn.vulnerability * 0.05, -1, 1),
        browFurrow: clamp(b.browFurrow * inten + tension * 0.20 + thinkFurrow - warmth * 0.09),
        browAsym: clamp((b.mouthAsym * 0.4 + (Math.sin(this.t * 0.3) * 0.1 * motionScale)) * inten, -1, 1),
        mouthOpen,
        mouthCurve: clamp(b.mouthCurve * inten + warmth * 0.11 + dyn.valence * 0.08
                          - tension * 0.10 - (s.phase === "thinking" ? 0.05 : 0), -1, 1),
        mouthAsym: clamp(b.mouthAsym * inten * lerp(0.4, 1.35, dyn.playfulness), -1, 1),
        breath, sway,
        audioLevel: this.audioSm,
        shoulder: clamp(0.5 + conf * 0.16 - dyn.vulnerability * 0.14 + (breath - 0.5) * 0.1),
        // ── cinematic light intent (A4) — renderer-independent; the flat
        // renderer maps these to the .ap-rim / .ap-shade / .ap-cool overlays,
        // a rig could map them to real key/fill lights. Warm key opens on
        // LISTENING + swells with breath; cools + dims on THINKING; tracks
        // speaking energy on SPEAKING.
        rim: clamp(0.34 + energy * 0.34 + warmth * 0.08
                   + (breath - 0.5) * 0.10
                   + (s.phase === "speaking" ? this.audioSm * 0.32 : 0)
                   + (s.phase === "listening" ? 0.14 : 0)
                   - (s.phase === "thinking" ? 0.10 : 0)),
        shade: clamp(0.12 + tension * 0.48 + dyn.vulnerability * 0.15
                     + (s.phase === "thinking" ? 0.10 : 0)
                     - (breath - 0.5) * 0.06),
        coolLight: clamp((s.phase === "thinking" ? 0.55 : 0)
                         + (1 - energy) * 0.12 + tension * 0.10
                         - warmth * 0.15 - (s.phase === "speaking" ? 0.20 : 0)),
        warmthGlow: warmth,
        energy, tension, phase: s.phase, reducedMotion: rm,
        // ── which emotion, by name (A5) ── every channel above is a NUMBER, so
        // a renderer that selects whole assets per emotion (video loops, a
        // sprite set, a Live2D expression) has nothing to key off. These two
        // are an additive extension of the AvatarController -> pose contract:
        // nothing that existed before changes, and the backend avatar_state
        // contract is untouched — `expression` was already in it.
        // `expressionIntensity` is the COMPOSURE-DAMPED value, so a renderer
        // that falls back to neutral below a threshold gets compose-then-react
        // for free.
        expression: t.expression || "neutral",
        expressionIntensity: effIntensity,
        // 1 when she is settled (idle / listening), falling toward 0.45 while
        // she works. An asset-swapping renderer holds its current face until
        // this comes back up, so she never changes expression mid-sentence —
        // the change lands right after the exchange does.
        composure: this.composure,
      };
      this.pose = pose;
      return pose;
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // Generated placeholder asset — a stylised warm-noir portrait, split into
  // the SAME named layers a real rig uses. Deliberately graphic / low-detail
  // (film key-art, not a cartoon face): most of the form sits in shadow with a
  // gold rim. Returns an <svg> with id'd <g> layers the renderer drives.
  // ═══════════════════════════════════════════════════════════════════════
  function buildElianaPlaceholderSVG() {
    const W = 600, H = 860;
    const svg = document.createElementNS(SVGNS, "svg");
    // viewBox origin pushed right of 0 so the figure sits toward the LEFT of
    // the stage (and bleeds past its right edge) — composed like the target
    // render, not a centered portrait. Bottom-anchored = chest-up crop.
    svg.setAttribute("viewBox", `74 0 ${W} ${H}`);
    svg.setAttribute("preserveAspectRatio", "xMinYMax slice");
    svg.setAttribute("class", "avatar-svg");
    // Deliberately a near-silhouette: the figure sits almost entirely in
    // shadow, read only by a warm gold rim on the left contour and the faint
    // turn of the face. It is NOT trying to look like a photo of a person —
    // competing with the reference render and losing would look worse than an
    // intentional key-art silhouette. Every rig layer/part still exists (the
    // renderer drives them); they are just painted dark and low-contrast.
    svg.innerHTML = `
    <defs>
      <radialGradient id="a-key" cx="28%" cy="24%" r="90%">
        <stop offset="0%"  stop-color="#2a2013"/>
        <stop offset="38%" stop-color="#160f09"/>
        <stop offset="100%" stop-color="#080605"/>
      </radialGradient>
      <linearGradient id="a-face" x1="0" y1="0" x2="1" y2="0.7">
        <stop offset="0%"  stop-color="#261c11"/>
        <stop offset="40%" stop-color="#160f09"/>
        <stop offset="100%" stop-color="#0c0806"/>
      </linearGradient>
      <linearGradient id="a-hair" x1="0" y1="0" x2="0.6" y2="1">
        <stop offset="0%" stop-color="#120d0a"/>
        <stop offset="60%" stop-color="#0a0706"/>
        <stop offset="100%" stop-color="#060403"/>
      </linearGradient>
      <linearGradient id="a-cloth" x1="0" y1="0" x2="0.25" y2="1">
        <stop offset="0%" stop-color="#100c09"/>
        <stop offset="100%" stop-color="#060504"/>
      </linearGradient>
      <linearGradient id="a-rim" x1="0" y1="0" x2="1" y2="0.15">
        <stop offset="0%" stop-color="#f4dca0"/>
        <stop offset="45%" stop-color="#c9a24b"/>
        <stop offset="100%" stop-color="#7a5f2c" stop-opacity="0"/>
      </linearGradient>
      <linearGradient id="a-shade" x1="1" y1="0" x2="0.2" y2="1">
        <stop offset="0%" stop-color="#04060c" stop-opacity="0.92"/>
        <stop offset="100%" stop-color="#04060c" stop-opacity="0"/>
      </linearGradient>
      <radialGradient id="a-bokeh" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#e8c47a" stop-opacity="0.75"/>
        <stop offset="70%" stop-color="#b98a3e" stop-opacity="0.18"/>
        <stop offset="100%" stop-color="#b98a3e" stop-opacity="0"/>
      </radialGradient>
      <filter id="a-blur-lg" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="20"/></filter>
      <filter id="a-blur-sm" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="6"/></filter>
      <filter id="a-glow" x="-80%" y="-80%" width="260%" height="260%"><feGaussianBlur stdDeviation="11"/></filter>
      <clipPath id="a-eyeL"><ellipse cx="242" cy="324" rx="24" ry="12"/></clipPath>
      <clipPath id="a-eyeR"><ellipse cx="344" cy="320" rx="24" ry="12"/></clipPath>
    </defs>

    <g id="layer-env">
      <rect x="0" y="0" width="${W}" height="${H}" fill="#070505"/>
      <g filter="url(#a-blur-lg)" opacity="0.85">
        <rect x="20"  y="-40" width="64"  height="${H + 80}" fill="#171009"/>
        <rect x="120" y="-40" width="40"  height="${H + 80}" fill="#1e1509"/>
        <rect x="440" y="-40" width="80"  height="${H + 80}" fill="#120d07"/>
        <rect x="0" y="0" width="${W}" height="${H}" fill="url(#a-key)"/>
      </g>
      <g filter="url(#a-blur-sm)" opacity="0.7">
        <circle cx="88"  cy="200" r="22" fill="url(#a-bokeh)"/>
        <circle cx="70"  cy="360" r="15" fill="url(#a-bokeh)"/>
        <circle cx="120" cy="520" r="18" fill="url(#a-bokeh)"/>
        <circle cx="52"  cy="650" r="13" fill="url(#a-bokeh)"/>
        <circle cx="500" cy="140" r="26" fill="url(#a-bokeh)"/>
      </g>
      <ellipse cx="300" cy="830" rx="460" ry="150" fill="#140e05" opacity="0.55" filter="url(#a-blur-lg)"/>
    </g>

    <g id="layer-body">
      <path d="M78 860 C 84 636 146 548 210 516 C 252 494 352 494 396 516 C 462 550 520 640 524 860 Z" fill="url(#a-cloth)"/>
      <path d="M210 516 C 252 494 352 494 396 516 L 356 596 C 318 572 282 572 246 592 Z" fill="#0a0705"/>
      <path d="M84 632 C 122 548 172 516 214 498" fill="none" stroke="url(#a-rim)" stroke-width="2.6" opacity="0.8"/>
      <path d="M120 720 C 130 660 150 610 186 566" fill="none" stroke="url(#a-rim)" stroke-width="1.5" opacity="0.4"/>
      <path d="M256 552 C 286 582 312 582 342 556" fill="none" stroke="#c9a24b" stroke-width="1.2" opacity="0.5"/>
      <path d="M264 560 C 292 600 320 600 346 566" fill="none" stroke="#c9a24b" stroke-width="1" opacity="0.36"/>
      <circle cx="220" cy="548" r="3.6" fill="#e2bd6a" opacity="0.8"/>
    </g>

    <g id="layer-hair-back">
      <path d="M162 250 C 142 112 228 36 312 36 C 404 36 476 126 456 264 C 476 372 456 486 420 540
               C 384 486 362 300 358 248 C 300 228 250 232 212 260 C 194 372 188 486 176 540
               C 144 486 154 356 162 250 Z" fill="url(#a-hair)"/>
      <path d="M176 146 C 206 88 258 62 312 62" fill="none" stroke="url(#a-rim)" stroke-width="3" opacity="0.7"/>
      <path d="M166 250 C 160 340 164 440 178 520" fill="none" stroke="url(#a-rim)" stroke-width="1.6" opacity="0.4"/>
    </g>

    <g id="layer-head">
      <path d="M212 248 C 212 166 256 114 306 114 C 360 114 402 172 400 260
               C 399 328 384 390 340 428 C 320 446 292 446 272 428 C 230 392 214 328 212 248 Z"
            fill="url(#a-face)"/>
      <path d="M218 196 C 220 150 246 118 286 116 C 250 132 230 165 226 214 Z" fill="#3a2b1a" opacity="0.4" filter="url(#a-blur-sm)"/>
      <path d="M300 298 C 289 318 289 334 302 346 C 293 338 288 324 293 305 Z" fill="#080503" opacity="0.6"/>
    </g>

    <g id="layer-brows">
      <path id="brow-l" d="M216 296 C 230 284 252 282 268 288" fill="none" stroke="#0a0604" stroke-width="5" stroke-linecap="round" opacity="0.75"/>
      <path id="brow-r" d="M324 286 C 340 280 360 282 374 292" fill="none" stroke="#0a0604" stroke-width="5" stroke-linecap="round" opacity="0.6"/>
    </g>

    <g id="layer-eyes">
      <ellipse cx="242" cy="324" rx="24" ry="12" fill="#0f0a06"/>
      <ellipse cx="344" cy="320" rx="24" ry="12" fill="#0f0a06"/>
      <ellipse cx="242" cy="326" rx="19" ry="6.5" fill="#453e30" opacity="0.24"/>
      <ellipse cx="344" cy="322" rx="19" ry="6.5" fill="#453e30" opacity="0.18"/>
    </g>

    <g id="layer-pupils">
      <g clip-path="url(#a-eyeL)"><g id="pupil-l">
        <circle cx="242" cy="325" r="7.5" fill="#2c2213"/>
        <circle cx="242" cy="325" r="3.4" fill="#0c0804"/>
      </g></g>
      <g clip-path="url(#a-eyeR)"><g id="pupil-r">
        <circle cx="344" cy="321" r="7.5" fill="#2c2213"/>
        <circle cx="344" cy="321" r="3.4" fill="#0c0804"/>
      </g></g>
    </g>

    <g id="layer-lids">
      <path id="lid-l" d="M214 324 C 230 306 258 306 272 318 L 272 302 L 214 302 Z" fill="url(#a-face)"/>
      <path id="lid-r" d="M318 320 C 334 304 360 304 374 316 L 374 300 L 318 300 Z" fill="url(#a-face)"/>
      <path d="M216 336 C 232 345 256 345 270 338" fill="none" stroke="#080503" stroke-width="1.2" opacity="0.45"/>
      <path d="M320 332 C 336 341 360 341 374 334" fill="none" stroke="#080503" stroke-width="1.2" opacity="0.4"/>
    </g>

    <g id="layer-mouth">
      <path id="mouth-inner" d="M282 400 Q 306 402 330 400 Q 306 403 282 400 Z" fill="#120806"/>
      <path id="lip-line" d="M280 399 Q 306 394 332 399" fill="none" stroke="#0a0605" stroke-width="3.4" stroke-linecap="round" opacity="0.7"/>
      <path id="lip-lo" d="M286 404 Q 306 412 326 404" fill="none" stroke="#c9a24b" stroke-width="1.6" opacity="0.22" stroke-linecap="round"/>
    </g>

    <g id="layer-hair-front">
      <path d="M194 252 C 188 146 248 90 312 88 C 300 116 248 130 234 210 C 226 252 218 302 212 332
               C 198 332 192 292 194 252 Z" fill="url(#a-hair)"/>
      <path d="M414 250 C 424 150 374 96 320 90 C 350 114 390 150 396 234 C 400 284 402 322 404 350
               C 418 342 416 300 414 250 Z" fill="url(#a-hair)"/>
      <path d="M226 208 C 222 262 218 316 214 346" fill="none" stroke="url(#a-rim)" stroke-width="1.5" opacity="0.55"/>
      <path d="M228 118 C 244 98 274 90 300 94" fill="none" stroke="url(#a-rim)" stroke-width="2" opacity="0.6"/>
      <path d="M200 170 C 196 210 194 250 196 286" fill="none" stroke="url(#a-rim)" stroke-width="1.3" opacity="0.4"/>
    </g>

    <g id="layer-rim" opacity="0.62">
      <path d="M214 140 C 194 214 194 342 240 434 C 258 470 296 476 320 456
               C 286 456 258 402 242 330 C 230 256 240 190 258 140 Z"
            fill="url(#a-rim)" filter="url(#a-glow)"/>
      <path d="M84 632 C 122 544 172 512 214 496" fill="none" stroke="url(#a-rim)" stroke-width="3.2" opacity="0.65" filter="url(#a-glow)"/>
      <path d="M300 452 C 292 476 276 494 252 506" fill="none" stroke="url(#a-rim)" stroke-width="2" opacity="0.4" filter="url(#a-glow)"/>
    </g>

    <g id="layer-shade" opacity="0.2">
      <rect x="286" y="0" width="314" height="${H}" fill="url(#a-shade)"/>
      <ellipse cx="486" cy="400" rx="240" ry="380" fill="#04060c" opacity="0.55" filter="url(#a-blur-lg)"/>
    </g>

    <rect id="layer-vignette" x="0" y="0" width="${W}" height="${H}" fill="none"
          style="pointer-events:none"/>
    `;
    return svg;
  }

  // ═══════════════════════════════════════════════════════════════════════
  // LayeredSvgRenderer — drives an id'd-layer SVG asset from `pose`.
  // Works with a generated asset (asset:"generated:...") or a fetched file.
  // ═══════════════════════════════════════════════════════════════════════
  const MANIFEST_DEFAULT = {
    name: "eliana-base-portrait",
    kind: "image-portrait",
    asset: "/ui/avatar/eliana_base.png",
    placeholder: false,
    rigged: false,
    anchors: { headPivot: [306, 300] },
    // continuous parameters this asset responds to (documented for a real rig):
    params: ["headYaw", "headPitch", "headRoll", "headTx", "headTy", "breath",
             "eyeOpenL", "eyeOpenR", "blink", "gazeX", "gazeY",
             "browRaise", "browFurrow", "browAsym", "mouthOpen", "mouthCurve",
             "mouthAsym", "rim", "shade", "expression", "valence", "arousal",
             "warmth", "amusement", "affection", "irritation", "curiosity"],
    required_for_production: [
      "A rigged Eliana portrait (waist-up, ~3/4 view) as either:",
      "  (a) a layered SVG with <g id='layer-{env,body,hair-back,head,brows,eyes,pupils,lids,mouth,hair-front,rim,shade}'>, or",
      "  (b) a sprite atlas + JSON (same layer ids) at 2x for retina, or",
      "  (c) a Live2D .moc3 / .model3.json (swap in a Live2DRenderer), or",
      "  (d) a rigged glTF head+bust for a ThreeAvatarRenderer.",
      "Per-layer pivots for head/hair; separate eyelid + pupil layers; ",
      "3+ mouth shapes (closed/mid/open) or a viseme set; neutral base geometry ",
      "so brows/lids/mouth carry expression via the params above.",
    ],
  };

  class LayeredSvgRenderer {
    constructor(manifest) {
      this.name = "layered·svg";
      this.kind = "svg-layered";
      this.manifest = Object.assign({}, MANIFEST_DEFAULT, manifest || {});
      this.placeholder = !!this.manifest.placeholder;
      this.rigged = false;
      this.assetTag = "placeholder";
      this.mount = null; this.svg = null; this.L = {};
      this.rm = false;
      this._m = { headTx: 0, headTy: 0, roll: 0, yaw: 0, pitch: 0, breath: 0.5,
                  browY: 0, browSq: 0, lidL: 1, lidR: 1, pupX: 0, pupY: 0,
                  mouthOpen: 0, mouthCurve: 0, rim: 0.4, shade: 0.14 };
    }
    async init(mountEl) {
      this.mount = mountEl;
      let svg = null;
      const asset = String(this.manifest.asset || "");
      try {
        if (asset.startsWith("generated:") || !/\.svg($|\?)/i.test(asset)) {
          // no real layered SVG available — use the procedural stand-in
          svg = buildElianaPlaceholderSVG();
          this.placeholder = true;
        } else {
          const txt = await fetch(asset).then(r => r.text());
          const doc = new DOMParser().parseFromString(txt, "image/svg+xml");
          if (doc.querySelector("parsererror")) throw new Error("not valid SVG");
          svg = doc.documentElement;
        }
      } catch (e) {
        throw new Error("avatar asset load failed: " + e.message);
      }
      svg.classList.add("avatar-svg");
      mountEl.appendChild(svg);
      this.svg = svg;
      for (const id of ["layer-env", "layer-body", "layer-hair-back", "layer-head",
                        "layer-brows", "layer-eyes", "layer-pupils", "layer-lids",
                        "layer-mouth", "layer-hair-front", "layer-rim", "layer-shade"]) {
        this.L[id] = svg.querySelector("#" + id);
      }
      this.pieces = {
        browL: svg.querySelector("#brow-l"), browR: svg.querySelector("#brow-r"),
        lidL: svg.querySelector("#lid-l"), lidR: svg.querySelector("#lid-r"),
        pupL: svg.querySelector("#pupil-l"), pupR: svg.querySelector("#pupil-r"),
        lipLine: svg.querySelector("#lip-line"), mouthInner: svg.querySelector("#mouth-inner"),
        lipLo: svg.querySelector("#lip-lo"),
      };
      this._lipD = this.pieces.lipLine ? this.pieces.lipLine.getAttribute("d") : null;
    }
    setReducedMotion(b) { this.rm = !!b; }
    destroy() { if (this.svg && this.svg.parentNode) this.svg.parentNode.removeChild(this.svg); this.svg = null; }

    frame(p) {
      if (!this.svg) return;
      const m = this._m, k = this.rm ? 0.35 : 1;
      // ease the render params toward pose (pose is already smoothed; this adds
      // per-channel micro-easing so nothing pops on expression change)
      const ez = (a, b2, t) => a + (b2 - a) * t;
      m.yaw   = ez(m.yaw,   p.headYaw   * 9  * k, 0.25);
      m.pitch = ez(m.pitch, p.headPitch * 7  * k, 0.25);
      m.roll  = ez(m.roll,  p.headRoll  * 5  * k, 0.20);
      m.headTx = ez(m.headTx, p.headTx * 10 * k, 0.18);
      m.headTy = ez(m.headTy, p.headTy * 9  * k, 0.18);
      m.breath = ez(m.breath, p.breath, 0.15);
      m.browY = ez(m.browY, -p.browRaise * 10 * k + p.browFurrow * 3, 0.3);
      m.browSq = ez(m.browSq, p.browFurrow * 6 * k, 0.3);
      m.lidL = ez(m.lidL, clamp(p.eyeOpenL ?? p.eyeOpen, 0, 1.3), 0.4);
      m.lidR = ez(m.lidR, clamp(p.eyeOpenR ?? p.eyeOpen, 0, 1.3), 0.4);
      m.pupX = ez(m.pupX, clamp(p.gazeX, -1, 1) * 11, 0.35);
      m.pupY = ez(m.pupY, clamp(p.gazeY, -1, 1) * 8, 0.35);
      m.mouthOpen = ez(m.mouthOpen, p.mouthOpen, 0.4);
      m.mouthCurve = ez(m.mouthCurve, p.mouthCurve, 0.25);
      m.rim = ez(m.rim, p.rim, 0.12);
      m.shade = ez(m.shade, p.shade, 0.12);

      const px = 306, py = 300;               // head pivot
      const headT = `translate(${m.headTx} ${m.headTy - (m.breath - 0.5) * 2})`
        + ` rotate(${m.roll} ${px} ${py})`
        + ` translate(${m.yaw} ${m.pitch})`;
      // head + attached feature layers follow the head
      for (const id of ["layer-head", "layer-brows", "layer-eyes", "layer-pupils",
                        "layer-lids", "layer-mouth"]) {
        if (this.L[id]) this.L[id].setAttribute("transform", headT);
      }
      // hair parallax (front more, back less, slight lag baked via smaller mult)
      if (this.L["layer-hair-front"])
        this.L["layer-hair-front"].setAttribute("transform",
          `translate(${m.headTx * 0.82} ${m.headTy * 0.82}) rotate(${m.roll * 0.85} ${px} ${py}) translate(${m.yaw * 0.9} ${m.pitch * 0.85})`);
      if (this.L["layer-hair-back"])
        this.L["layer-hair-back"].setAttribute("transform",
          `translate(${m.headTx * 0.5} ${m.headTy * 0.5}) rotate(${m.roll * 0.5} ${px} ${py}) translate(${m.yaw * 0.45} ${m.pitch * 0.4})`);
      // body: breathe + micro sway, opposite-ish parallax for depth
      if (this.L["layer-body"])
        this.L["layer-body"].setAttribute("transform",
          `translate(${m.headTx * -0.15 + p.sway * 6} ${-(m.breath - 0.5) * 3}) scale(1 ${1 + (m.breath - 0.5) * 0.006})`);
      // env: gentle counter-parallax (camera feel)
      if (this.L["layer-env"])
        this.L["layer-env"].setAttribute("transform", `translate(${-m.headTx * 0.35} ${-m.headTy * 0.2})`);

      // brows
      if (this.pieces.browL) this.pieces.browL.setAttribute("transform",
        `translate(${m.browSq + p.browAsym * 3} ${m.browY - p.browAsym * 2})`);
      if (this.pieces.browR) this.pieces.browR.setAttribute("transform",
        `translate(${-m.browSq - p.browAsym * 3} ${m.browY + p.browAsym * 2})`);

      // eyelids — close over the eye as eyeOpen → 0
      const lidClose = (open) => 1 - clamp(open / 1.0, 0, 1);   // 0 open .. 1 shut
      const setLid = (el, cx, close) => {
        if (!el) return;
        el.setAttribute("transform", `translate(0 ${close * 26}) scale(1 ${1 - close * 0.15})`);
        el.style.transformOrigin = `${cx}px 300px`;
      };
      setLid(this.pieces.lidL, 238, lidClose(m.lidL));
      setLid(this.pieces.lidR, 352, lidClose(m.lidR));

      // pupils (gaze) — translate within the eye clip
      if (this.pieces.pupL) this.pieces.pupL.setAttribute("transform", `translate(${m.pupX} ${m.pupY})`);
      if (this.pieces.pupR) this.pieces.pupR.setAttribute("transform", `translate(${m.pupX} ${m.pupY})`);

      // mouth — morph the lip line + open the inner shape
      if (this.pieces.lipLine) {
        const cx = 306, y = 398;
        const curve = m.mouthCurve;               // -1 frown .. 1 smile
        const asym = (p.mouthAsym || 0) * 3;
        const w = 30 + m.mouthOpen * 4;
        const midY = y - curve * 9 - m.mouthOpen * 1.5;
        this.pieces.lipLine.setAttribute("d",
          `M ${cx - w} ${y - asym} Q ${cx} ${midY} ${cx + w} ${y + asym}`);
        if (this.pieces.lipLo) this.pieces.lipLo.setAttribute("d",
          `M ${cx - w * 0.8} ${y + 6} Q ${cx} ${y + 10 + m.mouthOpen * 8} ${cx + w * 0.8} ${y + 6}`);
        if (this.pieces.mouthInner) {
          const o = m.mouthOpen;
          this.pieces.mouthInner.setAttribute("d", o < 0.03
            ? `M ${cx - 24} ${y} Q ${cx} ${y} ${cx + 24} ${y} Z`
            : `M ${cx - 24} ${y - 1} Q ${cx} ${midY} ${cx + 24} ${y + 1} Q ${cx} ${y + 2 + o * 22} ${cx - 24} ${y - 1} Z`);
          this.pieces.mouthInner.setAttribute("opacity", Math.min(1, o * 3));
        }
      }

      // rim-light + shade overlays
      if (this.L["layer-rim"]) this.L["layer-rim"].setAttribute("opacity", (0.28 + m.rim * 0.5).toFixed(3));
      if (this.L["layer-shade"]) this.L["layer-shade"].setAttribute("opacity", clamp(m.shade, 0, 0.55).toFixed(3));
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // ImagePortraitRenderer — the DEFAULT renderer. Shows the REAL flat Eliana
  // portrait (ui/avatar/eliana_base.png) and animates ONLY whole-figure
  // motion. Never touches the pixels of the face.
  //
  //   uses    : phase, headTx/headTy, headRoll, gazeX, breath, energy,
  //             rim, shade, reducedMotion
  //   ignores : eyeOpenL/R, blink, gazeY(mostly), browRaise/Furrow/Asym,
  //             mouthOpen/Curve/Asym, pupil* — a baked image can't honour them
  //
  // Motion budget (per §3 of the asset-integration brief):
  //   IDLE      subtle breathing (≤0.6% scale), tiny vertical drift, micro sway
  //   LISTENING slightly larger "attentive" scale, a touch more motion energy
  //   THINKING  slower cadence, slight downward/settled pose bias
  //   SPEAKING  small head/body micro-motion tied to speaking energy
  //   AFFECT    motion amplitude scales gently with `energy`
  // All eased. No procedural facial features, no warp, no stretch, no lip-sync.
  // ═══════════════════════════════════════════════════════════════════════
  class ImagePortraitRenderer {
    constructor(manifest) {
      this.name = "portrait·image";
      this.kind = "image-portrait";
      this.manifest = Object.assign({}, MANIFEST_DEFAULT, manifest || {});
      // this IS the real artwork — not a procedural placeholder — but it is a
      // FLAT portrait, so the rig is not yet real.
      this.placeholder = false;
      this.rigged = false;
      this.assetTag = "base portrait";
      this.rm = false;
      this.mount = null; this.root = null; this.el = null;
      this._m = { tx: 0, ty: 0, roll: 0, scale: 1, breath: 0.5,
                  rim: 0.4, shade: 0.14, energy: 0.35, warm: 0.5, cool: 0 };
    }
    async init(mountEl) {
      this.mount = mountEl;
      const src = this.manifest.asset;
      if (!src || String(src).startsWith("generated:")) {
        throw new Error("ImagePortraitRenderer needs manifest.asset to be an image URL (got " + src + ")");
      }
      // Probe the asset: a hard error (404 / not an image) → throw so the
      // viewport falls back to a procedural renderer. A slow load is NOT a
      // failure — mount anyway and let the background-image stream in.
      const img = new Image();
      img.decoding = "async";
      await new Promise((resolve) => {
        let done = false;
        const finish = (ok, err) => {
          if (done) return; done = true;
          if (!ok) this._loadError = err || "load failed";
          resolve();
        };
        img.onload = () => { this._natW = img.naturalWidth; this._natH = img.naturalHeight; finish(true); };
        img.onerror = () => finish(false, "onerror (asset missing or not an image)");
        setTimeout(() => finish(true), 2500);   // slow network: proceed, don't fall back
        img.src = src;
      });
      if (this._loadError) throw new Error("portrait asset load failed: " + src + " (" + this._loadError + ")");

      const root = document.createElement("div");
      root.className = "avatar-portrait";
      root.dataset.asset = src;

      const fig = document.createElement("div");
      fig.className = "ap-figure";
      fig.style.backgroundImage = `url("${src}")`;

      // renderer-level LIGHT overlays — these sit ABOVE the artwork and only
      // modulate perceived lighting/depth; they never alter the PNG itself.
      //   .ap-rim   warm upper-left key light (screen blend)
      //   .ap-shade shadow-side depth / cool fill (normal blend)
      //   .ap-cool  soft cool wash for THINKING introspection (soft-light) [A4]
      const rim = document.createElement("div"); rim.className = "ap-rim";
      const shade = document.createElement("div"); shade.className = "ap-shade";
      const cool = document.createElement("div"); cool.className = "ap-cool";

      root.append(fig, shade, cool, rim);   // rim on top so the key reads
      mountEl.appendChild(root);
      this.root = root; this.el = fig;
      this.rimEl = rim; this.shadeEl = shade; this.coolEl = cool;
    }
    setReducedMotion(b) { this.rm = !!b; }
    // Swap ONLY the portrait image for a narrative mode (e.g. Eden). `url` null
    // restores the manifest's base asset. Nothing else changes — same figure
    // element, same pose contract, same CSS framing. frame() only ever sets
    // transform/opacity/filter, so a one-time backgroundImage swap sticks.
    setPortrait(url) {
      if (!this.el) return;
      const src = url || this.manifest.asset;
      this._activeAsset = src;
      this.el.style.backgroundImage = `url("${src}")`;
      if (this.root) this.root.dataset.asset = src;
    }
    destroy() {
      if (this.root && this.root.parentNode) this.root.parentNode.removeChild(this.root);
      this.root = this.el = this.rimEl = this.shadeEl = this.coolEl = null;
    }
    frame(p) {
      figureMotionFrame(this, p);
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // figureMotionFrame — the whole-figure motion + light choreography, shared
  // by every renderer that presents Eliana as ONE piece of framed artwork
  // (the flat portrait and the video portrait). Extracted verbatim from
  // ImagePortraitRenderer so the two can never drift apart: identical eased
  // translation/roll/scale, identical per-phase presence, identical rim /
  // shade / cool overlay behaviour.
  //
  // `r` is the renderer, and must expose: `_m` (its eased-state bag), `rm`,
  // `el` (the transformed figure element) and `rimEl` / `shadeEl` / `coolEl`.
  // ═══════════════════════════════════════════════════════════════════════
  function figureMotionFrame(r, p) {
    if (!r.el) return;
    const m = r._m, k = r.rm ? 0.28 : 1;
    const ez = (a, b, t) => a + (b - a) * t;
    const energy = p.energy == null ? 0.35 : p.energy;
    const phase = p.phase || "idle";

    // whole-figure translation only (A3 — amplitudes raised from the
    // perception floor to clearly readable; affect-energy band widened so
    // calm vs animated reads). The .ap-figure bleed inset (-4%/-7% ≈ 30px)
    // absorbs this with room to spare; a hard PNG edge is never revealed.
    const amp = k * lerp(0.50, 1.80, clamp(energy));
    m.tx     = ez(m.tx,    (p.headTx * 9.0 + (p.gazeX || 0) * 4.0) * amp, 0.055);
    // A6: the breath's vertical lift, raised to take over from the scale above.
    m.ty     = ez(m.ty,    (p.headTy * 7.0 - (p.breath - 0.5) * 13.0) * amp, 0.06);
    m.roll   = ez(m.roll,  (p.headRoll || 0) * 1.7 * amp, 0.045);
    m.breath = ez(m.breath, p.breath == null ? 0.5 : p.breath, 0.07);
    m.energy = ez(m.energy, clamp(energy), 0.04);
    m.rim    = ez(m.rim,   p.rim == null ? 0.4 : p.rim, 0.05);
    m.shade  = ez(m.shade, p.shade == null ? 0.14 : p.shade, 0.05);
    m.warm   = ez(m.warm,  p.warmthGlow == null ? 0.5 : p.warmthGlow, 0.03);
    m.cool   = ez(m.cool,  p.coolLight == null ? 0 : p.coolLight, 0.035);

    // per-phase "presence" scale + its own settle time (A2) — snaps to
    // attention when listening, sinks back slowly into thinking, gentle life
    // when speaking. Spread widened from ±0.6% to ±1.0% so the four states
    // read distinctly; still well within the .ap-figure bleed inset.
    const psRaw      = phase === "listening" ? 1.020
                     : phase === "thinking"  ? 0.990
                     : phase === "speaking"  ? 1.008 : 1.000;
    // reduced motion: keep a faint state-scale for legibility, not the full ±1%
    const phaseScale = r.rm ? 1 + (psRaw - 1) * 0.4 : psRaw;
    const scaleTau   = phase === "listening" ? 0.090
                     : phase === "thinking"  ? 0.022
                     : phase === "speaking"  ? 0.055 : 0.032;
    // A6: this scale was the "camera zoom" tell. The artwork is ONE opaque
    // image — her AND the room behind her — so scaling it moves the background
    // too, and with the pivot at her waist the top of the frame travelled ~7px
    // per breath while her waist travelled 0. That differential is exactly the
    // cue the eye reads as a camera push. Cut to a third: enough to suggest a
    // chest swelling, below the threshold where the background gives it away.
    // The lift now carries the breath instead (see m.ty above) — a uniform
    // translate has no differential, so it does not read as a zoom.
    const breatheAmp = r.rm ? 0.0006 : 0.0035;
    const target = phaseScale * (1 + (m.breath - 0.5) * breatheAmp);
    m.scale = ez(m.scale, target, r.rm ? 0.02 : scaleTau);

    r.el.style.transform =
      `translate3d(${m.tx.toFixed(2)}px, ${m.ty.toFixed(2)}px, 0)`
      + ` rotate(${(m.roll * 0.7).toFixed(3)}deg)`
      + ` scale(${m.scale.toFixed(4)})`;

    // ── cinematic light choreography (A4) ── the key light + shadow are
    // no longer near-static: the warm key breathes with her, opens on
    // LISTENING, tracks voice energy on SPEAKING, and cools + recedes into a
    // soft introspective wash on THINKING. Overlays only — never the pixels.
    const par = r.rm ? 0 : 1;
    const bSwell = r.rm ? 0 : (m.breath - 0.5);   // -0.5..0.5, 0 under rm
    // restrained counter-parallax (A3) + a breath-linked swell of the light
    // pool (A4): the key expands a hair as she inhales.
    r.rimEl.style.transform =
      `translate3d(${(-m.tx * 0.22 * par).toFixed(2)}px, ${(-m.ty * 0.16 * par).toFixed(2)}px, 0)`
      + ` scale(${(1 + bSwell * 0.03).toFixed(4)})`;
    r.shadeEl.style.transform =
      `translate3d(${(m.tx * 0.12 * par).toFixed(2)}px, ${(m.ty * 0.09 * par).toFixed(2)}px, 0)`;
    r.coolEl.style.transform =
      `translate3d(${(-m.tx * 0.10 * par).toFixed(2)}px, ${(m.ty * 0.06 * par).toFixed(2)}px, 0)`;

    // warm key opacity — base + intent + a live breath shimmer + speaking energy.
    const rimO = 0.04 + m.rim * 0.13 + bSwell * 0.018
                 + (phase === "speaking" ? (p.audioLevel || 0) * 0.06 : 0);
    r.rimEl.style.opacity = clamp(rimO, 0, 0.24).toFixed(3);
    // warm/cool cast on the key: warmer + a touch more saturated when she is
    // warm / speaking; paler and cooler (hue toward silver) on THINKING.
    r.rimEl.style.filter =
      `saturate(${(1 + (m.warm - 0.5) * 0.5 - m.cool * 0.35).toFixed(3)}) `
      + `hue-rotate(${(-m.cool * 10).toFixed(1)}deg) `
      + `brightness(${(1 + (m.warm - 0.5) * 0.12 - m.cool * 0.10).toFixed(3)})`;

    // shadow-side depth — deepens with guardedness/tension + THINKING.
    r.shadeEl.style.opacity = clamp(0.09 + m.shade * 0.26, 0, 0.44).toFixed(3);
    // cool introspective wash — essentially only present on THINKING / low energy.
    r.coolEl.style.opacity = clamp(m.cool * 0.17, 0, 0.17).toFixed(3);
  }

  // ═══════════════════════════════════════════════════════════════════════
  // VideoPortraitRenderer — the expressive renderer (?renderer=video, or set
  // manifest.kind to "video-portrait" once the loops exist).
  //
  // A short seamless video loop per emotional state, cross-faded as her affect
  // moves. Why this and not a rig: what reads as "not alive" on a still portrait
  // is the absence of blinking and micro-motion, and no 2D rig on a photoreal
  // baked image produces those convincingly — deforming a photoreal face with
  // layer transforms is the steepest part of the uncanny valley. A generated
  // loop has real blinks, saccades and settling motion because the frames were
  // generated together, and nothing is being bent.
  //
  // It reuses figureMotionFrame(), so the breath-linked scale, per-phase
  // presence and rim/shade/cool light choreography are IDENTICAL to the flat
  // portrait — the loop supplies the face, the shared code supplies the body
  // language and the lighting. Same pose contract, same CSS, same overlays.
  //
  // Degrades honestly: if a state has no loop it falls back to neutral, and if
  // the neutral loop itself will not load, init() throws so AvatarViewport's
  // chain drops to ImagePortraitRenderer — exactly what ships today.
  // ═══════════════════════════════════════════════════════════════════════
  class VideoPortraitRenderer {
    constructor(manifest) {
      this.name = "portrait·video";
      this.kind = "video-portrait";
      this.manifest = Object.assign({}, MANIFEST_DEFAULT, manifest || {});
      this.cfg = this.manifest.video_portrait || {};
      this.placeholder = false;
      this.rigged = false;
      this.assetTag = "video portrait";
      this.rm = false;
      this.mount = null; this.root = null; this.el = null;
      this.rimEl = null; this.shadeEl = null; this.coolEl = null;
      this.stillEl = null;          // narrative-mode override (see setPortrait)
      this.layers = [];             // the two <video>s we cross-fade between
      this.front = 0;               // index of the one currently visible
      this.state = null;            // emotional state on screen
      this.pendingState = null;     // one currently loading
      // same eased-state bag figureMotionFrame expects from the flat renderer
      this._m = { tx: 0, ty: 0, roll: 0, scale: 1, breath: 0.5,
                  rim: 0.4, shade: 0.14, energy: 0.35, warm: 0.5, cool: 0 };
    }

    // A state's loop URL, or null when that state has no asset authored yet.
    _src(state) {
      const file = (this.cfg.states || {})[state];
      if (!file) return null;
      return String(file).startsWith("/") ? file : (this.cfg.base || "") + file;
    }

    _mkVideo() {
      const v = document.createElement("video");
      v.className = "ap-video";
      v.muted = true;            // required, or the browser blocks autoplay
      v.defaultMuted = true;
      v.loop = true;
      v.playsInline = true;
      v.preload = "auto";
      v.setAttribute("muted", "");
      v.setAttribute("playsinline", "");
      return v;
    }

    // Resolve once the element has enough of the file to show a frame. Rejects
    // on a real error or if it simply never arrives — a black rectangle where
    // her portrait should be is worse than falling back to the still image.
    _load(video, src, timeoutMs) {
      return new Promise((resolve, reject) => {
        let done = false;
        const finish = (ok, why) => {
          if (done) return;
          done = true;
          video.removeEventListener("loadeddata", onData);
          video.removeEventListener("error", onErr);
          ok ? resolve() : reject(new Error(why));
        };
        const onData = () => finish(true);
        const onErr = () => finish(false, "decode/network error on " + src);
        video.addEventListener("loadeddata", onData);
        video.addEventListener("error", onErr);
        setTimeout(() => finish(false, "timed out loading " + src), timeoutMs || 6000);
        video.src = src;
        video.load();
      });
    }

    async init(mountEl) {
      this.mount = mountEl;
      const first = this._src("neutral");
      if (!first) {
        throw new Error("VideoPortraitRenderer needs manifest.video_portrait.states.neutral "
                        + "(none declared — see ui/avatar/manifest.json)");
      }
      const probe = this._mkVideo();
      if (probe.canPlayType && !probe.canPlayType("video/webm") && !probe.canPlayType("video/mp4")) {
        throw new Error("this browser plays neither webm nor mp4");
      }
      // Probing BEFORE building any DOM means a failure leaves the mount clean
      // for whichever renderer the viewport falls back to.
      await this._load(probe, first);

      const root = document.createElement("div");
      root.className = "avatar-portrait";
      root.dataset.asset = first;

      // The transformed element is a WRAPPER, not the video itself, so the two
      // loops cross-fade inside a single moving frame — figureMotionFrame only
      // ever touches this one node.
      const fig = document.createElement("div");
      fig.className = "ap-figure ap-figure-video";

      const a = probe;                 // already loaded — reuse it, don't refetch
      const b = this._mkVideo();
      a.style.opacity = "1";
      fig.append(a, b);
      this.layers = [a, b];
      this.front = 0;
      this.state = "neutral";

      const rim = document.createElement("div"); rim.className = "ap-rim";
      const shade = document.createElement("div"); shade.className = "ap-shade";
      const cool = document.createElement("div"); cool.className = "ap-cool";

      root.append(fig, shade, cool, rim);
      mountEl.appendChild(root);
      this.root = root; this.el = fig;
      this.rimEl = rim; this.shadeEl = shade; this.coolEl = cool;

      if (!this.rm) a.play().catch(() => {});   // autoplay can still be refused
    }

    // Bring `state` up on the back layer, then swap. Kept on the back layer
    // until it can actually paint, so a switch never flashes black.
    _switchTo(state) {
      if (state === this.state || state === this.pendingState) return;
      const src = this._src(state);
      if (!src) {                                  // not authored yet
        if (this.state !== "neutral") this._switchTo("neutral");
        return;
      }
      this.pendingState = state;
      const back = this.layers[1 - this.front];
      this._load(back, src).then(() => {
        if (this.pendingState !== state || !this.el) return;   // superseded
        if (!this.rm) back.play().catch(() => {});
        back.style.opacity = "1";
        this.layers[this.front].style.opacity = "0";
        this.front = 1 - this.front;
        this.state = state;
        this.pendingState = null;
        if (this.root) this.root.dataset.asset = src;
        if (this.rm) this._pauseAll();
      }).catch(() => {
        // leave whatever is on screen; try nothing clever
        if (this.pendingState === state) this.pendingState = null;
      });
    }

    _pauseAll() { for (const v of this.layers) { try { v.pause(); } catch (_) {} } }

    setReducedMotion(b) {
      this.rm = !!b;
      if (!this.layers.length) return;
      // A paused video holds its current frame, which IS the poster — so
      // reduced motion genuinely stops her rather than merely slowing her.
      if (this.rm) this._pauseAll();
      else if (!this.stillEl) this.layers[this.front].play().catch(() => {});
    }

    // Narrative-mode portrait override (the Eden variant). A still image cannot
    // be a loop, so it is laid over the video and the loops are paused; passing
    // null lifts it and playback resumes.
    setPortrait(url) {
      if (!this.el) return;
      if (url) {
        if (!this.stillEl) {
          this.stillEl = document.createElement("div");
          this.stillEl.className = "ap-still";
          this.el.appendChild(this.stillEl);
        }
        this.stillEl.style.backgroundImage = `url("${url}")`;
        this.stillEl.style.opacity = "1";
        this._pauseAll();
        if (this.root) this.root.dataset.asset = url;
      } else if (this.stillEl) {
        this.stillEl.remove();
        this.stillEl = null;
        if (!this.rm) this.layers[this.front].play().catch(() => {});
      }
    }

    destroy() {
      this._pauseAll();
      for (const v of this.layers) { try { v.removeAttribute("src"); v.load(); } catch (_) {} }
      this.layers = [];
      if (this.root && this.root.parentNode) this.root.parentNode.removeChild(this.root);
      this.root = this.el = this.rimEl = this.shadeEl = this.coolEl = this.stillEl = null;
    }

    frame(p) {
      if (!this.el) return;
      // Only change face while she is SETTLED. Her committed affect arrives
      // after a reply finishes, so mid-turn the emotion on hand is the previous
      // one — swapping loops on it would have her change expression in the
      // middle of her own sentence. Holding until composure recovers means the
      // new face appears just as the exchange lands on her, which is both the
      // honest moment and the natural-looking one.
      if ((p.composure == null ? 1 : p.composure) > 0.8) {
        this._switchTo(stateFor(p.expression, p.expressionIntensity));
      }
      figureMotionFrame(this, p);
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // CanvasNoirRenderer — debug / fallback only (?renderer=canvas). Stylised.
  // ═══════════════════════════════════════════════════════════════════════
  class CanvasNoirRenderer {
    constructor() {
      this.name = "canvas·noir(debug)"; this.kind = "canvas"; this.rm = false;
      this.placeholder = true; this.rigged = false; this.assetTag = "placeholder";
    }
    init(mountEl) {
      this.mount = mountEl;
      this.canvas = document.createElement("canvas");
      this.canvas.className = "avatar-canvas";
      this.canvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;display:block";
      mountEl.appendChild(this.canvas);
      this.ctx = this.canvas.getContext("2d");
      this._resize();
      this._onR = () => this._resize(); window.addEventListener("resize", this._onR);
    }
    setReducedMotion(b) { this.rm = !!b; }
    destroy() { window.removeEventListener("resize", this._onR); if (this.canvas.parentNode) this.canvas.parentNode.removeChild(this.canvas); }
    _resize() {
      const r = this.mount.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.canvas.width = Math.max(1, r.width * dpr | 0);
      this.canvas.height = Math.max(1, r.height * dpr | 0);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this._w = r.width; this._h = r.height;
    }
    frame(p) {
      const ctx = this.ctx, w = this._w, h = this._h; if (!w) return;
      ctx.clearRect(0, 0, w, h);
      const cx = w * 0.5, cy = h * 0.58, u = Math.min(w * 0.6, h * 0.44);
      const g = ctx.createRadialGradient(cx - u * 0.5, cy - u * 0.6, u * 0.1, cx, cy, u * 1.6);
      g.addColorStop(0, "rgba(201,162,75,0.14)"); g.addColorStop(0.5, "rgba(60,48,30,0.05)"); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
      ctx.save();
      ctx.translate(cx + p.headTx * 8, cy + p.headTy * 6 - (p.breath - 0.5) * u * 0.02);
      ctx.rotate(p.headRoll * 0.12);
      const hw = u * 0.6, hh = u * 0.78;
      ctx.fillStyle = "#0c0b0a";
      ctx.beginPath(); ctx.ellipse(0, u * 0.75, u * 1.1, u * 0.55, 0, 0, Math.PI); ctx.fill();
      ctx.fillStyle = "#0a0908";
      ctx.beginPath(); ctx.ellipse(0, -u * 0.05, hw * 1.18, hh * 1.12, 0, 0, Math.PI * 2); ctx.fill();
      const fg = ctx.createLinearGradient(-hw, -hh, hw * 0.6, hh);
      fg.addColorStop(0, "#2a2016"); fg.addColorStop(0.5, "#20160e"); fg.addColorStop(1, "#120c08");
      ctx.fillStyle = fg;
      ctx.beginPath();
      ctx.moveTo(0, -hh);
      ctx.bezierCurveTo(hw, -hh * 0.9, hw, hh * 0.4, hw * 0.45, hh * 0.85);
      ctx.quadraticCurveTo(0, hh * 1.02, -hw * 0.45, hh * 0.85);
      ctx.bezierCurveTo(-hw, hh * 0.4, -hw, -hh * 0.9, 0, -hh);
      ctx.fill();
      ctx.strokeStyle = `rgba(230,199,120,${0.3 + p.rim * 0.4})`; ctx.lineWidth = 2.4;
      ctx.shadowColor = "rgba(201,162,75,0.5)"; ctx.shadowBlur = 8;
      ctx.beginPath(); ctx.moveTo(-hw * 0.6, -hh * 0.6);
      ctx.bezierCurveTo(-hw * 1.0, -hh * 0.1, -hw * 0.85, hh * 0.5, -hw * 0.38, hh * 0.8);
      ctx.stroke(); ctx.shadowBlur = 0;
      const eo = clamp(p.eyeOpen, 0, 1.3);
      for (const s of [-1, 1]) {
        const ex = s * hw * 0.4, ey = -hh * 0.04;
        ctx.fillStyle = "#0f0a06";
        ctx.beginPath(); ctx.ellipse(ex, ey, hw * 0.16, hh * 0.07 * Math.max(0.05, eo), 0, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#5c4622";
        ctx.beginPath(); ctx.arc(ex + p.gazeX * hw * 0.05, ey + p.gazeY * hh * 0.03, hw * 0.055 * Math.max(0.2, eo), 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = "#0c0805"; ctx.lineWidth = hh * 0.04; ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(ex - s * hw * 0.18, ey - hh * 0.16 - p.browRaise * hh * 0.07);
        ctx.quadraticCurveTo(ex, ey - hh * 0.2 - p.browRaise * hh * 0.07, ex + s * hw * 0.18, ey - hh * 0.13);
        ctx.stroke();
      }
      const mY = hh * 0.4, mW = hw * 0.32;
      ctx.strokeStyle = "#0b0806"; ctx.lineWidth = hh * 0.026; ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(-mW, mY); ctx.quadraticCurveTo(0, mY - p.mouthCurve * hh * 0.09 - p.mouthOpen * hh * 0.04, mW, mY);
      ctx.stroke();
      if (p.mouthOpen > 0.05) {
        ctx.fillStyle = "rgba(15,7,6,0.9)";
        ctx.beginPath(); ctx.ellipse(0, mY + p.mouthOpen * hh * 0.05, mW * 0.7, p.mouthOpen * hh * 0.11, 0, 0, Math.PI * 2); ctx.fill();
      }
      ctx.restore();
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // AvatarViewport — owns the mount element, RAF, controller, renderer swap.
  // ═══════════════════════════════════════════════════════════════════════
  class AvatarViewport {
    constructor(mountEl, opts = {}) {
      this.mount = mountEl;
      this.controller = new AvatarController(null);
      this._raf = 0; this._last = performance.now();
      this._loop = this._loop.bind(this);
      this.renderer = null;
      this._pendingRM = false;
      this._ready = null;
      const override = opts.renderer || (new URLSearchParams(location.search)).get("renderer");
      this._manifest = opts.manifest || window.ElianaAvatarManifest || null;
      // default is chosen from the manifest kind; ?renderer= forces one.
      const kind = override || (this._manifest && this._manifest.kind) || "image-portrait";
      this._ready = this._boot(kind, this._manifest);
    }
    _make(kind, manifest) {
      if (kind === "canvas") return new CanvasNoirRenderer();
      if (kind === "svg" || kind === "layered" || kind === "svg-layered")
        return new LayeredSvgRenderer(manifest);
      if (kind === "video" || kind === "video-portrait")
        return new VideoPortraitRenderer(manifest);
      return new ImagePortraitRenderer(manifest);
    }
    async _boot(kind, manifest) {
      // primary → the real flat portrait → procedural SVG rig stand-in → canvas
      // debug. Each fallback is self-contained so a bad asset path can never
      // leave the stage empty. The flat-portrait step matters: when the video
      // loops are missing or unplayable we want the artwork that ships today,
      // not a procedural drawing of her.
      const chain = [
        [kind, manifest],
        ["image-portrait", manifest],
        ["svg", { asset: "generated:eliana-noir-v1", placeholder: true, kind: "svg" }],
        ["canvas", null],
      ].filter((step, i, all) => i === 0 || step[0] !== all[0][0]);
      let r = null, used = 0;
      for (let i = 0; i < chain.length; i++) {
        try {
          r = this._make(chain[i][0], chain[i][1]);
          await r.init(this.mount);
          used = i;
          break;
        } catch (e) {
          console.warn("[avatar] renderer '" + chain[i][0] + "' failed: "
                       + (e && e.message || e) + (i < chain.length - 1 ? " — trying fallback" : ""));
          if (r && r.destroy) { try { r.destroy(); } catch (_) {} }
          r = null;
        }
      }
      if (!r) { console.error("[avatar] all renderers failed"); return; }
      this._fallback = used > 0;
      r.setReducedMotion(this._pendingRM);
      this.renderer = r;
      this.controller.setRenderer(r);
      if (this._pendingPortrait && r.setPortrait) r.setPortrait(this._pendingPortrait);
      this.start();
    }
    start() { if (!this._raf) { this._last = performance.now(); this._raf = requestAnimationFrame(this._loop); } }
    stop() { cancelAnimationFrame(this._raf); this._raf = 0; }
    _loop(now) {
      const dt = Math.max(0.001, (now - this._last) / 1000); this._last = now;
      const pose = this.controller.update(dt);
      if (this.renderer) this.renderer.frame(pose);
      this._raf = requestAnimationFrame(this._loop);
    }
    // public API — the rest of the app only uses these
    setState(s) { this.controller.setState(s); }
    setAudioLevel(x) { this.controller.setAudioLevel(x); }
    setReducedMotion(b) { this._pendingRM = !!b; this.controller.setReducedMotion(b); if (this.renderer) this.renderer.setReducedMotion(b); }
    // Narrative-mode portrait swap. Passthrough to the active renderer if it
    // supports it (ImagePortraitRenderer does); no-op on the SVG/canvas
    // fallbacks. `url` null restores the base portrait.
    setPortrait(url) {
      this._pendingPortrait = url || null;
      if (this.renderer && this.renderer.setPortrait) this.renderer.setPortrait(url || null);
    }
    async swapRenderer(renderer) {
      if (this.renderer && this.renderer.destroy) this.renderer.destroy();
      if (renderer.init) await renderer.init(this.mount);
      renderer.setReducedMotion(this._pendingRM);
      this.renderer = renderer; this.controller.setRenderer(renderer);
    }
    get rendererName() { return (this.renderer && this.renderer.name) + (this._fallback ? " (fallback)" : ""); }
    // procedural stand-in still on screen (SVG/canvas) — true placeholder art
    get isPlaceholder() { return !this.renderer || this.renderer.placeholder !== false; }
    // real Eliana artwork but not yet an independently-controllable rig
    get isRigged() { return !!(this.renderer && this.renderer.rigged); }
    // short honest label for the UI ("base portrait" / "placeholder" / …)
    get assetTag() {
      if (!this.renderer) return "no renderer";
      if (this.renderer.assetTag) return this.renderer.assetTag;
      return this.renderer.placeholder === false ? "" : "placeholder";
    }
  }

  global.ElianaAvatar = {
    AvatarViewport, AvatarController,
    ImagePortraitRenderer, VideoPortraitRenderer, LayeredSvgRenderer, CanvasNoirRenderer,
    buildElianaPlaceholderSVG, figureMotionFrame,
    EXPR, EMOTION_STATE, stateFor, MANIFEST_DEFAULT,
  };
})(window);
