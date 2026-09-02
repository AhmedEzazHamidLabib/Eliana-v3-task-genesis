"""
Regression tests — session integrity + session-memory lifecycle.

Covers (backend):
  1. fresh session -> exactly one greeting
  2. refresh / reconnect storm -> no extra greeting
  3. bootstrap + prosody never appear as USER / canonical text
  4. real speech never concatenates with bootstrap
  8. at most one canonical turn per utterance on the CLM path
  9. New Session clears the conversation but preserves long-term memory
 10. New Session runs consolidation exactly once
 11. duplicate facts are not duplicated
 12. changed facts / plans supersede old memory
 13. weak inference cannot become a durable fact
 14. resolved pending items are RESOLVED, not duplicated
 15. destructive clear actions do exactly what their warnings say
 16. refresh cannot resurrect cleared data

Mic ownership + endpointing (5/6/7 + JS side of 8) are test_voicefix.js.

Fully offline: an isolated temp memory dir, the ONE consolidation LLM call and
the greeting stream are monkeypatched. Run:  python test_session_integrity.py
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile

os.environ["ELIANA_HISTORY_PERSIST"] = "1"          # this test EXERCISES persistence
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
os.environ["ELIANA_TRACE"] = "0"

# ── isolate every durable store into a throwaway dir BEFORE anything loads ──
_TMP = tempfile.mkdtemp(prefix="eliana_sesstest_")
import eliana_memory as M
import eliana_history as H
from pathlib import Path

_MEM_ATTRS = ["MEMORIES_PATH", "USER_MODEL_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH",
              "THINKING_STATE_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
              "PENDING_THREADS_PATH", "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH",
              "SESSION_CAPSULES_PATH", "CANONICAL_HISTORY_PATH"]
for a in _MEM_ATTRS:
    setattr(M, a, Path(_TMP) / getattr(M, a).name)
M.MEMORY_DIR = Path(_TMP)
M._MEMORY_SCOPE_PATHS = (M.MEMORIES_PATH, M.USER_MODEL_PATH, M.NARRATIVE_PATH,
                         M.RELATIONSHIP_PATH, M.SELF_MODEL_PATH, M.PENDING_THREADS_PATH,
                         M.AFFECT_STATE_PATH, M.AFFECT_HISTORY_PATH)
M._ALL_SCOPE_PATHS = M._MEMORY_SCOPE_PATHS + (M.CANONICAL_HISTORY_PATH,
                     M.SESSION_CAPSULES_PATH, M.THINKING_STATE_PATH, M.LAST_EVAL_PATH)
M._WIPE_SCOPES = {"memories": M._MEMORY_SCOPE_PATHS, "all": M._ALL_SCOPE_PATHS}
H._HISTORY_PATH = Path(_TMP) / "canonical_history.jsonl"

import httpx  # noqa: E402
import executor  # noqa: E402
import eliana_voice as V  # noqa: E402
import eliana_conversational as ec  # noqa: E402
import eliana_evaluator as ev  # noqa: E402
import eliana_consolidation as CO  # noqa: E402
import eliana_context  # noqa: E402

BOOT = "Speak your greeting to the user."
SYS = "<evi system>"
_fails = 0
_consolidation_calls = 0


def check(name, cond, detail=""):
    global _fails
    if not cond:
        _fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{detail}]" if (detail and not cond) else ""))


def _sse_text(body: str) -> str:
    out = []
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        d = line[5:].strip()
        if d in ("", "[DONE]"):
            continue
        try:
            o = json.loads(d)
        except ValueError:
            continue
        for ch in o.get("choices", []):
            c = (ch.get("delta") or {}).get("content")
            if c:
                out.append(c)
    return "".join(out)


# canned consolidation result — deterministic, no LLM
_CANNED = {
    "operations": [
        {"op": "ADD", "store": "memory", "text": "the user is planning a trip to Chittagong",
         "evidence": "explicit_user_statement", "confidence": 0.9, "importance": 0.7},
        {"op": "ADD", "store": "user_model", "text": "the user secretly resents the deadline",
         "evidence": "weak_inference", "confidence": 0.6},
        {"op": "NO_CHANGE", "store": "memory", "reason": "greeting filler"},
    ],
    "capsule": {"what_we_were_doing": "planning the Chittagong trip",
                "what_changed": "picked dates", "where_it_ended": "need to book flights",
                "likely_next": "flight options"},
}


def _fake_call_model(system, user_message, max_tokens=1200):
    global _consolidation_calls
    _consolidation_calls += 1
    return json.dumps(_CANNED)


async def main():
    global _consolidation_calls
    ec.stream_model = lambda *a, **k: iter(["Hey — ", "good to hear you."])
    ev._call_model = _fake_call_model

    session = executor.Session()
    state = executor.ElianaState()
    clm = V.build_clm_app(session, state)
    tr = httpx.ASGITransport(app=clm)

    async with httpx.AsyncClient(transport=tr, base_url="http://clm") as c:
        # ═══ 1 + 2. one greeting, reconnect storm suppressed ═══
        r1 = await c.post("/chat/completions", json={"messages": [
            {"role": "system", "content": SYS}, {"role": "user", "content": BOOT}]})
        g1 = _sse_text(r1.text)
        check("1: fresh session greets once", bool(g1.strip()) and state.greeting_emitted)
        reconnect = {"messages": [{"role": "user", "content": BOOT},
                                  {"role": "assistant", "content": g1},
                                  {"role": "user", "content": BOOT}]}
        empties = [_sse_text((await c.post("/chat/completions", json=reconnect)).text) for _ in range(4)]
        check("2: reconnect storm -> no extra greeting", all(e.strip() == "" for e in empties))
        check("2: exactly one assistant turn total",
              len([t for t in state.history.turns if t.role == "assistant"]) == 1)

        # ═══ 3 + 4. bootstrap / prosody never USER-canonical, no concat ═══
        check("3: zero canonical USER turns from bootstrap",
              not [t for t in state.history.turns if t.role == "user"])
        r = await c.post("/chat/completions", json={"messages": [
            {"role": "user", "content": BOOT}, {"role": "assistant", "content": g1},
            {"role": "user", "content": "Speak your greeting to the user. Hello, how are you? {slightly calm}"}]})
        _ = _sse_text(r.text)
        await asyncio.sleep(0.15)
        u = [t for t in state.history.turns if t.role == "user"]
        check("4: bootstrap prefix stripped from real speech",
              len(u) == 1 and u[0].text == "Hello, how are you?", u and u[0].text)
        check("3: prosody annotation stripped from canonical text",
              "{" not in (u[0].text if u else "{"))

        # ═══ 8. one canonical turn per utterance ═══
        n_before = len(state.history.turns)
        for _ in range(2):  # Hume resends the same payload; must not double-commit
            await c.post("/chat/completions", json={"messages": [
                {"role": "user", "content": BOOT}, {"role": "assistant", "content": g1},
                {"role": "user", "content": "Hello, how are you?"},
                {"role": "assistant", "content": "Fine."},
                {"role": "user", "content": "what is 2 plus 2"}]})
        await asyncio.sleep(0.2)
        added_users = [t for t in state.history.turns[n_before:] if t.role == "user"]
        check("8: one utterance -> one canonical USER turn (no dup on resend)",
              sum(1 for t in added_users if "2 plus 2" in t.text) == 1, [t.text for t in added_users])

    # direct add_memory to give consolidation something to preserve/dup/supersede
    M.add_memory("the user works in logistics", "user job logistics", ["user"], 0.6, 0.7)
    M.apply_user_model_update({"action": "add", "text": "the user prefers short answers",
                               "confidence": 0.7})
    M.apply_pending_thread_update({"action": "add", "topic": "book the Chittagong flights",
                                   "importance": 0.7})
    mem_before = len(M.load_memories())
    um_before = len(M.load_user_model())

    # ═══ 9 + 10. New Session: preserve memory, clear convo, consolidate ONCE ═══
    _consolidation_calls = 0
    for _ in range(2):
        state.history.commit_user(f"lets plan the trip, step {_}")
        state.history.commit_assistant("ok", mode="CONVERSATIONAL")
    res = await executor.rotate_session(state)
    check("10: consolidation ran exactly once", _consolidation_calls == 1, _consolidation_calls)
    check("9: new session id", res["new_session"] != res["old_session"] and state.session_id == res["new_session"])
    check("9: working conversation cleared", len(state.history.turns) == 0)
    check("9: greeting latch reset for the NEW session", state.greeting_emitted is False)
    check("9: long-term memory preserved (logistics memory still there)",
          any("logistics" in (m.get("text") or "") for m in M.load_memories()))
    check("9: long-term user model preserved",
          any("short answers" in (u.get("text") or "") for u in M.load_user_model()))

    # ═══ 11. duplicate facts not duplicated ═══
    # add_memory's near-duplicate CONFIRM path is cosine-similarity based, so it
    # needs a real embedding backend. Skip the dedup assertions offline.
    _embeddings_ok = bool(M.embed_text("connectivity probe"))
    mem_after = M.load_memories()
    chittagong = [m for m in mem_after if "Chittagong" in (m.get("text") or "")]
    check("11: the Chittagong fact was added once", len(chittagong) == 1, len(chittagong))
    if _embeddings_ok:
        # re-run apply with the SAME ADD -> must NOT create a second row
        CO.apply_operations(_CANNED, session_id="again")
        chittagong2 = [m for m in M.load_memories() if "Chittagong" in (m.get("text") or "")]
        check("11: re-adding the same fact does not duplicate it", len(chittagong2) == 1, len(chittagong2))
    else:
        print("  SKIP 11: re-add dedup — no embedding backend (needs OPENAI_API_KEY)")
        chittagong2 = chittagong

    # ═══ 13. weak inference cannot become durable fact ═══
    check("13: weak_inference user-model op was NOT stored",
          not any("secretly resents" in (u.get("text") or "") for u in M.load_user_model()))

    # ═══ 12. changed facts supersede ═══
    tgt = chittagong2[0]["id"]
    CO.apply_operations({"operations": [
        {"op": "SUPERSEDE", "store": "memory", "target_id": tgt,
         "text": "the user CANCELLED the Chittagong trip",
         "evidence": "explicit_user_statement", "confidence": 0.9}]}, session_id="s")
    mems = M.load_memories()
    check("12: superseded memory replaced (old text gone, new text present)",
          not any(m["id"] == tgt for m in mems)
          and any("CANCELLED the Chittagong" in (m.get("text") or "") for m in mems))

    # ═══ 14. resolved pending item is resolved, not duplicated ═══
    thr = [t for t in M.load_pending_threads() if "flights" in (t.get("topic") or "")][0]
    CO.apply_operations({"operations": [
        {"op": "RESOLVE", "store": "pending_thread", "target_id": thr["id"],
         "text": "book the Chittagong flights", "evidence": "joint_decision"}]}, session_id="s")
    threads = M.load_pending_threads()
    flight_threads = [t for t in threads if "flights" in (t.get("topic") or "")]
    check("14: pending thread resolved in place (one row, status resolved)",
          len(flight_threads) == 1 and flight_threads[0]["status"] == "resolved",
          [(t["status"]) for t in flight_threads])

    # ═══ capsule written + surfaced ═══
    cap = M.latest_session_capsule()
    check("capsule written on New Session", cap is not None and cap.get("what_we_were_doing"))

    # ═══ 15. Clear Current Session: convo gone, memory intact, no consolidation ═══
    _consolidation_calls = 0
    state.history.commit_user("throwaway line about a secret plan")
    state.history.commit_assistant("noted", mode="CONVERSATIONAL")
    mem_snapshot = len(M.load_memories())
    cres = executor.clear_session(state)
    check("15: Clear Current Session discards the conversation", len(state.history.turns) == 0)
    check("15: Clear Current Session does NOT consolidate", _consolidation_calls == 0 and cres["consolidated"] is False)
    check("15: Clear Current Session leaves long-term memory untouched",
          len(M.load_memories()) == mem_snapshot)
    check("15: the discarded line did NOT enter memory",
          not any("secret plan" in (m.get("text") or "") for m in M.load_memories()))

    # ═══ 15. Clear Memories: stores gone, history + config kept ═══
    state.history.commit_user("a live line that should survive Clear Memories")
    wres = executor.wipe_data("memories")
    check("15: Clear Memories removed the memory stores",
          "memories.jsonl" in wres["removed"] and M.load_memories() == [])
    check("15: Clear Memories kept the current conversation",
          any("survive Clear Memories" in t.text for t in state.history.turns))
    check("15: Clear Memories kept the canonical history file",
          M.CANONICAL_HISTORY_PATH.exists())
    check("15: .env / config untouched (wipe refuses paths outside MEMORY_DIR)",
          all(Path(n).name == n for n in wres["removed"]))

    # ═══ 15 + 16. Clear All: everything durable gone, no resurrection on reload ═══
    state.history.commit_user("a line just before Clear All")
    ares = executor.wipe_data("all", state)
    check("15: Clear All removed canonical history + capsules + memory",
          "canonical_history.jsonl" in ares["removed"] and "session_capsules.jsonl" in ares["removed"])
    check("15: Clear All also cleared the live session", len(state.history.turns) == 0)
    check("16: reload after Clear All resurrects nothing",
          H.ConversationHistory().turns == [] and M.load_memories() == []
          and M.latest_session_capsule() is None)

    # ═══ legacy contaminated data: rows with NO session_id load as the current
    #     working session and CLEAR fully (file too), not archived forever ═══
    H._HISTORY_PATH.write_text(
        "".join(json.dumps({"id": f"leg{i}", "role": "user" if i % 2 == 0 else "assistant",
                            "text": f"legacy contaminated line {i}", "status": "final"}) + "\n"
                for i in range(6)), encoding="utf-8")
    legacy_hist = H.ConversationHistory()
    check("legacy: rows with no session_id load as the working history",
          len(legacy_hist.turns) == 6)
    legacy_hist.clear_current_session()
    check("legacy: clear_current_session empties the working history", len(legacy_hist.turns) == 0)
    check("legacy: clear_current_session drops the legacy rows from the file too",
          H.ConversationHistory().turns == [], H.ConversationHistory().turns)

    print()
    print("ALL PASS" if not _fails else f"{_fails} FAILURE(S)")


try:
    asyncio.run(main())
finally:
    shutil.rmtree(_TMP, ignore_errors=True)

sys.exit(1 if _fails else 0)
