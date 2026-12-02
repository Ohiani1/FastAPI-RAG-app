"""
Thin, swappable LLM wrapper. Everything else in the app calls `get_llm().complete(...)`
and never imports a provider SDK directly, so switching providers is one env var:

    LLM_PROVIDER=anthropic   (default)   or   LLM_PROVIDER=openai
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol, Union

from common.config import LLM_MODEL, LLM_PROVIDER

# Model defaults per provider; override with LLM_MODEL in .env.
DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5", "openai": "gpt-5-mini"}


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


# stream() yields text pieces as they arrive, then one final LLMResponse with the full
# text and token usage.
StreamItem = Union[str, LLMResponse]


class LLM(Protocol):
    def complete(self, system: str, messages: list[dict], max_tokens: int = 1024) -> LLMResponse: ...
    def stream(self, system: str, messages: list[dict], max_tokens: int = 1024) -> Iterator[StreamItem]: ...


class AnthropicLLM:
    def __init__(self, model: str):
        from anthropic import Anthropic
        self.client, self.model = Anthropic(), model   # reads ANTHROPIC_API_KEY

    def complete(self, system, messages, max_tokens=1024):
        extra = {"system": system} if system else {}   # empty system prompts are rejected
        resp = self.client.messages.create(
            model=self.model, messages=messages, max_tokens=max_tokens, **extra,
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        return LLMResponse(text, self.model, resp.usage.input_tokens, resp.usage.output_tokens)

    def stream(self, system, messages, max_tokens=1024):
        extra = {"system": system} if system else {}
        parts = []
        with self.client.messages.stream(
            model=self.model, messages=messages, max_tokens=max_tokens, **extra,
        ) as s:
            for text in s.text_stream:
                parts.append(text)
                yield text
            usage = s.get_final_message().usage
        yield LLMResponse("".join(parts), self.model, usage.input_tokens, usage.output_tokens)


class OpenAILLM:
    def __init__(self, model: str):
        from openai import OpenAI
        self.client, self.model = OpenAI(), model      # reads OPENAI_API_KEY

    def complete(self, system, messages, max_tokens=1024):
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=([{"role": "system", "content": system}] if system else []) + messages,
            max_completion_tokens=max_tokens,
        )
        return LLMResponse(resp.choices[0].message.content or "", self.model,
                           resp.usage.prompt_tokens, resp.usage.completion_tokens)

    def stream(self, system, messages, max_tokens=1024):
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=([{"role": "system", "content": system}] if system else []) + messages,
            max_completion_tokens=max_tokens,
            stream=True,
            stream_options={"include_usage": True},
        )
        parts, tok_in, tok_out = [], 0, 0
        for chunk in resp:
            if chunk.choices and chunk.choices[0].delta.content:
                parts.append(chunk.choices[0].delta.content)
                yield chunk.choices[0].delta.content
            if chunk.usage:
                tok_in, tok_out = chunk.usage.prompt_tokens, chunk.usage.completion_tokens
        yield LLMResponse("".join(parts), self.model, tok_in, tok_out)


def make_llm(provider: str, model: str = "") -> LLM:
    """Build a client for any provider/model (used for the answering LLM and the eval judge)."""
    cls = {"anthropic": AnthropicLLM, "openai": OpenAILLM}[provider]
    return cls(model or DEFAULT_MODELS[provider])


_llm: LLM | None = None


def get_llm() -> LLM:
    """The LLM that answers user questions, configured by LLM_PROVIDER / LLM_MODEL."""
    global _llm
    if _llm is None:
        _llm = make_llm(LLM_PROVIDER, LLM_MODEL)
    return _llm
