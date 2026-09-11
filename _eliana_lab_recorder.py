"""
eliana_lab/_recorder.py — inspection-only capture of Eliana's real provider
traffic and off-path evaluator/consolidation results.

OFF BY DEFAULT. `install()` monkeypatches a handful of well-defined boundaries;
every patch is a pass-through no-op unless `RECORDER.enabled` is True. Nothing
here changes Eliana's behaviour, latency, or the shape of any provider request.

What it captures, at the boundary immediately before / after the real call:
  - the EXACT provider request body passed to
      openai   client.chat.completions.create(...)   / client.embeddings.create(...)
      anthropic client.messages.create(...)          / client.messages.stream(...)
    (kwargs verbatim — never normalised into a common shape; secrets scrubbed)
  - the raw provider return: full response .model_dump() for non-stream; the
    ordered raw text chunks + a concatenation + sample chunk dumps for stream
  - eliana-level: build_context() bundles, resolve_thinking_objective(),
    run_*_evaluator() parsed results, apply_consolidation() proposed writes,
    _commit_evaluation() (what was actually committed / whether it was rejected)

Association with turns is done by the harness using monotonic `seq` ranges
(generation is synchronous inside process_user_turn) and by content matching
for the off-path evaluator (its user message contains the turn's text).
"""
from __future__ import annotations

import re
import threading
import time

_SECRET_KEY_RE = re.compile(
    r"^(?:api[_-]?key|authorization|auth|bearer|token|secret|password|"
    r"x[_-]?api[_-]?key|.*_api_key|.*_secret|.*_token|openai_api_key|"
    r"anthropic_api_key|xai_api_key|hume_.*)$",
    re.IGNORECASE,
)


class _Recorder:
    def __init__(self):
        self.enabled = False
        self.calls: list = []      # provider calls
        self.events: list = []     # eliana-level events
        self._seq = 0
        self._lock = threading.Lock()
        self._installed = False
        self._orig: dict = {}

    def reset(self):
        with self._lock:
            self.calls = []
            self.events = []
            self._seq = 0

    def _next(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def _add_call(self, rec: dict):
        with self._lock:
            self.calls.append(rec)

    def _add_event(self, rec: dict):
        with self._lock:
            self.events.append(rec)


RECORDER = _Recorder()


# ─────────────────────────────────────────────────────────────────────────
# serialisation helpers — faithful, embedding-free, secret-free
# ─────────────────────────────────────────────────────────────────────────
def _looks_like_vector(v) -> bool:
    return (isinstance(v, (list, tuple)) and len(v) >= 32
            and all(isinstance(x, (int, float)) for x in v[:8])
            and all(isinstance(x, (int, float)) for x in v))


def scrub(obj, _depth=0):
    if _depth > 40:
        return "<max depth>"
    if obj is None or isinstance(obj, (bool, int, float, str)):
        if isinstance(obj, str) and len(obj) > 200_000:
            return obj[:200_000] + f"...<truncated {len(obj)-200_000} chars>"
        return obj
    if _looks_like_vector(obj):
        return f"<embedding vector: {len(obj)} dims, stripped>"
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            ks = str(k)
            if _SECRET_KEY_RE.match(ks):
                out[ks] = "<redacted>"
            elif ks == "embedding":
                out[ks] = f"<embedding vector: {len(v) if hasattr(v,'__len__') else '?'} dims, stripped>"
            else:
                out[ks] = scrub(v, _depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [scrub(x, _depth + 1) for x in obj]
    # pydantic / SDK model
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                d = fn(mode="json") if attr == "model_dump" else fn()
                return scrub(d, _depth + 1)
            except TypeError:
                try:
                    return scrub(fn(), _depth + 1)
                except Exception:
                    pass
            except Exception:
                pass
    try:
        return scrub(vars(obj), _depth + 1)
    except Exception:
        return repr(obj)[:4000]


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time()%1*1000):03d}Z"


def _classify(system_text: str) -> str:
    s = system_text or ""
    if "post-turn evaluator" in s or "strict evaluator for Eliana's Thinking" in s \
            or "evaluator for Eliana's Task cognition" in s:
        return "evaluator"
    if "operating in deliberate Thinking mode" in s:
        return "thinking_generation"
    if "operating in Task mode" in s:
        return "task_generation"
    if "UNDERSTAND THE MOVE" in s or "SILENT COGNITION" in s or "CURRENT SUBJECTIVE STATE" in s \
            or "You are Eliana: a simulated human cognition" in s:
        return "conversational_generation"
    return "unknown"


# ─────────────────────────────────────────────────────────────────────────
# stream proxies
# ─────────────────────────────────────────────────────────────────────────
def _wrap_openai_stream(stream, rec):
    rec["stream"] = True
    chunks_text, dumps = [], []
    finish = None

    def gen():
        nonlocal finish
        try:
            for i, chunk in enumerate(stream):
                try:
                    if chunk.choices:
                        d = chunk.choices[0].delta
                        piece = getattr(d, "content", None)
                        if piece:
                            chunks_text.append(piece)
                        fr = chunk.choices[0].finish_reason
                        if fr:
                            finish = fr
                    if i < 3 or i % 40 == 0:
                        dumps.append(scrub(chunk))
                except Exception:
                    pass
                yield chunk
        finally:
            rec["raw_return"] = {
                "stream": True,
                "text_chunks": chunks_text,
                "concatenated": "".join(chunks_text),
                "n_text_chunks": len(chunks_text),
                "finish_reason": finish,
                "chunk_dumps_sample": dumps,
            }
    return gen()


class _AnthStreamProxy:
    def __init__(self, real, rec):
        self._real, self._rec = real, rec
        self._deltas = []

    @property
    def text_stream(self):
        def g():
            for d in self._real.text_stream:
                if d:
                    self._deltas.append(d)
                yield d
        return g()

    def __getattr__(self, n):
        return getattr(self._real, n)


class _AnthStreamMgrProxy:
    def __init__(self, real_mgr, rec):
        self._real_mgr, self._rec = real_mgr, rec
        self._proxy = None

    def __enter__(self):
        s = self._real_mgr.__enter__()
        self._proxy = _AnthStreamProxy(s, self._rec)
        return self._proxy

    def __exit__(self, *a):
        try:
            fm = self._proxy._real.get_final_message()
            self._rec["raw_return"] = {
                "stream": True,
                "text_deltas": self._proxy._deltas,
                "concatenated": "".join(self._proxy._deltas),
                "n_text_deltas": len(self._proxy._deltas),
                "final_message": scrub(fm),
            }
        except Exception as e:
            self._rec["raw_return"] = {
                "stream": True,
                "text_deltas": self._proxy._deltas if self._proxy else [],
                "concatenated": "".join(self._proxy._deltas) if self._proxy else "",
                "final_message_error": f"{type(e).__name__}: {e}",
            }
        return self._real_mgr.__exit__(*a)

    def __getattr__(self, n):
        return getattr(self._real_mgr, n)


# ─────────────────────────────────────────────────────────────────────────
# install / uninstall
# ─────────────────────────────────────────────────────────────────────────
def install():
    if RECORDER._installed:
        return
    import openai.resources.chat.completions as _occ
    import openai.resources.embeddings as _oce
    import anthropic.resources.messages as _amr
    import eliana_evaluator as _ev
    import eliana_context as _ctx
    import eliana_conversational as _ec
    import eliana_affect as _af
    O = RECORDER._orig

    O["oai_chat"] = _occ.Completions.create
    O["oai_embed"] = _oce.Embeddings.create
    O["anth_create"] = _amr.Messages.create
    O["anth_stream"] = _amr.Messages.stream
    O["run_evaluator"] = _ev.run_evaluator
    O["run_thinking_evaluator"] = _ev.run_thinking_evaluator
    O["run_task_evaluator"] = _ev.run_task_evaluator
    O["apply_consolidation"] = _ev.apply_consolidation
    O["build_context"] = _ctx.build_context
    O["resolve_thinking_objective"] = _ctx.resolve_thinking_objective
    O["commit_evaluation"] = _ec._commit_evaluation
    O["commit_from_evaluation"] = _af.commit_from_evaluation

    def oai_chat(self, *args, **kwargs):
        if not RECORDER.enabled:
            return O["oai_chat"](self, *args, **kwargs)
        seq = RECORDER._next()
        sysmsg = ""
        for m in kwargs.get("messages", []) or []:
            if isinstance(m, dict) and m.get("role") == "system":
                sysmsg = m.get("content") or ""
        rec = {"seq": seq, "t": _now(), "thread": threading.current_thread().name,
               "provider": "openai", "sdk_method": "chat.completions.create",
               "kind": _classify(sysmsg),
               "request_body": scrub(kwargs)}
        try:
            base_url = str(getattr(self._client, "base_url", "") or "")
            if "x.ai" in base_url:
                rec["provider"] = "grok"
        except Exception:
            pass
        result = O["oai_chat"](self, *args, **kwargs)
        if kwargs.get("stream"):
            RECORDER._add_call(rec)
            return _wrap_openai_stream(result, rec)
        rec["raw_return"] = scrub(result)
        try:
            rec["response_text"] = result.choices[0].message.content
        except Exception:
            pass
        RECORDER._add_call(rec)
        return result

    def oai_embed(self, *args, **kwargs):
        if not RECORDER.enabled:
            return O["oai_embed"](self, *args, **kwargs)
        seq = RECORDER._next()
        rec = {"seq": seq, "t": _now(), "thread": threading.current_thread().name,
               "provider": "openai", "sdk_method": "embeddings.create", "kind": "embedding",
               "request_body": scrub(kwargs)}
        result = O["oai_embed"](self, *args, **kwargs)
        rec["raw_return"] = scrub(result)   # scrub() strips the vectors
        RECORDER._add_call(rec)
        return result

    def anth_create(self, *args, **kwargs):
        if not RECORDER.enabled:
            return O["anth_create"](self, *args, **kwargs)
        seq = RECORDER._next()
        rec = {"seq": seq, "t": _now(), "thread": threading.current_thread().name,
               "provider": "anthropic", "sdk_method": "messages.create",
               "kind": _classify(kwargs.get("system") or ""),
               "request_body": scrub(kwargs)}
        result = O["anth_create"](self, *args, **kwargs)
        rec["raw_return"] = scrub(result)
        try:
            rec["response_text"] = "".join(
                getattr(b, "text", "") for b in result.content if getattr(b, "type", None) == "text")
        except Exception:
            pass
        RECORDER._add_call(rec)
        return result

    def anth_stream(self, *args, **kwargs):
        real = O["anth_stream"](self, *args, **kwargs)
        if not RECORDER.enabled:
            return real
        seq = RECORDER._next()
        rec = {"seq": seq, "t": _now(), "thread": threading.current_thread().name,
               "provider": "anthropic", "sdk_method": "messages.stream",
               "kind": _classify(kwargs.get("system") or ""),
               "request_body": scrub(kwargs)}
        RECORDER._add_call(rec)
        return _AnthStreamMgrProxy(real, rec)

    _occ.Completions.create = oai_chat
    _oce.Embeddings.create = oai_embed
    _amr.Messages.create = anth_create
    _amr.Messages.stream = anth_stream

    # ── eliana-level events ──
    def _mk_eval_wrap(name, key_user, key_resp):
        orig = O[name]

        def w(**kw):
            if not RECORDER.enabled:
                return orig(**kw)
            seq_before = RECORDER._seq
            res = orig(**kw)
            seq_after = RECORDER._seq
            RECORDER._add_event({
                "seq": RECORDER._next(), "t": _now(),
                "thread": threading.current_thread().name,
                "event": name,
                "user_input": kw.get(key_user),
                "eliana_output": kw.get(key_resp),
                "provider_call_seq_range": [seq_before, seq_after],
                "parsed_result": scrub(res),
                "next_turn_feedback": (res or {}).get("evaluation", {}).get("next_turn_feedback"),
                "looks_empty": _looks_empty_eval(res),
            })
            return res
        return w

    _ev.run_evaluator = _mk_eval_wrap("run_evaluator", "user_input", "eliana_response")
    _ev.run_thinking_evaluator = _mk_eval_wrap("run_thinking_evaluator", "user_input", "eliana_answer")
    _ev.run_task_evaluator = _mk_eval_wrap("run_task_evaluator", "user_input", "task_result")

    _orig_consol = O["apply_consolidation"]

    def consol_w(eval_result, source_turn_ids=None, **kw):
        if not RECORDER.enabled:
            return _orig_consol(eval_result, source_turn_ids, **kw)
        RECORDER._add_event({
            "seq": RECORDER._next(), "t": _now(),
            "thread": threading.current_thread().name,
            "event": "apply_consolidation",
            "source_turn_ids": list(source_turn_ids or []),
            "proposed_updates": {
                "retrieval_memories": scrub(eval_result.get("retrieval_memories") or []),
                "user_model_updates": scrub(eval_result.get("user_model_updates") or []),
                "relationship_updates": scrub(eval_result.get("relationship_updates") or []),
                "self_model_updates": scrub(eval_result.get("self_model_updates") or []),
                "pending_thread_updates": scrub(eval_result.get("pending_thread_updates") or []),
                "narrative_summary": scrub(eval_result.get("narrative_summary") or {}),
                "relationship_dimension_updates": scrub(eval_result.get("relationship_dimension_updates") or []),
                "relationship_evidence_log": scrub(eval_result.get("relationship_evidence_log") or []),
            },
        })
        return _orig_consol(eval_result, source_turn_ids, **kw)
    _ev.apply_consolidation = consol_w

    _orig_bc = O["build_context"]

    def bc_w(mode, current_message, history, conversation_state=None, **kw):
        b = _orig_bc(mode, current_message, history, conversation_state, **kw)
        if RECORDER.enabled:
            r = b.retrieved or {}
            cs = b.conversation_state
            RECORDER._add_event({
                "seq": RECORDER._next(), "t": _now(),
                "thread": threading.current_thread().name,
                "event": "build_context",
                "mode": b.mode, "current_message": current_message,
                "history_pairs": scrub(b.history_pairs),
                "history_turns": [scrub(t.to_dict()) for t in b.history_turns],
                "memory_section": b.memory_section,
                "evaluator_feedback": b.evaluator_feedback,
                "prosody": scrub(b.prosody),
                "affect_snapshot": scrub(getattr(b, "affect", None)),
                "sensitivities": scrub(getattr(b, "sensitivities", None)),
                "retrieved": {
                    "memories": scrub(r.get("retrieved_memories") or []),
                    "user_model": scrub(r.get("retrieved_user_model") or []),
                    "relationship": scrub(r.get("relationship") or []),
                    "self_model": scrub(r.get("self_model") or []),
                    "pending_threads": scrub(r.get("pending_threads") or []),
                    "narrative": r.get("narrative", ""),
                    "last_feedback": r.get("last_feedback", ""),
                },
                "conversation_state": scrub(cs.as_dict()) if cs is not None else None,
            })
        return b
    _ctx.build_context = bc_w

    _orig_rt = O["resolve_thinking_objective"]

    def rt_w(current_message, history, conversation_state, **kw):
        msg, src = _orig_rt(current_message, history, conversation_state, **kw)
        if RECORDER.enabled:
            RECORDER._add_event({
                "seq": RECORDER._next(), "t": _now(),
                "thread": threading.current_thread().name,
                "event": "resolve_thinking_objective",
                "current_message": current_message,
                "explicit_subject": kw.get("explicit_subject"),
                "escalation_objective": kw.get("escalation_objective"),
                "resolved_message": msg, "source": src,
            })
        return msg, src
    _ctx.resolve_thinking_objective = rt_w

    _orig_ce = O["commit_evaluation"]

    def ce_w(eval_result, turn_version=None):
        applied = _orig_ce(eval_result, turn_version)
        if RECORDER.enabled:
            RECORDER._add_event({
                "seq": RECORDER._next(), "t": _now(),
                "thread": threading.current_thread().name,
                "event": "_commit_evaluation",
                "turn_version": turn_version,
                "applied": bool(applied),
                "next_turn_feedback": (eval_result or {}).get("evaluation", {}).get("next_turn_feedback"),
                "failure_diagnosis": (eval_result or {}).get("evaluation", {}).get("failure_diagnosis"),
            })
        return applied
    _ec._commit_evaluation = ce_w

    _orig_af = O["commit_from_evaluation"]

    def af_w(eval_result, turn_version=None, source_turn_ids=None, **kw):
        report = _orig_af(eval_result, turn_version, source_turn_ids, **kw)
        if RECORDER.enabled:
            ev = eval_result or {}
            RECORDER._add_event({
                "seq": RECORDER._next(), "t": _now(),
                "thread": threading.current_thread().name,
                "event": "commit_from_evaluation",
                "turn_version": turn_version,
                "source_turn_ids": list(source_turn_ids or []),
                "proposed": {
                    "user_affect": scrub(ev.get("user_affect") or {}),
                    "eliana_affect_update": scrub(ev.get("eliana_affect_update") or {}),
                    "sensitivity_adjustments": scrub(ev.get("sensitivity_adjustments") or {}),
                },
                "committed": scrub(report),
            })
        return report
    _af.commit_from_evaluation = af_w

    RECORDER._installed = True


def _looks_empty_eval(res: dict) -> bool:
    try:
        import eliana_evaluator as ev
        return res in (ev.EMPTY_EVALUATION, ev.EMPTY_THINKING_EVALUATION, ev.EMPTY_TASK_EVALUATION)
    except Exception:
        return False


def uninstall():
    if not RECORDER._installed:
        return
    import openai.resources.chat.completions as _occ
    import openai.resources.embeddings as _oce
    import anthropic.resources.messages as _amr
    import eliana_evaluator as _ev
    import eliana_context as _ctx
    import eliana_conversational as _ec
    import eliana_affect as _af
    O = RECORDER._orig
    _occ.Completions.create = O["oai_chat"]
    _oce.Embeddings.create = O["oai_embed"]
    _amr.Messages.create = O["anth_create"]
    _amr.Messages.stream = O["anth_stream"]
    _ev.run_evaluator = O["run_evaluator"]
    _ev.run_thinking_evaluator = O["run_thinking_evaluator"]
    _ev.run_task_evaluator = O["run_task_evaluator"]
    _ev.apply_consolidation = O["apply_consolidation"]
    _ctx.build_context = O["build_context"]
    _ctx.resolve_thinking_objective = O["resolve_thinking_objective"]
    _ec._commit_evaluation = O["commit_evaluation"]
    _af.commit_from_evaluation = O["commit_from_evaluation"]
    RECORDER._installed = False
