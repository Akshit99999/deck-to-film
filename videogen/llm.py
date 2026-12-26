"""LLM adapter — one interface for Gemini and Anthropic.

Pick the provider with `llm.provider` (auto | gemini | anthropic).
With `auto`, the adapter uses Gemini when a Gemini key exists, else Anthropic.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

from videogen.config import Settings

logger = logging.getLogger(__name__)

# USD per 1M input tokens (rough estimates for the cost preview)
_INPUT_PRICE_PER_MILLION = {
    "gemini": 0.30,
    "anthropic": 3.00,
}

_DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
    "anthropic": "claude-sonnet-4-5",
}


class LLMError(RuntimeError):
    """Raised when the LLM call cannot run."""


class LLMClient:
    """Thin provider layer for one-shot text completions."""

    def __init__(self, cfg: Settings) -> None:
        llm_cfg = cfg.llm
        self.cfg = cfg
        self.provider = self._resolve_provider()
        self.model = self._resolve_model()
        self.max_tokens = llm_cfg.max_tokens
        self.temperature = llm_cfg.temperature

    def _resolve_provider(self) -> str:
        requested = getattr(self.cfg.llm, "provider", "auto")
        if requested in ("gemini", "anthropic"):
            return requested
        if self._gemini_key() or self._anthropic_key():
            if self._gemini_key():
                return "gemini"
            return "anthropic"
        return "none"

    def _resolve_model(self) -> str:
        configured = getattr(self.cfg.llm, "model", "")
        if not isinstance(configured, str):
            configured = ""
        if self.provider == "anthropic":
            if configured.startswith("claude"):
                return configured
            return _DEFAULT_MODELS["anthropic"]
        if configured.startswith("gemini"):
            return configured
        return _DEFAULT_MODELS["gemini"]

    def _gemini_key(self) -> str:
        key = getattr(self.cfg, "gemini_api_key", None)
        if isinstance(key, str) and key:
            return key
        return os.environ.get("GEMINI_API_KEY", "")

    def _anthropic_key(self) -> str:
        key = getattr(self.cfg, "anthropic_api_key", None)
        if isinstance(key, str) and key:
            return key
        return os.environ.get("ANTHROPIC_API_KEY", "")

    @property
    def input_cost_per_million(self) -> float:
        return _INPUT_PRICE_PER_MILLION.get(self.provider, 0.30)

    def describe(self) -> str:
        if self.provider == "none":
            return "no provider (API key missing)"
        return f"{self.provider}:{self.model}"

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=15))
    def complete(
        self,
        system: str,
        user: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        """Run one completion and return the text."""
        tokens = max_tokens if max_tokens is not None else self.max_tokens
        temp = temperature if temperature is not None else self.temperature
        if self.provider == "gemini":
            return self._complete_gemini(system, user, tokens, temp)
        if self.provider == "anthropic":
            return self._complete_anthropic(system, user, tokens, temp)
        raise LLMError(
            "No LLM API key set. Set GEMINI_API_KEY or ANTHROPIC_API_KEY, "
            "or set llm.provider in the config."
        )

    def _complete_gemini(self, system: str, user: str, max_tokens: int, temperature: float) -> str:
        from google import genai
        from google.genai import types as genai_types

        key = self._gemini_key()
        if not key:
            raise LLMError("GEMINI_API_KEY is not set.")
        client = genai.Client(api_key=key)

        candidates = list(dict.fromkeys([self.model, "gemini-2.5-flash"]))
        last_err: Exception | None = None
        for model_name in candidates:
            try:
                logger.info("Calling Gemini model %s...", model_name)
                response = client.models.generate_content(
                    model=model_name,
                    contents=user,
                    config=genai_types.GenerateContentConfig(
                        system_instruction=system,
                        thinking_config=genai_types.ThinkingConfig(thinking_budget=0),
                        max_output_tokens=max_tokens,
                        temperature=temperature,
                    ),
                )
                if response.text:
                    return response.text
            except Exception as exc:  # noqa: BLE001 - try the next model
                logger.warning("Model %s failed: %s. Trying fallback...", model_name, exc)
                last_err = exc
        raise last_err or LLMError("All Gemini models failed")

    def _complete_anthropic(
        self, system: str, user: str, max_tokens: int, temperature: float
    ) -> str:
        from anthropic import Anthropic

        key = self._anthropic_key()
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set.")
        client = Anthropic(api_key=key)
        models = list(dict.fromkeys([self.model, "claude-haiku-4-5"]))
        last_err: Exception | None = None
        for model_name in models:
            try:
                logger.info("Calling Anthropic model %s...", model_name)
                message: Any = client.messages.create(
                    model=model_name,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                )
                parts = [block.text for block in message.content if getattr(block, "type", "") == "text"]
                text = "".join(parts).strip()
                if text:
                    return text
            except Exception as exc:  # noqa: BLE001 - try the next model
                logger.warning("Model %s failed: %s. Trying fallback...", model_name, exc)
                last_err = exc
        raise last_err or LLMError("All Anthropic models failed")
