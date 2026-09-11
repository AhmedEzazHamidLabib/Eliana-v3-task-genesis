"""
eliana_email_llm.py — the ONE model-call helper shared inside the JARVIS
email subsystem (style extraction, drafting, reply classification).

Unlike eliana_evaluator.py's deliberate duplication of call_model/extract_
json (justified there by avoiding an import cycle across genuinely separate
cognitive-mode files), the three email-subsystem callers are all part of the
SAME new subsystem with no cycle risk — one shared helper here instead of
three internal copies.

Provider/model resolution reuses eliana_prompts.CONVERSATIONAL_MODELS (the
project's one alias table) via the DEFAULT_EMAIL_* constants — never a
hardcoded MODEL= literal (the seam flagged in JARVIS_EMAIL_HITL_DESIGN.md
1.6/2.8, deliberately not repeated).

Leaf-ish: imports eliana_prompts only.
"""

from __future__ import annotations

import json
import os
import re

from dotenv import load_dotenv

import eliana_prompts as _prompts

load_dotenv()


def resolve_model(default_alias_attr: str, env_var: str) -> dict:
    """default_alias_attr: the name of a DEFAULT_EMAIL_* constant on
    eliana_prompts (e.g. "DEFAULT_EMAIL_DRAFT"). env_var: its override env
    var name. Read fresh each call, same re-import-safety convention as
    eliana_conversational.evaluator_model()."""
    alias = (os.getenv(env_var) or getattr(_prompts, default_alias_attr)).strip().lower()
    if alias not in _prompts.CONVERSATIONAL_MODELS:
        raise ValueError(f"unknown model alias {alias!r} for {default_alias_attr} "
                         f"(set {env_var} to one of {list(_prompts.CONVERSATIONAL_MODELS)})")
    return {"alias": alias, **_prompts.CONVERSATIONAL_MODELS[alias]}


def call_model(system: str, user_message: str, *, model: dict, max_tokens: int = 1800) -> str:
    """Off-path call — no latency budget pressure (these all run outside
    any real-time path: batch style extraction, drafting a queued email,
    classifying a polled reply). Never wraps in a retry loop; callers treat
    any failure as "safe fallback" per their own module's documented
    conservative default (e.g. eliana_email_risk's Tier-2-on-failure)."""
    provider, model_id = model["provider"], model["model"]

    if provider in ("anthropic", "claude"):
        from anthropic import Anthropic
        client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        response = client.messages.create(
            model=model_id, max_tokens=max(max_tokens, 4000),
            system=system, messages=[{"role": "user", "content": user_message}])
        text = "".join(getattr(b, "text", "") for b in response.content
                       if getattr(b, "type", None) == "text")
        return text or "".join(str(getattr(b, "text", "")) for b in response.content)

    from openai import OpenAI
    if provider == "openai":
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    elif provider == "grok":
        client = OpenAI(api_key=os.getenv("XAI_API_KEY"), base_url="https://api.x.ai/v1")
    else:
        raise ValueError(f"unknown provider {provider!r}")

    _floor = 4000 if str(model_id).startswith("gpt-5") else 0
    _mt = max(max_tokens, _floor)
    token_kw = ({"max_completion_tokens": _mt} if str(model_id).startswith("gpt-5") else {"max_tokens": _mt})
    response = client.chat.completions.create(
        model=model_id,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user_message}],
        **token_kw)
    return response.choices[0].message.content


def extract_json(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("No valid JSON object found in model output.")
        return json.loads(match.group())
