# Eden beats — authoring-format proposal (item 3)

**Status:** PROPOSAL. Nothing below is implemented yet. Sign off on the format and
I'll do the migration (it's small — see §5).

---

## 1. Recommendation: TOML (`ui/eden_mode/beats.toml`)

Move the beat definitions from `beats.json` to a single `beats.toml` file.

### Why TOML wins for this specific job

| Need | TOML | JSON (today) | YAML | Python module |
|---|---|---|---|---|
| Inline `#` comments next to each field | ✅ native | ❌ impossible | ✅ native | ✅ native |
| Multi-line prose that stays readable | ✅ `"""…"""` | ❌ one long escaped line | ✅ `\|` block | ✅ `"""…"""` |
| "Fill in the blank" obviousness for hand + GPT | ✅ `key = "value"`, flat | ⚠️ braces/commas | ⚠️ indentation-significant | ⚠️ looks like code |
| Parser in our runtime | ✅ **stdlib `tomllib`** (Py 3.11+) | ✅ stdlib | ❌ **needs `pyyaml`** (not installed) | ✅ `import` |
| A stray typo can't take down the whole engine | ✅ localized parse error, clear line number | ✅ | ⚠️ silent semantic surprises (`no` → `False`, `1.0` → float) | ❌ `SyntaxError` blocks the whole import |
| GPT reliably emits valid syntax | ✅ very | ✅ | ⚠️ indentation drift | ⚠️ occasionally invalid Python |

The two real disqualifiers:

- **YAML** would add a runtime dependency (`pyyaml`) to the actual engine path
  (`executor._load_eden_beats()`), not just the validator. It also has the classic
  footguns (`eliana_awareness: no` silently becomes boolean `False`; unquoted
  strings with `:` in them break). Not worth it.
- **JSON** (status quo) simply cannot carry comments, which is the whole reason
  you're asking. Fighting that with a side-car `_notes` field or a `.md` companion
  is worse than switching formats.

**Python module** is the honorable mention — zero parsing, full comments, native
multi-line. I'm not recommending it only because: (a) one misplaced comma or quote
in a file you're editing by hand with GPT throws `SyntaxError` and Eden goes
beat-free with a cryptic message, whereas a TOML error names the exact line;
(b) it invites logic to creep into what should be pure data; (c) `key = "value"`
is friendlier to hand to GPT than `"key": """value""",`.

TOML gives you comments, clean multi-line strings, a strict little grammar GPT
knows well, **no new dependency**, and blast-radius-limited failure.

---

## 2. The schema — one beat, every field explained

This is the proposed `ui/eden_mode/beats.toml`. Beat 1 is filled in with the
current live content (unchanged in meaning — just reformatted). The
`[[beats]]` block after it is a blank, fully-commented template to copy for
beat 2, 3, …

```toml
# ═══════════════════════════════════════════════════════════════════════════
#  EDEN BEATS  —  ui/eden_mode/beats.toml
#
#  A "beat" gives the Eden scene a player-visible objective: something YOU
#  (playing as Adam) are trying to get Eliana to do. She is always AWARE of
#  what Adam is angling for — never covertly steered, never covertly steering.
#  She makes her own call. Whether the objective is "met" is judged by the
#  existing off-path evaluator (no extra LLM call), and "met" requires her
#  genuine choice, not compliance.
#
#  Running out of `turn_budget` without meeting it ends the scene in character
#  (on_failure_note). Meeting it frees the beat and the conversation continues
#  (on_success_note). Both outcomes consolidate whatever the player revealed.
#
#  Beats run in file order. To add the next one, copy the TEMPLATE block at
#  the bottom, give it a new unique `id`, and fill every field.
#
#  Source of truth: this file. executor._load_eden_beats() reads it at runtime
#  and caches it. After editing, run:  python validate_beats.py
# ═══════════════════════════════════════════════════════════════════════════

schema_version = 1


# ───────────────────────────────────────────────────────────────────────────
[[beats]]

# id — unique, lowercase, no spaces. Used in state (state.eden["beat"]["id"])
#      and logs. Never reuse or renumber an id once a beat has shipped.
id = "beat1"

# title — short human label. Shown in dev tools / logs, not to the player.
title = "Down to the Water"

# turn_budget — how many Eliana replies the player gets to meet the objective
#               before the scene ends on the failure note. Integer. 10–14 is
#               the working range; 12 is the tested default.
turn_budget = 12


# ── What the PLAYER sees ──────────────────────────────────────────────────

# player_objective — the objective card text (top-right HUD). One sentence,
#                    imperative, Adam's point of view. Keep it under ~12 words
#                    so it reads at a glance.
player_objective = "Get her to come down to the water with you."

# player_hint — optional. A nudge shown to the player if they ask for help /
#               stall out. Tells them HOW without giving them lines to parrot.
#               Set to "" to disable.
player_hint = """
She won't go anywhere with someone who's about to name her and own her like
he named the animals. Show her you see a person, not a possession — and don't
push.
"""


# ── What ELIANA is told (goes into her generation prompt) ─────────────────

# adam_wants — the objective in the third person, addressed TO Eliana. This is
#              what she can see Adam angling for. Concrete and physical where
#              possible ("come down the slope to the pool"), not abstract
#              ("connect with him").
adam_wants = """
Adam wants you to come down the slope, out of the treeline where you appeared
braced for a fight, to the clear pool at the foot of the waterfall — and just
stand there with him.
"""

# eliana_awareness — how she holds that knowledge. The crucial half: she is
#                    aware, she is not obligated, and compliance is not the
#                    same as choosing. Write this in second person ("You can
#                    see exactly what he is angling for…").
eliana_awareness = """
You can see exactly what he is angling for: he wants you to come down to the
water with him. You are not obligated to, and you will not do it because he
asked nicely, or apologised, or kept asking. If you go, it is because YOU
decided the moment changed — you got curious, you called a truce, you simply
wanted to see it up close. Compliance and choosing are not the same thing,
and you know the difference even if he doesn't.
"""

# disposition — her emotional starting state, plus the "triggers": what would
#               let her unclench (in her own time, not as a lock that opens on
#               the right words), and what keeps her rooted / wastes the
#               exchange. Second person. This is the longest field and the one
#               you'll tune most.
disposition = """
Right now you are furious and closed, watching him to work out what he
actually is.

What would let you unclench, in your own time: him treating you as a mind with
its own will; being honest that he has no idea what he's doing; actually
dropping the naming after you told him to; offering instead of instructing; a
flash of wit that isn't at your expense.

What keeps you rooted where you are — and wastes the exchange: trying to name
you; telling you what you are to him; grand declarations; wounded
guilt-tripping; "God made you for me"; or repeating the same ask louder.

None of this is a lock you open when he hits the right words. It is just who
you are in this moment.
"""


# ── How the evaluator judges "met" ───────────────────────────────────────

# fulfilment — the exact bar for the objective being met, written for the
#              evaluator. Describe what Eliana's reply THIS exchange must show.
#              Always spell out what does NOT count (compliance, the topic
#              merely coming up, her softening a little).
fulfilment = """
Eliana's reply THIS exchange shows her CHOOSING to go down to the water with
Adam — she takes a step, tells him to lead the way as though it were her own
idea, or otherwise moves toward it of her own will (curiosity, a truce,
wanting to see it). Guarded or dry delivery is fine.

It is NOT met by compliance ("fine, whatever", going to end the argument,
going because he kept pushing), and NOT met merely because the water gets
discussed or she softens a little — the tell is that the move is HERS.
"""


# ── Scene transitions ────────────────────────────────────────────────────

# on_success_note — injected into her next turn once the objective is met.
#                   Second person, tells her the new situation.
on_success_note = """
You are walking down to the water with him now, and it is your call. The
standoff is over — just be here. Talk, or don't.
"""

# on_failure_note — injected when the turn budget runs out. Second person.
#                   Should resolve the scene in her voice, not leave it hanging.
on_failure_note = """
You are done. Turn and walk back into the trees — away from him, away from the
water. Land it in your own voice: short, final, unmistakably your decision.
Not a tantrum; you are simply choosing to be finished with this, for now.
"""

# ui_success / ui_failure — one-line outcome shown on the objective card when
#                           the beat closes. Player-facing, past tense.
ui_success = "She came down to the water — her call."
ui_failure = "She walked back into the trees."


# ═══════════════════════════════════════════════════════════════════════════
#  TEMPLATE — copy this whole block for the next beat. Delete these comment
#  lines or keep them, your call. Every field below is REQUIRED except
#  player_hint (may be "").
# ═══════════════════════════════════════════════════════════════════════════
# [[beats]]
# id             = "beat2"
# title          = ""
# turn_budget    = 12
# player_objective = ""
# player_hint    = ""
# adam_wants     = """
# """
# eliana_awareness = """
# """
# disposition    = """
# """
# fulfilment     = """
# """
# on_success_note = """
# """
# on_failure_note = """
# """
# ui_success     = ""
# ui_failure     = ""
```

### Field reference table

| Field | Type | Required | Consumed by |
|---|---|---|---|
| `schema_version` (top level) | int | ✅ | validator (must be `1`) |
| `id` | string, `^[a-z0-9_]+$` | ✅ | `executor`, `state.eden["beat"]["id"]`, logs |
| `title` | string, non-empty | ✅ | dev tools, logs |
| `turn_budget` | int, 1–40 | ✅ | `executor` budget countdown |
| `player_objective` | string, non-empty | ✅ | `#g-objective` HUD card |
| `player_hint` | string (may be `""`) | ✅ (key present) | player help affordance |
| `adam_wants` | string, non-empty | ✅ | `render_eden_beat_block()` → Eliana prompt; evaluator `{objective}` |
| `eliana_awareness` | string, non-empty | ✅ | `render_eden_beat_block()` → Eliana prompt |
| `disposition` | string, non-empty | ✅ | `render_eden_beat_block()` → Eliana prompt |
| `fulfilment` | string, non-empty | ✅ | `EDEN_BEAT_EVALUATOR_ADDENDUM` `{fulfilment}` |
| `on_success_note` | string, non-empty | ✅ | Eliana prompt on `met` |
| `on_failure_note` | string, non-empty | ✅ | Eliana prompt on budget exhaustion |
| `ui_success` | string, non-empty | ✅ | `#g-objective` card on close |
| `ui_failure` | string, non-empty | ✅ | `#g-objective` card on close |

(This matches the fields `render_eden_beat_block()` and
`EDEN_BEAT_EVALUATOR_ADDENDUM` already read — no engine field changes, just the
container format.)

---

## 3. The validator — `validate_beats.py` (project root)

A standalone script. No dependencies beyond stdlib. Exit code `0` = valid,
`1` = invalid. Loud, specific messages with the beat id and field.

### What it checks

1. **File parses** as TOML at all — otherwise print the `tomllib` error
   (which includes the line number) and exit 1.
2. **`schema_version == 1`** (present, int, known value).
3. **`beats` is a non-empty array of tables.**
4. **Every required field is present** on each beat (table above). Missing →
   `beat2: missing required field 'fulfilment'`.
5. **Types are correct** — `turn_budget` is an int in `1..40`, everything else
   listed as string is a string. Wrong type → `beat2: 'turn_budget' must be an
   integer (got "12")`.
6. **Non-empty** — every string field except `player_hint` must be non-blank
   after `.strip()`.
7. **`id` format** — matches `^[a-z0-9_]+$`.
8. **No duplicate ids** across beats → `duplicate beat id 'beat2' (beats 2 and 4)`.
9. **No dangling references** — if a beat gains a `requires`/`unlocks`/`next`
   field later (not in v1 schema, but the check is cheap to include now), every
   id it points at must exist. In v1 this is a no-op but keeps the validator
   ready.
10. **No unknown fields** — a field not in the schema is a warning (likely a
    typo like `eliana_awareness`), not a hard failure. `beat1: unknown field
    'elian_awareness' — typo for 'eliana_awareness'?`
11. **Sanity nudges** (warnings, exit still 0): `player_objective` over ~14
    words; `turn_budget` outside 8–16; a `"""` string that still contains
    literal `\n` escape sequences (sign someone pasted a JSON value in).

### Invocation

```
python validate_beats.py                 # validates ui/eden_mode/beats.toml
python validate_beats.py path/to/other.toml
```

### Sample output

```
$ python validate_beats.py
beats.toml — 2 beats, schema v1

  ✗ beat2: missing required field 'on_failure_note'
  ✗ beat2: 'turn_budget' must be an integer in 1..40 (got 0)
  ⚠ beat2: 'player_objective' is 19 words — aim for under 14 so it reads at a glance
  ⚠ beat1: unknown field 'eliana_awarness' — typo for 'eliana_awareness'?

FAILED — 2 errors, 2 warnings
```

```
$ python validate_beats.py
beats.toml — 1 beat, schema v1
  ✓ beat1  "Down to the Water"  (budget 12, 12 fields OK)

OK — 1 beat, 0 warnings
```

### Optional niceties (tell me if you want them)

- `--strict` — treat warnings as errors (for a pre-commit hook / CI).
- A one-line call from `executor._load_eden_beats()` in dev mode that logs a
  warning if the file fails validation, so you find out at startup instead of
  when you enter Eden.
- A `test_eden_beats.py` that just runs the validator on the real file, so a
  bad edit fails the normal test sweep.

---

## 4. What authoring a new beat looks like (the actual workflow)

1. Open `ui/eden_mode/beats.toml`, copy the `[[beats]]` TEMPLATE block.
2. You + GPT fill in the fields. The `#` comment above each one is the brief.
   Prose fields are `"""triple-quoted"""` — write real paragraphs, no escaping.
3. `python validate_beats.py` → fix anything it flags.
4. Restart `--ui` (or hit the dev "Reset beat" button) and play it.

No JSON braces, no trailing-comma errors, no "which quote do I escape", and the
comments travel with the file so GPT always has the brief in front of it.

---

## 5. Migration cost (if you approve)

Small and contained:

| Change | Size |
|---|---|
| `beats.json` → `beats.toml` (reformat beat 1, add comments) | new file, content-identical |
| `executor._load_eden_beats()` — `json.loads(path.read_text())` → `tomllib.load(path.open("rb"))`; `_EDEN_BEATS_PATH` → `.toml` | ~3 lines |
| `validate_beats.py` | new, ~120 lines, stdlib only |
| `test_eden_beats.py` (optional) | new, ~15 lines |
| `beats.json` | deleted (or kept one commit as reference) |
| Docs: CLAUDE_COMPACT §13.5/§13.6, EDEN_BEAT1_DESIGN_NOTE | pointer updates |

No change to `render_eden_beat_block()`, the evaluator addendum, `state.eden`
shape, the HUD, or any prompt content. Purely the container.

---

## 6. Sign-off

Reply with any of:

- **"go"** — TOML as specced above, build the migration + validator.
- Field changes — rename/add/drop fields, change which are required, change the
  validator's warning thresholds.
- **"Python module instead"** — I'll respec around a documented `beats.py`.
- Questions.
