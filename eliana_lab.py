"""
eliana_lab.py — conversation-recording inspection harness (OFF by default).

Runs scripted multi-turn conversations through the REAL production Eliana
runtime (executor.process_user_turn), captures — at the exact provider
boundary — every generation / evaluator / memory call, and writes one JSON per
conversation into eliana_lab/ for manual inspection by the project owner.

    python eliana_lab.py            # run all 3 conversations
    python eliana_lab.py 1          # run just conversation 1

Isolation: each conversation gets its own empty temp memory dir; the real
eliana_memory/ is never touched (verified at the end). Canonical history is
in-memory per conversation (ELIANA_HISTORY_PERSIST=0).

Nothing here changes Eliana's behaviour — the recorder patches are pass-through
no-ops unless RECORDER.enabled, and it is only enabled while this harness runs.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent
OUT_DIR = REPO / "eliana_lab"
OUT_DIR.mkdir(exist_ok=True)

from _eliana_lab_recorder import RECORDER, install as _install, uninstall as _uninstall, scrub  # noqa: E402

_MEM_ATTRS = ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
              "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
              "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH")

_EVAL_TIMEOUT_S = float(os.getenv("ELIANA_LAB_EVAL_TIMEOUT", "600"))


# ═════════════════════════════════════════════════════════════════════════
# SCRIPTS
# ═════════════════════════════════════════════════════════════════════════
SCRIPTS = {
    "conversation_01": {
        "description": "Continuity + Thinking switch. A coherent Chittagong "
        "waste-to-energy project conversation that switches to Thinking mode "
        "mid-thread ('can you use thinking mode for this?') and back.",
        "turns": [
            "I have a project where I need to work on waste management in Chittagong. I'm trying to figure out what direction makes sense.",
            "The main goal is actually turning the waste into energy.",
            "What approaches do you think are worth looking at?",
            "Can you keep it shorter? I'm talking to you, not reading a report.",
            "Okay, anaerobic digestion sounds more interesting.",
            "Hmm.",
            "Can you use thinking mode for this?",
            "But specifically for Chittagong, what would make the most sense?",
            "Okay, switch back to normal conversation.",
            "So if you had to pick one direction for the project, what would you pick?",
        ],
    },
    "conversation_02": {
        "description": "Misunderstanding + correction + disagreement. Probes "
        "conversational interpretation, whether Eliana surrenders under "
        "disagreement, and whether the evaluator treats user displeasure "
        "itself as a failure.",
        "turns": [
            "I think people overvalue being agreeable in conversations.",
            "I don't mean you should deliberately be rude. I mean disagreement itself isn't a social failure.",
            "Why do you think people confuse the two?",
            "I don't think that's quite what I meant.",
            "My point is that someone's displeasure is evidence about the interaction, but it doesn't automatically mean you behaved wrongly.",
            "Do you agree with that?",
            "I think you're giving my position too much credit there.",
            "Push back on the weakest part of what I'm saying.",
            "No, I disagree with that criticism.",
            "Do you still think your criticism is valid?",
        ],
    },
    "conversation_03": {
        "description": "Memory + mode switching. A conversation about Eliana's "
        "own memory design that routes through Conversation -> Thinking -> "
        "Conversation and checks recall of an earlier stated preference and an "
        "earlier problem statement.",
        "turns": [
            "I'm working on Eliana right now. For voice conversations I strongly prefer answers that sound spoken rather than like essays.",
            "I don't necessarily mean one sentence. I just don't want a giant wall of text unless I ask for detail.",
            "Anyway, one problem I've been thinking about is how memory should distinguish things I said once from patterns you've seen repeatedly.",
            "What would you do?",
            "Think more deeply about that.",
            "Yeah, that distinction between observations and stable beliefs is the part I care about.",
            "Go back to normal conversation.",
            "What was the preference I mentioned earlier about how you should talk to me?",
            "And what was the actual memory-design problem I was asking about?",
            "Suppose I contradicted that preference once tomorrow. Should you immediately rewrite the user model?",
            "Why not?",
            "Okay, summarize the principle in a way you'd actually remember.",
        ],
    },
}


# ═════════════════════════════════════════════════════════════════════════
# isolation
# ═════════════════════════════════════════════════════════════════════════
def _snapshot_real_memory() -> dict:
    import eliana_memory as M
    import eliana_history as H
    out = {}
    for p in list(getattr(M, a) for a in _MEM_ATTRS) + [getattr(H, "_HISTORY_PATH")]:
        p = Path(p)
        if p.exists():
            b = p.read_bytes()
            out[p.name] = {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b),
                           "mtime": p.stat().st_mtime}
        else:
            out[p.name] = None
    return out


class _Isolated:
    def __init__(self, cid: str):
        self.cid = cid
        self.tmp = Path(tempfile.mkdtemp(prefix=f"eliana-lab-{cid}-"))
        self._saved = {}

    def __enter__(self):
        import eliana_memory as M
        import eliana_history as H
        import eliana_conversational as ec
        import eliana_thinking as et
        import eliana_task as etk
        import eliana_affect as ea
        self._saved["mem"] = {a: getattr(M, a) for a in _MEM_ATTRS}
        self._saved["MEMORY_DIR"] = M.MEMORY_DIR
        self._saved["HIST"] = H._HISTORY_PATH
        self._saved["persist"] = os.environ.get("ELIANA_HISTORY_PERSIST")
        for a in _MEM_ATTRS:
            setattr(M, a, self.tmp / getattr(M, a).name)
        M.MEMORY_DIR = self.tmp
        H._HISTORY_PATH = self.tmp / "canonical_history.jsonl"
        os.environ["ELIANA_HISTORY_PERSIST"] = "0"
        # reset per-process cognition caches so each conversation starts clean
        ec._last_evaluation = None
        ec._last_evaluation_loaded = False
        ec._last_eval_version = -1
        et._state.update(phi=None, last_evaluation=None, last_system_prompt=None,
                         last_constraint_map=None)
        et._pending_finalize = None
        etk._last_evaluation = None
        etk._pending_finalize = None
        ea.reset_cache()  # forget any committed affect state from a prior conversation
        return self

    def __exit__(self, *a):
        import eliana_memory as M
        import eliana_history as H
        import eliana_affect as ea
        for k, v in self._saved["mem"].items():
            setattr(M, k, v)
        M.MEMORY_DIR = self._saved["MEMORY_DIR"]
        H._HISTORY_PATH = self._saved["HIST"]
        ea.reset_cache()  # drop the isolated affect state; real path restored above
        if self._saved["persist"] is None:
            os.environ.pop("ELIANA_HISTORY_PERSIST", None)
        else:
            os.environ["ELIANA_HISTORY_PERSIST"] = self._saved["persist"]

    def dump_final_stores(self) -> dict:
        import eliana_memory as M
        out = {}
        for name, loader in (("memories", M.load_memories), ("user_model", M.load_user_model),
                             ("relationship", M.load_relationship), ("self_model", M.load_self_model),
                             ("pending_threads", M.load_pending_threads)):
            try:
                out[name] = scrub(loader())
            except Exception as e:
                out[name] = f"<error: {e}>"
        try:
            out["narrative_summary"] = M.load_narrative()
        except Exception:
            out["narrative_summary"] = None
        try:
            out["affect_state"] = scrub(M.load_affect_state())
            out["affect_history"] = scrub(M.load_affect_history())
        except Exception as e:
            out["affect_state"] = f"<error: {e}>"
        return out


# ═════════════════════════════════════════════════════════════════════════
# per-turn record assembly from recorder captures
# ═════════════════════════════════════════════════════════════════════════
def _calls_in(seq_lo, seq_hi):
    return [c for c in RECORDER.calls if seq_lo < c["seq"] <= seq_hi]


def _events_in(seq_lo, seq_hi):
    return [e for e in RECORDER.events if seq_lo < e["seq"] <= seq_hi]


def _find_generation_call(user_text, route, seq_lo, seq_hi):
    want = {"CONVERSATIONAL": "conversational_generation", "GREETING": "conversational_generation",
            "THINKING": "thinking_generation", "TASK": "task_generation"}.get(route)
    for c in _calls_in(seq_lo, seq_hi):
        if want and c["kind"] == want:
            return c
    # fallback: any generation-kind call in the window
    for c in _calls_in(seq_lo, seq_hi):
        if c["kind"] in ("conversational_generation", "thinking_generation", "task_generation"):
            return c
    return None


def _find_evaluator_for(user_text, response_text):
    """Off-path: match by the user text embedded in the evaluator's user message."""
    for e in RECORDER.events:
        if e["event"] in ("run_evaluator", "run_thinking_evaluator", "run_task_evaluator"):
            ui = e.get("user_input")
            if ui is not None and str(ui).strip() == str(user_text).strip():
                return e
    return None


def _eval_provider_call(ev):
    """The `evaluator`-kind provider call made inside this run_*_evaluator."""
    lo, hi = ev.get("provider_call_seq_range") or [0, ev["seq"]]
    cands = [c for c in RECORDER.calls if lo < c["seq"] <= hi and c["kind"] == "evaluator"]
    if cands:
        return cands[0]
    cands = [c for c in RECORDER.calls if c["kind"] == "evaluator" and c["seq"] < ev["seq"]]
    return cands[-1] if cands else None


def _find_consolidations_for(turn_ids):
    ids = set(i for i in turn_ids if i)
    if not ids:
        return []
    return [e for e in RECORDER.events
            if e["event"] == "apply_consolidation" and (set(e.get("source_turn_ids") or []) & ids)]


def _find_affect_commit_for(turn_ids):
    ids = set(i for i in turn_ids if i)
    if not ids:
        return None
    for e in RECORDER.events:
        if e["event"] == "commit_from_evaluation" and (set(e.get("source_turn_ids") or []) & ids):
            return e
    return None


def _find_commit_evaluation_for(ev):
    """Match by next_turn_feedback content — off-path commits from concurrent
    turns interleave, so 'nearest by seq' is not reliable."""
    want = ev.get("next_turn_feedback")
    for e in RECORDER.events:
        if e["event"] == "_commit_evaluation" and e.get("next_turn_feedback") == want:
            return e
    # fallback: first commit after this eval
    later = [e for e in RECORDER.events if e["event"] == "_commit_evaluation" and e["seq"] > ev["seq"]]
    return later[0] if later else None


def _eval_record(user_text, resp, route) -> dict:
    ev = _find_evaluator_for(user_text, resp)
    if ev is None:
        why = "not run for this turn (evaluator may not have started, or this turn type runs none)"
        if route in ("TASK_FAST", "GREETING"):
            why = f"{route} turns run no evaluator by design"
        return {"status": "not_run", "reason": why}
    pcall = _eval_provider_call(ev)
    commit = _find_commit_evaluation_for(ev)
    prov, model = _model_provider_of(pcall)
    status = "ok"
    if ev.get("looks_empty"):
        status = "returned_empty (run_*_evaluator caught an exception and returned EMPTY_*)"
    out = {
        "status": status,
        "wrapper": ev["event"],
        "completed_at": ev.get("t"),
        "thread": ev.get("thread"),
        "provider": prov,
        "model": model,
        "prompt_sent": pcall.get("request_body") if pcall else None,
        "raw_return": pcall.get("raw_return") if pcall else None,
        "raw_return_text": pcall.get("response_text") if pcall else None,
        "parsed_result": ev.get("parsed_result"),
        "next_turn_feedback": (ev.get("parsed_result") or {}).get("evaluation", {}).get("next_turn_feedback"),
        "failure_diagnosis": (ev.get("parsed_result") or {}).get("evaluation", {}).get("failure_diagnosis"),
        "committed_as_last_evaluation": (commit or {}).get("applied") if commit else None,
        "commit_note": None if commit is None else (
            "applied — becomes _last_evaluation for whichever later turn retrieves it"
            if commit.get("applied") else "REJECTED by turn_version guard (a newer eval already committed)"),
    }
    if pcall is None:
        out["note"] = "evaluator wrapper ran but no provider call was captured (raised before the API call?)"
    return out


def _nonempty_updates(proposed: dict) -> dict:
    return {k: v for k, v in (proposed or {}).items()
            if v and not (k == "narrative_summary" and not v.get("changed"))}


def _model_provider_of(call):
    if not call:
        return None, None
    rb = call.get("request_body") or {}
    return call.get("provider"), rb.get("model")


def _assemble_turn(idx, user_text, turn_obj, prev_route, seq_lo, seq_hi):
    route = turn_obj.route or "CONVERSATIONAL"
    resp = turn_obj.response or ""
    rec = {
        "turn": idx,
        "user": user_text,
        "canonical_user_id": turn_obj.canonical_user_id,
        "canonical_assistant_id": turn_obj.canonical_assistant_id,
        "turn_status": turn_obj.status,
    }

    # ── generation ──
    gcall = _find_generation_call(user_text, route, seq_lo, seq_hi)
    if route == "TASK_FAST":
        rec["generation"] = {
            "mode": "TASK_FAST", "provider": None, "model": None,
            "prompt_sent": None, "raw_return": None, "response": resp,
            "note": "deterministic registered action — no generation LLM call",
        }
    elif gcall is None:
        rec["generation"] = {
            "mode": route, "provider": None, "model": None,
            "prompt_sent": None, "raw_return": None, "response": resp,
            "note": "no generation LLM call captured in this turn's window "
                    "(greeting bootstrap, or a path with no model call)",
        }
    else:
        prov, model = _model_provider_of(gcall)
        rec["generation"] = {
            "mode": route,
            "provider": prov,
            "model": model,
            "provider_sdk_method": gcall.get("sdk_method"),
            "prompt_sent": gcall.get("request_body"),
            "raw_return": gcall.get("raw_return"),
            "response": resp,
        }
        if route == "THINKING":
            try:
                import eliana_thinking as et
                rec["generation"]["thinking_constraint_map"] = scrub(et._state.get("last_constraint_map"))
                rec["generation"]["note"] = ("raw_return is the raw structured-JSON stream; "
                                             "response is only the extracted `answer` field")
            except Exception:
                pass

    # ── evaluator (off-path) ──
    rec["evaluator"] = _eval_record(user_text, resp, route)

    # ── context ──
    ctxs = [e for e in _events_in(seq_lo, seq_hi)
            if e["event"] == "build_context" and str(e.get("current_message", "")).strip() == user_text.strip()]
    cx = None
    for c in ctxs:
        if c.get("mode") == route or (route in ("CONVERSATIONAL", "GREETING") and c.get("mode") in ("CONVERSATIONAL", "GREETING")):
            cx = c
    cx = cx or (ctxs[-1] if ctxs else None)
    if cx is None:
        rec["context"] = {"note": "no build_context event captured for this turn"}
    else:
        r = cx.get("retrieved") or {}
        rec["context"] = {
            "mode": cx.get("mode"),
            "built_at": cx.get("t"),
            "generation_time_affect": cx.get("affect_snapshot"),
            "generation_time_sensitivities": cx.get("sensitivities"),
            "prosody": cx.get("prosody"),
            "canonical_history_used": cx.get("history_pairs"),
            "canonical_turns_used": cx.get("history_turns"),
            "memories_retrieved": r.get("memories") or [],
            "user_model_retrieved": r.get("user_model") or [],
            "relationship_retrieved": r.get("relationship") or [],
            "self_model_retrieved": r.get("self_model") or [],
            "pending_threads_retrieved": r.get("pending_threads") or [],
            "narrative_in_context": r.get("narrative") or "",
            "previous_evaluator_feedback": cx.get("evaluator_feedback") or r.get("last_feedback") or "",
            "conversation_state": cx.get("conversation_state"),
            "memory_section_text": cx.get("memory_section"),
        }

    # ── state changes proposed by this turn's consolidation ──
    consols = _find_consolidations_for([turn_obj.canonical_user_id, turn_obj.canonical_assistant_id])
    if consols:
        merged = {}
        for c in consols:
            for k, v in _nonempty_updates(c.get("proposed_updates")).items():
                merged[k] = (merged.get(k, []) + v) if isinstance(v, list) else v
        rec["state_changes"] = merged or {"note": "consolidation ran, proposed no durable changes"}
    else:
        rec["state_changes"] = {"note": "consolidation not yet associated (may be off-path / pending)"}

    # ── structured affect / emotion / sensitivity update this turn (off-path) ──
    afev = _find_affect_commit_for([turn_obj.canonical_user_id, turn_obj.canonical_assistant_id])
    if afev is not None:
        rec["affect_update"] = {
            "turn_version": afev.get("turn_version"),
            "proposed_by_evaluator": afev.get("proposed"),
            "committed_after_stale_check": afev.get("committed"),
        }
    else:
        rec["affect_update"] = {"note": "affect commit not yet associated (off-path / pending) "
                                        "or this turn type runs no evaluator"}

    # ── route / mode transition ──
    trans = {}
    if route != prev_route:
        trans["route_changed"] = {"from": prev_route, "to": route}
    if getattr(turn_obj, "escalation_objective", None):
        trans["escalation_objective_fallback"] = turn_obj.escalation_objective
    rtev = [e for e in _events_in(seq_lo, seq_hi)
            if e["event"] == "resolve_thinking_objective" and str(e.get("current_message", "")).strip() == user_text.strip()]
    if rtev:
        trans["thinking_objective_resolution"] = {
            "source": rtev[-1].get("source"),
            "resolved_message": rtev[-1].get("resolved_message"),
            "explicit_subject": rtev[-1].get("explicit_subject"),
            "note": "source=canonical_history means the utterance was NOT rewritten; "
                    "Thinking resolves the referent from the dialogue above",
        }
    rec["mode_transition"] = trans or None
    return rec


# ═════════════════════════════════════════════════════════════════════════
# run one conversation
# ═════════════════════════════════════════════════════════════════════════
async def run_conversation(cid: str) -> dict:
    import executor
    import eliana_conversational as ec

    spec = SCRIPTS[cid]
    convo = {
        "conversation_id": cid,
        "description": spec["description"],
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "models": {
            "conversation": scrub(ec.conversational_model()),
            "thinking": {"provider": "anthropic" if _thinking_provider() == "claude" else _thinking_provider(),
                         "model": _thinking_model()},
            "evaluator": scrub(ec.evaluator_model()),
            "embeddings": "text-embedding-3-small (openai)",
        },
        "turns": [],
    }

    session = executor.Session()
    state = executor.ElianaState()
    pending: list = []
    prev_route = None
    print(f"\n{'='*70}\n{cid}: {len(spec['turns'])} turns\n{'='*70}")

    for i, user_text in enumerate(spec["turns"], 1):
        seq_lo = RECORDER._seq
        turn = executor.TurnContext(user_text, source="typed")
        deltas = []
        err = None
        try:
            async for d in executor.process_user_turn(turn, session, state):
                if d:
                    deltas.append(d)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        # a conversational turn's _commit_conversational (which spawns the
        # finalizer) runs in the detached pump task; await it so
        # turn.pending_eval is populated before we record it.
        if getattr(turn, "pump", None) is not None:
            try:
                await asyncio.wait_for(turn.pump, timeout=120)
            except Exception:
                pass
        seq_hi = RECORDER._seq
        if not turn.response:
            turn.response = "".join(deltas)
        for pt in (turn.pending_eval, state.pending_post_turn):
            if pt is not None and pt not in pending:
                pending.append(pt)
        rec = _assemble_turn(i, user_text, turn, prev_route, seq_lo, seq_hi)
        if err:
            rec["turn_error"] = err
        convo["turns"].append(rec)
        prev_route = turn.route
        print(f"  turn {i:2} [{(turn.route or '?'):14}] {user_text[:52]!r}")
        print(f"          -> {turn.response[:100]!r}")

    # ── wait for outstanding off-path evaluators / finalizers ──
    print(f"  waiting for {len([p for p in pending if not p.done()])} pending off-path finalizer(s)...")
    t0 = time.monotonic()
    try:
        await asyncio.wait_for(
            asyncio.gather(*[p for p in pending if p is not None], return_exceptions=True),
            timeout=_EVAL_TIMEOUT_S)
    except asyncio.TimeoutError:
        convo["_finalizer_timeout"] = True
        print("  WARNING: finalizer wait timed out")
    print(f"  finalizers settled in {time.monotonic()-t0:.1f}s")

    await session.close()

    # ── second pass: fill in evaluator/state_changes now that off-path work is done ──
    prev_route = None
    for i, user_text in enumerate(spec["turns"], 1):
        turn_rec = convo["turns"][i - 1]
        _refill_offpath(turn_rec, user_text)
        prev_route = turn_rec["generation"]["mode"]

    convo["final_isolated_stores"] = None   # filled by caller (has the _Isolated)
    convo["recorder_summary"] = {
        "provider_calls": len(RECORDER.calls),
        "eliana_events": len(RECORDER.events),
        "call_kinds": _count([c["kind"] for c in RECORDER.calls]),
        "event_kinds": _count([e["event"] for e in RECORDER.events]),
    }
    return convo


def _refill_offpath(turn_rec, user_text):
    """After the finalizer wait, re-resolve evaluator + consolidation for turns
    whose off-path work hadn't completed during the first pass."""
    resp = turn_rec["generation"]["response"]
    cur = turn_rec.get("evaluator") or {}
    if cur.get("status") == "not_run" or cur.get("prompt_sent") is None:
        turn_rec["evaluator"] = _eval_record(user_text, resp, turn_rec["generation"]["mode"])
    consols = _find_consolidations_for([turn_rec.get("canonical_user_id"),
                                       turn_rec.get("canonical_assistant_id")])
    if consols:
        merged = {}
        for c in consols:
            for k, v in _nonempty_updates(c.get("proposed_updates")).items():
                merged[k] = (merged.get(k, []) + v) if isinstance(v, list) else v
        if merged:
            turn_rec["state_changes"] = merged
    afev = _find_affect_commit_for([turn_rec.get("canonical_user_id"),
                                    turn_rec.get("canonical_assistant_id")])
    if afev is not None:
        turn_rec["affect_update"] = {
            "turn_version": afev.get("turn_version"),
            "proposed_by_evaluator": afev.get("proposed"),
            "committed_after_stale_check": afev.get("committed"),
        }


def _count(xs):
    d = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d


def _thinking_provider():
    import eliana_thinking as et
    return et.MODEL_PROVIDER


def _thinking_model():
    import eliana_thinking as et
    p = et.MODEL_PROVIDER.lower()
    return {"claude": et.CLAUDE_MODEL, "openai": et.OPENAI_MODEL, "grok": et.GROK_MODEL}.get(p, "?")


# ═════════════════════════════════════════════════════════════════════════
# validation
# ═════════════════════════════════════════════════════════════════════════
_SECRET_SCAN = ("api_key", "authorization", "bearer ", "sk-", "openai_api_key",
                "anthropic_api_key", "xai_api_key", "hume_api_key", "x-api-key")


def validate(paths, real_before, real_after) -> list:
    issues = []
    for p in paths:
        p = Path(p)
        if not p.exists():
            issues.append(f"MISSING FILE: {p}")
            continue
        raw = p.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except Exception as e:
            issues.append(f"{p.name}: does not parse: {e}")
            continue
        turns = data.get("turns", [])
        if len(turns) < 2:
            issues.append(f"{p.name}: fewer than 2 turns")
        for t in turns:
            n = t["turn"]
            g = t.get("generation") or {}
            if "response" not in g:
                issues.append(f"{p.name} turn {n}: generation has no 'response'")
            if g.get("mode") not in ("TASK_FAST",) and g.get("prompt_sent") is None and "note" not in g:
                issues.append(f"{p.name} turn {n}: generation missing prompt_sent and no explanatory note")
            ev = t.get("evaluator") or {}
            if ev.get("status") not in ("not_run",) and ev.get("prompt_sent") is None and "note" not in ev:
                issues.append(f"{p.name} turn {n}: evaluator ran but no prompt_sent and no note")
        import re as _re
        # real-secret checks: an actual key/token VALUE, an Authorization header,
        # or an api_key field carrying a value (bare words like "task-" or a
        # prose mention of "api_key" are fine — these files are inspection artifacts)
        if (_re.search(r"sk-(?:proj-|ant-|or-|[A-Za-z0-9]{24,})", raw)
                or _re.search(r"\bBearer\s+[A-Za-z0-9_.\-]{20,}", raw)
                or _re.search(r'"(?:api_key|authorization|x-api-key|anthropic_api_key|openai_api_key|xai_api_key)"\s*:\s*"[^"]{8,}"', raw, _re.IGNORECASE)):
            issues.append(f"{p.name}: LOOKS LIKE A REAL SECRET VALUE IS PRESENT")
        # embedding vectors
        if _re.search(r"\[\s*-?\d\.\d{4,},\s*-?\d\.\d{4,},\s*-?\d\.\d{4,}", raw):
            issues.append(f"{p.name}: looks like a raw embedding vector is present")
        # thinking-context check
        for t in turns:
            if (t.get("generation") or {}).get("mode") == "THINKING":
                hist = json.dumps(t.get("context", {}).get("canonical_history_used", []))
                if "waste" not in hist.lower() and "memory" not in hist.lower() and "essay" not in hist.lower():
                    issues.append(f"{p.name} turn {t['turn']}: THINKING turn's context has no recognisable "
                                  f"preceding conversation")
    # real memory untouched
    for k, before in real_before.items():
        after = real_after.get(k)
        if before is None and after is None:
            continue
        if (before or {}).get("sha256") != (after or {}).get("sha256"):
            issues.append(f"REAL MEMORY MODIFIED: {k}  {before} -> {after}")
    return issues


# ═════════════════════════════════════════════════════════════════════════
async def main(only=None):
    from dotenv import load_dotenv
    load_dotenv()

    real_before = _snapshot_real_memory()
    _install()
    RECORDER.enabled = True
    written = []
    fail_notes = []
    try:
        for cid in (["conversation_%02d" % int(only)] if only else list(SCRIPTS)):
            RECORDER.reset()
            with _Isolated(cid) as iso:
                convo = await run_conversation(cid)
                convo["final_isolated_stores"] = iso.dump_final_stores()
                convo["_isolated_memory_dir"] = str(iso.tmp)
            path = OUT_DIR / f"{cid}.json"
            path.write_text(json.dumps(convo, indent=2, ensure_ascii=False), encoding="utf-8")
            written.append(path)
            for t in convo["turns"]:
                ev = t.get("evaluator") or {}
                g = t.get("generation") or {}
                if "returned_empty" in str(ev.get("status")) or (g.get("mode") not in ("TASK_FAST",) and g.get("prompt_sent") is None and "note" not in g):
                    fail_notes.append(f"{cid} turn {t['turn']}: {ev.get('status')}")
            print(f"  wrote {path}")
    finally:
        RECORDER.enabled = False
        _uninstall()

    real_after = _snapshot_real_memory()
    issues = validate(written, real_before, real_after)
    print("\n" + "=" * 70 + "\nVALIDATION\n" + "=" * 70)
    if issues:
        for i in issues:
            print("  FAIL " + i)
    else:
        print("  all checks passed")
    print("\nfiles:")
    for p in written:
        print("  " + str(p))
    if fail_notes:
        print("\nprovider/evaluator anomalies:")
        for f in fail_notes:
            print("  " + f)
    return 0 if not issues else 1


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else None
    sys.exit(asyncio.run(main(only)))
