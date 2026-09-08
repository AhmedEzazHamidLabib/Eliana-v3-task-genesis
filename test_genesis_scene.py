"""
Genesis scene — the first persistent post-Panel-16 gameplay scene (presentation
layer only). No API calls.

Structural checks:
  - the four game assets exist at their final subfolder paths, and the two
    character PNGs + background are real (character PNGs have a genuine alpha
    channel; the background is opaque).
  - hud_reference.png is NEVER referenced by the runtime files (reference only).
  - #genesis scene markup exists with the layer order bg -> fx -> adam ->
    eliana -> hud -> (dialogue/leave), and the two character layers are TWO
    independent elements (not one flattened asset).
  - app.js drives it from a generically-named beat config (GENESIS_BEATS /
    currentBeat / GENESIS_SCENE_META) — not hardcoded to the beat1 filenames
    in the render path — and there is NO emotion->pose / affect->asset wiring.
  - styles.css gives the two characters DIFFERENT idle-animation periods and
    a prefers-reduced-motion freeze.
  - the collapsible state panel is reused (#right-live / renderPanels), not
    rebuilt; the collapse behavior is the same #app[data-eden-panels] toggle.
  - the existing Eden backend routing / entry-exit is untouched.

Run:  .venv/Scripts/python.exe test_genesis_scene.py
"""
import json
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

# -- 1. assets at final paths ----------------------------------------------
print("\n-- assets --")
paths = {
    "bg":     A / "backgrounds" / "bg_riverbank.png",
    "adam":   A / "characters" / "beat1_adam.png",
    "eliana": A / "characters" / "beat1_eliana.png",
    "ref":    A / "reference" / "hud_reference.png",
}
for k, p in paths.items():
    check(f"{k} asset exists at {p.relative_to(REPO)}", p.exists())

try:
    from PIL import Image
    import numpy as np
    im_a = Image.open(paths["adam"]); im_e = Image.open(paths["eliana"]); im_bg = Image.open(paths["bg"])
    check("adam PNG has a real alpha channel (RGBA)", im_a.mode == "RGBA")
    check("eliana PNG has a real alpha channel (RGBA)", im_e.mode == "RGBA")
    if im_a.mode == "RGBA":
        aa = np.array(im_a.getchannel("A"))
        # corners genuinely transparent + RGB zeroed under alpha 0 (proper cutout)
        corners = np.concatenate([aa[:100, :100].ravel(), aa[:100, -100:].ravel()])
        check("adam: corner region is mostly transparent (alpha 0)", (corners == 0).mean() > 0.5,
              f"{(corners == 0).mean():.2f}")
        rgb_a = np.array(im_a.convert("RGB"))
        if (aa == 0).any():
            check("adam: RGB is zeroed under fully-transparent pixels (real cutout, not baked checkerboard)",
                  rgb_a[aa == 0].max() == 0)
    check("bg_riverbank flattened to opaque (RGB, no alpha channel)", im_bg.mode == "RGB")
except ImportError:
    print("  (PIL not available — skipping pixel checks)")

# -- 2. hud_reference is reference-only, never rendered --------------------
print("\n-- reference-only --")
for fn, txt in (("index.html", IDX), ("styles.css", CSS), ("app.js", APP)):
    # a comment mentioning the reference is fine; being loaded as an image is not
    rendered = bool(re.search(r"url\([^)]*hud_reference", txt)) or bool(re.search(r"src[=:][^,;\n]{0,40}hud_reference", txt))
    check(f"hud_reference.png is never RENDERED by {fn} (comments ok)", not rendered)

# -- 3. scene markup + layer order ----------------------------------------
print("\n-- #genesis markup --")
check("#genesis container present", 'id="genesis"' in IDX)
for el in ("g-bg", "g-fx", "g-adam", "g-eliana", "g-hud", "g-leave", "g-panel-tab"):
    check(f"  layer/element #{el}", f'id="{el}"' in IDX)
# adam layer must appear before eliana layer (back-to-front paint order)
check("adam layer is declared before eliana layer",
      IDX.index('id="g-adam"') < IDX.index('id="g-eliana"'))
check("bg/fx declared before the character layers",
      IDX.index('id="g-bg"') < IDX.index('id="g-adam"')
      and IDX.index('id="g-fx"') < IDX.index('id="g-adam"'))
check("two INDEPENDENT character <img> elements (not one flattened asset)",
      'id="g-adam-img"' in IDX and 'id="g-eliana-img"' in IDX)
check("HUD header has chapter / daytime / place spans",
      all(x in IDX for x in ('id="g-hud-chapter"', 'id="g-hud-daytime"', 'id="g-hud-place"')))

# -- 4. generic beat config, no emotion->pose ------------------------------
print("\n-- beat config (generic; story-state only) --")
check("GENESIS_BEATS config object in app.js", "GENESIS_BEATS" in APP)
check("currentBeat selector (fixed now, swappable later)", "currentBeat" in APP and 'currentBeat = "beat1"' in APP)
check("GENESIS_SCENE_META is a config constant (HUD text not inlined in markup)",
      "GENESIS_SCENE_META" in APP)
check("beat config keyed generically ('beat1', not the raw filenames)",
      re.search(r"GENESIS_BEATS\s*=\s*\{\s*beat1\s*:", APP) is not None)
check("character asset paths come from the beat config, not hardcoded in the render call",
      "beat.adam" in APP and "beat.eliana" in APP and "genesisWireBeat" in APP)
# NO emotion / affect / pose wiring in the scene — strip comments first so
# a comment that MENTIONS the future emotion system doesn't trip this.
_app_code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", APP, flags=re.S))
check("NO emotion->pose / affect->asset mapping in app.js scene CODE (comments ok)",
      not re.search(r"(emotion|affect|primary_emotion|expression)\s*[\.\[(].*?(\.src|beat[12]_)", _app_code, re.I))
check("GENESIS_BEATS references no affect/emotion field",
      not re.search(r"GENESIS_BEATS[\s\S]{0,400}(emotion|affect|expression)", APP, re.I))
check("NO ACT / OBSERVE / ITEMS / objective UI added",
      not re.search(r"\b(ACT|OBSERVE|ITEMS|objective|quest)\b", IDX))

# -- 5. idle motion: two different periods + reduced-motion freeze ---------
print("\n-- ambient idle motion --")
for kf in ("g-drift-a", "g-drift-b", "g-breath-a", "g-breath-b", "g-kenburns"):
    check(f"  @keyframes {kf}", f"@keyframes {kf}" in CSS)
# adam and eliana breath/drift durations must differ (no synchronised bobbing)
adam_durs = re.findall(r"\.g-adam(?:\s+\.g-fig)?\s*\{[^}]*animation:g-[\w-]+ ([\d.]+)s", CSS)
eliana_durs = re.findall(r"\.g-eliana(?:\s+\.g-fig)?\s*\{[^}]*animation:g-[\w-]+ ([\d.]+)s", CSS)
check("adam has drift + breath animation durations", len(adam_durs) >= 2, str(adam_durs))
check("eliana has drift + breath animation durations", len(eliana_durs) >= 2, str(eliana_durs))
check("adam and eliana use DIFFERENT animation periods (not synchronised)",
      len(adam_durs) >= 2 and len(eliana_durs) >= 2 and set(adam_durs).isdisjoint(set(eliana_durs)),
      f"adam={adam_durs} eliana={eliana_durs}")
check("eliana has an animation-delay phase offset", "animation-delay" in CSS)
check("prefers-reduced-motion freezes the scene animation",
      "prefers-reduced-motion" in CSS
      and re.search(r"prefers-reduced-motion[^}]*animation:none", CSS, re.S) is not None)
check("cursor parallax is gated on reduced-motion in app.js",
      "_reduceMotion" in APP and "prefers-reduced-motion" in APP)

# -- 6. state panel REUSED, not rebuilt ----------------------------------
print("\n-- state panel reuse --")
check("floating card = the existing .col-right (restyled, not a new component)",
      '#app[data-eden="1"] .col-right{' in CSS and "position:fixed" in CSS)
check("live panels (#right-live) unchanged in markup",
      'id="right-live"' in IDX and "renderPanels" in APP)
check("collapse uses the same #app[data-eden-panels] state as before",
      "data-eden-panels" in CSS and "app.dataset.edenPanels" in APP)
check("collapse is pure show/hide — renderPanels still runs (no data gated on it)",
      "togglePanelsCollapsed" in APP and "renderPanels" in APP)

# -- 7. backend routing / entry-exit untouched --------------------------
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
