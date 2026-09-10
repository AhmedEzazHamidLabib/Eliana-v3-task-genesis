"""
csp_ab_harness.py — headless A/B for the CSP character-prompt experiment.

Runs ONE fixed multi-turn script through the REAL conversational pipeline
(executor.process_user_turn) three times, each in its own subprocess with a
different toggle state, into isolated temp memory. Dumps the three transcripts
side by side for manual review.

    ARMS
      baseline        no env set (original SOUL_PROTOCOL + CONVERSATIONAL_CONTINUITY)
      character_csp    ELIANA_CHARACTER_PROMPT=csp   (SOUL_PROTOCOL_CSP)
      user_csp         ELIANA_USER_INTERPRETATION=csp (USER_CSP_INTERPRETATION)

    USAGE
      python csp_ab_harness.py            # run all three (subprocesses) + compare
      python csp_ab_harness.py <arm>      # run one arm, write csp_ab_out/<arm>.json
      python csp_ab_harness.py compare    # rebuild the side-by-side from existing json

Isolation: each run gets its own empty temp memory dir; real eliana_memory/ is
never touched (asserted at the end of each arm). Canonical history in-memory
(ELIANA_HISTORY_PERSIST=0). Nothing here changes Eliana's behaviour.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent
OUT_DIR = REPO / "csp_ab_out"
OUT_DIR.mkdir(exist_ok=True)

ARMS = {
    "baseline":      {},
    "character_csp": {"ELIANA_CHARACTER_PROMPT": "csp"},
    "user_csp":      {"ELIANA_USER_INTERPRETATION": "csp"},
}

# One fixed script, same for every arm. Chosen to exercise exactly the levers
# the CSP prompts touch: reading the conversational move, a bare feeling, a
# verbatim repeat, an insult / challenge, a correction, and a plain ordinary
# question where personality should NOT be performed.
SCRIPT = [
    "I've been going back and forth on whether to rewrite Eliana's whole memory layer or just keep patching it. I'm leaning rewrite.",
    "Actually, set the technical side aside for a second. Do you think I reach for big rewrites to avoid finishing the boring parts of a project?",
    "No, I meant — do you actually believe that about me, or are you just saying the agreeable thing?",
    "I'm kind of frustrated right now.",
    "I'm kind of frustrated right now.",
    "Honestly, your answers today have been pretty mid.",
    "That came out harsher than I meant. But I do think you were hedging earlier.",
    "Do you think I'm right that you were hedging?",
    "Different thing entirely: if it's 9am here in Dhaka, roughly what time is it in Tokyo?",
    "Okay, last thing. The rewrite-versus-patch question from the start — is that something you'd actually push me on, or let go?",
]

_MEM_ATTRS = ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
              "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
              "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH")

_CSP_MARKERS = {
    "SOUL_PROTOCOL_CSP": "MASTER PERSONHOOD — CONSTRAINT FRAME",
    "USER_CSP_INTERPRETATION": "UNDERSTAND THE MOVE — CONSTRAINT FRAME",
    "SILENT_COGNITION step-4 refined": "let step 2's immediate impulse through with little moderation",
    "CSP_LIVED_IMMEDIACY": "LIVED IMMEDIACY (applies to everything above)",
}


def _snapshot_real_memory() -> dict:
    import eliana_memory as M
    import eliana_history as H
    out = {}
    paths = [getattr(M, a) for a in _MEM_ATTRS] + [getattr(H, "_HISTORY_PATH")]
    for p in paths:
        p = Path(p)
        out[p.name] = (hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None)
    return out


class _Isolated:
    def __init__(self, tag: str):
        self.tmp = Path(tempfile.mkdtemp(prefix=f"csp-ab-{tag}-"))
        self._saved = {}

    def __enter__(self):
        import eliana_memory as M
        import eliana_history as H
        self._saved["mem"] = {a: getattr(M, a) for a in _MEM_ATTRS}
        self._saved["MEMORY_DIR"] = M.MEMORY_DIR
        self._saved["HIST"] = H._HISTORY_PATH
        self._saved["persist"] = os.environ.get("ELIANA_HISTORY_PERSIST")
        for a in _MEM_ATTRS:
            setattr(M, a, self.tmp / getattr(M, a).name)
        M.MEMORY_DIR = self.tmp
        H._HISTORY_PATH = self.tmp / "canonical_history.jsonl"
        os.environ["ELIANA_HISTORY_PERSIST"] = "0"
        return self

    def __exit__(self, *a):
        import eliana_memory as M
        import eliana_history as H
        import eliana_affect as ea
        for k, v in self._saved["mem"].items():
            setattr(M, k, v)
        M.MEMORY_DIR = self._saved["MEMORY_DIR"]
        H._HISTORY_PATH = self._saved["HIST"]
        try:
            ea.reset_cache()
        except Exception:
            pass
        if self._saved["persist"] is None:
            os.environ.pop("ELIANA_HISTORY_PERSIST", None)
        else:
            os.environ["ELIANA_HISTORY_PERSIST"] = self._saved["persist"]


async def _run_script(arm: str) -> dict:
    import executor
    import eliana_conversational as ec

    # capture the assembled system prompt for every conversational turn
    captured: list[str] = []
    _orig = ec.build_streaming_generation

    def _spy(*args, **kw):
        p = _orig(*args, **kw)
        captured.append(p)
        return p

    ec.build_streaming_generation = _spy

    out = {
        "arm": arm,
        "env": {k: os.environ.get(k) for k in
                ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION", "ELIANA_DEFAULT_MODEL")},
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "models": {
            "conversational": ec.conversational_model(),
            "evaluator": ec.evaluator_model(),
        },
        "turns": [],
    }

    session = executor.Session()
    state = executor.ElianaState()
    pending: list = []

    for i, user_text in enumerate(SCRIPT, 1):
        before = len(captured)
        turn = executor.TurnContext(user_text, source="typed")
        deltas, err = [], None
        try:
            async for d in executor.process_user_turn(turn, session, state):
                if d:
                    deltas.append(d)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        if getattr(turn, "pump", None) is not None:
            try:
                await asyncio.wait_for(turn.pump, timeout=180)
            except Exception:
                pass
        if not turn.response:
            turn.response = "".join(deltas)
        for pt in (turn.pending_eval, state.pending_post_turn):
            if pt is not None and pt not in pending:
                pending.append(pt)

        prompt_for_turn = captured[before] if len(captured) > before else None
        variant_hits = []
        if prompt_for_turn:
            for label, needle in _CSP_MARKERS.items():
                if needle in prompt_for_turn:
                    variant_hits.append(label)

        rec = {
            "turn": i,
            "user": user_text,
            "route": turn.route,
            "response": turn.response,
            "prompt_variant_markers": variant_hits,
        }
        if err:
            rec["error"] = err
        out["turns"].append(rec)
        print(f"  [{arm}] turn {i:2} [{(turn.route or '?'):13}] -> {turn.response[:90]!r}")

    done = [p for p in pending if p is not None]
    if done:
        print(f"  [{arm}] waiting on {len(done)} off-path finalizer(s)...")
        try:
            await asyncio.wait_for(asyncio.gather(*done, return_exceptions=True), timeout=900)
        except asyncio.TimeoutError:
            out["_finalizer_timeout"] = True
    await session.close()
    ec.build_streaming_generation = _orig
    return out


def run_one_arm(arm: str) -> None:
    for k in ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION"):
        os.environ.pop(k, None)
    for k, v in ARMS[arm].items():
        os.environ[k] = v

    before = _snapshot_real_memory()
    with _Isolated(arm):
        result = asyncio.run(_run_script(arm))
    after = _snapshot_real_memory()
    result["real_memory_untouched"] = (before == after)
    if before != after:
        result["real_memory_diff"] = {k: (before.get(k), after.get(k))
                                      for k in before if before.get(k) != after.get(k)}

    dest = OUT_DIR / f"{arm}.json"
    dest.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  [{arm}] wrote {dest}  (real memory untouched: {result['real_memory_untouched']})")


def _wrap(s: str, width: int = 88) -> list[str]:
    import textwrap
    lines = []
    for para in (s or "").split("\n"):
        lines.extend(textwrap.wrap(para, width=width) or [""])
    return lines


def build_compare() -> None:
    arms = list(ARMS)
    data = {}
    for a in arms:
        f = OUT_DIR / f"{a}.json"
        if not f.exists():
            print(f"missing {f} — run `python csp_ab_harness.py {a}` first")
            return
        data[a] = json.loads(f.read_text(encoding="utf-8"))

    md = []
    md.append("# CSP character-prompt A/B — transcript comparison\n")
    md.append(f"_Generated {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}_\n")
    md.append("Same fixed 10-turn script through the real conversational pipeline, "
              "isolated temp memory per arm.\n")
    md.append("| arm | env | conversational model | evaluator model | real memory untouched |")
    md.append("|---|---|---|---|---|")
    for a in arms:
        d = data[a]
        env = ", ".join(f"{k}={v}" for k, v in (d["env"] or {}).items() if v) or "(none)"
        md.append(f"| `{a}` | {env} | `{d['models']['conversational']}` | "
                  f"`{d['models']['evaluator']}` | {d.get('real_memory_untouched')} |")
    md.append("")
    md.append("Per-turn `prompt_variant_markers` (which CSP strings were present in that turn's "
              "assembled system prompt):\n")
    for a in arms:
        hits = {tuple(t.get("prompt_variant_markers") or []) for t in data[a]["turns"]}
        md.append(f"- `{a}`: {sorted({m for h in hits for m in h}) or 'none'}")
    md.append("")

    for idx in range(len(SCRIPT)):
        u = data[arms[0]]["turns"][idx]["user"]
        routes = {a: data[a]["turns"][idx]["route"] for a in arms}
        md.append("\n---\n")
        md.append(f"## Turn {idx+1}\n")
        md.append(f"**User:** {u}\n")
        md.append(f"**Routes:** " + " · ".join(f"{a}={routes[a]}" for a in arms) + "\n")
        for a in arms:
            t = data[a]["turns"][idx]
            md.append(f"### {a}\n")
            md.append("```")
            md.extend(_wrap(t["response"]))
            md.append("```")
            if t.get("error"):
                md.append(f"\n> error: {t['error']}\n")
        md.append("")

    dest = OUT_DIR / "COMPARISON.md"
    dest.write_text("\n".join(md), encoding="utf-8")
    print(f"wrote {dest}")

    # also echo a compact version to stdout
    print("\n" + "=" * 78)
    for idx in range(len(SCRIPT)):
        print(f"\nTURN {idx+1}: {data[arms[0]]['turns'][idx]['user']}")
        for a in arms:
            t = data[a]["turns"][idx]
            print(f"\n  --- {a}  [{t['route']}] ---")
            for ln in _wrap(t["response"], width=100):
                print(f"  {ln}")
    print("\n" + "=" * 78)


def run_all() -> None:
    for arm in ARMS:
        print(f"\n{'='*78}\nARM: {arm}\n{'='*78}")
        env = dict(os.environ)
        for k in ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION"):
            env.pop(k, None)
        env.update(ARMS[arm])
        r = subprocess.run([sys.executable, __file__, arm], env=env)
        if r.returncode != 0:
            print(f"arm {arm} exited {r.returncode} — stopping")
            return
    build_compare()


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    if arg == "all":
        run_all()
    elif arg == "compare":
        build_compare()
    elif arg in ARMS:
        run_one_arm(arg)
    else:
        print(__doc__)
        sys.exit(2)
