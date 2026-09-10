"""DEV-ONLY Eden tools — structural + isolated-state smoke. No API calls."""
import os, tempfile, pathlib, sys
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="devtools-"))
import eliana_memory as M
for a in ("MEMORIES_PATH","USER_MODEL_PATH","RELATIONSHIP_PATH","SELF_MODEL_PATH","PENDING_THREADS_PATH",
          "NARRATIVE_PATH","LAST_EVAL_PATH","THINKING_STATE_PATH","AFFECT_STATE_PATH","AFFECT_HISTORY_PATH",
          "SESSION_CAPSULES_PATH","COMPACT_STATE_PATH"):
    setattr(M, a, _TMP / getattr(M, a).name)
M.MEMORY_DIR = _TMP
import eliana_history as H
H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
import executor, eliana_conversational as ec, eliana_prompts as p
executor._EDEN_STATE_PATH = _TMP / "eden_mode.json"

fails = 0
def chk(n, c):
    global fails
    print(("PASS " if c else "FAIL ") + n); fails += (0 if c else 1)

st = executor.ElianaState()
# a Tavern turn that must survive both dev resets
st.history.commit_user("real tavern question about my project", mode="CONVERSATIONAL")
st.history.commit_assistant("a normal tavern answer", mode="CONVERSATIONAL")
tav_ids = {t.id for t in st.history.turns}

executor.enter_eden(st)   # also commits the prologue pair + 4 prologue memories
chk("enter starts beat1", st.eden["beat"]["id"] == "beat1")
chk("enter committed the prologue", any((t.mode or "") == "EDEN_PROLOGUE" for t in st.history.turns))
# simulate a few EDEN turns + a stale evaluator verdict
st.history.commit_user("adam line", mode="EDEN")
st.history.commit_assistant("eliana line", mode="EDEN")
n_before_reset = len(st.history.turns)
st.eden["beat"].update(turns_used=7, status="failed", evidence="old")
ec._last_evaluation = {"eden_objective": {"status": "failed", "evidence": "stale"}, "evaluation": {}}

# ── beat reset ──
r = executor._dev_eden_reset_beat(st)
chk("beat reset ok", r["ok"] and st.eden["beat"] == {"id": "beat1", "turns_used": 0, "status": "open", "evidence": ""})
chk("beat reset keeps Eden active", st.eden["active"] is True and st.eden["started_at"] is not None)
chk("beat reset clears stale eden_objective", "eden_objective" not in (ec._last_evaluation or {}))
chk("beat reset touches NO history", len(st.history.turns) == n_before_reset)

# ── full wipe ──
M.add_memory(text="a normal fact", retrieval_text="a normal fact", tags=["project"],
             importance=0.5, confidence=0.7)
M.save_narrative(p.EDEN_PROLOGUE_NARRATIVE)   # simulate the prologue narrative being current

w = executor._dev_eden_wipe(st)
chk("wipe ok", w["ok"])
chk("wipe: state.eden fully reset", st.eden == {"active": False, "started_at": None, "beat": None})
chk("wipe: every EDEN / EDEN_PROLOGUE turn retracted",
    w["turns_retracted"] >= 4 and not any((t.mode or "") in ("EDEN", "EDEN_PROLOGUE") for t in st.history.turns))
chk("wipe: Tavern turns untouched", {t.id for t in st.history.turns} == tav_ids)
chk("wipe: all prologue-tagged memories gone, non-prologue kept",
    not any("prologue" in (m.get("tags") or []) for m in M.load_memories())
    and any(m["text"] == "a normal fact" for m in M.load_memories()))
chk("wipe: prologue narrative reset", w["narrative_reset"] and (M.load_narrative() or "") == "")
chk("wipe: sidecar deleted", not executor._EDEN_STATE_PATH.exists())

# ── narrative NOT reset when it isn't the prologue one ──
executor.enter_eden(st)
M.save_narrative("a real narrative the user built up in Tavern")
w2 = executor._dev_eden_wipe(st)
chk("wipe: leaves a non-prologue narrative alone",
    not w2["narrative_reset"] and M.load_narrative().startswith("a real narrative"))

# ── UI wiring present ──
UI = pathlib.Path("eliana_ui.py").read_text(encoding="utf-8")
chk("eliana_ui registers both DEV-ONLY routes",
    "/api/dev/eden/wipe" in UI and "/api/dev/eden/reset-beat" in UI and "DEV-ONLY" in UI)
IDX = pathlib.Path("ui/index.html").read_text(encoding="utf-8")
chk("index.html loads the dev tools behind a DEV-ONLY comment",
    "eden_dev_tools.js" in IDX and "eden_dev_tools.css" in IDX and "DEV-ONLY" in IDX)
chk("dev tools JS + CSS files exist",
    pathlib.Path("ui/dev/eden_dev_tools.js").exists() and pathlib.Path("ui/dev/eden_dev_tools.css").exists())

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
