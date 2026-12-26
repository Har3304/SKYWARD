"""Model provider adapters. All three hosted/local options speak the OpenAI chat-completions shape.

Nothing here runs unless a provider is configured. Keys stay server-side and are never logged or returned.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx

from .config import Settings, settings

DEFAULT_BASE = {
    "huggingface": "https://router.huggingface.co/v1",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
}


class ProviderError(RuntimeError):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind  # not_configured|timeout|http_error|bad_response|cooldown|budget


@dataclass
class Completion:
    text: str
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: str | None       # None = unknown (price not configured or usage not reported)
    latency_ms: float
    model: str
    actor: str                 # live_model | replayed_model


class Provider:
    name = "none"
    actor = "live_model"

    def available(self) -> tuple[bool, str]:
        return False, "no provider configured (set SKYWARD_LLM_PROVIDER and SKYWARD_LLM_MODEL)"

    def complete(self, messages: list[dict], max_tokens: int = 400) -> Completion:
        raise ProviderError("not_configured")


class OpenAICompatible(Provider):
    _cooldown_until: dict[str, float] = {}

    def __init__(self, cfg: Settings, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.cfg, self.name, self._transport, self._sleep = cfg, cfg.llm_provider, transport, sleep
        self.base = (cfg.llm_base_url or DEFAULT_BASE.get(cfg.llm_provider, "")).rstrip("/")

    def available(self) -> tuple[bool, str]:
        if not self.base or not self.cfg.llm_model:
            return False, "provider selected but SKYWARD_LLM_MODEL / base URL is missing"
        if self.name != "ollama" and not self.cfg.llm_api_key:
            return False, "provider selected but SKYWARD_LLM_API_KEY is not set"
        if time.monotonic() < self._cooldown_until.get(self.name, 0):
            return False, "provider cooling down after repeated failures"
        return True, "configured (not verified until a call succeeds)"

    def _cost(self, tin, tout) -> str | None:
        if tin is None or tout is None or not self.cfg.llm_price_in or not self.cfg.llm_price_out:
            return None
        c = (Decimal(tin) * Decimal(self.cfg.llm_price_in) + Decimal(tout) * Decimal(self.cfg.llm_price_out)) / Decimal(10**6)
        return format(c, "f")

    def complete(self, messages: list[dict], max_tokens: int = 400) -> Completion:
        ok, why = self.available()
        if not ok:
            raise ProviderError("cooldown" if "cooling" in why else "not_configured", why)
        headers = {"Content-Type": "application/json"}
        if self.cfg.llm_api_key:
            headers["Authorization"] = f"Bearer {self.cfg.llm_api_key}"
        body = {"model": self.cfg.llm_model, "messages": messages, "max_tokens": max_tokens, "temperature": 0}
        last: ProviderError | None = None
        for attempt in range(self.cfg.llm_max_retries + 1):
            t0 = time.perf_counter()
            try:
                with httpx.Client(timeout=self.cfg.llm_timeout_s, transport=self._transport) as cl:
                    r = cl.post(self.base + "/chat/completions", headers=headers, json=body)
                if r.status_code in (408, 429) or r.status_code >= 500:
                    raise ProviderError("http_error", f"status {r.status_code}")
                if r.status_code >= 400:  # not retryable; never echo the body (may contain request data)
                    last = ProviderError("http_error", f"status {r.status_code}")
                    break
                data = r.json()
                text = data["choices"][0]["message"]["content"]
                if not isinstance(text, str):
                    raise ProviderError("bad_response", "no text content")
                u = data.get("usage") or {}
                tin, tout = u.get("prompt_tokens"), u.get("completion_tokens")
                return Completion(text, tin, tout, self._cost(tin, tout), (time.perf_counter() - t0) * 1000,
                                  str(data.get("model") or self.cfg.llm_model), self.actor)
            except httpx.TimeoutException:
                last = ProviderError("timeout", f"no answer within {self.cfg.llm_timeout_s}s")
            except httpx.HTTPError as e:
                last = ProviderError("http_error", type(e).__name__)
            except (KeyError, IndexError, TypeError, json.JSONDecodeError):
                last = ProviderError("bad_response", "unexpected response shape")
                break
            except ProviderError as e:
                last = e
            if attempt < self.cfg.llm_max_retries:
                self._sleep(min(2 ** attempt * 0.5, 4))
        self._cooldown_until[self.name] = time.monotonic() + self.cfg.llm_cooldown_s
        raise last or ProviderError("http_error")


class ReplayProvider(Provider):
    """Plays back recorded responses. Only for tests / explicitly labelled replay mode."""
    name, actor = "replay", "replayed_model"

    def __init__(self, responder):
        self._responder = responder  # callable(messages) -> str

    def available(self):
        return True, "REPLAY: recorded/scripted responses, not a live model"

    def complete(self, messages, max_tokens=400):
        t0 = time.perf_counter()
        return Completion(self._responder(messages), None, None, None, (time.perf_counter() - t0) * 1000,
                          "replay", self.actor)


_override: Provider | None = None


def set_provider(p: Provider | None) -> None:
    global _override
    _override = p


def get_provider() -> Provider:
    if _override is not None:
        return _override
    if settings.llm_provider in DEFAULT_BASE:
        return OpenAICompatible(settings)
    return Provider()
