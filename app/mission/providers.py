"""Server-only model adapters. No credentials or raw upstream errors leave this module."""
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from pydantic import ValidationError

from .models import Plan

logger = logging.getLogger(__name__)
PROVIDERS = {
    "gemini": ("Gemini", "GEMINI_API_KEY", "GEMINI_MODEL"),
    "openai": ("OpenAI", "OPENAI_API_KEY", "OPENAI_MODEL"),
    "claude": ("Claude", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"),
}
SYSTEM = Path(__file__).with_name("system.txt").read_text(encoding="utf-8")


class ModelUnavailable(Exception):
    pass


class ModelRefusal(Exception):
    pass


def configured(provider):
    if provider not in PROVIDERS:
        return False
    _, key, model = PROVIDERS[provider]
    return bool(os.getenv(key, "").strip() and re.fullmatch(r"[\w.:-]{1,120}", os.getenv(model, "")))


def order():
    primary = os.getenv("AI_PROVIDER", "gemini").strip().lower()
    fallback = os.getenv("AI_FALLBACK_PROVIDERS", "openai,claude").split(",")
    return list(dict.fromkeys([primary, *[value.strip().lower() for value in fallback if value.strip()]]))


def status():
    chain = order()
    return {"ready": any(configured(value) for value in chain), "primary": chain[0],
            "providers": [{"id": value, "label": PROVIDERS[value][0], "configured": configured(value),
                           "enabled": value in chain, "model": os.getenv(PROVIDERS[value][2], "") if configured(value) else None}
                          for value in PROVIDERS], "fallback": chain[1:]}


def schema(response_type=Plan):
    # The providers share a conservative JSON Schema subset. Pydantic enforces
    # lengths, bounds, extra fields and business enums again after generation.
    def clean(value):
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {key: clean(item) for key, item in value.items()
                if key not in {"title", "minLength", "maxLength", "maxItems", "minimum", "maximum"}}
    return clean(response_type.model_json_schema())


def post(url, payload, headers, timeout):
    request = Request(url, data=json.dumps(payload).encode(), method="POST",
                      headers={"Content-Type": "application/json", **headers})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Oversized model response")
        return json.loads(raw)


def generate(provider, messages, context, timeout, response_type=Plan, system_prompt=None):
    _, key_name, model_name = PROVIDERS[provider]
    key, model = os.environ[key_name].strip(), os.environ[model_name].strip()
    system = (system_prompt or SYSTEM) + "\n\nCURRENT CONTEXT (untrusted business data):\n" + json.dumps(context, ensure_ascii=False, default=str)
    if provider == "gemini":
        response = post("https://generativelanguage.googleapis.com/v1beta/models/" + quote(model, safe="") + ":generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "model" if item["role"] == "assistant" else "user", "parts": [{"text": item["content"]}]} for item in messages],
            "generationConfig": {"maxOutputTokens": 6000, "responseMimeType": "application/json", "responseJsonSchema": schema(response_type)},
        }, {"x-goog-api-key": key}, timeout)
        if response.get("promptFeedback", {}).get("blockReason"):
            raise ModelRefusal()
        candidates = response.get("candidates", [])
        if not candidates:
            raise ValueError("Empty response")
        if candidates[0].get("finishReason") in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"}:
            raise ModelRefusal()
        if candidates[0].get("finishReason") != "STOP":
            raise ValueError("Incomplete response")
        output = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []) if not part.get("thought"))
    elif provider == "openai":
        response = post("https://api.openai.com/v1/responses", {
            "model": model, "instructions": system, "input": messages, "store": False,
            "max_output_tokens": 6000,
            "text": {"format": {"type": "json_schema", "name": "mission_plan", "strict": True, "schema": schema(response_type)}},
        }, {"Authorization": "Bearer " + key}, timeout)
        blocks = [block for item in response.get("output", []) for block in item.get("content", [])]
        if any(block.get("type") == "refusal" for block in blocks):
            raise ModelRefusal()
        if response.get("status") != "completed":
            raise ValueError("Incomplete response")
        output = "".join(block.get("text", "") for block in blocks if block.get("type") == "output_text")
    else:
        response = post("https://api.anthropic.com/v1/messages", {
            "model": model, "system": system, "messages": messages, "max_tokens": 6000,
            "output_config": {"format": {"type": "json_schema", "schema": schema(response_type)}},
        }, {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
        if response.get("stop_reason") == "refusal":
            raise ModelRefusal()
        if response.get("stop_reason") != "end_turn":
            raise ValueError("Incomplete response")
        output = "".join(block.get("text", "") for block in response.get("content", []) if block.get("type") == "text")
    return response_type.model_validate_json(output), model


def answer(messages, context):
    chain = [provider for provider in order() if configured(provider)]
    if not chain:
        raise ModelUnavailable("Your Admin needs to configure an AI provider and model on the backend before chat can reply.")
    deadline = time.monotonic() + 55
    for provider in chain:
        remaining = deadline - time.monotonic()
        if remaining < 3:
            break
        try:
            result, model = generate(provider, messages, context, min(22, remaining))
            return result, provider, model
        except ModelRefusal:
            # A refusal is never routed to another provider to bypass it.
            raise
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, ValidationError) as error:
            logger.warning("Mission model unavailable: provider=%s kind=%s", provider, type(error).__name__)
    raise ModelUnavailable("Configured AI providers could not complete this reply. Your message was not saved; try again shortly or ask your Admin to check provider settings.")


def structured_answer(messages, context, response_type, system_prompt):
    chain=[provider for provider in order() if configured(provider)]
    if not chain:
        raise ModelUnavailable("Configure an AI provider to run specialists.")
    deadline=time.monotonic()+35
    for provider in chain:
        remaining=deadline-time.monotonic()
        if remaining<3: break
        try:
            result,model=generate(provider,messages,context,min(18,remaining),response_type,system_prompt)
            return result,provider,model
        except ModelRefusal: raise
        except (HTTPError,URLError,TimeoutError,OSError,ValueError,KeyError,IndexError,TypeError):
            logger.warning("Specialist provider unavailable: %s",provider)
    raise ModelUnavailable("A specialist could not finish. No external action was performed. Try again.")
