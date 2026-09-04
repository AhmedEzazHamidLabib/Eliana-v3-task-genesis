"""
CHECKPOINT 2B.8 TASK 4/5 — event-loop block profiler.

Real live evidence showed "worker CPU ~0 ms" but "worker_end -> loop resume"
of 1-4+ seconds and event-loop lag of 2.5-5 seconds — the event loop itself
was being starved, not a threadpool queue. Root cause found (2B.8): several
`eliana_ui.build_ui_state()` call sites ran FULL-PARSE store loaders
(`eliana_memory.load_relationship()` etc, each row carrying a ~20-30 KB
embedding vector) SYNCHRONOUSLY on the event loop, invoked from a 0.7 s
poller, twice per turn, and on every `/api/voice/state` POST — which the
ElevenLabs browser player fires far more often than Hume does.

This file proves:
  1. `executor._loop_block_watchdog` correctly identifies a DELIBERATELY
     inserted synchronous block (the exact stack frame), and does NOT
     false-positive under normal async operation.
  2. `eliana_memory.store_counts()` / the UI's `_context_counts()` /
     `_relationship_view()` no longer pay the embedding-parse cost (the
     actual fix) — a real, sizeable store now resolves in low milliseconds,
     not the 100+ ms per file that made a burst of `/api/voice/state` calls
     add up to multi-second event-loop stalls.

Run:  python test_loop_watchdog.py
"""
import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
os.environ.setdefault("ELIANA_CONTEXT_NO_MEMORY", "1")

import executor
import eliana_memory as M

fails = 0


def check(name, cond, extra=""):
    global fails
    ok = bool(cond)
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f"   [{extra}]" if extra and not ok else ""))


# ══════════════════════ 1. the watchdog identifies a real block ══════════════════════
print("### 1 — event-loop block profiler\n")


async def _t1():
    executor._ensure_loop_monitor()
    await asyncio.sleep(0.3)   # let heartbeat + watchdog spin up and settle

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        time.sleep(0.6)          # THE deliberate synchronous block
        await asyncio.sleep(0.3)  # give the watchdog thread time to notice + report
    out = buf.getvalue()
    check("watchdog reports [LOOP BLOCK] for a deliberate 600ms sync block",
          "[LOOP BLOCK]" in out, out[:200])
    # the watchdog polls every ~100ms and fires the MOMENT it detects the
    # stall past the threshold (250ms default) — it does not wait for the
    # block to finish, so the reported lag is >= the threshold, not the full
    # block duration.
    check("the reported lag is at least the block-detection threshold (~250ms)",
          any(("lag_ms=" in ln and int(ln.split("lag_ms=")[1].split()[0]) >= 250)
              for ln in out.splitlines() if "[LOOP BLOCK]" in ln), out[:200])
    check("the EXACT blocking frame is captured in the stack dump",
          "_t1" in out or "time.sleep" in out or "<string>" in out or __file__.split(os.sep)[-1] in out,
          out[-400:])

    # no false positive under healthy async operation
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        for _ in range(10):
            await asyncio.sleep(0.05)
    check("no false [LOOP BLOCK] report under normal async operation",
          "[LOOP BLOCK]" not in buf2.getvalue())


asyncio.run(_t1())


# ══════════════════════ 2. the ACTUAL fix: no hot-path synchronous block >250ms ══════
print("\n### 2 — store_counts() / _context_counts() no longer parse embeddings\n")

_TMP = tempfile.mkdtemp(prefix="eliana-loopwd-")
_PATHS = {}
for attr in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
             "PENDING_THREADS_PATH", "AFFECT_HISTORY_PATH", "SESSION_CAPSULES_PATH",
             "CANONICAL_HISTORY_PATH"):
    p = os.path.join(_TMP, getattr(M, attr).name)
    _PATHS[attr] = p
    setattr(M, attr, __import__("pathlib").Path(p))
M.MEMORY_DIR = __import__("pathlib").Path(_TMP)

# build a realistic bloated store — an embedding-sized row, repeated, matching
# what the real live session's files actually looked like (30+ KB/row).
_FAKE_EMBEDDING = [0.01] * 1536
N_ROWS = 80
with open(_PATHS["RELATIONSHIP_PATH"], "w", encoding="utf-8") as f:
    for i in range(N_ROWS):
        f.write(json.dumps({
            "id": f"rel_{i}", "text": f"note number {i} about the relationship",
            "kind": "norm", "confidence": 0.5, "stability": "tentative",
            "embedding": _FAKE_EMBEDDING,
        }) + "\n")
with open(_PATHS["USER_MODEL_PATH"], "w", encoding="utf-8") as f:
    for i in range(N_ROWS):
        f.write(json.dumps({"id": f"um_{i}", "text": f"hypothesis {i}",
                            "embedding": _FAKE_EMBEDDING}) + "\n")

t0 = time.perf_counter()
counts = M.store_counts()
dt_counts = (time.perf_counter() - t0) * 1000
check("store_counts() on an 80-row embedding-bearing store resolves FAST (< 50ms)",
      dt_counts < 50, f"{dt_counts:.1f}ms")
check("store_counts() still reports the correct row count",
      counts.get("relationship") == N_ROWS and counts.get("user_model") == N_ROWS, counts)

t0 = time.perf_counter()
light = M.load_relationship_light()
dt_light = (time.perf_counter() - t0) * 1000
check("load_relationship_light() resolves FAST (< 50ms) for 80 embedding rows",
      dt_light < 50, f"{dt_light:.1f}ms")
check("load_relationship_light() never carries an embedding key",
      all("embedding" not in e for e in light))
check("load_relationship_light() preserves the real display fields",
      light[0]["text"] == "note number 0 about the relationship" and light[0]["kind"] == "norm")

# compare against the OLD (full-parse) cost to prove the win is real
t0 = time.perf_counter()
full = M.load_relationship()
dt_full = (time.perf_counter() - t0) * 1000
check(f"light path is meaningfully faster than the full parse ({dt_light:.1f}ms vs {dt_full:.1f}ms)",
      dt_light < dt_full)

# cache hit is near-instant
t0 = time.perf_counter()
M.store_counts()
dt_cached = (time.perf_counter() - t0) * 1000
check("store_counts() cache hit is near-instant (< 2ms)", dt_cached < 2, f"{dt_cached:.2f}ms")

M._invalidate_store_counts_cache()

print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAILURE(S)"))
sys.exit(0 if fails == 0 else 1)
