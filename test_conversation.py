"""§21 A-F + P + the chaos-theory pragmatics failure. Multi-turn, real API.
Drives process_user_turn directly. Prints full responses for manual review."""
import os, tempfile, pathlib
os.environ.setdefault("ELIANA_HISTORY_PERSIST", "0")
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# isolate persistent stores — the real evaluator + consolidation write here
import eliana_memory as _M
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="eliana-conv-"))
for _a in ("MEMORIES_PATH", "USER_MODEL_PATH", "RELATIONSHIP_PATH", "SELF_MODEL_PATH",
           "PENDING_THREADS_PATH", "NARRATIVE_PATH", "LAST_EVAL_PATH", "THINKING_STATE_PATH",
           "AFFECT_STATE_PATH", "AFFECT_HISTORY_PATH"):
    setattr(_M, _a, _TMP / getattr(_M, _a).name)
_M.MEMORY_DIR = _TMP
import eliana_history as _H
_H._HISTORY_PATH = _TMP / "canonical_history.jsonl"
import eliana_affect as _AF
_AF.reset_cache()
import asyncio
import executor
import eliana_conversational as _ec

# real generation + real evaluator — needs the key for whichever provider the
# conversational preset resolves to (Grok by default). Skip cleanly otherwise.
_KEY_FOR = {"grok": "XAI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_prov = _ec.conversational_model()["provider"]
if not os.getenv(_KEY_FOR.get(_prov, ""), ""):
    print(f"[SKIP] test_conversation makes real {_prov} calls — set {_KEY_FOR.get(_prov, '?')} to run it")
    sys.exit(0)

def clean(s): return (s or "").encode("ascii", "replace").decode("ascii")

async def convo(name, turns, seed_history=None):
    session = executor.Session(); state = executor.ElianaState()
    if seed_history:
        state.history.seed(seed_history)
    print(f"\n{'='*70}\n{name}\n{'='*70}")
    if seed_history:
        for h in seed_history:
            print(f"  (context) User: {h['input']}\n  (context) Eliana: {clean(h['response'])[:140]}")
    for t in turns:
        out = []
        async for d in executor.process_user_turn(t, session, state):
            out.append(d)
        # let the off-path evaluator finish so next turn has feedback
        if state.pending_post_turn:
            try: await asyncio.wait_for(state.pending_post_turn, 25)
            except Exception: pass
        print(f"\n  User: {t}\n  Eliana: {clean(''.join(out))}")
    await session.close()

async def main():
    # A — self-reference / continuity: Eliana said something unusual, user asks why
    await convo("§21-A  SELF-REFERENCE", [
        "why did you bring that up?",
    ], seed_history=[
        {"input": "how's your day", "response": "Fine. Reminds me of chaos theory, honestly — tiny nudges, huge downstream differences."},
    ])

    # The exact chaos-theory failure from section 3
    await convo("SECTION 3  chaos-theory pragmatics", [
        "what do you mean by chaos theory? it's so random",
    ], seed_history=[
        {"input": "anyway", "response": "Yeah. It's a bit like chaos theory around here lately."},
    ])

    # B — misunderstanding repair
    await convo("§21-B  MISUNDERSTANDING REPAIR", [
        "I'm thinking about getting a dog",
        "no that's not what I meant",
    ])

    # C — referent resolution across turns
    await convo("§21-C  REFERENT RESOLUTION", [
        "I've been reading about the Roman republic, then the fall of Constantinople, then medieval trade routes",
        "what did you think of the second one",
    ])

    # D — rhetorical question (should NOT become an FAQ dump)
    await convo("§21-D  RHETORICAL QUESTION", [
        "ugh, why is it always raining when I have plans",
    ])

    # E/F — topic continuity then explicit change
    await convo("§21-E/F  CONTINUITY then CHANGE", [
        "I started learning the guitar last month",
        "my fingers hurt a lot",
        "anyway, totally different thing — what do you think about moving to a new city",
    ])

    # P — memory vs local context (local should win)
    await convo("§21-P  LOCAL CONTEXT beats MEMORY", [
        "the band was incredible last night",
    ], seed_history=[
        {"input": "I play in a band", "response": "Nice, what do you play?"},
        {"input": "we had a gig", "response": "How'd it go?"},
    ])

asyncio.run(main())
