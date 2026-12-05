from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


@dataclass
class LLMResponse:
    content: str
    model: str
    tokens_prompt: int
    tokens_completion: int
    provider: str
    error: Optional[str] = None


class LLMClient:
    """Async OpenAI-compatible client targeting FreeLLMAPI with offline fallback."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        default_model: Optional[str] = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.base_url = (
            base_url if base_url is not None else os.getenv("FREELLMAPI_BASE_URL", "http://127.0.0.1:31415/v1")
        ).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("FREELLMAPI_API_KEY", "")
        self.default_model = default_model if default_model is not None else os.getenv("LLM_MODEL", "auto")
        self.timeout_seconds = timeout_seconds

    def _is_local_url(self) -> bool:
        host = (urlparse(self.base_url).hostname or "").lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    async def chat_completion(
        self,
        messages: list[dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        target_model = model or self.default_model
        if not self.api_key or self.api_key == "YOUR_FREELLMAPI_KEY_HERE":
            return self._offline_fallback(messages, target_model, error="FREELLMAPI_API_KEY not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": target_model,
            "messages": messages,
            "temperature": temperature,
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                trust_env=not self._is_local_url(),
            ) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                choice = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                return LLMResponse(
                    content=choice,
                    model=data.get("model", target_model),
                    tokens_prompt=int(usage.get("prompt_tokens", 0)),
                    tokens_completion=int(usage.get("completion_tokens", 0)),
                    provider="freellmapi",
                )
        except Exception as exc:
            return self._offline_fallback(messages, target_model, error=f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _offline_fallback(
        messages: list[dict[str, str]],
        model: str,
        error: Optional[str] = None,
    ) -> LLMResponse:
        last_user = next(
            (m["content"] for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        content = f"[offline-fallback] Echo response for: {last_user[:120]}"
        prompt_tokens = max(1, len(last_user.split()))
        completion_tokens = max(1, len(content.split()))
        return LLMResponse(
            content=content,
            model=model,
            tokens_prompt=prompt_tokens,
            tokens_completion=completion_tokens,
            provider="offline-fallback",
            error=error,
        )

    async def are_equivalent_queries(self, query_a: str, query_b: str) -> bool:
        """Ask the LLM judge whether two queries request essentially the same answer."""
        if not self.api_key or self.api_key == "YOUR_FREELLMAPI_KEY_HERE":
            return False

        judge_prompt = (
            "Do these two user questions ask for essentially the same core information "
            "such that an answer to Question B would accurately satisfy Question A?\n"
            f"Question A: {query_a}\n"
            f"Question B: {query_b}\n"
            "Reply with ONLY YES or NO."
        )
        resp = await self.chat_completion(
            messages=[{"role": "user", "content": judge_prompt}],
            temperature=0.0,
        )
        if resp.provider == "offline-fallback":
            return False
        return resp.content.strip().upper().startswith("YES")
