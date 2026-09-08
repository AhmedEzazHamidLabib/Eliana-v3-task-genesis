"""
Evaluator model/provider configuration (no API calls).

Verifies the post-turn evaluator now runs on a current-generation model, that
the config is centralized (eliana_conversational.EVALUATOR_MODEL /
evaluator_model()), and that the conversational `--model` preset can NEVER
change it. Off-path-ness of the evaluator is covered by test_presets.py /
test_lifecycle.py; here we only pin the model wiring.

Run:  python test_evaluator_model.py
"""
import os
import sys

import eliana_conversational as ec
import eliana_evaluator as ev

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


# ── 1. centralized config exists and points at a strong, supported model ──
m = ec.evaluator_model()
check("evaluator_model() returns provider+model", set(m) == {"provider", "model"}, str(m))
check("evaluator is NOT the old gpt-4o default", m["model"] != "gpt-4o", str(m))
check("evaluator uses a supported provider path",
      m["provider"] in ("anthropic", "openai", "grok"), str(m))
# 2026-09-07: OpenAI + Anthropic are credit-blocked; the baked evaluator default
# is now the `grok-reasoning` preset (grok-4.3). ELIANA_DEFAULT_EVALUATOR=terra
# reverts it; ELIANA_EVALUATOR_MODEL=... still overrides per run.
check("evaluator default is the grok-reasoning preset (grok-4.3) while OpenAI is down",
      ec.EVALUATOR_MODEL == ec.CONVERSATIONAL_MODELS["grok-reasoning"], str(ec.EVALUATOR_MODEL))
check("EVALUATOR_MODEL constant present", isinstance(ec.EVALUATOR_MODEL, dict)
      and ec.EVALUATOR_MODEL.get("model"), str(getattr(ec, "EVALUATOR_MODEL", None)))

os.environ["ELIANA_DEFAULT_EVALUATOR"] = "terra"
check("ELIANA_DEFAULT_EVALUATOR=terra reverts the baked default to gpt-5.6-terra",
      ec._default_evaluator_model() == {"provider": "openai", "model": "gpt-5.6-terra"})
os.environ["ELIANA_DEFAULT_EVALUATOR"] = "grok/grok-9-hypothetical"
check("ELIANA_DEFAULT_EVALUATOR=provider/model honored",
      ec._default_evaluator_model() == {"provider": "grok", "model": "grok-9-hypothetical"})
del os.environ["ELIANA_DEFAULT_EVALUATOR"]

# ── 2. conversational --model must NOT change the evaluator ──
baseline = ec.evaluator_model()
for alias in ec.CONVERSATIONAL_MODELS:
    ec.set_conversational_model(alias)
    check(f"--model {alias}: conversational changes",
          ec.conversational_model()["alias"] == alias)
    check(f"--model {alias}: evaluator UNCHANGED",
          ec.evaluator_model() == baseline, str(ec.evaluator_model()))
ec.set_conversational_model()  # back to the default preset

# ── 3. evaluator module reads the centralized config (no scattered strings) ──
check("eliana_evaluator._evaluator_model() delegates to eliana_conversational",
      ev._evaluator_model() == ec.evaluator_model())
for gone in ("MODEL_PROVIDER", "CLAUDE_MODEL", "OPENAI_MODEL", "GROK_MODEL"):
    check(f"eliana_evaluator no longer defines a hardcoded {gone}",
          not hasattr(ev, gone))

# ── 4. explicit per-run override still works, independent of --model ──
os.environ["ELIANA_EVALUATOR_MODEL"] = "sonnet"
check("ELIANA_EVALUATOR_MODEL=sonnet honored",
      ec.evaluator_model() == {"provider": "anthropic", "model": "claude-sonnet-5"})
os.environ["ELIANA_EVALUATOR_MODEL"] = "openai/some-model"
check("ELIANA_EVALUATOR_MODEL=provider/model honored",
      ec.evaluator_model() == {"provider": "openai", "model": "some-model"})
del os.environ["ELIANA_EVALUATOR_MODEL"]
check("override cleared -> back to EVALUATOR_MODEL", ec.evaluator_model() == ec.EVALUATOR_MODEL)

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
