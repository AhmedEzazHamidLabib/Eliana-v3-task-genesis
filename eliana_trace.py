"""
eliana_trace.py — voice-turn latency instrumentation (DIAGNOSTIC ONLY).

This module adds NOTHING to Eliana's cognition. It records monotonic
timestamps around each latency-producing stage of a single user turn,
under one shared turn ID, then prints a compact per-turn summary and
appends one JSON line to voice_latency_log.jsonl.

Why an 8th file (the project deliberately stays at 7 core modules):
this is temporary measurement scaffolding, not a cognitive component.
Keeping it in one place means every instrumented call site is a single
guarded one-liner (`trace.mark(...)` / `with trace.span(...):`) instead
of timing globals smeared across six modules. Delete this file and the
`trace.*` call sites to remove instrumentation entirely; every call here
is a no-op when no turn is active, so the cognitive modules keep working
standalone and under test.

Concurrency (2026-08-28): Hume can overlap CLM requests (premature
endpointing + continued speech), so "the active turn" is REQUEST-LOCAL,
held in a ContextVar. Each Starlette request handler / asyncio task has
its own copy, so `trace.mark(...)` from request A never lands on request
B's trace. `asyncio.to_thread` propagates the ContextVar into worker
threads, so memory/embedding spans still attach correctly. Deferred
off-path work (evaluator) that outlives the request is pinned explicitly
with `bind(captured_trace)`. Hume audio callbacks run in a different task
(no ContextVar); they correlate to a recent trace via `_recent`.
"""

from __future__ import annotations

import contextvars
import json
import os
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

_LOG_PATH = Path(__file__).resolve().parent / "voice_latency_log.jsonl"

# Master switch. Set ELIANA_TRACE=0 to compile every call site into a no-op.
_ENABLED = os.getenv("ELIANA_TRACE", "1") not in ("0", "false", "False", "")

_lock = threading.Lock()
# REQUEST-LOCAL active turn — the core of concurrency-safe tracing.
_active_cv: "contextvars.ContextVar[Optional[TurnTrace]]" = contextvars.ContextVar(
    "eliana_active_turn", default=None
)
_last: Optional["TurnTrace"] = None
_recent: "deque[TurnTrace]" = deque(maxlen=12)  # for Hume-audio correlation only


class TurnTrace:
    def __init__(self, source: str, user_text: Optional[str] = None):
        self.turn_id = uuid.uuid4().hex[:12]
        self.source = source              # "voice" | "typed" | "synthetic"
        self.user_text = (user_text or "")[:200]
        self.t0 = time.monotonic()
        self.wall_start = time.time()
        # each event: {"label": str, "t": <seconds since t0>, "meta": {...}}
        self.events: list[dict] = []
        self._open_spans: dict[str, float] = {}
        self.mark("turn.created", source=source)

    # ── recording ────────────────────────────────────────────────────────
    def mark(self, label: str, **meta) -> None:
        self.events.append({
            "label": label,
            "t": round(time.monotonic() - self.t0, 4),
            "meta": meta or {},
        })

    def span_start(self, name: str, **meta) -> None:
        self._open_spans[name] = time.monotonic()
        self.mark(f"{name}.start", **meta)

    def span_end(self, name: str, **meta) -> None:
        started = self._open_spans.pop(name, None)
        if started is not None:
            meta = {**meta, "dur_ms": round((time.monotonic() - started) * 1000, 1)}
        self.mark(f"{name}.end", **meta)

    # ── queries used by the summary ──────────────────────────────────────
    def first_t(self, *labels: str) -> Optional[float]:
        hits = [e["t"] for e in self.events if e["label"] in labels]
        return min(hits) if hits else None

    def last_t(self, *labels: str) -> Optional[float]:
        hits = [e["t"] for e in self.events if e["label"] in labels]
        return max(hits) if hits else None

    def span_dur(self, name: str) -> Optional[float]:
        s = self.first_t(f"{name}.start")
        e = self.last_t(f"{name}.end")
        if s is None or e is None:
            return None
        return e - s

    def _span_dur_all(self, name: str) -> Optional[float]:
        """Summed duration of EVERY occurrence of a repeatable span (e.g. `embed`
        may fire once per turn, or several times if retrieval re-embeds)."""
        starts = [e["t"] for e in self.events if e["label"] == f"{name}.start"]
        ends = [e["t"] for e in self.events if e["label"] == f"{name}.end"]
        if not starts or len(ends) != len(starts):
            return self.span_dur(name)
        return sum(en - st for st, en in zip(sorted(starts), sorted(ends)))

    def meta_of(self, label: str) -> dict:
        for e in self.events:
            if e["label"] == label:
                return e["meta"]
        return {}

    def _gap_s(self, a: str, b: str) -> Optional[float]:
        ta, tb = self.first_t(a), self.first_t(b)
        return None if (ta is None or tb is None) else (tb - ta)

    def _pregen_loop_lag(self) -> Optional[float]:
        vals = [v for v in ((self.meta_of("ctx.resumed") or {}).get("loop_lag_ms"),
                            (self.meta_of("prompt_assembly.resumed") or {}).get("loop_lag_ms"))
                if v is not None]
        return max(vals) if vals else None

    # ── output ──────────────────────────────────────────────────────────
    def summary(self) -> dict:
        def ms(x: Optional[float]) -> Optional[float]:
            return None if x is None else round(x * 1000, 1)

        # first model/API call of any kind after the request landed
        first_call = self.first_t(
            "classifier.start", "embed.start",
            "final_llm.start", "evaluator.start", "task_llm.start",
            "thinking_llm.start",
        )
        final_llm_start = self.first_t("final_llm.start", "task_llm.start", "thinking_llm.start")
        final_llm_ttft = self.first_t("final_llm.first_token", "task_llm.first_token",
                                      "thinking_llm.first_token")
        final_llm_end = self.last_t("final_llm.end", "task_llm.end", "thinking_llm.end")
        # "response generation complete" = the moment the full reply text is
        # in hand and ready to hand off (first SSE token), NOT final_llm.end —
        # the evaluator + persistence still run between those two points.
        response_ready = self.first_t("sse.first_token") or final_llm_end

        ttft = None
        if final_llm_start is not None and final_llm_ttft is not None:
            ttft = final_llm_ttft - final_llm_start

        final_meta = (self.meta_of("final_llm.end") or self.meta_of("task_llm.end")
                      or self.meta_of("thinking_llm.end"))
        sse_chunks = self.meta_of("sse.done").get("content_chunks")

        streamed_into_hume = bool(final_meta.get("streamed")) and (sse_chunks or 0) > 1

        first_sse = self.first_t("sse.first_token")
        eval_start = self.first_t("evaluator.start")
        eval_end = self.last_t("evaluator.end")
        deferred = self.first_t("evaluator.deferred") is not None
        # Distinguish the real states — the summary prints at [DONE], BEFORE
        # the deferred evaluator has necessarily started, so "not started
        # yet" must not read as "ran on-path".
        if eval_start is None:
            evaluator_status = "deferred_not_started" if deferred else "none"
        elif eval_end is None:
            evaluator_status = "running_offpath" if deferred else "running_onpath"
        elif deferred or (first_sse is not None and eval_start >= first_sse):
            evaluator_status = "completed_offpath"
        else:
            evaluator_status = "completed_onpath"
        evaluator_offpath = evaluator_status in (
            "deferred_not_started", "running_offpath", "completed_offpath")

        # everything blocking between turn start and the final generation call
        anchor = self.first_t("turn_lock.acquired") or 0.0
        pre_gen = None
        if final_llm_start is not None:
            pre_gen = final_llm_start - anchor

        classifier_calls = sum(1 for e in self.events if e["label"] == "classifier.end")
        # actual generative LLM calls made this turn (any point)
        llm_calls = sum(1 for e in self.events if e["label"] in (
            "final_llm.start", "task_llm.start", "thinking_llm.start"))
        # which conversational preset produced this turn's generation
        _fm = self.meta_of("final_llm.start")
        conv_model = ({"alias": _fm.get("model_alias"), "provider": _fm.get("provider"),
                       "model": _fm.get("model")} if _fm.get("model_alias") else None)
        # route.forced is the FINAL routing decision (manual prefix, task
        # lock, greeting, or the registered-action fast path) and wins over
        # the earlier intent-detector guess.
        route = (self.meta_of("route.forced").get("mode")
                 or self.meta_of("intent_detector.end").get("result")
                 or self.meta_of("classifier.end").get("result"))
        superseded = self.first_t("turn.superseded") is not None

        # ── task-specific timing (only meaningful when a task ran) ──
        exec_dur = self.span_dur("executor") or self.span_dur("executor_send")
        task_stages = {
            "route_detection_ms": ms(self.span_dur("intent_detector")),
            "ack_sse_ms": ms(self.first_t("ack.emitted")),
            "executor_start_ms": ms(self.first_t("executor.start", "executor_send.start")),
            "executor_wallclock_ms": ms(exec_dur),
            "completion_sse_ms": ms(self.first_t("task.completion_emitted")),
            "total_task_ms": ms(self.first_t("sse.done")),
        } if route in ("TASK", "TASK_FAST", "TASK_LOCK") else None

        return {
            "turn_id": self.turn_id,
            "source": self.source,
            "route": route,
            "superseded": superseded,
            "conversational_model": conv_model,
            "user_text": self.user_text,
            "stages_ms": {
                "request_received->first_model_call": ms(first_call),
                "intent_detector_duration": ms(self.span_dur("intent_detector")),
                "router_duration": ms(self.span_dur("classifier")),
                "memory_duration": ms(self.span_dur("memory")),
                # fine-grained PRE-GENERATION breakdown so no time is hidden
                "context_build_duration": ms(self.span_dur("context_build")),
                "ctx_embed_duration": ms(self.span_dur("ctx.embed")),
                "ctx_stores_duration": ms(self.span_dur("ctx.stores")),
                "embed_duration_total": ms(self._span_dur_all("embed")),
                "prompt_assembly_duration": ms(self.span_dur("prompt_assembly")),
                # 2B.7 pool-hop split
                "ctx_pool_queue_wait": ms(self._gap_s("ctx.dispatch", "context_build.worker_begin")),
                "ctx_worker_cpu": ms(self._gap_s("context_build.worker_begin", "context_build.worker_end")),
                "ctx_loop_resume": ms(self._gap_s("context_build.worker_end", "ctx.resumed")),
                "pa_pool_queue_wait": ms(self._gap_s("prompt_assembly.dispatch", "prompt_assembly.worker_begin")),
                "pa_worker_cpu": ms(self._gap_s("prompt_assembly.worker_begin", "prompt_assembly.worker_end")),
                "pa_loop_resume": ms(self._gap_s("prompt_assembly.worker_end", "prompt_assembly.resumed")),
                "event_loop_lag_max_pregen": self._pregen_loop_lag(),
                # 2B.6 fine-grained PRE-GEN + TTFT attribution
                "ctx_threadpool_queue_wait": ms(
                    (self.first_t("context_build.start") or 0) - (self.first_t("ctx.dispatch") or 0)
                    if self.first_t("ctx.dispatch") is not None
                    and self.first_t("context_build.start") is not None else None),
                "ctx_to_prompt_assembly_gap": ms(
                    (self.first_t("prompt_assembly.start") or 0) - (self.first_t("context_build.end") or 0)
                    if self.first_t("context_build.end") is not None
                    and self.first_t("prompt_assembly.start") is not None else None),
                "prompt_assembly_to_dispatch_gap": ms(
                    (self.first_t("final_llm.start") or 0) - (self.first_t("prompt_assembly.end") or 0)
                    if self.first_t("prompt_assembly.end") is not None
                    and self.first_t("final_llm.start") is not None else None),
                "ttft_local_dispatch_prep": ms(
                    (self.first_t("final_llm.provider_dispatch") or 0) - (self.first_t("final_llm.dispatch") or 0)
                    if self.first_t("final_llm.dispatch") is not None
                    and self.first_t("final_llm.provider_dispatch") is not None else None),
                "ttft_provider_connect": ms(
                    (self.first_t("final_llm.stream_open") or 0) - (self.first_t("final_llm.provider_dispatch") or 0)
                    if self.first_t("final_llm.provider_dispatch") is not None
                    and self.first_t("final_llm.stream_open") is not None else None),
                "ttft_provider_to_first_token": ms(
                    (self.first_t("final_llm.first_token") or 0) - (self.first_t("final_llm.stream_open") or 0)
                    if self.first_t("final_llm.stream_open") is not None
                    and self.first_t("final_llm.first_token") is not None else None),
                "pre_generation_total": ms(pre_gen),
                "ack_at": ms(self.first_t("ack.emitted")),
                # final_llm_ttft is ONLY reported when a generative LLM ran;
                # never label executor time as LLM TTFT.
                "final_llm_ttft": ms(ttft) if llm_calls else None,
                "final_llm_wallclock": ms(self.span_dur("final_llm")
                                          or self.span_dur("task_llm")
                                          or self.span_dur("thinking_llm")) if llm_calls else None,
                "executor_wallclock": ms(exec_dur),
                "evaluator_duration": ms(self.span_dur("evaluator")),
                "persist_duration": ms(self.span_dur("persist")),
                "request_received->first_sse_token": ms(first_sse),
                "request_received->first_hume_audio": ms(self.first_t("hume.audio_first")),
                "request_received->sse_done": ms(self.first_t("sse.done")),
                "total_response_generation": ms(response_ready),
            },
            "task_stages_ms": task_stages,
            "embedding_calls": sum(1 for e in self.events if e["label"] == "embed.end"),
            "classifier_llm_calls": classifier_calls,
            "generative_llm_calls": llm_calls,
            "generative_llm_calls_before_first_token": self._count_pre_response_llm_calls(),
            "final_llm_streamed": bool(final_meta.get("streamed")),
            "streamed_token_by_token_into_hume": streamed_into_hume,
            "sse_content_chunks": sse_chunks,
            "evaluator_status": evaluator_status,
            "evaluator_offpath": evaluator_offpath,
            "intent_detector_result": self.meta_of("intent_detector.end").get("result"),
        }

    def _count_pre_response_llm_calls(self) -> int:
        # GENERATIVE LLM calls that begin before the first spoken token.
        # Post-refactor this must be exactly 1 for a conversational turn
        # (the single folded generation call). Classifier + embeddings are
        # not generative; the internal-state call no longer exists.
        first_sse = self.first_t("sse.first_token")
        n = 0
        for e in self.events:
            if e["label"] in ("final_llm.start", "task_llm.start", "thinking_llm.start"):
                if first_sse is None or e["t"] <= first_sse:
                    n += 1
        return n

    def render(self) -> str:
        # ASCII only — this prints to the Windows console (cp1252), which
        # cannot encode box-drawing chars or em dashes.
        s = self.summary()
        g = s["stages_ms"]
        bar = "-" * 62

        def row(label: str, key: str) -> str:
            v = g.get(key)
            val = "     n/a " if v is None else f"{v:>9.1f}"
            return f"  {label:<44} {val} ms"

        text = self.user_text[:70].encode("ascii", "replace").decode("ascii")
        sup = "  [SUPERSEDED - this partial turn was replaced by a fuller one]" if s["superseded"] else ""
        cm = s.get("conversational_model")
        cm_line = (f" model: {cm['alias']} -> {cm['provider']} / {cm['model']}" if cm else None)
        lines = [
            "",
            bar,
            f" TURN {s['turn_id']}  ({s['source']}, route={s['route']})" + sup,
            f" \"{text}\"",
        ]
        if cm_line:
            lines.append(cm_line)
        lines.append(bar)
        ts = s.get("task_stages_ms")
        if ts:
            def trow(label, key):
                v = ts.get(key)
                return f"  {label:<44} {'     n/a ' if v is None else f'{v:>9.1f}'} ms"
            lines += [
                trow("route detection", "route_detection_ms"),
                trow("ack -> SSE", "ack_sse_ms"),
                trow("executor start", "executor_start_ms"),
                trow("executor wallclock", "executor_wallclock_ms"),
                trow("completion response emitted", "completion_sse_ms"),
                trow("total task wallclock (-> [DONE])", "total_task_ms"),
                bar,
                f"  generative LLM calls={s['generative_llm_calls']}  "
                f"(deterministic fast path = 0)  evaluator: {s['evaluator_status']}",
                bar,
            ]
            return "\n".join(lines)
        # reconcile the PRE-GENERATION window: everything from turn_lock.acquired
        # to final_llm.start should add up to pre_generation_total.
        pg = g.get("pre_generation_total")

        # ── 2B.6 fine-grained PRE-GENERATION attribution ──────────────────
        # threadpool queue wait = dispatch mark (on the loop) -> span .start
        # (inside the worker). LOCAL dispatch prep + UPSTREAM provider TTFT are
        # split by the stream_model marks. What remains "unaccounted" after all
        # of this is genuine event-loop scheduling jitter and should be small.
        def gap(a: str, b: str):
            ta, tb = self.first_t(a), self.first_t(b)
            return None if (ta is None or tb is None) else round((tb - ta) * 1000, 1)

        ctx_queue = gap("ctx.dispatch", "context_build.start")
        ctx_to_pa = gap("context_build.end", "prompt_assembly.start")
        pa_to_gen = gap("prompt_assembly.end", "final_llm.start")
        # 2B.7 — split the pool hop into: queue wait (dispatch -> worker_begin),
        # actual CPU in the worker (worker_begin -> worker_end), loop-resume
        # delay (worker_end -> the next loop-side mark). A multi-second gap in
        # any of these has a NAMED owner now.
        ctx_pool_wait = gap("ctx.dispatch", "context_build.worker_begin")
        ctx_cpu = gap("context_build.worker_begin", "context_build.worker_end")
        ctx_resume = gap("context_build.worker_end", "ctx.resumed")
        pa_pool_wait = gap("prompt_assembly.dispatch", "prompt_assembly.worker_begin")
        pa_cpu = gap("prompt_assembly.worker_begin", "prompt_assembly.worker_end")
        pa_resume = gap("prompt_assembly.worker_end", "prompt_assembly.resumed")
        ctx_lag = (self.meta_of("ctx.resumed") or {}).get("loop_lag_ms")
        pa_lag = (self.meta_of("prompt_assembly.resumed") or {}).get("loop_lag_ms")
        crit_pool = (self.meta_of("ctx.dispatch") or {}).get("crit_pool")
        offpath_pool = (self.meta_of("ctx.dispatch") or {}).get("offpath_pool")
        ctx_thread = (self.meta_of("context_build.worker_begin") or {}).get("thread")
        # TTFT breakdown — these are AFTER final_llm.start, i.e. inside
        # final_llm_ttft, not inside pre_generation_total.
        gen_prep = gap("final_llm.dispatch", "final_llm.provider_dispatch")
        prov_connect = gap("final_llm.provider_dispatch", "final_llm.stream_open")
        prov_ttft = gap("final_llm.stream_open", "final_llm.first_token")

        def qrow(label, v):
            return f"  {label:<44} {'     n/a ' if v is None else f'{v:>9.1f}'} ms"

        acct = sum(v for v in (g.get("intent_detector_duration"),
                               g.get("context_build_duration"),
                               g.get("prompt_assembly_duration"),
                               ctx_queue, ctx_to_pa, pa_to_gen) if v)
        unexplained = None if pg is None else round(pg - acct, 1)
        lines += [
            row("intent detector (local)", "intent_detector_duration"),
            row("router / classifier LLM", "router_duration"),
            qrow("ctx crit-pool queue wait", ctx_pool_wait if ctx_pool_wait is not None else ctx_queue),
            qrow("ctx worker CPU (retrieval+embed)", ctx_cpu),
            qrow("ctx worker_end -> loop resume", ctx_resume),
            row("  context build span (queue+cpu+resume)", "context_build_duration"),
            row("  - query embedding", "ctx_embed_duration"),
            row("  - memory / user-model / narrative", "memory_duration"),
            row("  - relationship / self / threads", "ctx_stores_duration"),
            row("  - embedding calls (summed, all)", "embed_duration_total"),
            qrow("ctx.end -> prompt assembly (loop sync)", ctx_to_pa),
            qrow("pa crit-pool queue wait", pa_pool_wait),
            qrow("pa worker CPU (string build)", pa_cpu),
            qrow("pa worker_end -> loop resume", pa_resume),
            row("  prompt assembly span (queue+cpu+resume)", "prompt_assembly_duration"),
            qrow("prompt assembly -> generation dispatch", pa_to_gen),
            f"  {'event-loop lag (worst, pre-gen window)':<44} "
            + (f"{max(x for x in (ctx_lag, pa_lag) if x is not None):>9.1f} ms"
               if any(x is not None for x in (ctx_lag, pa_lag)) else "     n/a  ms"),
            f"  crit-pool@dispatch: {crit_pool}   offpath-pool: {offpath_pool}",
            "  internal-state/reflection                folded into final generation call",
            row("PRE-GENERATION TOTAL", "pre_generation_total"),
            f"  {'PRE-GEN unaccounted (loop jitter, residual)':<44} "
            + ("     n/a " if unexplained is None else f"{unexplained:>9.1f}") + " ms",
            bar,
            "  FINAL-LLM TTFT breakdown (local dispatch vs UPSTREAM provider):",
            qrow("local dispatch prep (to stream_model)", gen_prep),
            qrow("provider connect + headers (UPSTREAM)", prov_connect),
            qrow("provider gen -> first token (UPSTREAM)", prov_ttft),
            row("ack emitted at", "ack_at"),
            row("final LLM TTFT", "final_llm_ttft"),
            row("final LLM wallclock", "final_llm_wallclock"),
            row("evaluator duration (OFF-PATH)", "evaluator_duration"),
            row("persist duration (OFF-PATH)", "persist_duration"),
            row("request_received -> first SSE token", "request_received->first_sse_token"),
            row("request_received -> first Hume audio", "request_received->first_hume_audio"),
            row("request_received -> SSE [DONE]", "request_received->sse_done"),
            row("total response generation", "total_response_generation"),
            bar,
            f"  route={s['route']}  classifier LLM calls={s['classifier_llm_calls']}  "
            f"generative LLM calls before first token={s['generative_llm_calls_before_first_token']}  "
            f"embeddings={s['embedding_calls']}  SSE chunks={s['sse_content_chunks']}",
            f"  final LLM streamed: {s['final_llm_streamed']}   "
            f"token-by-token into Hume: {s['streamed_token_by_token_into_hume']}",
            f"  evaluator: {s['evaluator_status']}  (a snapshot at [DONE]; the off-path"
            f" line below reports final timing)",
            bar,
        ]
        return "\n".join(lines)

    def as_record(self) -> dict:
        return {
            "wall_start": self.wall_start,
            "summary": self.summary(),
            "events": self.events,
        }


# ── module-level API (all no-ops when disabled / no active turn) ─────────
def begin(source: str, user_text: Optional[str] = None) -> Optional[TurnTrace]:
    """Create a REQUEST-LOCAL active turn. Concurrent requests each get
    their own; nothing they record can collide."""
    if not _ENABLED:
        return None
    t = TurnTrace(source, user_text)
    _active_cv.set(t)
    with _lock:
        _recent.append(t)
    return t


def get() -> Optional[TurnTrace]:
    return _active_cv.get() if _ENABLED else None


def active_or_last() -> Optional[TurnTrace]:
    if not _ENABLED:
        return None
    return _active_cv.get() or _last


def latest_awaiting_audio() -> Optional[TurnTrace]:
    """Best-effort correlation for the Hume audio callback, which runs in a
    different task with no ContextVar: the most recent trace that emitted an
    SSE token but hasn't yet recorded first audio."""
    if not _ENABLED:
        return None
    with _lock:
        for t in reversed(_recent):
            if t.first_t("sse.first_token") is not None and t.first_t("hume.audio_first") is None:
                return t
    return _last


def _safe(op: str, fn, name: str, meta: dict) -> None:
    """Diagnostics are best-effort — a trace failure (e.g. a meta key that
    shadows mark()/span_*()'s own positional parameter) must NEVER propagate
    into a live turn or the EVI websocket loop. Retry once with namespaced
    keys, then log and swallow."""
    try:
        fn(name, **meta)
        return
    except TypeError:
        try:
            fn(name, **{f"m_{k}": v for k, v in meta.items()})
            return
        except Exception as e:
            _report(op, name, e)
    except Exception as e:
        _report(op, name, e)


def _report(op: str, name: str, exc: BaseException) -> None:
    try:
        print(f"[trace warning: {op}({name!r}) failed, continuing: "
              f"{type(exc).__name__}: {exc}]", flush=True)
    except Exception:
        pass


def mark(label: str, **meta) -> None:
    t = _active_cv.get()
    if t is not None:
        _safe("mark", t.mark, label, meta)


def mark_external(label: str, **meta) -> None:
    """For callbacks (Hume audio/assistant events) in a task with no
    ContextVar — correlate to a recent trace rather than a global."""
    t = latest_awaiting_audio() if label.startswith("hume.audio") else (_active_cv.get() or _last)
    if t is not None:
        _safe("mark_external", t.mark, label, meta)


@contextmanager
def span(name: str, **meta):
    t = _active_cv.get()
    if t is None:
        yield
        return
    _safe("span_start", t.span_start, name, meta)
    try:
        yield t
    finally:
        _safe("span_end", t.span_end, name, {})


def span_start(name: str, **meta) -> None:
    t = _active_cv.get()
    if t is not None:
        _safe("span_start", t.span_start, name, meta)


def span_end(name: str, **meta) -> None:
    t = _active_cv.get()
    if t is not None:
        _safe("span_end", t.span_end, name, meta)


class _Bound:
    """A recorder pinned to one specific TurnTrace, for deferred / off-path
    work (evaluator + persistence) that runs after the active-turn global has
    already been cleared. Methods are no-ops if the bound trace is None."""

    __slots__ = ("_tr",)

    def __init__(self, tr: Optional["TurnTrace"]):
        self._tr = tr

    def mark(self, label: str, **meta) -> None:
        if self._tr is not None:
            _safe("mark", self._tr.mark, label, meta)

    def span_start(self, name: str, **meta) -> None:
        if self._tr is not None:
            _safe("span_start", self._tr.span_start, name, meta)

    def span_end(self, name: str, **meta) -> None:
        if self._tr is not None:
            _safe("span_end", self._tr.span_end, name, meta)

    @contextmanager
    def span(self, name: str, **meta):
        self.span_start(name, **meta)
        try:
            yield
        finally:
            self.span_end(name)


def bind(tr: Optional["TurnTrace"] = None) -> _Bound:
    """Recorder for a specific turn. `bind()` with no arg pins the currently
    active turn (use for inline work); `bind(captured_trace)` pins a turn you
    captured earlier (use for deferred post-turn work)."""
    return _Bound(tr if tr is not None else _active_cv.get())


def _write_record(t: "TurnTrace") -> None:
    try:
        with open(_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(t.as_record()) + "\n")
    except Exception as e:  # never let logging break a turn
        print(f"[trace warning: could not write {_LOG_PATH.name}: {e}]")


def end_turn(pending_task=None, **meta) -> Optional[dict]:
    """Finalize the active turn. The per-turn latency summary prints now
    (the spoken response is already fully delivered by this point). If
    `pending_task` is given (the off-path evaluator/persistence task), the
    JSONL record is written only after it completes, so its spans — which
    were recorded against this same trace object by reference — are included.
    """
    global _last
    t = _active_cv.get()
    if t is None:
        return None
    if meta:
        t.mark("turn.end", **meta)
    with _lock:
        _last = t
    _active_cv.set(None)
    try:
        print(t.render())
    except Exception as e:
        print(f"[trace warning: could not render summary: {e!r}]")

    if pending_task is not None:
        async def _flush():
            try:
                await pending_task
            except Exception as e:  # diagnostic: do NOT swallow silently
                print(f"[trace] turn {t.turn_id} off-path task raised "
                      f"{type(e).__name__}: {e}")
            t.mark("post_turn.recorded")
            _write_record(t)
            try:
                s = t.summary()
                g = s["stages_ms"]
                print(f"[trace] turn {t.turn_id} off-path post-turn: "
                      f"status={s['evaluator_status']} "
                      f"evaluator={g.get('evaluator_duration')} ms "
                      f"persist={g.get('persist_duration')} ms")
            except Exception as e:
                print(f"[trace] turn {t.turn_id} off-path summary failed: {e!r}")

        try:
            import asyncio
            task = asyncio.ensure_future(_flush())
            task.add_done_callback(_bg_task_guard)
        except RuntimeError:
            _write_record(t)  # no running loop -> write what we have
    else:
        _write_record(t)
    return t.summary()


def _bg_task_guard(task) -> None:
    """Surface exceptions from the trace flush task instead of the
    'Task exception was never retrieved' warning."""
    try:
        if not task.cancelled() and task.exception() is not None:
            exc = task.exception()
            print(f"[trace] flush task EXCEPTION {type(exc).__name__}: {exc}")
    except Exception:
        pass
