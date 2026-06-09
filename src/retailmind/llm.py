from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator

from .config import get_settings


@dataclass(frozen=True)
class LLMStatus:
    provider: str
    base_url: str
    model: str
    configured: bool
    last_error: str | None


class LLMClient:
    """Small OpenAI-compatible adapter with a safe offline fallback path."""

    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = os.environ.get("RETAILMIND_LLM_BASE_URL", settings.llm_base_url).rstrip("/")
        self.api_key = os.environ.get("RETAILMIND_LLM_API_KEY", "")
        self.model = os.environ.get("RETAILMIND_LLM_MODEL", settings.llm_model)
        self.timeout = float(os.environ.get("RETAILMIND_LLM_TIMEOUT", "30"))
        self.last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key)

    def status(self) -> LLMStatus:
        provider = "deepseek" if "deepseek" in self.base_url.lower() else "openai-compatible"
        return LLMStatus(
            provider=provider,
            base_url=self.base_url,
            model=self.model,
            configured=self.enabled,
            last_error=self.last_error,
        )

    def complete(self, messages: list[dict[str, str]], temperature: float = 0.2) -> str | None:
        if not self.enabled:
            self.last_error = "RETAILMIND_LLM_API_KEY is not configured; using offline baseline."
            return None
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        request = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            self.last_error = f"HTTP {exc.code}: {details[:240]}"
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self.last_error = str(exc)
            return None
        choices = body.get("choices", [])
        if not choices:
            self.last_error = "LLM response has no choices."
            return None
        return choices[0].get("message", {}).get("content")

    def stream_complete(
        self, messages: list[dict[str, str]], temperature: float = 0.2
    ) -> Iterator[str]:
        if not self.enabled:
            self.last_error = "RETAILMIND_LLM_API_KEY is not configured; using offline baseline."
            return
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        request = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=max(self.timeout, 45)) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    delta = chunk.get("choices", [{}])[0].get("delta", {})
                    content = delta.get("content")
                    if content:
                        yield content
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="ignore")
            self.last_error = f"HTTP {exc.code}: {details[:240]}"
            return
        except (urllib.error.URLError, TimeoutError) as exc:
            self.last_error = str(exc)
            return


def build_grounded_messages(
    query: str,
    intent_label: str,
    context: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    evidence = "\n".join(
        f"[{index}] {item['source']} | {item['title']} | {item['text']}"
        for index, item in enumerate(context, start=1)
    )
    history_text = "\n".join(
        f"{item['role']}: {item['content']}" for item in (history or [])[-6:]
    )
    return [
        {
            "role": "system",
            "content": (
                "你是 RetailMind 电商智能助手。请只基于给定证据回答，"
                "优先直接回答用户问题，不要机械复述证据。"
                "价格、参数、是否适合这类明确问题要先给明确结论；"
                "优缺点问题用“优点/风险/建议”组织。"
                "只在必要时引用1到3条关键证据，不能编造证据中没有的信息。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"最近对话：\n{history_text or '无'}\n\n"
                f"用户意图：{intent_label}\n问题：{query}\n证据：\n{evidence}"
            ),
        },
    ]
