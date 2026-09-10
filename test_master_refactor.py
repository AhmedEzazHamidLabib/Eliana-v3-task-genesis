"""
MASTER REFACTOR (2026-09-09) — context architecture + identity layers + silent
cognition. MASTER_REFACTOR_INSPECTION.md. No API calls.

Covers the parts test_csp_prompts.py does not:
  A. compact conversational/Eden context block (4 fields + memories), sidecar
     override + atomic-store fallback, and that THINKING/TASK keep the full
     _compose_memory_section.
  B. the six "restored" blocks are still injected (decision 1): UNDERSTAND THE
     MOVE, VOICE RESPONSE STYLE, repetition note, self-review feedback note,
     prosody block; and the 17-D block is gone.
  C. static identity layers: ELIANA_SELF_CSP + COGNITION_GROUNDING always-on;
     origin layers gated on the CSP character toggle.
  D. ELIANA_COGNITION v1/v2 toggle.
  E. evaluator narrative responsibility carries the sizing-discipline line.

Run:  .venv/Scripts/python.exe test_master_refactor.py
"""
import importlib
import os
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

for v in ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION", "ELIANA_COGNITION"):
    os.environ.pop(v, None)

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def _fresh(m):
    sys.modules.pop(m, None)
    return importlib.import_module(m)


# isolate memory to a temp dir so the sidecar + narrative are ours
_tmp = Path(tempfile.mkdtemp(prefix="csp-master-"))
p = _fresh("eliana_prompts")
memory = _fresh("eliana_memory")
for a in ("MEMORIES_PATH", "USER_MODEL_PATH", "NARRATIVE_PATH", "RELATIONSHIP_PATH",
          "SELF_MODEL_PATH", "PENDING_THREADS_PATH", "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH",
          "LAST_EVAL_PATH", "THINKING_STATE_PATH", "SESSION_CAPSULES_PATH", "COMPACT_STATE_PATH"):
    setattr(memory, a, _tmp / getattr(memory, a).name)
memory.MEMORY_DIR = _tmp
ectx = _fresh("eliana_context")
ec = _fresh("eliana_conversational")
et = _fresh("eliana_thinking")
etk = _fresh("eliana_task")
hist_mod = _fresh("eliana_history")


def _hist():
    h = hist_mod.ConversationHistory()
    for i in range(4):
        h.commit_user(f"user message number {i} about the memory layer rewrite", request_ids=[f"r{i}u"])
        h.commit_assistant(f"eliana reply number {i} with some opinion in it", mode="CONVERSATIONAL")
    return h


# ── A. compact context ───────────────────────────────────────────────────
print("\n── A. compact conversational/Eden context ──")
memory.save_narrative("User is rewriting Eliana's memory layer; debating rewrite vs patch. Frustrated with pace.")
memory.apply_user_model_update({"action": "add", "text": "Terse under stress; wants concrete steps not reassurance",
                                "domains": ["communication"], "confidence": 0.8, "stability": "stable",
                                "source_turn_ids": ["x"]})
memory.apply_relationship_update({"action": "add", "text": "Established, high trust; blunt pushback well received",
                                  "kind": "trust", "confidence": 0.8, "stability": "stable", "source_turn_ids": ["x"]})

b = ectx.build_context("CONVERSATIONAL", "so is the rewrite worth it", _hist())
ms = b.memory_section
check("compact block carries all four fields",
      all(h in ms for h in ("[NARRATIVE]", "[USER]", "[RELATIONSHIP]", "[WATCH FOR / STRATEGY]")))
check("[NARRATIVE] falls back to the per-turn narrative store", "rewrite vs patch" in ms)
check("[USER] falls back to a 1-line derivation from the atomic user model",
      "Terse under stress" in ms)
check("[RELATIONSHIP] falls back to the top relationship row", "high trust" in ms)
check("compact block does NOT dump the self-model bullet section",
      "YOUR OWN STANDING POSITIONS" not in ms)
check("compact block has no 17-D CURRENT SUBJECTIVE STATE", "CURRENT SUBJECTIVE STATE" not in ms)

# sidecar override
memory.save_compact_state({"user": "SIDECAR user line", "relationship": "SIDECAR rel line",
                           "watch_for": "SIDECAR strategy line", "narrative": "SIDECAR narrative line"})
b2 = ectx.build_context("CONVERSATIONAL", "hi", _hist())
check("sidecar overrides all four fields when present",
      all(s in b2.memory_section for s in ("SIDECAR user line", "SIDECAR rel line",
                                           "SIDECAR strategy line", "SIDECAR narrative line")))
memory.save_compact_state({})

check("EDEN mode also gets the compact block",
      "[WATCH FOR / STRATEGY]" in ectx.build_context("EDEN", "hi", _hist()).memory_section)
check("THINKING keeps the FULL _compose_memory_section (NARRATIVE CONTEXT: header)",
      "NARRATIVE CONTEXT:" in ectx.build_context("THINKING", "hi", _hist()).memory_section)
check("TASK keeps the FULL _compose_memory_section",
      "NARRATIVE CONTEXT:" in ectx.build_context("TASK", "hi", _hist()).memory_section)


# ── B. restored blocks + 17-D removed ────────────────────────────────────
print("\n── B. restored blocks (decision 1) ──")
CTX = {"memory_section": b.memory_section, "last_feedback": "You led with validation last turn; lead with the judgment."}
prompt = ec.build_streaming_generation(
    "so is the rewrite worth it",
    [{"input": "so is the rewrite worth it", "response": "earlier answer"}] * 2,
    CTX, None, None, {"anger": 0.7}, None, False, False)
check("UNDERSTAND THE MOVE block still injected", "one continuous conversation" in prompt)
check("VOICE RESPONSE STYLE still injected", "VOICE RESPONSE STYLE" in prompt)
check("self-review feedback note still injected", "LAST TURN'S SELF-REVIEW" in prompt
      and "lead with the judgment" in prompt)
check("prosody block still injected when prosody present", "PROSODY" in prompt.upper())
check("deterministic repetition note still injected on a real repeat",
      "[REPETITION" in prompt)
check("17-D CURRENT SUBJECTIVE STATE block NOT injected", "CURRENT SUBJECTIVE STATE" not in prompt)
check("raw window is 20 messages (slice widened from 8)",
      "history[-20:]" in Path("eliana_conversational.py").read_text(encoding="utf-8"))


# ── C. static identity layers ────────────────────────────────────────────
print("\n── C. static identity layers ──")
d = ec.build_streaming_generation("hi", [], {"memory_section": "", "last_feedback": ""})
check("ELIANA_SELF_CSP always injected (default variant)", "[ELIANA SELF]" in d)
check("COGNITION_GROUNDING always injected (default variant)", "[COGNITION GROUNDING]" in d)
check("origin layers NOT injected in the default (original) variant",
      "[NARRATIVE — TAVERN" not in d)
os.environ["ELIANA_CHARACTER_PROMPT"] = "csp"
d_csp = ec.build_streaming_generation("hi", [], {"memory_section": "", "last_feedback": ""})
d_csp_eden = ec.build_streaming_generation("hi", [], {"memory_section": "", "last_feedback": ""},
                                           None, None, None, None, True, True)
check("TAVERN_ORIGIN_CSP injected under a CSP variant (non-Eden)", "[NARRATIVE — TAVERN" in d_csp)
check("EDEN_ORIGIN_CSP + ORIGIN_CONTINUITY injected under a CSP variant (Eden)",
      "[NARRATIVE — EDEN / ORIGIN" in d_csp_eden and "[CONTINUITY]" in d_csp_eden)
check("Tavern origin NOT in the Eden prompt / Eden origin NOT in the Tavern prompt",
      "[NARRATIVE — TAVERN" not in d_csp_eden and "[NARRATIVE — EDEN / ORIGIN" not in d_csp)
os.environ.pop("ELIANA_CHARACTER_PROMPT")


# ── D. ELIANA_COGNITION toggle ───────────────────────────────────────────
print("\n── D. ELIANA_COGNITION ──")
check("default is v1 (the shipped step-4 SILENT_COGNITION)",
      p.cognition_variant() == "v1" and p.active_silent_cognition() is p.SILENT_COGNITION)
os.environ["ELIANA_COGNITION"] = "v2"
dv2 = ec.build_streaming_generation("hi", [], {"memory_section": "", "last_feedback": ""})
check("v2 swaps in the 7-step SILENT_COGNITION_V2",
      "1. PERCEIVE" in dv2 and "4. NAFS" in dv2 and "5. AQL" in dv2 and "7. RESPOND" in dv2)
check("v2 keeps the spontaneity outcome (step 6)",
      "let step 4's impulse through with little moderation" in dv2)
check("v2 keeps the hard prohibitions",
      "contradicting an established fact" in dv2 and "generic assistant voice" in dv2)
os.environ.pop("ELIANA_COGNITION")


# ── E. evaluator sizing discipline ──────────────────────────────────────
print("\n── E. evaluator narrative sizing discipline ──")
S = p._SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS
check("narrative responsibility now carries an explicit line-count discipline",
      "1-3 short lines" in S and "Most updates need only 1" in S)
check("anti-circular rules still intact (unchanged)",
      "An existing user-model statement is NEVER its own evidence" in S
      and "an existing entry is NEVER its own evidence" in S)


# ── F. Eden UI transcript partition (item 6) ─────────────────────────────
print("\n── F. Eden transcript partition (item 6) ──")
CSS = Path("ui/styles.css").read_text(encoding="utf-8")
APP = Path("ui/app.js").read_text(encoding="utf-8")
check("styles.css hides pre-Eden turns under [data-eden]",
      '#app[data-eden="1"] #transcript .msg:not(.msg-eden)' in CSS and "display:none" in CSS)
check("styles.css also hides Eden turns in the Tavern view (symmetric rule — 2026-09-10 item 1)",
      '#app:not([data-eden="1"]) #transcript .msg.msg-eden' in CSS)
check("sendTurn tags optimistic bubbles EDEN while an Eden turn is in flight",
      "_optMode = edenActive ? \"EDEN\"" in APP and "mode: _optMode" in APP)
check("projectHumeUserBubble tags its bubble EDEN under edenActive",
      "mode: edenActive ? \"EDEN\" : undefined" in APP)
check("eden toggle re-sticks the transcript scroll",
      "the visible message set just changed" in APP)

# ── G. Eden narrative sizing override (item 7) ───────────────────────────
print("\n── G. EVALUATOR_EDEN_BLOCK narrative sizing (item 7) ──")
EB = p.EVALUATOR_EDEN_BLOCK
check("EVALUATOR_EDEN_BLOCK carries the 4-6 line Eden narrative override",
      "NARRATIVE SIZING — EDEN OVERRIDE" in EB and "4-6 lines" in EB)
check("override leaves USER MODEL / RELATIONSHIP MODEL length alone",
      "USER MODEL and RELATIONSHIP MODEL stay at their normal length" in EB)
check("_compose_compact_context does NOT truncate the [NARRATIVE] field",
      "narrative = (cs.get(\"narrative\") or retrieved.get(\"narrative\") or \"\").strip()"
      in Path("eliana_context.py").read_text(encoding="utf-8"))

# ── H. Eden beat / objective system (item 4) ────────────────────────────
print("\n── H. Eden beat / objective (item 4) ──")
import json as _json
import executor as _ex
_beats = _ex._load_eden_beats()   # canonical structure (parsed + normalised from beats.toml)
check("beats.toml defines beat1 (player-goal framing): budget + adam_wants + eliana_awareness + fulfilment",
      _beats and _beats[0]["id"] == "beat1" and _beats[0].get("turn_budget")
      and _beats[0].get("player_objective") and _beats[0].get("adam_wants")
      and _beats[0].get("eliana_awareness") and _beats[0].get("fulfilment")
      and _beats[0].get("on_failure_note"))
check("beat1 has NO stale 'answer for claiming' / 'worth your time' wording anywhere",
      not any(s in _json.dumps(_beats[0]).lower()
              for s in ("answer for claiming", "worth your time", "worth talking to",
                        "non-deflecting", "eliana_objective")))
_bb = p.render_eden_beat_block({**_beats[0], "status": "open", "turns_used": 4, "failing": False})
check("render_eden_beat_block: Adam's aim + Eliana-aware framing + no-narrate instruction",
      "WHAT ADAM IS AFTER" in _bb and _beats[0]["adam_wants"][:40] in _bb
      and _beats[0]["eliana_awareness"][:40] in _bb and "Never narrate" in _bb)
check("render_eden_beat_block adds the failure-landing note only when failing",
      _beats[0]["on_failure_note"][:30] not in _bb
      and _beats[0]["on_failure_note"][:30]
      in p.render_eden_beat_block({**_beats[0], "status": "open", "turns_used": 12, "failing": True}))
check("render_eden_beat_block returns '' for a resolved beat",
      p.render_eden_beat_block({**_beats[0], "status": "met"}) == "")
check("EDEN_BEAT_EVALUATOR_ADDENDUM: player-goal framing + conservative eden_objective object",
      "\"eden_objective\"" in p.EDEN_BEAT_EVALUATOR_ADDENDUM
      and "WHAT ADAM WANTS" in p.EDEN_BEAT_EVALUATOR_ADDENDUM
      and "not compliance" in p.EDEN_BEAT_EVALUATOR_ADDENDUM
      and "Be conservative" in p.EDEN_BEAT_EVALUATOR_ADDENDUM)
import executor as _ex
check("executor loads the beat defs + resolves the first beat id",
      [b["id"] for b in _ex._load_eden_beats()] == ["beat1"] and _ex._first_eden_beat_id() == "beat1")
check("build_generation_prompt threads eden_beat into the Eden prompt",
      "WHAT ADAM IS AFTER" in ec.build_generation_prompt(
          user_input="hi", history=[], sensitivities=None, memory_section="", last_eval_feedback="",
          eden=True, eden_beat={**_beats[0], "status": "open", "turns_used": 2, "failing": False}))
check("build_generation_prompt ignores eden_beat when not eden",
      "WHAT ADAM IS AFTER" not in ec.build_generation_prompt(
          user_input="hi", history=[], sensitivities=None, memory_section="", last_eval_feedback="",
          eden=False, eden_beat={**_beats[0], "status": "open", "turns_used": 2, "failing": False}))
APP = Path("ui/app.js").read_text(encoding="utf-8")
check("app.js renders the objective HUD from s.eden.beat", "applyEdenBeat" in APP and "g-obj-text" in APP)
check("index.html has the #g-objective element",
      'id="g-objective"' in Path("ui/index.html").read_text(encoding="utf-8"))


print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
