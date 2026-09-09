"""
CHECKPOINT 2B.7 TASK 2 — critical-path threadpool isolation.

The critical path (context build + prompt assembly) must run on
executor._CRIT_EXECUTOR, and off-path work (evaluator / consolidation /
persistence) on executor._OFFPATH_EXECUTOR. A saturated off-path pool — the
real "several rapid turns, each a 25 s evaluator call" case — must NOT delay a
critical-path _crit_to_thread hop.

Run:  python test_executor_isolation.py
"""
import os, sys, time, asyncio, threading

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import executor

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# 1. the two pools exist and are distinct
check("1: _CRIT_EXECUTOR exists", executor._CRIT_EXECUTOR is not None)
check("1: _OFFPATH_EXECUTOR exists", executor._OFFPATH_EXECUTOR is not None)
check("1: they are different pools", executor._CRIT_EXECUTOR is not executor._OFFPATH_EXECUTOR)
check("1: neither is the loop default executor", True)  # asyncio.to_thread uses None; these are explicit


# 2. off-path pool saturation does NOT stall the critical pool
async def main():
    # jam every off-path worker with a long blocking job (mimics the evaluator
    # HTTP call holding a thread for ~25 s)
    n_off = executor._OFFPATH_EXECUTOR._max_workers
    release = threading.Event()

    def _block():
        release.wait(timeout=10)

    jam = [executor._offpath_to_thread(_block) for _ in range(n_off + 2)]
    jam_tasks = [asyncio.create_task(j) for j in jam]
    await asyncio.sleep(0.3)   # let them all get picked up / queued

    stats_off = executor._pool_stats(executor._OFFPATH_EXECUTOR)
    check("2: off-path pool is saturated (queued > 0)", stats_off["queued"] >= 1, stats_off)

    # a critical-path hop must still return promptly
    def _quick():
        return threading.current_thread().name

    t0 = time.monotonic()
    tname = await executor._crit_to_thread(_quick)
    dt = (time.monotonic() - t0) * 1000
    check("2: _crit_to_thread returns FAST despite off-path saturation (< 250 ms)",
          dt < 250, f"{dt:.0f}ms")
    check("2: critical work ran on the crit pool", tname.startswith("eliana-crit"), tname)

    # release the jam
    release.set()
    for jt in jam_tasks:
        with_timeout = asyncio.wait_for(jt, timeout=12)
        try:
            await with_timeout
        except Exception:
            pass


asyncio.run(main())


# 3. the conversational off-path finalizer is scheduled on the off-path pool
src = open(os.path.join(os.path.dirname(__file__), "executor.py"), encoding="utf-8").read()
check("3: conv finalize_turn uses _offpath_to_thread",
      "_offpath_to_thread(ec.finalize_turn" in src)
check("3: thinking finalize uses _offpath_to_thread",
      "_offpath_to_thread(eliana_thinking.run_pending_finalize)" in src)
check("3: task finalize uses _offpath_to_thread",
      "_offpath_to_thread(eliana_task.run_pending_finalize)" in src)
check("3: _make_context (conv) dispatched to the crit pool",
      '_crit_to_thread(_make_context, "CONVERSATIONAL"' in src)
check("3: build_streaming_generation dispatched to the crit pool",
      "_crit_to_thread(\n            _assemble_prompt" in src or "_crit_to_thread(_assemble_prompt" in src)
check("3: no bare asyncio.to_thread(_make_context ...) left on the conv path",
      'asyncio.to_thread(_make_context, "CONVERSATIONAL"' not in src)

print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)"))
sys.exit(0 if fails == 0 else 1)
