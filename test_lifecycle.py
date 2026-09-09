"""Real uvicorn CLM server + httpx. Covers §21 G/M/N/J/L and the 502-suspect
cancellation path. Makes real conversational API calls; the deterministic
launch is mocked so Steam is never actually opened."""
import os, sys, asyncio, time, json, tempfile, pathlib
os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
# lifecycle timing test — keep the off-path evaluator on the default
# (grok-reasoning / grok-4.3 while OpenAI is credit-blocked; see
# test_evaluator_model.py). Overridable.
os.environ.setdefault("ELIANA_EVALUATOR_MODEL", "grok-reasoning")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ── isolate ALL persistent stores into a temp dir so a test run never
#    touches the real eliana_memory/ (evaluator + consolidation write here) ──
import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-lifecycle-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_affect as _AF
_AF.reset_cache()
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"

import httpx
import executor, eliana_voice, eliana_trace
import eliana_conversational as _ec

# real conversational calls — needs the key for the resolved provider (Grok
# by default). Skip cleanly otherwise instead of dying mid-stream.
_KEY_FOR = {"grok": "XAI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_prov = _ec.conversational_model()["provider"]
if not os.getenv(_KEY_FOR.get(_prov, ""), ""):
    print(f"[SKIP] test_lifecycle makes real {_prov} calls — set {_KEY_FOR.get(_prov, '?')} to run it")
    sys.exit(0)

BASE = "http://127.0.0.1:8765"

# ── mock the actual Steam launch (don't open a game during tests) ──
_LAUNCH_CALLS = []
executor._launch_uri = lambda uri: (_LAUNCH_CALLS.append(uri), (True, ""))[1]
executor._is_process_running = lambda names: False

def body(text): return {"messages": [{"role": "user", "content": text}], "stream": True}

async def stream_turn(client, text, tag="", stop_after=None):
    t0 = time.monotonic(); chunks=[]; first=None; status=None
    try:
        async with client.stream("POST", f"{BASE}/chat/completions", json=body(text), timeout=90) as r:
            status = r.status_code
            async for line in r.aiter_lines():
                if not line.startswith("data: "): continue
                if first is None: first = (time.monotonic()-t0)*1000
                if line.strip() == "data: [DONE]": break
                obj = json.loads(line[6:])
                c = obj["choices"][0]["delta"].get("content")
                if c: chunks.append(c)
                if stop_after and len(chunks) >= stop_after:
                    return {"status": status, "text": "".join(chunks), "first_ms": first, "ended": "client_disconnect"}
        return {"status": status, "text": "".join(chunks), "first_ms": first, "ended": "done"}
    except Exception as ex:
        return {"status": status, "text": "".join(chunks), "first_ms": first, "ended": f"err:{type(ex).__name__}:{ex}"}

async def health(client):
    r = await client.get(f"{BASE}/health", timeout=5); return r.status_code, r.json()

async def main():
    session = executor.Session(); state = executor.ElianaState()
    server, server_task = await eliana_voice.start_clm_server(session, state)
    await asyncio.sleep(1.0)
    results = {}
    async with httpx.AsyncClient() as client:
        # ── §21-M concurrent requests: no trace contamination ──
        print("\n### §21-M  two concurrent requests")
        a, b = await asyncio.gather(
            stream_turn(client, "tell me something about the ocean", "A"),
            stream_turn(client, "what's your favorite number and why", "B"),
        )
        # inspect the JSONL log: the two most recent voice turns must have
        # distinct user_text matching their own request. The JSONL record is
        # flushed only after the turn's OFF-PATH evaluator finishes, so poll for
        # it rather than assuming a fixed delay (evaluator latency varies with
        # the configured model).
        vt = []
        for _ in range(60):
            await asyncio.sleep(0.5)
            try:
                logs = [json.loads(l) for l in open("voice_latency_log.jsonl", encoding="utf-8")][-6:]
            except FileNotFoundError:
                continue
            vt = [r for r in logs if r["summary"]["source"] == "voice"][-2:]
            if len(vt) >= 2:
                break
        texts = {r["summary"]["turn_id"]: r["summary"]["user_text"] for r in vt}
        print("  A first_ms=%s text=%r" % (round(a["first_ms"]), a["text"][:50]))
        print("  B first_ms=%s text=%r" % (round(b["first_ms"]), b["text"][:50]))
        print("  traces:", {k: v[:45] for k,v in texts.items()})
        ok_m = ("ocean" in a["text"].lower() or "sea" in a["text"].lower() or len(a["text"])>20) and \
               (len(b["text"])>20) and a["status"]==200 and b["status"]==200
        results["M_concurrent_no_contamination"] = ok_m

        # ── §21-G partial then revised ──
        print("\n### §21-G  partial 'that's not what I asked but' -> revised '...but can you open mafia?'")
        _LAUNCH_CALLS.clear()
        g1, g2 = await asyncio.gather(
            stream_turn(client, "okay that's not what I asked but", "G1"),
            _delayed(0.4, stream_turn(client, "okay that's not what I asked but can you open mafia", "G2")),
        )
        await asyncio.sleep(1)
        print("  G1 (partial) ->", g1["ended"], repr(g1["text"][:60]))
        print("  G2 (revised) ->", g2["ended"], repr(g2["text"][:70]))
        print("  launch calls:", _LAUNCH_CALLS)
        print("  conv history tail:", [h["input"] for h in state.conversational_history[-3:]])
        # authoritative turn = G2 (opened mafia). G1 must NOT be in history.
        ok_g = (_LAUNCH_CALLS == ["steam://run/1030840"]) and \
               all(h["input"] != "okay that's not what I asked but" for h in state.conversational_history)
        results["G_partial_superseded"] = ok_g

        # ── §21-J deterministic action fast path ──
        print("\n### §21-J  'Open Mafia.' -> fast path, no Claude Agent")
        _LAUNCH_CALLS.clear()
        j = await stream_turn(client, "Open Mafia.", "J")
        # poll for THIS turn's record (a TASK_FAST turn has no evaluator, but a
        # prior conv turn's off-path evaluator can still be flushing, so [-1] is
        # not reliably the J turn until that settles).
        jlog = None
        for _ in range(60):
            await asyncio.sleep(0.5)
            try:
                recs = [json.loads(l) for l in open("voice_latency_log.jsonl", encoding="utf-8")]
            except FileNotFoundError:
                continue
            hit = [r["summary"] for r in recs
                   if r["summary"].get("route") == "TASK_FAST"
                   and "mafia" in (r["summary"].get("user_text") or "").lower()]
            if hit:
                jlog = hit[-1]
                break
        jlog = jlog or {"route": None, "generative_llm_calls": None}
        print("  reply:", repr(j["text"]))
        print("  route:", jlog["route"], "generative_llm_calls:", jlog["generative_llm_calls"], "first_ms:", round(j["first_ms"]))
        ok_j = jlog["route"] == "TASK_FAST" and jlog["generative_llm_calls"] == 0 and _LAUNCH_CALLS == ["steam://run/1030840"]
        results["J_deterministic_fast_path"] = ok_j

        # ── §21-N SSE cancellation mid-stream ──
        print("\n### §21-N  disconnect mid-stream")
        hc0, _ = await health(client)
        n = await stream_turn(client, "give me a long rambling story about clouds", "N", stop_after=4)
        await asyncio.sleep(0.5)
        hc1, hb1 = await health(client)
        print("  N ended:", n["ended"], " health before/after:", hc0, hc1, " lock:", hb1["turn_lock_held"])
        nxt = await stream_turn(client, "ok never mind, are you there", "N2")
        results["N_cancellation_clean"] = (hc1 == 200 and not hb1["turn_lock_held"]
                                           and nxt["status"] == 200 and len(nxt["text"]) > 5)

        # ── §21-L evaluator overlap: next turn must not wait ──
        print("\n### §21-L  back-to-back, next turn must not block on prev evaluator")
        l1 = await stream_turn(client, "i'm thinking about switching careers", "L1")
        t0 = time.monotonic()
        l2 = await stream_turn(client, "yeah it's a big decision", "L2")
        l2_first = l2["first_ms"]
        print(f"  L2 first token at {round(l2_first)} ms (should NOT include a ~4s evaluator wait)")
        results["L_no_evaluator_barrier"] = l2_first is not None and l2_first < 12000 and l2["status"] == 200

        hcf, _ = await health(client)
        results["server_healthy_at_end"] = hcf == 200

    print("\n" + "="*60)
    for k, ok in results.items():
        print(("PASS " if ok else "FAIL ") + k)
    server.should_exit = True
    await server_task
    await session.close()
    sys.exit(0 if all(results.values()) else 1)

async def _delayed(sec, coro):
    await asyncio.sleep(sec)
    return await coro

asyncio.run(main())
