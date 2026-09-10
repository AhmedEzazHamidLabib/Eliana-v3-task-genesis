"""
Genesis scene — the first persistent post-Panel-16 gameplay scene (presentation
layer only). No API calls.

2026-09-08 revision: the scene is now ONE flattened hero image
(beat1_scene.png — both figures + environment composited by the generator),
rendered through the SAME AvatarViewport / ImagePortraitRenderer the normal
chat portrait uses, so the idle "breathing" is the eliana_base.png treatment
pointed at this asset. No 3-layer compositing, no per-character animation, no
colour-grade / contact-shadow pass.

Structural checks:
  - beat1_scene.png exists at its final path and is a real opaque photo.
  - hud_reference.png is NEVER referenced by the runtime files (reference only).
  - #genesis markup = #g-scene (image mount) -> #g-atmos -> #g-hud -> dialogue,
    with NO leftover 3-layer ids (g-bg / g-adam / g-eliana / g-fx / g-*-img).
  - app.js drives it from a generically-named beat config (GENESIS_BEATS /
    currentBeat / GENESIS_SCENE_META) whose beat shape is {scene}, NOT the old
    {bg, adam, eliana} — clean removal, one shape only.
  - the scene reuses AvatarViewport / ImagePortraitRenderer (image-portrait)
    for idle motion — no bespoke per-character keyframe animation, no
    emotion->pose / affect->asset wiring.
  - reduced motion is honoured via AvatarViewport.setReducedMotion(_reduceMotion).
  - .g-atmos overlay present; .chat-card dialogue box still reused/restyled.
  - the collapsible state panel is reused (#right-live / renderPanels), not
    rebuilt; the collapse behavior is the same #app[data-eden-panels] toggle.
  - the existing Eden backend routing / entry-exit is untouched.

Run:  .venv/Scripts/python.exe test_genesis_scene.py
"""
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent
fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


A = REPO / "ui" / "genesis_game_assets"
IDX = (REPO / "ui" / "index.html").read_text(encoding="utf-8")
CSS = (REPO / "ui" / "styles.css").read_text(encoding="utf-8")
APP = (REPO / "ui" / "app.js").read_text(encoding="utf-8")
AVATAR = (REPO / "ui" / "avatar.js").read_text(encoding="utf-8")

# -- 1. the single hero image + reference asset --------------------------
print("\n-- assets --")
scene = A / "characters" / "beat1_scene.png"
ref = A / "reference" / "hud_reference.png"
check("beat1_scene.png exists", scene.exists(), str(scene.relative_to(REPO)))
check("hud_reference.png exists (design reference)", ref.exists())
try:
    from PIL import Image
    im = Image.open(scene)
    check("beat1_scene.png is a real opaque photo (RGB, no alpha)", im.mode == "RGB", im.mode)
    check("beat1_scene.png is landscape / ~16:9", im.width > im.height * 1.4,
          f"{im.width}x{im.height}")
except ImportError:
    print("  (PIL not available — skipping pixel checks)")

# -- 2. hud_reference is reference-only, never rendered -----------------
print("\n-- reference-only --")
for fn, txt in (("index.html", IDX), ("styles.css", CSS), ("app.js", APP)):
    rendered = bool(re.search(r"url\([^)]*hud_reference", txt)) or bool(
        re.search(r"src[=:][^,;\n]{0,40}hud_reference", txt))
    check(f"hud_reference.png is never RENDERED by {fn} (comments ok)", not rendered)

# -- 3. markup: single-image scene, no 3-layer leftovers ----------------
print("\n-- #genesis markup --")
check("#genesis container present", 'id="genesis"' in IDX)
check("#g-scene image mount present", 'id="g-scene"' in IDX)
check("#g-atmos overlay present", 'id="g-atmos"' in IDX)
for el in ("g-hud", "g-leave", "g-panel-tab"):
    check(f"  element #{el}", f'id="{el}"' in IDX)
check("HUD header has chapter / daytime / place spans",
      all(x in IDX for x in ('id="g-hud-chapter"', 'id="g-hud-daytime"', 'id="g-hud-place"')))
# NO leftover 3-layer ids anywhere in the runtime files
STALE = ("g-bg", "g-fx", "g-adam", "g-eliana", "g-adam-img", "g-eliana-img",
         "g-godray", "g-haze", "g-char", "--g-grade", "--g-par", "genesisParallax")
for tok in STALE:
    hits = [f for f, t in (("index.html", IDX), ("styles.css", CSS), ("app.js", APP)) if tok in t]
    check(f"no leftover '{tok}' in runtime files", not hits, ",".join(hits))
for kf in ("g-drift-a", "g-drift-b", "g-breath-a", "g-breath-b", "g-kenburns"):
    check(f"old @keyframes {kf} removed", f"@keyframes {kf}" not in CSS)

# -- 4. beat config: {scene} only, generic, no emotion->pose ------------
print("\n-- beat config (generic; {scene} shape only) --")
check("GENESIS_BEATS config object in app.js", "GENESIS_BEATS" in APP)
check("currentBeat selector (fixed now, swappable later)",
      "currentBeat" in APP and 'currentBeat = "beat1"' in APP)
check("GENESIS_SCENE_META is a config constant (HUD text not inlined in markup)",
      "GENESIS_SCENE_META" in APP)
check("beat shape is {scene} — beat1 maps straight to a scene image",
      re.search(r"GENESIS_BEATS\s*=\s*\{\s*beat1\s*:\s*\{\s*scene\s*:", APP) is not None)
check("NO leftover {bg, adam, eliana} beat shape",
      not re.search(r"beat\.(bg|adam|eliana)\b", APP)
      and not re.search(r"GENESIS_BEATS[\s\S]{0,300}\b(adam|eliana)\s*:", APP))
_app_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", APP, flags=re.S))
check("NO emotion->pose / affect->asset mapping in the scene CODE (comments ok)",
      not re.search(r"(emotion|affect|primary_emotion|expression)\s*[\.\[(].*?(setPortrait|scene|beat[12])",
                    _app_code, re.I))
check("genesisAvatar is fed a fixed idle state, not live affect",
      re.search(r'genesisAvatar[\s\S]{0,400}setState\(\s*\{\s*phase:\s*["\']idle', APP) is not None
      or re.search(r'setState\(\s*\{\s*phase:\s*["\']idle["\'],\s*expression:\s*["\']neutral', APP) is not None)
check("NO ACT / OBSERVE / ITEMS / quest adventure-game UI added",
      # item 4 (2026-09-09) added an Eden BEAT OBJECTIVE HUD line (#g-objective) —
      # that is authorised. Still no adventure-game verb UI / rejected beat engine.
      not re.search(r"\b(ACT|OBSERVE|ITEMS|quest|BEAT_REGISTRY)\b", IDX))

# -- 5. reuse of the existing avatar renderer for idle motion ----------
print("\n-- idle motion via the reused ImagePortraitRenderer --")
check("scene mounts an AvatarViewport (image-portrait renderer)",
      "AvatarViewport" in APP and "image-portrait" in APP
      and re.search(r'new\s+window\.ElianaAvatar\.AvatarViewport\(\s*mount', APP) is not None)
check("the hero image is passed as the renderer's asset",
      re.search(r"asset:\s*GENESIS_BEATS\[currentBeat\]\.scene", APP) is not None)
check("ImagePortraitRenderer really does whole-figure breath/scale motion",
      "breatheAmp" in AVATAR and "class ImagePortraitRenderer" in AVATAR)
check("no bespoke per-character @keyframes animation for the scene",
      not re.search(r"@keyframes g-(drift|breath|kenburns)", CSS))
check("reduced motion honoured via setReducedMotion(_reduceMotion)",
      "_reduceMotion" in APP and "setReducedMotion(_reduceMotion)" in APP)
check("grain is disabled under prefers-reduced-motion",
      re.search(r"prefers-reduced-motion[\s\S]{0,120}\.g-atmos::after\{\s*display:none", CSS) is not None)

# -- 6. overlay + dialogue box reuse ----------------------------------
print("\n-- .g-atmos overlay + dialogue box --")
check(".g-atmos vignette overlay defined", '.g-atmos{' in CSS.replace(" ", "") or '.g-atmos {' in CSS
      or re.search(r"\.g-atmos\s*\{", CSS) is not None)
check("dialogue box = the existing .chat-card, restyled (not a new component)",
      '#app[data-eden="1"] .chat-card{' in CSS)
check("portrait key-light overlays: decision recorded in a comment",
      "ap-rim" in CSS and "ap-shade" in CSS)

# -- 7. state panel REUSED, not rebuilt ------------------------------
print("\n-- state panel reuse --")
check("floating card = the existing .col-right (restyled, not a new component)",
      '#app[data-eden="1"] .col-right{' in CSS and "position:fixed" in CSS)
check("live panels (#right-live) unchanged in markup",
      'id="right-live"' in IDX and "renderPanels" in APP)
check("collapse uses the same #app[data-eden-panels] state as before",
      "data-eden-panels" in CSS and "app.dataset.edenPanels" in APP)
check("collapse is pure show/hide — renderPanels still runs (no data gated on it)",
      "togglePanelsCollapsed" in APP and "renderPanels" in APP)

# -- 8. backend routing / entry-exit untouched ----------------------
print("\n-- backend + entry/exit preserved --")
EXE = (REPO / "executor.py").read_text(encoding="utf-8")
UI = (REPO / "eliana_ui.py").read_text(encoding="utf-8")
check("/api/eden/enter + /api/eden/exit routes still present",
      "/api/eden/enter" in UI and "/api/eden/exit" in UI)
check("turn.eden routing still in executor (Grok + EDEN framing)", "turn.eden" in EXE)
check("cutscene ?enter=eden handoff still present",
      '"/?enter=eden"' in (REPO / "ui/genesis_cutscene/cutscene.js").read_text(encoding="utf-8"))
check("Leave affordance calls the existing edenExit (back to V-Model)",
      'id="g-leave"' in IDX
      and re.search(r'"#g-leave"[\s\S]{0,80}edenExit', APP) is not None)

print()
if fails:
    print(f"{fails} FAILURE(S)")
    sys.exit(1)
print("ALL PASS")
