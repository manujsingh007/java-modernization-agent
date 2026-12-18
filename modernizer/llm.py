"""Minimal LLM clients over plain HTTP, so the agent has no framework lock-in.

- GeminiClient: Google Gemini API (GEMINI_API_KEY).
- OpenAICompatibleClient: any /chat/completions endpoint: OpenAI GPT models, or local Llama/Qwen
  models served by Ollama, vLLM or LM Studio.
- ScriptedClient: replays fixed answers; used in tests to drive the agent deterministically.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import requests


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


class LLMError(RuntimeError):
    pass


class LLMClient:
    name = "llm"
    model = ""

    def __init__(self):
        self.usage = Usage()

    def complete(self, system: str, user: str) -> str:
        start = time.monotonic()
        text, tin, tout = self._complete(system, user)
        self.usage.calls += 1
        self.usage.input_tokens += tin
        self.usage.output_tokens += tout
        self.usage.seconds += time.monotonic() - start
        return text

    def _complete(self, system: str, user: str) -> tuple[str, int, int]:
        raise NotImplementedError


def _post_with_retry(url: str, *, headers: dict, payload: dict, timeout: int, retries: int = 4) -> dict:
    delay = 2.0
    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except requests.RequestException as exc:
            if attempt == retries:
                raise LLMError(f"request failed: {exc}") from exc
        else:
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise LLMError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        time.sleep(delay)
        delay *= 2
    raise LLMError("unreachable")


class GeminiClient(LLMClient):
    name = "gemini"

    def __init__(self, model: str = "gemini-2.5-flash", api_key: str | None = None, temperature: float = 0.2,
                 timeout: int = 180):
        super().__init__()
        self.model = model
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not self.api_key:
            raise LLMError("Set GEMINI_API_KEY to use the Gemini provider.")
        self.temperature = temperature
        self.timeout = timeout

    def _complete(self, system, user):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        data = _post_with_retry(url, headers={"x-goog-api-key": self.api_key}, timeout=self.timeout, payload={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": self.temperature},
        })
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"unexpected response: {str(data)[:300]}") from exc
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        meta = data.get("usageMetadata", {})
        return text, meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0)


class OpenAICompatibleClient(LLMClient):
    name = "openai"

    def __init__(self, model: str = "gpt-4.1-mini", base_url: str | None = None, api_key: str | None = None,
                 temperature: float = 0.2, timeout: int = 300):
        super().__init__()
        self.model = model
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or "not-needed-for-local"
        self.temperature = temperature
        self.timeout = timeout

    def _complete(self, system, user):
        data = _post_with_retry(f"{self.base_url}/chat/completions", timeout=self.timeout,
                                headers={"Authorization": f"Bearer {self.api_key}"}, payload={
            "model": self.model, "temperature": self.temperature,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        })
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"unexpected response: {str(data)[:300]}") from exc
        usage = data.get("usage") or {}
        return text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)


class ScriptedClient(LLMClient):
    """Returns queued answers in order and records every prompt it was sent."""
    name = "scripted"
    model = "scripted"

    def __init__(self, answers: list[str]):
        super().__init__()
        self.answers = list(answers)
        self.prompts: list[tuple[str, str]] = []

    def _complete(self, system, user):
        self.prompts.append((system, user))
        if not self.answers:
            raise LLMError("scripted client ran out of answers")
        return self.answers.pop(0), len(user) // 4, 0
