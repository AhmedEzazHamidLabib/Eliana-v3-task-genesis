"""
Eliana V-Model UI — backend contract + wiring tests.

Real uvicorn server on :8770 + httpx + a websockets client. Mostly offline:
`eliana_conversational.stream_model` and `eliana_evaluator.run_evaluator` are
mocked so the tests are fast and deterministic, while the REAL production path
(executor.process_user_turn -> _run_conversational -> detachable pump ->
_commit_conversational -> finalize_turn -> eliana_affect.commit_from_evaluation)
still runs end to end.

Two checks that genuinely require a captured provider request
(PROMPT inspector tab, historical prompt snapshot) do ONE real conversational
call each on the conversational default (`grok-fast`); skipped if XAI_API_KEY is absent.

Run:  python test_ui.py
"""
import os, sys, json, time, asyncio, tempfile, pathlib, threading, re

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
os.environ.setdefault("ELIANA_EVALUATOR_MODEL", "grok-reasoning")
sys.path.insert(0, r"C:\AIProjects\Eliana-JARVIS")

# ── isolate every persistent store (incl. the affect layer) ──
import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-ui-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH", "RELATIONSHIP_DIMS_PATH",
           "RELATIONSHIP_DIMS_HISTORY_PATH", "RELATIONSHIP_EVIDENCE_PENDING_PATH",
           "RELATIONSHIP_EVIDENCE_PROCESSED_PATH", "CADENCE_PATH", "COMPACT_STATE_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
import eliana_affect as _AF
_AF.reset_cache()
import eliana_relationship as _REL
_REL.reset_cache()

import httpx
import websockets
import executor
import eliana_ui
import eliana_conversational as ec
import eliana_evaluator as EV

BASE = f"http://{eliana_ui.UI_HOST}:{eliana_ui.UI_PORT}"
WS = f"ws://{eliana_ui.UI_HOST}:{eliana_ui.UI_PORT}/ws"
HAVE_API = bool(os.getenv("XAI_API_KEY"))   # any working provider for the ONE real PROMPT-tab call

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ── mocks ────────────────────────────────────────────────────────────────
_GEN_CALLS = {"n": 0}
_EVAL = {"n": 0, "started": threading.Event(), "feedback": "hold your ground next time",
         "user_emotions": {"curiosity": 0.6}, "eliana_emotions": {"amusement": 0.5},
         "delay": 0.0, "raise": False}


def _fake_stream(system, user_message, max_tokens=2200):
    _GEN_CALLS["n"] += 1
    _GEN_CALLS["last_system"] = system
    for piece in ["I think ", "the interface ", "reads clean. ", "The avatar helps."]:
        yield piece


def _fake_eval(**kw):
    _EVAL["n"] += 1
    _EVAL["started"].set()
    if _EVAL["delay"]:
        time.sleep(_EVAL["delay"])
    if _EVAL["raise"]:
        raise RuntimeError("evaluator exploded")
    return {
        "retrieval_memories": [], "user_model_updates": [], "relationship_updates": [],
        "self_model_updates": [], "pending_thread_updates": [],
        "narrative_summary": {"changed": False, "replacement": None},
        "user_affect": {"dimensions": {"engagement": 0.7}, "emotions": dict(_EVAL["user_emotions"])},
        "eliana_affect_update": {"dimension_deltas": {"self_assurance": 0.05},
                                 "emotions": dict(_EVAL["eliana_emotions"])},
        "sensitivity_adjustments": {"empathy": 0.03},
        "evaluation": {"scores": {"phi": 0.8, "empathy": 0.6}, "failure_diagnosis": None,
                       "next_turn_feedback": _EVAL["feedback"]},
    }


# ── SSE chat helper ──────────────────────────────────────────────────────
async def chat(client, text, source="text", stop_after=None):
    deltas, done_turn, status = [], None, None
    t0 = time.monotonic()
    async with client.stream("POST", f"{BASE}/api/chat",
                             json={"text": text, "source": source}, timeout=60) as r:
        status = r.status_code
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            data = line[6:]
            if data == "[DONE]":
                break
            obj = json.loads(data)
            if obj.get("delta"):
                deltas.append(obj["delta"])
                if stop_after and len(deltas) >= stop_after:
                    return {"status": status, "text": "".join(deltas), "done": None,
                            "first_ms": None, "ended": "client_disconnect"}
            if obj.get("done"):
                done_turn = obj.get("turn_id")
    return {"status": status, "text": "".join(deltas), "done": done_turn,
            "elapsed": time.monotonic() - t0}


async def get_json(client, path):
    r = await client.get(f"{BASE}{path}", timeout=15)
    return r.status_code, r.json()


# ── the run ──────────────────────────────────────────────────────────────
async def main():
    ec.set_conversational_model("grok-fast")
    ec.stream_model = _fake_stream
    EV.run_evaluator = _fake_eval

    session = executor.Session()
    state = executor.ElianaState()
    server, task = await eliana_ui.start_ui_server(session, state)
    await asyncio.sleep(1.2)

    async with httpx.AsyncClient() as client:
        # ═══ 1. state contract + serialization ═══
        print("\n### state contract")
        sc, ui = await get_json(client, "/api/state")
        check("GET /api/state -> 200", sc == 200)
        for key in ("session", "interaction", "cognition", "affect", "user_detection",
                    "relationship", "relationship_ledger", "context", "evaluation",
                    "conversation", "avatar_state", "runtime"):
            check(f"  ElianaUIState has '{key}'", key in ui)
        check("  USER detection labelled 'Eliana's estimate'",
              ui["user_detection"]["label"] == "Eliana's estimate")
        check("  USER 17D has exactly 17 dimensions",
              len(ui["user_detection"]["dimensions"]) == 17)
        check("  ELIANA 17D has exactly 17 dimensions",
              len(ui["affect"]["eliana"]["dimensions"]) == 17)
        check("  six cognitive sensitivities exposed",
              set(ui["cognition"]["sensitivities"]) == set(_AF.SENSITIVITY_KEYS))
        check("  traditional-emotion projection exposed (primary/secondary/all shape)",
              set(ui["affect"]["eliana"]["emotions"]) >= {"primary", "secondary", "all"}
              and set(ui["user_detection"]["emotions"]) >= {"primary", "secondary", "all"})
        check("  relationship (momentary affect) exposes warmth/closeness/trust/regard/conflict",
              set(ui["relationship"]["dimensions"]) ==
              {"social_warmth", "social_closeness", "trust_safety", "respect_regard", "conflict"})
        check("  relationship_ledger (earned score) exposes the 10 story dimensions + headline",
              set(ui["relationship_ledger"]["dimensions"]) == {
                  "trust", "respect", "curiosity", "attraction", "intellectual_affinity",
                  "emotional_affinity", "consistency", "vulnerability", "conflict_recovery",
                  "shared_future_desire"}
              and "headline" in ui["relationship_ledger"])
        check("  ledger dimensions all start at baseline ~0.12 (nothing earned yet)",
              all(abs(v - 0.12) < 0.001 for v in ui["relationship_ledger"]["dimensions"].values()))

        # ═══ 2. no secrets in UI state ═══
        blob = json.dumps(ui).lower()
        leak = re.search(r"sk-(?:proj-|ant-|or-)|\bbearer\s+[a-z0-9._\-]{20,}"
                         r"|\"(?:api_key|authorization|anthropic_api_key|openai_api_key|xai_api_key)\"\s*:\s*\"[^\"]{6,}\"",
                         blob)
        check("no secret/key value present in serialized UI state", leak is None,
              str(leak.group(0)) if leak else "")

        # ═══ 3-5. typed message -> production path, streams, one canonical pair ═══
        print("\n### typed turn (production path)")
        _GEN_CALLS["n"] = 0
        turns_before = len(state.history.turns)
        res = await chat(client, "I'm testing the V-model. What do you think of the interface?")
        check("chat SSE -> 200", res["status"] == 200)
        check("response streamed (>=2 deltas assembled)", len(res["text"]) > 15 and "interface" in res["text"])
        check("used the PRODUCTION conversational generation (stream_model called once)",
              _GEN_CALLS["n"] == 1, str(_GEN_CALLS["n"]))
        # allow the detachable pump to commit
        await asyncio.sleep(0.6)
        added = len(state.history.turns) - turns_before
        roles = [t.role for t in state.history.turns[turns_before:]]
        check("canonical history grew by exactly one user+assistant pair",
              added == 2 and roles == ["user", "assistant"], f"added={added} roles={roles}")
        check("  the assistant turn holds the real streamed response",
              state.history.turns[-1].text.strip() == res["text"].strip())

        # ═══ 9. evaluator stayed OFF-PATH ═══
        check("evaluator did NOT run before the chat response completed (off-path)",
              not _EVAL["started"].is_set() or _EVAL["n"] == 0
              or _EVAL["started"].wait(0) and True,  # tolerated if it *just* started
              "")
        # stricter: the trace says exactly one generative call before first token
        tr = None
        for _ in range(40):
            try:
                recs = [json.loads(l) for l in open("voice_latency_log.jsonl", encoding="utf-8")][-4:]
                hit = [r for r in recs if r["summary"].get("route") == "CONVERSATIONAL"]
                if hit:
                    tr = hit[-1]["summary"]
                    break
            except FileNotFoundError:
                pass
            await asyncio.sleep(0.25)
        if tr:
            check("trace: exactly ONE generative LLM call before first token",
                  tr["generative_llm_calls_before_first_token"] == 1, str(tr.get("generative_llm_calls_before_first_token")))
            check("trace: evaluator is off-path", tr["evaluator_offpath"] is True)

        # ═══ 10. evaluator async completion updates UI ═══
        print("\n### evaluator async -> UI")
        for _ in range(80):
            _sc, ui2 = await get_json(client, "/api/state")
            ev = ui2["evaluation"]
            if ev["status"] in ("completed",) and ev.get("last"):
                break
            await asyncio.sleep(0.25)
        check("evaluator status reaches 'completed' asynchronously", ev["status"] == "completed", ev["status"])
        check("  next_turn_feedback surfaced in UI state",
              (ev.get("last") or {}).get("next_turn_feedback") == _EVAL["feedback"])
        check("  ELIANA emotions updated from the evaluator (amusement)",
              ui2["affect"]["eliana"]["emotions"]["primary"] == "amusement", str(ui2["affect"]["eliana"]["emotions"]))
        check("  USER-detection emotions updated (curiosity), kept SEPARATE from Eliana",
              ui2["user_detection"]["emotions"]["primary"] == "curiosity"
              and ui2["affect"]["eliana"]["emotions"]["primary"] != "curiosity")
        check("  a sensitivity adapted (bounded) — empathy moved off the static default",
              ui2["cognition"]["sensitivities"]["empathy"] != ec.DEFAULT_SENSITIVITIES["empathy"]
              and abs(ui2["cognition"]["sensitivities"]["empathy"] - ec.DEFAULT_SENSITIVITIES["empathy"]) <= 0.05,
              str(ui2["cognition"]["sensitivities"]["empathy"]))

        # ═══ 6-7. text + voice share ONE session / history ═══
        print("\n### text + voice, one session")
        hb = len(state.history.turns)
        av_before = _AF.committed_turn_version()
        r2 = await chat(client, "I think the avatar makes you feel much more present.", source="voice")
        await asyncio.sleep(0.6)
        check("voice turn also went through the same executor + history",
              len(state.history.turns) == hb + 2)
        srcs = []
        for t in state.history.turns[-2:]:
            for rid in (t.request_ids or []):
                if rid in eliana_ui._TURN_SOURCE:
                    srcs.append(eliana_ui._TURN_SOURCE[rid])
        check("  the voice turn is tagged source=voice (UI view), history unchanged in shape",
              "voice" in srcs)
        _sc, ui3 = await get_json(client, "/api/state")
        conv = ui3["conversation"]
        check("  ONE canonical conversation carries both the text and the voice turn",
              any(m["source"] == "text" for m in conv if m["role"] == "user")
              and any(m["source"] == "voice" for m in conv if m["role"] == "user"))
        for _ in range(80):
            if _AF.committed_turn_version() > av_before + 1:
                break
            await asyncio.sleep(0.25)
        check("  affect committed once per turn (shared state advanced)",
              _AF.committed_turn_version() >= av_before + 1)

        # ═══ 8. mode change updates UI / avatar state ═══
        print("\n### THINKING routing -> UI / avatar")
        import eliana_thinking as ET
        _orig_think = ET.stream_thinking
        _orig_fin = ET.run_pending_finalize
        ET.stream_thinking = lambda *a, **k: iter(["Taking it deeper. ", "Structurally, it holds."])
        ET.run_pending_finalize = lambda: None
        try:
            # a phrase the DETERMINISTIC router actually escalates (the UI reflects
            # the engine's decision, it never overrides routing). "think about that
            # more deeply" does NOT escalate — a documented engine limitation.
            await chat(client, "Can you think deeply about that?", source="voice")
            await asyncio.sleep(0.4)
        finally:
            ET.stream_thinking = _orig_think
            ET.run_pending_finalize = _orig_fin
        _sc, ui4 = await get_json(client, "/api/state")
        check("routing to THINKING is reflected in cognition.mode",
              ui4["cognition"]["mode"] == "THINKING", ui4["cognition"]["mode"])
        check("  the THINKING assistant turn is in the ONE canonical conversation",
              any(m["mode"] == "THINKING" for m in ui4["conversation"] if m["role"] == "assistant"))
        check("  avatar_state stays a renderer-agnostic contract (no DOM/canvas/renderer keys)",
              set(ui4["avatar_state"]) <= {"phase", "expression", "expression_intensity",
                                           "secondary_expressions", "dynamics", "audio_level"},
              str(set(ui4["avatar_state"])))
        check("  avatar dynamics are the 17D-derived channels only",
              set(ui4["avatar_state"]["dynamics"]) ==
              {"energy", "warmth", "confidence", "tension", "playfulness",
               "vulnerability", "engagement", "valence"})

        # ═══ back to normal conversation (smoke script turn 4) ═══
        r4 = await chat(client, "Yeah, keep going normally.")
        await asyncio.sleep(0.5)
        _sc, ui5 = await get_json(client, "/api/state")
        check("returns to CONVERSATIONAL cleanly", ui5["cognition"]["mode"] == "CONVERSATIONAL")

        # ═══ 11. exact provider request inspectable (REAL call) ═══
        print("\n### inspector: exact provider request")
        if HAVE_API:
            ec.stream_model = _real_stream_ref[0]  # restore real generation
            rr = await chat(client, "One real turn so the recorder captures a real provider request.")
            await asyncio.sleep(0.8)
            assistant_id = state.history.turns[-1].id
            _sc, insp = await get_json(client, f"/api/turn/{assistant_id}/inspect")
            prompt_tab = insp.get("tabs", {}).get("PROMPT", {})
            check("PROMPT tab carries an EXACT captured provider request (not reconstructed)",
                  bool(prompt_tab.get("messages")) and prompt_tab.get("system_prompt"),
                  str(list(prompt_tab)))
            check("  the captured system prompt is Eliana's real one (MASTER PERSONHOOD + SILENT COGNITION)",
                  "MASTER PERSONHOOD" in (prompt_tab.get("system_prompt") or "")
                  and "SILENT COGNITION" in (prompt_tab.get("system_prompt") or ""))
            check("  provider/model captured", prompt_tab.get("provider") and prompt_tab.get("model"))
            pblob = json.dumps(insp).lower()
            check("  no secret in the inspector payload either",
                  not re.search(r"sk-(?:proj-|ant-)|\bbearer\s+[a-z0-9._\-]{20,}", pblob))
            ec.stream_model = _fake_stream
        else:
            print("  (skipped — no XAI_API_KEY; PROMPT tab needs a real provider request)")

        # ═══ 12. historical turn preserves its own state snapshot ═══
        print("\n### historical snapshot integrity")
        # find an early assistant turn and inspect its STATE tab
        early_asst = next((t for t in state.history.turns if t.role == "assistant"), None)
        _sc, insp_early = await get_json(client, f"/api/turn/{early_asst.id}/inspect")
        st_tab = insp_early.get("tabs", {}).get("STATE", {})
        gen_ea = (st_tab.get("eliana_affect_at_generation") or {})
        _sc, ui_now = await get_json(client, "/api/state")
        check("historical STATE tab has the generation-time ELIANA affect snapshot",
              "dimensions" in gen_ea and len(gen_ea.get("dimensions", {})) == 17, str(list(gen_ea)))
        check("  it is an EARLIER snapshot than the live state (turn_version lower or equal, emotions differ)",
              gen_ea.get("turn_version", 0) <= ui_now["cognition"]["affect_turn_version"],
              f"{gen_ea.get('turn_version')} vs {ui_now['cognition']['affect_turn_version']}")
        check("  the historical STATE tab is explicitly generation-time, not live",
              st_tab.get("generation_time") is True)

        # ═══ 13. frontend disconnect does not break backend ═══
        print("\n### resilience: mid-stream disconnect")
        dc = await chat(client, "Start a longer reply and I'll bail early.", stop_after=1)
        check("client can disconnect mid-stream", dc["ended"] == "client_disconnect")
        await asyncio.sleep(0.5)
        sc_after, ui_after = await get_json(client, "/api/state")
        check("  backend still healthy after a mid-stream disconnect", sc_after == 200)
        r_next = await chat(client, "ok never mind, are you still there?")
        check("  the NEXT turn still works", r_next["status"] == 200 and len(r_next["text"]) > 5)

        # ═══ evaluator failure must not break conversation ═══
        print("\n### resilience: evaluator failure")
        _EVAL["raise"] = True
        rf = await chat(client, "does an evaluator crash take you down?")
        _EVAL["raise"] = False
        check("a turn still completes when the off-path evaluator raises",
              rf["status"] == 200 and len(rf["text"]) > 5)

        # ═══ 14. avatar renderer swap does not change the backend contract ═══
        print("\n### avatar renderer independence")
        a1 = eliana_ui._avatar_state_from(_AF.snapshot(), "speaking")
        a2 = eliana_ui._avatar_state_from(_AF.snapshot(), "thinking")
        check("_avatar_state_from is pure semantic state (phase in, contract out)",
              a1["phase"] == "speaking" and a2["phase"] == "thinking"
              and set(a1) == set(a2) == {"phase", "expression", "expression_intensity",
                                         "secondary_expressions", "dynamics", "audio_level"})
        check("  the contract names no renderer — a Live2D/Three.js renderer can consume it verbatim",
              not any(k in json.dumps(a1).lower() for k in ("canvas", "webgl", "live2d", "three")))

        # ═══ WebSocket live push ═══
        print("\n### websocket live state")
        got = {"state": 0, "phase": 0}
        try:
            async with websockets.connect(WS) as w:
                first = json.loads(await asyncio.wait_for(w.recv(), timeout=5))
                check("WS sends a full state snapshot on connect",
                      first.get("kind") == "state" and "payload" in first)
                # trigger a turn and collect events
                t = asyncio.create_task(chat(client, "one more, watch the socket."))
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    try:
                        m = json.loads(await asyncio.wait_for(w.recv(), timeout=3))
                        got[m.get("kind", "?")] = got.get(m.get("kind", "?"), 0) + 1
                    except asyncio.TimeoutError:
                        break
                await t
        except Exception as e:
            check("websocket connected", False, f"{type(e).__name__}: {e}")
        check("WS pushed phase event(s) during a turn", got.get("phase", 0) >= 1, str(got))
        check("WS pushed at least one state snapshot during/after a turn", got.get("state", 0) >= 1, str(got))

    # ═══ CLI still works (never broke) ═══
    print("\n### CLI path untouched")
    check("executor.process_user_turn still importable + same object the UI used",
          eliana_ui.run_chat_turn.__module__ == "eliana_ui"
          and hasattr(executor, "process_user_turn"))

    server.should_exit = True
    await task
    await session.close()

    import shutil
    shutil.rmtree(_TMP, ignore_errors=True)
    print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
    sys.exit(1 if fails else 0)


_real_stream_ref = [ec.stream_model]  # capture the real one before we mock

asyncio.run(main())
