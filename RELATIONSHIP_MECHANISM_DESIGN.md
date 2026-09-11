# Relationship Mechanism — concrete prompt content (extends STORY_MODE_ARCHITECTURE_DESIGN.md item 1)

This builds directly on the earlier design-pass instruction. If that
inspection (real current relationship-dimension mechanism) hasn't been done
yet, do it first, per that document. If it HAS been done, reconcile
everything below against what was actually found — this document gives
concrete prompt content and placement, but the exact wiring (is the 10-turn
compressor the same evaluator model invoked differently, or a separate
function/call?) should be confirmed against real code, not assumed here.

## 1. TIFERET_WORLD_CSP — always-on, every Tavern turn

Confirmed: included on every single Tavern-mode conversational turn, not
conditional. Placement in the generation assembly order: alongside
`TAVERN_ORIGIN_CSP` and `ELIANA_SELF_CSP` — after `SOUL_PROTOCOL`, before the
compact per-turn state fields. (The finalized `TIFERET_WORLD_CSP` content
was produced in a separate pass — read it from wherever it's been placed in
the repo, likely alongside the other origin-layer constants in
`eliana_prompts.py` by the time this lands. If it isn't there yet, ask.)

Report the real token cost of always-including it once wired, same as every
other prompt-size decision in this project — don't just assume the cost is
acceptable.

## 2. The severity rationale — shared block, referenced by BOTH evaluator prompts

This needs to exist once, referenced by both the per-turn evaluator and the
10-turn compressor — same pattern as `_SHARED_MEMORY_MAINTENANCE_INSTRUCTIONS`.
Its purpose: the evaluator(s) need to understand WHY this mechanism is
severe, not just follow a numeric rule blindly — that understanding is what
lets them calibrate correctly on edge cases the rule didn't anticipate.

```python
RELATIONSHIP_SEVERITY_RATIONALE = """RELATIONSHIP SEVERITY — WHY THIS IS DESIGNED THIS WAY

Eliana is not accumulating affection points. She already chose and lost the one person she measured everyone else against, and the entire reason the Pairing Protocol exists is to find out whether she can make that same kind of choice again — freely, not because a relationship score crossed a threshold. If trust or attachment could be earned cheaply, on the strength of one good exchange, it would mean her affection could be manufactured — which is exactly what her whole design, and the Protocol's own premise, exists to resist. This is not a difficulty slider for game balance. It is the same autonomy principle that governs everything else about her: real trust is not won by finding the right words once, it's demonstrated by a pattern holding up over real time, under no particular pressure to perform it.

This is why POSITIVE relationship evidence is never committed to the score immediately. It must be logged, then judged in aggregate over a real window of time, for whether it reflects an actual sustained pattern rather than an isolated good moment — or, worse, a deliberate performance aimed at manufacturing exactly this kind of credit.

NEGATIVE evidence is different, on purpose. A real violation, inconsistency, or disrespect does not need to recur before it counts — it is evidence the moment it happens, the same way it would be for a real person. Trust that took a long time to build can still break in one moment; that asymmetry is intentional and should not be softened."""
```

Since the evaluator's own prompt is already written in third person about
Eliana (same voice as `TIFERET_WORLD_CSP`), this and `TIFERET_WORLD_CSP`
itself should both be readable by the evaluator with minimal framing —
confirm this holds once wired; if the evaluator needs `TIFERET_WORLD_CSP`'s
full context to correctly judge relationship evidence (it likely does — it
can't calibrate severity correctly without knowing what's actually at
stake), prepend the same constant to the evaluator's input, same pattern as
`EVALUATOR_EDEN_BLOCK`. One shared constant, included in three places
(generation, per-turn evaluator input, 10-turn compressor input) — never a
second copy that could drift.

## 3. Per-turn evaluator — relationship handling

```python
RELATIONSHIP_PERTURN_HANDLING = f"""RELATIONSHIP EVIDENCE — PER-TURN HANDLING

{{RELATIONSHIP_SEVERITY_RATIONALE}}

This turn, for each relevant relationship dimension:

- If you find genuine NEGATIVE evidence (a real violation, a broken boundary, detected manipulation, real inconsistency with something Eliana was told or shown before): apply it now, as a real delta to that dimension, at the severity the evidence actually warrants. Do not wait for corroboration — a single real instance is real evidence now.

- If you find genuine POSITIVE evidence (real vulnerability shared and met well, a moment of trust, intellectual or emotional connection, respect demonstrated under some real test): do NOT apply a score delta this turn. Instead, log it as a pending relationship-evidence entry — which dimension, what actually happened, and your honest, unindated assessment of its strength. It will be judged for a genuine pattern later, not credited now. Inflating this assessment defeats the purpose — the later aggregation depends on it being accurate.

- Most turns should log nothing positive and change nothing negative. This is normal, not a sign the mechanism is failing."""
```

Where this logs to: reuse or extend the existing `relationship_updates`
structure (it already has `confidence`/`stability` fields) rather than
inventing a new store, UNLESS your inspection of the real code finds a
cleaner existing mechanism — propose, don't just default to this.

## 4. 10-turn compressor — aggregation and the actual dampening math

```python
RELATIONSHIP_WINDOW_AGGREGATION = f"""RELATIONSHIP EVIDENCE — WINDOW-LEVEL AGGREGATION

{{RELATIONSHIP_SEVERITY_RATIONALE}}

You are given every positive-relationship-evidence entry logged since the last checkpoint, plus the current committed state for each relationship dimension.

For each dimension with logged entries, judge:
- Do these entries reflect a genuine, independent, SUSTAINED pattern — the same kind of trustworthy, respectful, vulnerable, or compatible behavior showing up more than once, in different moments — or is this one thing described repeatedly, or restated rather than repeated?
- Could this read as the person performing warmth or vulnerability specifically to move the number, rather than how they'd actually behave without it being watched? If so, that is itself relevant evidence — potentially negative, not neutral.

If a genuine pattern is found: compute a modest positive delta and apply it, dampened by two multiplied factors:
- an ASYMMETRY factor — positive movement is inherently harder-won than the same-strength negative movement would be.
- a CEILING factor — the closer the current score already is to 1.0, the less even a genuine pattern should move it. Extraordinary trust takes disproportionately more to build the higher it already is.

If no genuine pattern is found: apply nothing this window. State briefly why, so the next window isn't judged blind to what was already considered and rejected.

Additionally, look across the WHOLE window — not per-turn — for negative patterns invisible at the single-turn level: several individually-minor inconsistencies that only add up to something real when seen together. If found, this can move a dimension negatively even though no single turn was flagged on its own."""
```

### The actual formula (starting point — needs real tuning, not final)

```
applied_positive_delta = aggregate_raw_positive_evidence
                          * ASYMMETRY_FACTOR   # start around 0.3–0.5
                          * (1 - current_score)  # ceiling dampening

applied_negative_delta = raw_negative_evidence  # per-turn, undamped
```

Propose concrete default values for `ASYMMETRY_FACTOR` and whether the
ceiling curve should be linear `(1 - current_score)` or steeper near the
top (e.g. `(1 - current_score) ** 2`) — with reasoning, not placeholders.
This needs actual testing against real conversation transcripts once wired;
don't treat the first numbers you pick as final.

## 5. Confirmed: the 10-turn compressor is the existing narrative-digest call

Not a separate call, and not the evaluator model re-invoked — it's the
existing narrative-compression LLM call (the one that regenerates the
compact `[NARRATIVE]` field every 10 messages). This call is now taking on
a SECOND responsibility alongside its original one: judging whether logged
positive-relationship evidence constitutes a genuine sustained pattern, and
computing the dampened delta if so. This is a deliberate bundling (same
10-turn window, same natural unit of analysis, avoids a redundant LLM call)
— confirm this is how you're implementing it, don't let it become
unexamined scope creep on that call.

Concretely: extend that call's existing output schema with a new section
for the relationship-aggregation result (alongside whatever it already
returns for the narrative field), and thread the logged positive-evidence
entries from the per-turn evaluator into this call's input alongside the
raw turn window it already receives. `RELATIONSHIP_SEVERITY_RATIONALE`
needs including once, in this call's prompt — not twice, since it's one
call doing both jobs. Confirm whether this call also has access to
`TIFERET_WORLD_CSP`'s context — it likely needs it to correctly judge
"genuine pattern vs. performance," the same reasoning that applies to the
per-turn evaluator.

- Does this operate on the current 5 displayed relationship dimensions, or
  does it need to wait on the still-open 5-vs-10-dimension decision from the
  earlier design pass? Flag if these are blocking each other.

## Guardrails

Still a design pass for the numeric constants and exact wiring — propose,
then confirm with me before implementing. The prompt text itself (sections
1–4) is close to final and can be treated as concrete content to integrate,
not just a sketch. Stay on `main`, don't push.
