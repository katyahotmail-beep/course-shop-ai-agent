from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol
import httpx
from .config import Settings


class ProviderError(Exception):
    pass


class ProviderTimeout(ProviderError):
    pass


@dataclass
class Completion:
    content: str
    prompt_tokens: int
    completion_tokens: int
    estimated: bool = False
    cached_prompt_tokens: int | None = None


class GenerationLimitExceeded(ProviderError):
    def __init__(self, completion: Completion):
        super().__init__("Generation stopped at the token limit")
        self.completion = completion


class Model(Protocol):
    def complete(self, messages: list[dict]) -> Completion: ...


class QwenClient:
    """OpenAI-compatible /chat/completions; no dependence on a vendor-specific tool API."""

    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ):
        self.settings = settings
        self.transport = transport

    def complete(self, messages: list[dict]) -> Completion:
        headers = {"Content-Type": "application/json"}
        if self.settings.api_key:
            headers["Authorization"] = "Bearer " + self.settings.api_key
        try:
            with httpx.Client(
                timeout=self.settings.timeout, transport=self.transport, trust_env=False
            ) as client:
                response = client.post(
                    self.settings.base_url + "/chat/completions",
                    headers=headers,
                    json={
                        "model": self.settings.model,
                        "messages": messages,
                        "temperature": self.settings.temperature,
                        "max_tokens": self.settings.max_tokens,
                        "stream": False,
                    },
                )
                response.raise_for_status()
                data = response.json()
            choice = data["choices"][0]
            if not isinstance(choice, dict):
                raise ValueError("Invalid choice")
            truncated = choice.get("finish_reason") == "length"
            content = "" if truncated else choice["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("Invalid content")
            usage = data.get("usage") or {}
            if not isinstance(usage, dict):
                usage = {}
            prompt_tokens, completion_tokens = usage.get("prompt_tokens"), usage.get(
                "completion_tokens"
            )
            estimated = not (
                type(prompt_tokens) is int
                and type(completion_tokens) is int
                and prompt_tokens >= 0
                and completion_tokens >= 0
            )
            if estimated:
                # Approximation only; actual provider counters are preferred.
                prompt_tokens = sum(
                    max(1, (len(m["content"]) + 2) // 3) for m in messages
                )
                completion_tokens = max(1, (len(content) + 2) // 3)
            usage_details = usage.get("prompt_tokens_details") or {}
            cached_prompt_tokens = (
                usage_details.get("cached_tokens")
                if isinstance(usage_details, dict)
                else None
            )
            cached_prompt_tokens = (
                cached_prompt_tokens
                if not estimated
                and type(cached_prompt_tokens) is int
                and 0 <= cached_prompt_tokens <= prompt_tokens
                else None
            )
            completion = Completion(
                content,
                prompt_tokens,
                completion_tokens,
                estimated,
                cached_prompt_tokens,
            )
            if truncated:
                raise GenerationLimitExceeded(completion)
            return completion
        except httpx.TimeoutException as exc:
            raise ProviderTimeout("Local model timed out") from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "Local model unavailable or malformed response"
            ) from exc
