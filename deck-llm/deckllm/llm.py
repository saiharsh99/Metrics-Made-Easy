"""One client for both backends: Ollama / llama.cpp on the Omen PC and vLLM on
the rented server all speak the OpenAI chat-completions API."""

from __future__ import annotations

import json
import os
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)


class LLMError(RuntimeError):
    pass


def parse_json(text: str) -> dict:
    text = _FENCE.sub("", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


class ChatLLM:
    def __init__(self, base_url: str, model: str, api_key: str | None = None,
                 temperature: float = 0.2, max_tokens: int = 4096, timeout_s: float = 300,
                 client=None):
        from openai import OpenAI

        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.client = client or OpenAI(base_url=base_url, api_key=api_key or "not-needed",
                                       timeout=timeout_s)

    @classmethod
    def from_config(cls, cfg: dict) -> "ChatLLM":
        key = os.environ.get(cfg["api_key_env"]) if cfg.get("api_key_env") else None
        return cls(cfg["base_url"], cfg["model"], key, cfg.get("temperature", 0.2),
                   cfg.get("max_tokens", 4096), cfg.get("timeout_s", 300))

    def chat(self, messages: list[dict]) -> str:
        resp = self.client.chat.completions.create(
            model=self.model, messages=messages, temperature=self.temperature,
            max_tokens=self.max_tokens, response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content or ""

    def complete_json(self, system: str, user: str, schema: type[T], retries: int = 2) -> T:
        """Ask for JSON matching `schema`; on bad output, show the model its error and retry."""
        messages = [
            {"role": "system", "content": system + "\n\nReply with JSON only, matching this JSON schema:\n"
             + json.dumps(schema.model_json_schema())},
            {"role": "user", "content": user},
        ]
        last_err = None
        for _ in range(retries + 1):
            raw = self.chat(messages)
            try:
                return schema.model_validate(parse_json(raw))
            except (json.JSONDecodeError, ValidationError) as e:
                last_err = e
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"That was invalid: {e}\nReturn corrected JSON only."}]
        raise LLMError(f"model did not return valid {schema.__name__}: {last_err}")
