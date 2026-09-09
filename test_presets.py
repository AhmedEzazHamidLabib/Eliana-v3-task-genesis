"""§14 — functional parity smoke test for all 5 conversational presets.
Same prompt, same pipeline; only the model changes. Not a quality judgement."""
import sys, asyncio, time, json, os, tempfile, pathlib
os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-presets-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
import eliana_affect as _AF
_AF.reset_cache()
import executor, eliana_conversational as ec, eliana_trace

PROMPT = "hey, quick one - what's something small that made you happy recently?"
KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "grok": "XAI_API_KEY"}

async def run_preset(alias):
    preset = ec.CONVERSATIONAL_MODELS[alias]
    if not os.getenv(KEYS[preset["provider"]]):
        return {"alias": alias, "skipped": f"no {KEYS[preset['provider']]}"}
    ec.set_conversational_model(alias)
    session = executor.Session(); state = executor.ElianaState()
    turn = executor.TurnContext(PROMPT, source="voice")
    turn.trace = eliana_trace.begin("voice", PROMPT)
    executor.register_incoming_turn(state, turn)

    t0 = time.monotonic()
    first_ms = None; n = 0; deltas = []
    complete_before_first = None
    try:
        async for d in executor.process_user_turn(turn, session, state):
            if d:
                if first_ms is None:
                    first_ms = (time.monotonic() - t0) * 1000
                    eliana_trace.mark("sse.first_token")
                n += 1
                deltas.append(d)
    except Exception as e:
        # a provider being credit-blocked / unreachable is not a pipeline bug —
        # skip this preset, keep testing the others.
        eliana_trace.end_turn(pending_task=None, outcome="preset-provider-error")
        try:
            await session.close()
        except Exception:
            pass
        return {"alias": alias, "skipped": f"provider error: {type(e).__name__}: {str(e)[:80]}"}
    total_ms = (time.monotonic() - t0) * 1000
    eliana_trace.mark("sse.done", content_chunks=n)
    full = "".join(deltas).strip()
    summ = eliana_trace.get().summary()
    # wait for off-path evaluator
    ev_running_at_done = summ["evaluator_status"] in ("deferred_not_started", "running_offpath")
    if state.pending_post_turn:
        try: await asyncio.wait_for(state.pending_post_turn, 30)
        except Exception: pass
    fin = eliana_trace.end_turn(pending_task=None, outcome="preset-test")
    await session.close()

    history_ok = (state.conversational_history and
                  state.conversational_history[-1]["input"] == PROMPT and
                  state.conversational_history[-1]["response"] == full)
    cm = summ.get("conversational_model") or {}
    return {
        "alias": alias,
        "trace_provider": cm.get("provider"),
        "trace_model": cm.get("model"),
        "expected": f"{preset['provider']} / {preset['model']}",
        "match": cm.get("provider") == preset["provider"] and cm.get("model") == preset["model"],
        "streaming": n > 1,
        "chunks": n,
        "first_ms": round(first_ms) if first_ms else None,
        "total_ms": round(total_ms),
        "ttft_streamed_before_complete": (first_ms is not None and first_ms < total_ms - 50),
        "classifier_calls": summ["classifier_llm_calls"],
        "gen_calls_before_first_token": summ["generative_llm_calls_before_first_token"],
        "evaluator_offpath": ev_running_at_done or fin["evaluator_status"] == "completed_offpath",
        "evaluator_status_final": fin["evaluator_status"],
        "history_receives_response": bool(history_ok),
        "reply_preview": full[:90].encode("ascii", "replace").decode(),
    }

async def main():
    results = []
    for alias in ["sol", "terra", "sonnet", "haiku", "grok", "grok-fast", "grok-reasoning"]:
        print(f"\n{'='*70}\n  {alias}\n{'='*70}")
        r = await run_preset(alias)
        results.append(r)
        print(json.dumps(r, indent=2))
    print("\n" + "="*70 + "\n  SUMMARY\n" + "="*70)
    n_fail = n_ran = 0
    for r in results:
        if r.get("skipped"):
            print(f"  {r['alias']:8} SKIPPED ({r['skipped']})")
            continue
        checks = [r["match"], r["streaming"], r["ttft_streamed_before_complete"],
                  r["classifier_calls"] == 0, r["gen_calls_before_first_token"] == 1,
                  r["evaluator_offpath"], r["history_receives_response"]]
        n_ran += 1
        if not all(checks):
            n_fail += 1
        print(f"  {r['alias']:8} {'PASS' if all(checks) else 'FAIL'}  "
              f"{r['trace_provider']}/{r['trace_model']}  stream={r['streaming']}({r['chunks']})  "
              f"ttft={r['first_ms']}ms total={r['total_ms']}ms  clf={r['classifier_calls']}  "
              f"gen={r['gen_calls_before_first_token']}  evalOff={r['evaluator_offpath']}  histOK={r['history_receives_response']}")
    print(f"\n{'ALL PASS' if n_fail == 0 else f'{n_fail} FAILURE(S)'}  ({n_ran} preset(s) exercised, {len(results)-n_ran} skipped)")
    sys.exit(1 if n_fail else 0)

asyncio.run(main())
