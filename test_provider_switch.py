"""
Provider switch — Grok fallback defaults while OpenAI + Anthropic are
credit-blocked (2026-09-07). No API calls.

Verifies:
  - the four chat-completion call sites resolve to Grok by default:
      conversational generation  -> grok-fast      (grok-4.20-0309-non-reasoning)
      evaluator / consolidation   -> grok-reasoning (grok-4.3)
      Thinking                    -> grok / grok-4.3
      Task                        -> grok / grok-4.3
  - each revert env var restores OpenAI (one env var, no code change):
      ELIANA_DEFAULT_MODEL=terra       -> conversational back on gpt-5.6-terra
      ELIANA_DEFAULT_EVALUATOR=terra   -> evaluator back on gpt-5.6-terra
      ELIANA_MODEL_PROVIDER=openai     -> Thinking/Task back on OpenAI (gpt-4o)
  - reasoning_effort is NEVER sent to any grok-4.20 variant (both 400 on it),
    but IS sent to grok-4.3 / grok-4.5 / grok-4.6, and never to non-grok.
  - the eden generator is unchanged (grok-4.20-0309-non-reasoning), and an A/B
    on the conversational --model still can't move the evaluator or eden.

Run:  .venv/Scripts/python.exe test_provider_switch.py
"""
import importlib
import os
import sys

fails = 0


def check(name, cond, extra=""):
    global fails
    if not cond:
        fails += 1
    print(("PASS " if cond else "FAIL ") + name + (f"   [{extra}]" if extra and not cond else ""))


def _fresh(mod_name):
    """Re-import a module so a module-level `os.getenv(...)` default is
    re-evaluated under the current environment."""
    for m in list(sys.modules):
        if m == mod_name:
            del sys.modules[m]
    return importlib.import_module(mod_name)


# ── 1. defaults (no env overrides) ──────────────────────────────────────────
for v in ("ELIANA_DEFAULT_MODEL", "ELIANA_DEFAULT_EVALUATOR", "ELIANA_MODEL_PROVIDER",
          "ELIANA_VOICE_MODEL", "ELIANA_EVALUATOR_MODEL", "ELIANA_GROK_MODEL",
          "ELIANA_GROK_REASONING_EFFORT"):
    os.environ.pop(v, None)

ec = _fresh("eliana_conversational")
et = _fresh("eliana_thinking")
etk = _fresh("eliana_task")

check("conversational default -> grok-fast / grok-4.20-0309-non-reasoning",
      ec.conversational_model() == {"alias": "grok-fast", "provider": "grok",
                                    "model": "grok-4.20-0309-non-reasoning"},
      str(ec.conversational_model()))
check("evaluator default -> grok-reasoning preset (grok-4.3)",
      ec.evaluator_model() == {"provider": "grok", "model": "grok-4.3"},
      str(ec.evaluator_model()))
check("Thinking default -> grok / grok-4.3",
      et.MODEL_PROVIDER == "grok" and et.GROK_MODEL == "grok-4.3",
      f"{et.MODEL_PROVIDER}/{et.GROK_MODEL}")
check("Task default -> grok / grok-4.3",
      etk.MODEL_PROVIDER == "grok" and etk.GROK_MODEL == "grok-4.3",
      f"{etk.MODEL_PROVIDER}/{etk.GROK_MODEL}")
check("Thinking/Task no longer default to the dead 'claude' or the invalid 'grok-4-latest'",
      et.MODEL_PROVIDER != "claude" and et.GROK_MODEL != "grok-4-latest"
      and etk.GROK_MODEL != "grok-4-latest")
check("eden generator unchanged (grok-4.20-0309-non-reasoning)",
      ec.eden_model()["model"] == "grok-4.20-0309-non-reasoning", str(ec.eden_model()))

# ── 2. reasoning_effort routing ────────────────────────────────────────────
check("reasoning_effort NOT sent to grok-4.20-0309-non-reasoning",
      ec._reasoning_kwarg("grok", "grok-4.20-0309-non-reasoning") == {})
check("reasoning_effort NOT sent to grok-4.20-0309-reasoning (also 400s on it)",
      ec._reasoning_kwarg("grok", "grok-4.20-0309-reasoning") == {})
check("reasoning_effort SENT to grok-4.3 (default low)",
      ec._reasoning_kwarg("grok", "grok-4.3") == {"reasoning_effort": "low"})
check("reasoning_effort SENT to grok-4.6 / grok-4.5",
      ec._reasoning_kwarg("grok", "grok-4.6") == {"reasoning_effort": "low"}
      and ec._reasoning_kwarg("grok", "grok-4.5") == {"reasoning_effort": "low"})
check("reasoning_effort NEVER sent to a non-grok provider",
      ec._reasoning_kwarg("openai", "gpt-5.6-terra") == {}
      and ec._reasoning_kwarg("anthropic", "claude-sonnet-5") == {})
os.environ["ELIANA_GROK_REASONING_EFFORT"] = "medium"
check("ELIANA_GROK_REASONING_EFFORT=medium honored for grok-4.3",
      ec._reasoning_kwarg("grok", "grok-4.3") == {"reasoning_effort": "medium"})
os.environ["ELIANA_GROK_REASONING_EFFORT"] = "omit"
check("ELIANA_GROK_REASONING_EFFORT=omit sends nothing",
      ec._reasoning_kwarg("grok", "grok-4.3") == {})
os.environ.pop("ELIANA_GROK_REASONING_EFFORT")

# ── 3. A/B isolation ──────────────────────────────────────────────────────
_ev_before = ec.evaluator_model()
_eden_before = ec.eden_model()
for alias in ec.CONVERSATIONAL_MODELS:
    ec.set_conversational_model(alias)
    check(f"--model {alias}: evaluator unchanged", ec.evaluator_model() == _ev_before)
    check(f"--model {alias}: eden unchanged", ec.eden_model() == _eden_before)
ec.set_conversational_model()

# ── 4. revert env vars (one var each, no code change) ─────────────────────
os.environ["ELIANA_DEFAULT_MODEL"] = "terra"
ec = _fresh("eliana_conversational")
check("ELIANA_DEFAULT_MODEL=terra -> conversational back on openai / gpt-5.6-terra",
      ec.conversational_model() == {"alias": "terra", "provider": "openai", "model": "gpt-5.6-terra"},
      str(ec.conversational_model()))
os.environ.pop("ELIANA_DEFAULT_MODEL")

os.environ["ELIANA_DEFAULT_EVALUATOR"] = "terra"
ec = _fresh("eliana_conversational")
check("ELIANA_DEFAULT_EVALUATOR=terra -> evaluator back on openai / gpt-5.6-terra",
      ec.evaluator_model() == {"provider": "openai", "model": "gpt-5.6-terra"},
      str(ec.evaluator_model()))
os.environ.pop("ELIANA_DEFAULT_EVALUATOR")

os.environ["ELIANA_EVALUATOR_MODEL"] = "terra"
ec = _fresh("eliana_conversational")
check("ELIANA_EVALUATOR_MODEL=terra (per-run) also reverts, highest priority",
      ec.evaluator_model() == {"provider": "openai", "model": "gpt-5.6-terra"})
os.environ.pop("ELIANA_EVALUATOR_MODEL")

os.environ["ELIANA_MODEL_PROVIDER"] = "openai"
et = _fresh("eliana_thinking")
etk = _fresh("eliana_task")
check("ELIANA_MODEL_PROVIDER=openai -> Thinking back on openai / gpt-4o",
      et.MODEL_PROVIDER == "openai" and et.OPENAI_MODEL == "gpt-4o")
check("ELIANA_MODEL_PROVIDER=openai -> Task back on openai / gpt-4o",
      etk.MODEL_PROVIDER == "openai" and etk.OPENAI_MODEL == "gpt-4o")
os.environ.pop("ELIANA_MODEL_PROVIDER")

os.environ["ELIANA_GROK_MODEL"] = "grok-4.5"
et = _fresh("eliana_thinking")
check("ELIANA_GROK_MODEL=grok-4.5 -> Thinking grok model overridden",
      et.GROK_MODEL == "grok-4.5")
os.environ.pop("ELIANA_GROK_MODEL")

# ── 5. voice / text provider split (item 1, 2026-09-09) ──────────────────
for v in ("ELIANA_TEXT_MODEL", "ELIANA_DEFAULT_MODEL", "ELIANA_VOICE_MODEL"):
    os.environ.pop(v, None)
ec = _fresh("eliana_conversational")
check("text_model() defaults to Claude Sonnet 5",
      ec.text_model() == {"alias": "sonnet", "provider": "anthropic", "model": "claude-sonnet-5"},
      str(ec.text_model()))
check("conversational_model() (the VOICE slot) is unchanged — still grok-fast",
      ec.conversational_model()["model"] == "grok-4.20-0309-non-reasoning")
check("eden_model() unchanged by the split", ec.eden_model()["provider"] == "grok")
os.environ["ELIANA_TEXT_MODEL"] = "off"
check("ELIANA_TEXT_MODEL=off disables the split (text follows the voice model)",
      ec.text_model() is None)
os.environ["ELIANA_TEXT_MODEL"] = "haiku"
check("ELIANA_TEXT_MODEL=haiku honored", ec.text_model()["model"] == "claude-haiku-4-5")
os.environ["ELIANA_TEXT_MODEL"] = "openai/gpt-4o"
check("ELIANA_TEXT_MODEL=provider/model honored",
      ec.text_model() == {"alias": "text", "provider": "openai", "model": "gpt-4o"})
os.environ.pop("ELIANA_TEXT_MODEL")
os.environ["ELIANA_DEFAULT_MODEL"] = "terra"
ec = _fresh("eliana_conversational")
check("ELIANA_DEFAULT_MODEL set -> split disabled (deliberate global choice wins)",
      ec.text_model() is None and ec.conversational_model()["alias"] == "terra")
os.environ.pop("ELIANA_DEFAULT_MODEL")
ec = _fresh("eliana_conversational")
ec.set_conversational_model("grok")   # simulate --model grok
check("--model <alias> -> split disabled", ec.text_model() is None)
ec.set_conversational_model()
check("Anthropic conv kwargs: Sonnet 5 gets adaptive thinking + effort:low",
      ec._anthropic_conv_kwargs("claude-sonnet-5")
      == {"thinking": {"type": "adaptive"}, "output_config": {"effort": "low"}})
check("Anthropic conv kwargs: Haiku 4.5 gets nothing (rejects output_config.effort)",
      ec._anthropic_conv_kwargs("claude-haiku-4-5") == {})
os.environ["ELIANA_SONNET_EFFORT"] = "medium"
check("ELIANA_SONNET_EFFORT=medium honored",
      ec._anthropic_conv_kwargs("claude-sonnet-5")["output_config"] == {"effort": "medium"})
os.environ.pop("ELIANA_SONNET_EFFORT")

print("\n" + ("ALL PASS" if not fails else f"{fails} FAILURE(S)"))
sys.exit(1 if fails else 0)
