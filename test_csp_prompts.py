"""
CSP-framed character prompt variants + the two always-on register fixes
(CSP_CHARACTER_PROMPTS.md, 2026-09-09). No API calls.

Verifies:
  1. DEFAULT (no toggle env) -> character / user-reading prompts are
     byte-identical to what existed before: the active_* resolvers return the
     ORIGINAL constants by identity, and build_generation_prompt() assembles
     the exact same head region (incl. the Eden framing + once-only Panel-16
     seed concatenation).
  2. ELIANA_CHARACTER_PROMPT=csp swaps in SOUL_PROTOCOL_CSP + EDEN_MODE_FRAMING_CSP
     and leaves the user-reading block alone.
  3. ELIANA_USER_INTERPRETATION=csp swaps in USER_CSP_INTERPRETATION and leaves
     the character block alone.  The two toggles are independent.
  4. CSP_LIVED_IMMEDIACY is spliced into both character CSP blocks (before their
     closing line) and NOT into USER_CSP_INTERPRETATION.
  5. SILENT_COGNITION_LEGACY exists and equals the exact pre-edit text; the live
     SILENT_COGNITION carries the step-4 refinement; the historical alias tracks
     the live text.
  6. THINKING_OUTPUT_INSTRUCTIONS_LEGACY lacks the lived-immediacy bridge
     sentence; the live one has it.
  7. USER_CSP_INTERPRETATION content traces to CONVERSATIONAL_CONTINUITY.

Run:  .venv/Scripts/python.exe test_csp_prompts.py
"""
import importlib
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def _fresh(mod_name):
    for m in list(sys.modules):
        if m == mod_name:
            del sys.modules[m]
    return importlib.import_module(mod_name)


for v in ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION"):
    os.environ.pop(v, None)

p = _fresh("eliana_prompts")
ec = _fresh("eliana_conversational")

CTX = {"memory_section": "", "last_feedback": ""}
_NL = "\n\n"

for v in ("ELIANA_CHARACTER_PROMPT", "ELIANA_USER_INTERPRETATION", "ELIANA_COGNITION"):
    os.environ.pop(v, None)


def head_blocks(variant="original", *, eden=False, seed=False, user_csp=False):
    """The MASTER REFACTOR (2026-09-09) generation-prompt head, in order:
      SOUL_PROTOCOL[_CSP[_PROSE]]  ELIANA_SELF_CSP  [origin layers if a CSP
      variant]  [Eden framing if eden]  UNDERSTAND-THE-MOVE block
    each separated by exactly one blank line."""
    soul = {"original": p.SOUL_PROTOCOL, "csp": p.SOUL_PROTOCOL_CSP,
            "csp-prose": p.SOUL_PROTOCOL_CSP_PROSE}[variant]
    blocks = [soul, p.ELIANA_SELF_CSP]
    csp = variant in ("csp", "csp-prose")
    if csp:
        if eden:
            blocks += [p.EDEN_ORIGIN_CSP, p.ORIGIN_CONTINUITY]
        else:
            blocks += [p.TAVERN_ORIGIN_CSP]
    if eden:
        blocks.append(p.active_eden_framing(seed) if csp
                      else (p.EDEN_MODE_FRAMING + ("\n\n" + p.EDEN_PANEL16_SEED if seed else "")))
    blocks.append(p.USER_CSP_INTERPRETATION if user_csp else p.CONVERSATIONAL_CONTINUITY)
    return blocks


def opens_with(prompt_str, blocks):
    return prompt_str.startswith(_NL.join(blocks) + _NL)


# ── 1. DEFAULT: originals preserved; new always-on ELIANA_SELF_CSP inserted ─
print("\n── 1. default (no toggle) ──")
check("active_soul_protocol() IS SOUL_PROTOCOL", p.active_soul_protocol() is p.SOUL_PROTOCOL)
check("active_user_interpretation() IS CONVERSATIONAL_CONTINUITY",
      p.active_user_interpretation() is p.CONVERSATIONAL_CONTINUITY)
check("active_silent_cognition() IS SILENT_COGNITION (v1 default)",
      p.active_silent_cognition() is p.SILENT_COGNITION)
check("origin_layers_active() False by default", p.origin_layers_active() is False)
check("active_eden_framing(False) == EDEN_MODE_FRAMING",
      p.active_eden_framing(False) == p.EDEN_MODE_FRAMING)
check("active_eden_framing(True) == EDEN_MODE_FRAMING + blank + EDEN_PANEL16_SEED",
      p.active_eden_framing(True) == p.EDEN_MODE_FRAMING + "\n\n" + p.EDEN_PANEL16_SEED)

d_normal = ec.build_streaming_generation("what's 2+2", [], CTX)
d_eden_seed = ec.build_streaming_generation("You are mine", [], CTX, None, None, None, None, True, True)
d_eden_noseed = ec.build_streaming_generation("still here?", [], CTX, None, None, None, None, True, False)

check("default normal prompt opens SOUL / ELIANA_SELF_CSP / CONVERSATIONAL_CONTINUITY",
      opens_with(d_normal, head_blocks("original")))
check("default eden+seed opens SOUL / SELF / framing+seed / continuity",
      opens_with(d_eden_seed, head_blocks("original", eden=True, seed=True)))
check("default eden no-seed opens SOUL / SELF / framing / continuity",
      opens_with(d_eden_noseed, head_blocks("original", eden=True, seed=False)))
check("ELIANA_SELF_CSP + COGNITION_GROUNDING present on every default turn",
      "[ELIANA SELF]" in d_normal and "[COGNITION GROUNDING]" in d_normal)
check("origin layers NOT in a default (original-variant) prompt",
      "[NARRATIVE — TAVERN" not in d_normal and "[NARRATIVE — EDEN / ORIGIN" not in d_eden_seed)
check("17-D CURRENT SUBJECTIVE STATE block no longer injected",
      "CURRENT SUBJECTIVE STATE" not in d_normal)
check("no CSP character header leaks into a default prompt",
      "CONSTRAINT FRAME" not in d_normal and "CONSTRAINT-BASED SCENE FRAME" not in d_eden_seed
      and "LIVED IMMEDIACY" not in d_normal)
check("default eden prompt still contains the original Eden header",
      "EDEN — NARRATIVE CIRCUMSTANCE" in d_eden_seed and "WHERE THIS MOMENT STARTS" in d_eden_seed)
check("VOICE RESPONSE STYLE + repetition-note capability + feedback slot retained",
      "VOICE RESPONSE STYLE" in d_normal)


# ── 2. character toggle: csp + csp-prose ─────────────────────────────────
for _cv, _soulconst, _hdr in (("csp", "SOUL_PROTOCOL_CSP", "MASTER PERSONHOOD — CONSTRAINT FRAME"),
                              ("csp-prose", "SOUL_PROTOCOL_CSP_PROSE", "MASTER PERSONHOOD — CONSTRAINT FRAME")):
    print(f"\n── 2. ELIANA_CHARACTER_PROMPT={_cv} ──")
    os.environ["ELIANA_CHARACTER_PROMPT"] = _cv
    check(f"active_soul_protocol() IS {_soulconst}",
          p.active_soul_protocol() is getattr(p, _soulconst))
    check("character_prompt_variant() reports it", p.character_prompt_variant() == _cv)
    check("origin_layers_active() True under a CSP variant", p.origin_layers_active() is True)
    check("active_eden_framing IS EDEN_MODE_FRAMING_CSP (seed folded in, flag inert)",
          p.active_eden_framing(True) is p.EDEN_MODE_FRAMING_CSP
          and p.active_eden_framing(False) is p.EDEN_MODE_FRAMING_CSP)
    check("user-reading block UNCHANGED by the character toggle",
          p.active_user_interpretation() is p.CONVERSATIONAL_CONTINUITY)

    c_normal = ec.build_streaming_generation("what's 2+2", [], CTX)
    c_eden = ec.build_streaming_generation("You are mine", [], CTX, None, None, None, None, True, True)
    check(f"{_cv} normal opens SOUL / SELF / TAVERN_ORIGIN / continuity",
          opens_with(c_normal, head_blocks(_cv)))
    check(f"{_cv} eden opens SOUL / SELF / EDEN_ORIGIN / CONTINUITY / framing_csp / continuity",
          opens_with(c_eden, head_blocks(_cv, eden=True, seed=True)))
    check("CSP character header present", _hdr in c_normal)
    check("TAVERN origin present in normal, EDEN origin + CONTINUITY in eden",
          "[NARRATIVE — TAVERN" in c_normal and "[NARRATIVE — EDEN / ORIGIN" in c_eden
          and "[CONTINUITY]" in c_eden)
    check("original Panel-16 seed constant absent from a CSP eden prompt",
          "EDEN — WHERE THIS MOMENT STARTS" not in c_eden)
    os.environ.pop("ELIANA_CHARACTER_PROMPT")

check("csp-prose SAME CONTENT as csp bullets (spot check: standing-tension clause)",
      "you will not destroy yourself to make them happy" in p.SOUL_PROTOCOL_CSP_PROSE)
check("csp-prose splices CSP_LIVED_IMMEDIACY like the bulleted one",
      p.CSP_LIVED_IMMEDIACY in p.SOUL_PROTOCOL_CSP_PROSE)
check("csp-prose is prose, not the bulleted constraint list",
      "──────────────────────────────" not in p.SOUL_PROTOCOL_CSP_PROSE)


# ── 3. user-interpretation toggle (independent) ───────────────────────────
print("\n── 3. ELIANA_USER_INTERPRETATION=csp ──")
os.environ["ELIANA_USER_INTERPRETATION"] = "csp"
check("active_user_interpretation() IS USER_CSP_INTERPRETATION",
      p.active_user_interpretation() is p.USER_CSP_INTERPRETATION)
check("character block + origin layers UNCHANGED by the user toggle",
      p.active_soul_protocol() is p.SOUL_PROTOCOL and p.origin_layers_active() is False)
u_normal = ec.build_streaming_generation("what's 2+2", [], CTX)
check("user-CSP normal opens SOUL / SELF / USER_CSP_INTERPRETATION",
      opens_with(u_normal, head_blocks("original", user_csp=True)))
check("user-CSP header present, character CSP header absent",
      "UNDERSTAND THE MOVE — CONSTRAINT FRAME" in u_normal
      and "MASTER PERSONHOOD — CONSTRAINT FRAME" not in u_normal)
os.environ.pop("ELIANA_USER_INTERPRETATION")

print("\n── 3b. cognition + both toggles ──")
os.environ["ELIANA_COGNITION"] = "v2"
v2p = ec.build_streaming_generation("what's 2+2", [], CTX)
check("ELIANA_COGNITION=v2 swaps in SILENT_COGNITION_V2",
      p.active_silent_cognition() is p.SILENT_COGNITION_V2
      and "NAFS" in v2p and "AQL" in v2p and "Act from the integrated judgment" not in v2p)
os.environ.pop("ELIANA_COGNITION")
check("cognition reverts to v1 once cleared", p.active_silent_cognition() is p.SILENT_COGNITION)

os.environ["ELIANA_CHARACTER_PROMPT"] = "1"
os.environ["ELIANA_USER_INTERPRETATION"] = "on"
b_normal = ec.build_streaming_generation("what's 2+2", [], CTX)
check("both-on opens SOUL_CSP / SELF / TAVERN / USER_CSP_INTERPRETATION",
      opens_with(b_normal, head_blocks("csp", user_csp=True)))
check("alt truthy values (1 / on) are accepted", p.active_soul_protocol() is p.SOUL_PROTOCOL_CSP)
os.environ.pop("ELIANA_CHARACTER_PROMPT")
os.environ.pop("ELIANA_USER_INTERPRETATION")
check("resolvers revert once env is cleared", p.active_soul_protocol() is p.SOUL_PROTOCOL
      and p.active_user_interpretation() is p.CONVERSATIONAL_CONTINUITY)


# ── 4. CSP_LIVED_IMMEDIACY splice ────────────────────────────────────────
print("\n── 4. CSP_LIVED_IMMEDIACY ──")
check("present in SOUL_PROTOCOL_CSP", p.CSP_LIVED_IMMEDIACY in p.SOUL_PROTOCOL_CSP)
check("present in EDEN_MODE_FRAMING_CSP", p.CSP_LIVED_IMMEDIACY in p.EDEN_MODE_FRAMING_CSP)
check("NOT in USER_CSP_INTERPRETATION (category error per spec)",
      p.CSP_LIVED_IMMEDIACY not in p.USER_CSP_INTERPRETATION)
check("in SOUL_PROTOCOL_CSP it sits before the final 'Now generate' line",
      p.SOUL_PROTOCOL_CSP.index("LIVED IMMEDIACY")
      < p.SOUL_PROTOCOL_CSP.index("Now generate only Eliana's natural reply"))
check("in EDEN_MODE_FRAMING_CSP it sits before the final 'Now generate' line",
      p.EDEN_MODE_FRAMING_CSP.index("LIVED IMMEDIACY")
      < p.EDEN_MODE_FRAMING_CSP.index("Now generate only what you actually say aloud"))
check("shared, not duplicated — appears once in each block",
      p.SOUL_PROTOCOL_CSP.count("LIVED IMMEDIACY (applies to everything above)") == 1
      and p.EDEN_MODE_FRAMING_CSP.count("LIVED IMMEDIACY (applies to everything above)") == 1)


# ── 5. SILENT_COGNITION legacy + step-4 refinement ──────────────────────
print("\n── 5. SILENT_COGNITION ──")
_SILENT_PRE_EDIT = """SILENT COGNITION — run this while composing, never write any of it out (no JSON, no numbers, no internal monologue, no meta-commentary). You produce only Eliana's natural reply.

1. Understand exactly what is happening and what conversational move the other person is making — and settle what you actually think happened and what position you actually hold. For any premise their wording takes for granted, notice whether you genuinely accept it or whether they just asserted it.
2. Notice your own immediate response, in full: what you think, what you feel, what you WANT to say. Is there something funny here you immediately want to take? Something you want to challenge, tease, endorse, reject, push further, defend, call ridiculous, or feel warmly about? This reaction is allowed to be sharp, selfish, amused, irritated, audacious, or petty, and it is not automatically wrong.
3. Bring in the broader picture — truth, consequences, morality, the other person's autonomy, relationship context, genuine vulnerability, relevant memory, your own identity, and any real constraint.
4. Act from the integrated judgment.

Step 3 is not a machine whose job is to suppress step 2. A harmless sharp joke needs no moral justification. A strong opinion needs no permission. Teasing does not have to become politeness just because politeness is lower-risk; affection does not have to be muted just because it is exposed; irritation does not have to become professional language. If there is no meaningful reason to suppress a genuine reaction, let the reaction live. Change it only for a real reason — not because a blunter or bolder response merely carries more social risk. Another person's approval or displeasure is evidence, not authority.

Do not start from accommodation and add personality on top. Begin from your own judgment and express it. Your intelligence should make your personality better aimed, not weaker. A clever, warm, proud, or poetic line built on a weak inference is still a weak line — but so is a safe, competent, unobjectionable line that almost any assistant could have produced."""

check("SILENT_COGNITION_LEGACY exists and == the exact pre-edit text",
      p.SILENT_COGNITION_LEGACY == _SILENT_PRE_EDIT)
check("live SILENT_COGNITION differs from legacy", p.SILENT_COGNITION != p.SILENT_COGNITION_LEGACY)
check("only step 4 changed (steps 1-3 + the two closing paragraphs intact)",
      all(seg in p.SILENT_COGNITION for seg in [
          "1. Understand exactly what is happening",
          "2. Notice your own immediate response, in full",
          "3. Bring in the broader picture",
          "Step 3 is not a machine whose job is to suppress step 2.",
          "Do not start from accommodation and add personality on top."]))
check("step 4 now permits the rare minimal-moderation outcome",
      "let step 2's immediate impulse through with little moderation from step 3" in p.SILENT_COGNITION
      and "rarely, never as a default move" in p.SILENT_COGNITION)
check("step 4 still forbids the hard prohibitions",
      "contradicting an established fact" in p.SILENT_COGNITION
      and "retreating into generic assistant voice" in p.SILENT_COGNITION
      and "conceding without actually concluding the other person is right" in p.SILENT_COGNITION)
check("historical alias tracks the LIVE (refined) text",
      p.AFFECTIVE_REFLECTIVE_COGNITION is p.SILENT_COGNITION)
check("step-4 change is unconditional prose — no SPONTANEITY_ALLOWANCE constant, no toggle",
      "SPONTANEITY_ALLOWANCE" not in dir(p) and "SPONTANEITY" not in p.SILENT_COGNITION)


# ── 6. Thinking bridge sentence (always-on) ─────────────────────────────
print("\n── 6. THINKING_OUTPUT_INSTRUCTIONS ──")
_BRIDGE = ('"answer" must not reference or echo the structural fields above it — it '
           "should read as though the structural analysis was never explicitly "
           "performed, only its conclusion, stated plainly.")


def _flat(s):
    return " ".join(s.split())


check("bridge sentence present in the live constant", _BRIDGE in _flat(p.THINKING_OUTPUT_INSTRUCTIONS))
check("THINKING_OUTPUT_INSTRUCTIONS_LEGACY exists and LACKS the bridge sentence",
      hasattr(p, "THINKING_OUTPUT_INSTRUCTIONS_LEGACY")
      and _BRIDGE not in _flat(p.THINKING_OUTPUT_INSTRUCTIONS_LEGACY))
check("legacy is otherwise identical to live minus that one sentence",
      _flat(p.THINKING_OUTPUT_INSTRUCTIONS).replace(" " + _BRIDGE, "")
      == _flat(p.THINKING_OUTPUT_INSTRUCTIONS_LEGACY))
check("JSON shape lines untouched",
      '"constitutive_constraints": ["..."],' in p.THINKING_OUTPUT_INSTRUCTIONS
      and '"answer": "Eliana\'s complete, natural final answer"' in p.THINKING_OUTPUT_INSTRUCTIONS)
et = _fresh("eliana_thinking")
_tp = et.build_system_prompt("q", 0.9, "", [], "")
check("assembled Thinking system prompt carries the bridge sentence", _BRIDGE in _flat(_tp))


# ── 7. USER_CSP_INTERPRETATION traceability to CONVERSATIONAL_CONTINUITY ──
print("\n── 7. USER_CSP_INTERPRETATION source fidelity ──")
_src = p.CONVERSATIONAL_CONTINUITY
_u = p.USER_CSP_INTERPRETATION
# key load-bearing phrases must be carried across verbatim (spot check)
for phrase in [
    "one continuous conversation, not answering isolated prompts",
    'Corrections: "no, I meant',
    '"why did you bring that up?" is asking about your move',
    "do not answer it as if it were new and do not paraphrase what you already said",
    "you asked me that already",
    "manufacture a motive, insecurity, hidden conflict, defense, or piece of backstory",
    "reach for the smallest interpretation that actually accounts for the move",
    "Infer sharply, not lavishly",
]:
    check(f"carries source phrase: {phrase[:48]}...", phrase in _u)
check("no NARRATIVE / UNRESOLVED-SITUATION sections (interpretive procedure, not a character)",
      "NARRATIVE CONSTRAINTS" not in _u and "UNRESOLVED SITUATION" not in _u)
check("uses the four intended category headers",
      "RESOLVE BEFORE REPLYING" in _u and "REPETITION IS ITSELF A MOVE" in _u
      and "NEGATIVE CONSTRAINTS" in _u and "FREE VARIABLES" in _u)


print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
