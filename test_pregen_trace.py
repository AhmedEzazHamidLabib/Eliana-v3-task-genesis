"""
CHECKPOINT 2B.3 — PRE-GENERATION timing must reconcile.

The trace render must break the window between `turn_lock.acquired` and
`final_llm.start` into named components whose sum equals PRE-GENERATION TOTAL
(so ~9 s of "unexplained" latency can never hide inside it again).

Run:  python test_pregen_trace.py
"""
import sys, time
sys.path.insert(0, r"C:\AIProjects\Eliana-JARVIS")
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

print("\n" + ("ALL PASS" if fails == 0 else f"{fails} FAIL"))
sys.exit(1 if fails else 0)
