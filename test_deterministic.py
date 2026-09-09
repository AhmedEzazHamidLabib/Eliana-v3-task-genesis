"""Deterministic (no-API) checks: §5 prosody split, §6 bootstrap, §7 task
detection, §8 registered action, §1 supersession string logic."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import executor as e
import eliana_voice as v

fails = 0
def check(name, got, want):
    global fails
    ok = got == want
    if not ok: fails += 1
    print(("PASS " if ok else "XXXX ") + name + (f"  got={got!r} want={want!r}" if not ok else ""))

print("=== §7 intent detection (incl. embedded 'can you open X') ===")
for text, want in [
    ("Open mafia for me.", "TASK"),
    ("Open Mafia.", "TASK"),
    ("Okay, that's something I didn't ask for, but can you open mafia?", "TASK"),
    ("could you launch steam", "TASK"),
    ("would you start the game", "TASK"),
    ("can you run the build", "TASK"),
    ("I opened Mafia yesterday.", None),
    ("Can you believe I opened Mafia?", None),
    ("What happens when you open Mafia?", None),
    ("Why does Steam open Mafia like that?", None),
    ("I've had a weird day today.", None),
    ("Do you think consciousness can emerge from computation?", None),
    ("Think carefully about whether this architecture makes sense.", "THINKING"),
    ("what did you mean by that", None),
    ("no, the thing before that", None),
    # explicit THINKING-mode escalation phrases
    ("use thinking mode", "THINKING"),
    ("can you use thinking mode instead", "THINKING"),
    ("switch to thinking mode", "THINKING"),
    ("think deeply about this", "THINKING"),
    ("think this through carefully", "THINKING"),
    ("reason deeply about this", "THINKING"),
    ("do a deep analysis of this", "THINKING"),
    ("use deep reasoning", "THINKING"),
    # ordinary "think" must stay conversational
    ("what do you think about this?", None),
    ("I think that's wrong", None),
    ("do you think he's lying?", None),
    ("what do you think I should do?", None),
]:
    check(f"intent({text!r})", e.detect_intent_escalation(text), want)

print("\n=== §8 registered action resolver ===")
for text, want_name in [
    ("Open Mafia.", "Mafia: Definitive Edition"),
    ("can you open mafia", "Mafia: Definitive Edition"),
    ("launch mafia definitive edition", "Mafia: Definitive Edition"),
    ("okay that's not what I meant, but can you open mafia?", "Mafia: Definitive Edition"),
    ("I opened Mafia yesterday.", None),
    ("what happens when you open mafia", None),
    ("open my email", None),
    ("play some music", None),
]:
    r = e.resolve_registered_action(text)
    check(f"registered({text!r})", (r or {}).get("display_name"), want_name)

print("\n=== §5 prosody / transcript separation ===")
for raw, want_text in [
    ("What do you mean by chaos theory? It's so random.\n{very slightly focused, very slightly bored, very slightly calm}",
     "What do you mean by chaos theory? It's so random."),
    ("Hey there. {Concentration: 0.19 Boredom: 0.15 Calmness: 0.14}", "Hey there."),
    ("Just a normal sentence with no prosody.", "Just a normal sentence with no prosody."),
    ("I'm doing okay [slightly tired].", "I'm doing okay"),
]:
    t, p = v._split_transcript_and_prosody(raw)
    check(f"transcript split", t, want_text)
    print(f"     prosody -> { {k: round(x,2) for k,x in p.items()} }")

# weak-signal check (§21-O): "very slightly bored" -> low score
_, p = v._split_transcript_and_prosody("hm. {very slightly bored}")
bored = p.get("Bored") or p.get("Bored".title()) or next((x for k,x in p.items() if 'bor' in k.lower()), None)
check("§21-O weak prosody stays weak (<=0.2)", bored is not None and bored <= 0.2, True)

print("\n=== §6 bootstrap detection ===")
for msgs, want in [
    ([{"role":"user","content":"Speak your greeting to the user."}], (True, "")),
    ([{"role":"system","content":"speak your greeting to the user"}], (True, "")),
    ([{"role":"user","content":"hey how's it going"}], (False, "hey how's it going")),
]:
    txt, pros, boot = v._extract_user_turn({"messages": msgs})
    check("bootstrap", (boot, txt), want)

print("\n=== §1 supersession string logic ===")
for prev, new, want in [
    ("okay thats something i didnt ask for", "okay thats something i didnt ask for but can you open mafia", True),
    ("hello", "hello how are you", True),
    ("what time is it", "what is the weather", False),
    ("open mafia", "open mafia", True),   # exact retry -> dedupe
    ("okay thats something i didnt ask for but can you open mafia", "okay thats something i didnt ask for", False),  # truncation
]:
    check(f"is_revision", e._is_revision(e._normalize_turn_text(prev), e._normalize_turn_text(new)), want)

print(f"\n{'ALL PASS' if not fails else str(fails)+' FAILURES'}")
sys.exit(1 if fails else 0)
