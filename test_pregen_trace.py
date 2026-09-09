"""
CHECKPOINT 2B.3 — PRE-GENERATION timing must reconcile.

The trace render must break the window between `turn_lock.acquired` and
`final_llm.start` into named components whose sum equals PRE-GENERATION TOTAL
(so ~9 s of "unexplained" latency can never hide inside it again).

Run:  python test_pregen_trace.py
"""
import os
import sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eliana_trace as T

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def build(embed_s=0.12, mem_s=0.06, stores_s=0.04, prompt_s=0.02, intent_s=0.01):
    t = T.TurnTrace("voice", "nine times nine")
    t.mark("turn_lock.acquired")
    t.span_start("intent_detector"); time.sleep(intent_s); t.span_end("intent_detector", result="CONVERSATIONAL")
    t.span_start("context_build", mode="CONVERSATIONAL")
    t.span_start("ctx.embed", chars=15)
    t.span_start("embed", chars=15); time.sleep(embed_s); t.span_end("embed", ok=True)
    t.span_end("ctx.embed", ok=True)
    t.span_start("memory"); time.sleep(mem_s); t.span_end("memory")
    t.span_start("ctx.stores"); time.sleep(stores_s); t.span_end("ctx.stores")
    t.span_end("context_build")
    t.span_start("prompt_assembly"); time.sleep(prompt_s); t.span_end("prompt_assembly")
    t.span_start("final_llm", streamed=True)
    return t


# ── the breakdown reconciles ────────────────────────────────────────────────
t = build()
s = t.summary()["stages_ms"]
pg = s["pre_generation_total"]
acct = sum(v for v in (s["intent_detector_duration"], s["context_build_duration"],
                       s["prompt_assembly_duration"]) if v)
unexplained = pg - acct
check("PRE-GENERATION TOTAL is measured", pg is not None and pg > 0)
check("context_build == ctx.embed + memory + ctx.stores (within 5ms)",
      abs((s["context_build_duration"] or 0)
          - ((s["ctx_embed_duration"] or 0) + (s["memory_duration"] or 0) + (s["ctx_stores_duration"] or 0))) < 5,
      f"cb={s['context_build_duration']} e={s['ctx_embed_duration']} m={s['memory_duration']} st={s['ctx_stores_duration']}")
check("intent + context_build + prompt_assembly == PRE-GENERATION TOTAL (unexplained < 5ms)",
      abs(unexplained) < 5, f"pg={pg} accounted={acct} unexplained={unexplained}")
check("the query-embedding component is broken out (not hidden)",
      s["ctx_embed_duration"] is not None and s["ctx_embed_duration"] >= 90,
      str(s["ctx_embed_duration"]))
check("embed_duration_total is summed across every embed span",
      s["embed_duration_total"] is not None and s["embed_duration_total"] >= 90,
      str(s["embed_duration_total"]))

# ── a slow embedding shows up as the culprit, not as unexplained time ───────
slow = build(embed_s=0.30)
ss = slow.summary()["stages_ms"]
acct2 = sum(v for v in (ss["intent_detector_duration"], ss["context_build_duration"],
                        ss["prompt_assembly_duration"]) if v)
check("a 300ms embedding lands in ctx.embed, not in unexplained time",
      ss["ctx_embed_duration"] >= 290 and abs(ss["pre_generation_total"] - acct2) < 5,
      f"embed={ss['ctx_embed_duration']} unexplained={ss['pre_generation_total']-acct2}")

# ── the render text carries the reconciliation line ────────────────────────
txt = build().render()
check("render shows the 'PRE-GEN unaccounted' reconciliation line", "PRE-GEN unaccounted" in txt)
check("render shows the query-embedding sub-row", "query embedding" in txt)


# ── 2B.6: threadpool queue wait + local-vs-upstream TTFT split ──────────────
def build_full(ctx_queue_s=0.20, pa_queue_s=0.0, gen_prep_s=0.0,
               connect_s=0.15, ttft_s=1.10):
    t = T.TurnTrace("voice", "hello")
    t.mark("turn_lock.acquired")
    t.span_start("intent_detector"); t.span_end("intent_detector", result="CONVERSATIONAL")
    t.mark("ctx.dispatch")
    time.sleep(ctx_queue_s)                      # threadpool queue wait
    t.span_start("context_build", mode="CONVERSATIONAL")
    t.span_start("ctx.embed"); time.sleep(0.05); t.span_end("ctx.embed")
    t.span_end("context_build")
    t.mark("prompt_assembly.dispatch")
    time.sleep(pa_queue_s)
    t.span_start("prompt_assembly"); time.sleep(0.02); t.span_end("prompt_assembly")
    t.span_start("final_llm", streamed=True)     # END of pre-generation
    t.mark("final_llm.dispatch")
    time.sleep(gen_prep_s)
    t.mark("final_llm.provider_dispatch")
    time.sleep(connect_s)
    t.mark("final_llm.stream_open")
    time.sleep(ttft_s)
    t.mark("final_llm.first_token")
    return t


tf = build_full()
sf = tf.summary()["stages_ms"]
check("ctx threadpool queue wait is measured (~200ms)",
      sf["ctx_threadpool_queue_wait"] is not None and 180 <= sf["ctx_threadpool_queue_wait"] <= 320,
      str(sf["ctx_threadpool_queue_wait"]))
check("provider connect (UPSTREAM) is measured (~150ms)",
      sf["ttft_provider_connect"] is not None and 120 <= sf["ttft_provider_connect"] <= 260,
      str(sf["ttft_provider_connect"]))
check("provider -> first token (UPSTREAM) is measured (~1.1s)",
      sf["ttft_provider_to_first_token"] is not None and sf["ttft_provider_to_first_token"] >= 1000,
      str(sf["ttft_provider_to_first_token"]))
ftxt = tf.render()
check("render splits local dispatch prep vs UPSTREAM provider time",
      "UPSTREAM" in ftxt and "local dispatch prep" in ftxt
      and ("ctx crit-pool queue wait" in ftxt or "ctx threadpool queue wait" in ftxt))
# with the queue wait now named, PRE-GEN unaccounted collapses toward ~0
acct3 = sum(v for v in (sf["intent_detector_duration"], sf["ctx_threadpool_queue_wait"],
                        sf["context_build_duration"], sf["ctx_to_prompt_assembly_gap"],
                        sf["prompt_assembly_duration"], sf["prompt_assembly_to_dispatch_gap"]) if v)
check("naming the queue wait collapses PRE-GEN unaccounted (< 15ms)",
      abs(sf["pre_generation_total"] - acct3) < 15,
      f"pg={sf['pre_generation_total']} accounted={acct3}")

print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAIL"))
sys.exit(1 if fails else 0)
