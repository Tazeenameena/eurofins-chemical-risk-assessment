"""
modules/llm.py
==============
One place for every OpenAI call the app makes.

* Model comes from OPENAI_MODEL (default gpt-4o-mini).
* Asks for temperature 0 (most consistent output). Newer reasoning models
  only accept their default temperature, so if the API rejects it the call
  is retried once without it — any OpenAI chat model can be configured.
* Asks for a JSON object; if the model rejects that option it is retried
  without it (the prompts already ask for JSON only).
* Any failure raises AIError with a message that can be shown to the user.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict


class AIError(RuntimeError):
    """The AI could not produce a result. The message is safe to show in the UI."""


def ai_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def model_name() -> str:
    return os.getenv("OPENAI_MODEL", "").strip() or "gpt-4o-mini"


def _invoke(system: str, user: str, temperature: bool, json_mode: bool) -> str:
    from langchain_openai import ChatOpenAI
    from langchain_core.messages import HumanMessage, SystemMessage

    kwargs = {"model": model_name(), "api_key": os.getenv("OPENAI_API_KEY"), "timeout": 180, "max_retries": 2}
    if temperature:
        kwargs["temperature"] = 0
    if json_mode:
        kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
    resp = ChatOpenAI(**kwargs).invoke([SystemMessage(content=system), HumanMessage(content=user)])
    content = resp.content if hasattr(resp, "content") else str(resp)
    if isinstance(content, list):  # some models return content blocks
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return content


def _friendly(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "invalid_api_key" in low or "incorrect api key" in low or "401" in low:
        return "The OpenAI API key was rejected. Check OPENAI_API_KEY in the app's secrets."
    if "spend_limit_exceeded" in low:
        return ("This month's AI spending limit has been reached. The app owner can raise it at "
                "platform.openai.com → Settings → Limits; otherwise it resets next month.")
    if ("insufficient_quota" in low or "credit_balance_exhausted" in low
            or "exceeded your current quota" in low or "billing" in low):
        return "The OpenAI account has no credit left. The app owner can add credit at platform.openai.com → Settings → Billing."
    if "model_not_found" in low or "does not exist" in low or "do not have access" in low:
        return f"The model '{model_name()}' is not available on this OpenAI account. Change OPENAI_MODEL in the app's secrets."
    if "rate limit" in low or "429" in low:
        return "OpenAI is rate-limiting requests right now. Wait a minute and try again."
    if "timed out" in low or "timeout" in low:
        return "The AI took too long to respond. Try again."
    return f"The AI request failed: {msg[:300]}"


def ask_json(system: str, user: str) -> Dict:
    """Send a prompt and return the parsed JSON object the model replies with."""
    if not ai_configured():
        raise AIError("AI is not configured. Add OPENAI_API_KEY to the app's secrets.")

    temperature, json_mode = True, True
    raw = None
    for _ in range(3):
        try:
            raw = _invoke(system, user, temperature, json_mode)
            break
        except Exception as exc:  # retry once per unsupported option
            low = str(exc).lower()
            if temperature and "temperature" in low:
                temperature = False
                continue
            if json_mode and "response_format" in low:
                json_mode = False
                continue
            raise AIError(_friendly(exc)) from exc
    if raw is None:
        raise AIError("The AI request failed.")

    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    try:
        return json.loads(text[start:end + 1])
    except Exception as exc:
        raise AIError("The AI replied, but not in the expected format. Please try again.") from exc
