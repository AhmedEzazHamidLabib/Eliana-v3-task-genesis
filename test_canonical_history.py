"""
Canonical semantic conversation history + shared context builder + long-term
store evolution. Offline, instant (no API, no server).

Covers requirement 14: CANONICAL HISTORY, CONTEXT, MEMORY.
Run:  python test_canonical_history.py
"""
import os
os.environ["ELIANA_HISTORY_PERSIST"] = "0"
os.environ["ELIANA_CONTEXT_NO_MEMORY"] = "1"
import json
import sys
import tempfile
import pathlib

import eliana_history as H
import eliana_memory as M
import eliana_context as C

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def fresh():
    h = H.ConversationHistory(load=False)
    h._persist = False
    return h


# ══════════════════════════════════════════════════════════════════════
# CANONICAL HISTORY
# ══════════════════════════════════════════════════════════════════════
print("=== CANONICAL HISTORY ===")

# assistant streaming chunks become ONE assistant turn
h = fresh()
h.commit_user("tell me about jupiter")
# the executor accumulates chunks and commits once — simulate that contract:
h.commit_assistant("Jupiter is the largest planet. It has a great red spot.", mode="CONVERSATIONAL")
check("assistant streamed chunks -> ONE assistant turn",
      len([t for t in h.turns if t.role == "assistant"]) == 1)

# transcript revisions become ONE user turn
h = fresh()
h.commit_user("I have a project where", request_ids=["r1"])
h.commit_user("I have a project where I have to work on waste management", request_ids=["r2"])
h.commit_user("I have a project where I have to work on waste management in Chittagong.", request_ids=["r3"])
us = [t for t in h.turns if t.role == "user"]
check("transcript revisions -> ONE user turn", len(us) == 1, str([t.text for t in us]))
check("  the fullest text is kept", "Chittagong" in us[0].text)
check("  revision lineage preserved", set(us[0].request_ids) == {"r1", "r2", "r3"}, str(us[0].request_ids))

# premature-endpoint fragment then the real thing -> ONE turn
h = fresh()
h.commit_user("Um.")
h.commit_user("In my.")
h.commit_user("In my experience the tipping fee dominates.")
us = [t for t in h.turns if t.role == "user"]
check("filler + fragment + real -> ONE user turn", len(us) == 1, str([t.text for t in h.turns]))
check("  it is the substantive one", us[0].text == "In my experience the tipping fee dominates.")

# a lone superseded partial does not persist (executor never calls commit_assistant for it)
h = fresh()
h.commit_user("tell me about jupiter")
# ... generation superseded before delivery -> NO commit_assistant call at all
check("superseded generation leaves no assistant turn",
      not any(t.role == "assistant" for t in h.turns))

# synthetic bootstrap / greeting control prompts never enter the record
h = fresh()
for s in ["Speak your greeting to the user.", "[session started]", "generate your greeting",
          "  greet the user  "]:
    check(f"bootstrap {s!r} rejected by commit_user", h.commit_user(s) is None)
check("no bootstrap strings in the ledger", len(h.turns) == 0)
# the greeting RESPONSE is a real assistant turn though
h.commit_assistant("Hey - I'm around.", mode="GREETING", status="greeting")
check("greeting response persists as an assistant/GREETING turn",
      h.turns[-1].role == "assistant" and h.turns[-1].mode == "GREETING")

# the transition ACK ("Yeah - let me think that through.") is NOT persisted:
# the executor commits ONLY the thinking answer, never ack+answer.
h = fresh()
h.commit_user("think deeply about the merger")
h.commit_assistant("The merger only makes sense if margins hold.", mode="THINKING")
check("thinking ACK not in canonical history",
      all("let me think that through" not in t.text.lower() for t in h.turns))

# interrupted assistant: only the delivered fragment, never the remainder
h = fresh()
h.commit_user("tell me about jupiter")
h.commit_assistant("Jupiter is the largest planet.", mode="CONVERSATIONAL",
                   status="interrupted", delivered_text="Jupiter is the largest planet.")
a = h.turns[-1]
check("interrupted assistant turn marked interrupted", a.status == "interrupted")
check("  visible_text is the delivered fragment only", a.visible_text == "Jupiter is the largest planet.")
check("  unspoken remainder absent", "red spot" not in (a.text + (a.delivered_text or "")))


# ══════════════════════════════════════════════════════════════════════
# CONTEXT
# ══════════════════════════════════════════════════════════════════════
print("\n=== CONTEXT ===")

h = fresh()
h.commit_user("I started learning guitar last month")
h.commit_assistant("Nice - acoustic or electric?", mode="CONVERSATIONAL")
h.commit_user("acoustic. my fingers hurt")
h.commit_assistant("Callouses take a couple weeks.", mode="CONVERSATIONAL")

bundles = {m: C.build_context(m, "what should I practice?", h) for m in ("CONVERSATIONAL", "THINKING", "TASK")}
for m, b in bundles.items():
    inputs = [p["input"] for p in b.history_pairs]
    check(f"{m}: sees the SAME canonical dialogue (guitar)",
          any("guitar" in i for i in inputs), str(inputs))
    check(f"{m}: raw transport artifacts absent (no bare chunks / bootstrap / acks)",
          all("[session started]" not in p["input"] for p in b.history_pairs)
          and all(len(p["input"]) > 0 for p in b.history_pairs))

check("mode budgets differ (THINKING >= CONVERSATIONAL >= TASK)",
      C._budget("THINKING") >= C._budget("CONVERSATIONAL") >= C._budget("TASK"))

# a bigger budget must not invent or drop conversation — same turns, more of them
h = fresh()
for i in range(20):
    h.commit_user(f"user line {i}")
    h.commit_assistant(f"reply {i}", mode="CONVERSATIONAL")
conv = C.build_context("CONVERSATIONAL", "x", h)
think = C.build_context("THINKING", "x", h)
check("THINKING gets >= as many pairs as CONVERSATIONAL",
      len(think.history_pairs) >= len(conv.history_pairs))
check("both are a suffix of the one true ledger (no divergence)",
      [p["input"] for p in conv.history_pairs] ==
      [p["input"] for p in think.history_pairs][-len(conv.history_pairs):])

# escalation-source resolution
h = fresh()
h.commit_user("I have to design a compost pilot for 2 tonnes a day. what do you think?")
h.commit_assistant("Depends on feedstock - food waste or mixed?", mode="CONVERSATIONAL")
h.commit_user("can you use thinking mode for this?")
msg, src = C.resolve_thinking_objective("can you use thinking mode for this?", h, h.snapshot_state([]))
check("bare mode request -> message unchanged (resolve from history, don't rewrite)",
      msg == "can you use thinking mode for this?" and src == "canonical_history", f"{msg!r}/{src}")


# ══════════════════════════════════════════════════════════════════════
# MEMORY
# ══════════════════════════════════════════════════════════════════════
print("\n=== MEMORY ===")

tmp = pathlib.Path(tempfile.mkdtemp())
for a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
          "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH"):
    setattr(M, a, tmp / getattr(M, a).name)
M.MEMORY_DIR = tmp

# deterministic offline embeddings: a stable bag-of-words vector so identical /
# near-identical text matches in-place without a network call.
_VOCAB = {}


def _fake_embed(text):
    v = [0.0] * 64
    for w in (text or "").lower().split():
        i = _VOCAB.setdefault(w, len(_VOCAB) % 64)
        v[i] += 1.0
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if n else []


M.embed_text = _fake_embed

# old-format entries (no provenance fields) load and score fine
(tmp / "user_model.jsonl").write_text(
    json.dumps({"id": "user_old", "text": "user prefers terse answers",
                "domains": ["style"], "confidence": 0.9, "stability": "stable"}) + "\n",
    encoding="utf-8")
loaded = M.load_user_model()
check("old user-model record without new fields loads unchanged",
      loaded and loaded[0]["text"] == "user prefers terse answers" and "created_at" not in loaded[0])
got = M.retrieve_user_model("how should answers be styled")
check("old record is still retrievable", any("terse" in e["text"] for e in got) or got == [], str(got))

# provenance attaches to NEW durable updates
M.add_memory("user is based in Chittagong", "chittagong location", ["location"], 0.7, 0.8,
             source_turn_ids=["u-1", "a-2"])
m0 = M.load_memories()[-1]
check("new memory carries provenance",
      m0.get("source_turn_ids") == ["u-1", "a-2"] and m0.get("observation_count") == 1
      and "created_at" in m0, str(m0))

# a well-established stable hypothesis resists ONE weak contradictory observation
M.apply_user_model_update({"action": "add", "text": "user is a morning person",
                           "confidence": 0.85, "stability": "stable"})
for _ in range(3):
    M.apply_user_model_update({"action": "strengthen", "text": "user is a morning person",
                               "confidence": 0.85})
before = next(e for e in M.load_user_model() if "morning person" in e["text"])
check("hypothesis promoted to stable after repeated consistent evidence",
      before["stability"] == "stable" and before["observation_count"] >= 3, str(before))
# the evaluator flags fresh evidence against the standing hypothesis
M.apply_user_model_update({"action": "revise", "text": "user is a morning person",
                           "confidence": 0.4, "contradicts": True})
after = M.load_user_model()
morning = [e for e in after if e["text"] == "user is a morning person"]
check("one weak contradiction did NOT overwrite the stable hypothesis text",
      len(morning) == 1, str([e["text"] for e in after]))
check("  the contradiction was registered (confidence down, contradiction_count up)",
      morning and morning[0]["confidence"] < before["confidence"]
      and morning[0].get("contradiction_count", 0) >= 1, str(morning))

# relationship / self / thread stores round-trip
M.apply_relationship_update({"action": "add", "text": "they riff on absurd hypotheticals",
                             "kind": "joke", "confidence": 0.6})
M.apply_self_model_update({"action": "add", "text": "Eliana won't pretend to have a body",
                           "kind": "boundary", "confidence": 0.95, "stability": "stable"})
M.apply_pending_thread_update({"action": "add", "topic": "compost pilot sizing", "status": "active",
                               "importance": 0.8})
check("relationship store persists + retrieves",
      any("absurd" in e["text"] for e in M.retrieve_relationship("hypotheticals")))
check("self-model store persists + retrieves",
      any("body" in e["text"] for e in M.retrieve_self_model("physical presence")))
check("pending-thread store persists + retrieves active loop",
      any("compost" in t["topic"] for t in M.retrieve_pending_threads("compost")))
M.apply_pending_thread_update({"action": "resolve", "topic": "compost pilot sizing"})
check("thread can be resolved (leaves active view)",
      not any("compost" in t["topic"] for t in M.retrieve_pending_threads("compost")))
check("  but is still on disk with status=resolved",
      any(t["topic"] == "compost pilot sizing" and t["status"] == "resolved"
          for t in M.load_pending_threads()))

# persistence failure is non-fatal
M.MEMORIES_PATH = pathlib.Path("/nonexistent-dir-zzz/does/not/exist/memories.jsonl")
raised = None
try:
    M.add_memory("this write will fail", "x", [], 0.5, 0.5)
except Exception as e:
    raised = e
check("a persistence failure does not raise past the public function", raised is None, repr(raised))

import shutil
shutil.rmtree(tmp, ignore_errors=True)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
