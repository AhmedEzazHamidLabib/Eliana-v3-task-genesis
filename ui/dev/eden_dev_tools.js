/* ═══════════════════════════════════════════════════════════════════════
   DEV-ONLY — Eden iteration tools.  CLAUDE_COMPACT §13.6.

   A small, muted, DEV-labelled panel that sits above "Leave the Riverbank"
   (bottom-left of the Eden scene). Two buttons:
     • Reset beat  → replay the current beat from turn 1 (stays in Eden)
     • Wipe Eden   → reset Eden as if never entered (narrower than New Session)

   Self-contained: this file + eden_dev_tools.css + the two /api/dev/eden/*
   routes in eliana_ui.py + executor._dev_eden_*. Delete all four to remove
   the feature — nothing else depends on it. NOT flag-gated on purpose (dev
   convenience); expected to be reworked into real Session & Data controls
   before any launch.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  if (window.__edenDevToolsLoaded) return;
  window.__edenDevToolsLoaded = true;

  var panel = document.createElement("div");
  panel.id = "eden-dev-tools";
  panel.hidden = true;
  panel.innerHTML =
    '<span class="edt-tag">DEV</span>' +
    '<button type="button" class="edt-btn" data-act="reset-beat" ' +
      'title="Replay the current beat from turn 1 — stays in Eden">Reset beat</button>' +
    '<button type="button" class="edt-btn edt-danger" data-act="wipe" ' +
      'title="Reset Eden as if never entered: retract Eden turns + prologue, drop prologue memories. Tavern chat untouched. Narrower than New Session.">Wipe Eden</button>';

  function mount() {
    var app = document.getElementById("app") || document.body;
    app.appendChild(panel);
    sync();
    // reflect Eden active/inactive without polling — watch #app[data-eden]
    var mo = new MutationObserver(sync);
    if (document.getElementById("app"))
      mo.observe(document.getElementById("app"), { attributes: true, attributeFilter: ["data-eden"] });
  }

  function sync() {
    var app = document.getElementById("app");
    panel.hidden = !(app && app.dataset.eden === "1");
  }

  function flash(btn, txt, ok) {
    var orig = btn.textContent;
    btn.textContent = txt;
    btn.classList.toggle("edt-ok", ok !== false);
    btn.classList.toggle("edt-err", ok === false);
    btn.disabled = true;
    setTimeout(function () {
      btn.textContent = orig; btn.disabled = false;
      btn.classList.remove("edt-ok", "edt-err");
    }, 1400);
  }

  panel.addEventListener("click", function (e) {
    var btn = e.target.closest(".edt-btn");
    if (!btn) return;
    var act = btn.dataset.act;
    if (act === "wipe" && !window.confirm(
        "Wipe Eden?\n\nRetracts every Eden + prologue turn, drops prologue memories, " +
        "and resets Eden state — as if you'd never entered. Tavern chat and all other " +
        "memory are untouched. This is NOT a full New Session.")) return;
    var url = act === "wipe" ? "/api/dev/eden/wipe" : "/api/dev/eden/reset-beat";
    btn.disabled = true;
    fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d && d.ok !== false) {
          flash(btn, act === "wipe" ? "wiped ✓" : "reset ✓", true);
          // the WS 'state' push the endpoint fires updates the scene; nothing else to do
        } else {
          flash(btn, "failed", false);
          console.warn("[eden-dev]", d);
        }
      })
      .catch(function (err) { flash(btn, "failed", false); console.warn("[eden-dev]", err); });
  });

  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
