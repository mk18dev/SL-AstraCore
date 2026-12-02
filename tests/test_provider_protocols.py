"""Native Anthropic and Gemini protocols.

They are not "OpenAI with another URL": each has a different auth header, a
different request body and a different reply shape. The tests assert the wire
format and the parts that must never leak (key in a query string, provider error
body, thinking parts).
"""

from __future__ import annotations

import json

import pytest

import astra.providers as providers
from astra.providers import (
    AnthropicProvider,
    GoogleProvider,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderConfigurationError,
    build_provider,
)


class FakeResponse:
    def __init__(self, body: bytes = b""):
        self._body = body
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        return self._body if size < 0 else self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def __iter__(self):
        return iter(self._body.splitlines(keepends=True))


def _capture(monkeypatch, body: bytes):
    seen = {}

    def fake(request, timeout):
        seen["url"] = request.full_url
        seen["headers"] = {k.lower(): v for k, v in request.headers.items()}
        seen["payload"] = json.loads(request.data)
        return FakeResponse(body)

    monkeypatch.setattr(providers, "urlopen", fake)
    return seen


def _sse(*events: dict) -> bytes:
    return b"".join(
        b"data: " + json.dumps(event).encode() + b"\n\n" for event in events
    )


def test_build_provider_selects_the_protocol():
    assert isinstance(build_provider(ProviderConfig()), OpenAICompatibleProvider)
    assert isinstance(
        build_provider(ProviderConfig(provider="anthropic")), AnthropicProvider
    )
    assert isinstance(build_provider(ProviderConfig(provider="google")), GoogleProvider)
    with pytest.raises(ProviderConfigurationError, match="must be one of"):
        build_provider(ProviderConfig(provider="mystery"))


def test_anthropic_sends_its_own_headers_and_body(monkeypatch):
    seen = _capture(
        monkeypatch,
        json.dumps({"content": [{"type": "text", "text": "hello"}]}).encode(),
    )
    provider = AnthropicProvider(
        ProviderConfig(
            provider="anthropic",
            base_url="https://api.anthropic.com/v1",
            model="claude-sonnet-4-20250514",
            api_key="anthropic-key",
        )
    )
    assert provider("prompt") == "hello"
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "anthropic-key"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert "authorization" not in seen["headers"]
    assert seen["payload"]["system"]
    assert seen["payload"]["max_tokens"] > 0
    assert seen["payload"]["messages"] == [{"role": "user", "content": "prompt"}]


def test_anthropic_requires_a_key():
    provider = AnthropicProvider(
        ProviderConfig(provider="anthropic", api_key="", model="claude")
    )
    with pytest.raises(ProviderConfigurationError, match="requires an API key"):
        provider("hi")


def test_anthropic_streams_text_deltas(monkeypatch):
    body = _sse(
        {"type": "message_start"},
        {"type": "ping"},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}},
        {"type": "message_stop"},
    )
    seen = _capture(monkeypatch, body)
    provider = AnthropicProvider(
        ProviderConfig(
            provider="anthropic",
            base_url="https://api.anthropic.com/v1",
            model="claude",
            api_key="k",
        )
    )
    assert "".join(provider.stream("hi")) == "Hello"
    assert seen["payload"]["stream"] is True


def test_anthropic_error_body_is_not_forwarded(monkeypatch):
    _capture(
        monkeypatch,
        json.dumps(
            {"type": "error", "error": {"message": "anthropic-key expired"}}
        ).encode(),
    )
    provider = AnthropicProvider(
        ProviderConfig(
            provider="anthropic",
            base_url="https://api.anthropic.com/v1",
            model="claude",
            api_key="anthropic-key",
        )
    )
    with pytest.raises(providers.ProviderRequestError) as exc:
        provider("hi")
    assert "anthropic-key" not in str(exc.value)


def test_google_uses_a_header_for_the_key_and_skips_thoughts(monkeypatch):
    seen = _capture(
        monkeypatch,
        json.dumps(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "thinking...", "thought": True},
                                {"text": "answer"},
                            ]
                        }
                    }
                ]
            }
        ).encode(),
    )
    provider = GoogleProvider(
        ProviderConfig(
            provider="google",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-2.5-flash",
            api_key="google-key",
        )
    )
    assert provider("prompt") == "answer"
    assert (
        seen["url"]
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash"
    )
    assert "google-key" not in seen["url"]
    assert seen["headers"]["x-goog-api-key"] == "google-key"
    assert "systemInstruction" in seen["payload"]
    assert seen["payload"]["contents"][0]["parts"][0]["text"] == "prompt"


def test_google_streams_from_the_stream_endpoint(monkeypatch):
    body = _sse(
        {"candidates": [{"content": {"parts": [{"text": "A"}]}}]},
        {"candidates": [{"content": {"parts": [{"text": "B"}]}}]},
    )
    seen = _capture(monkeypatch, body)
    provider = GoogleProvider(
        ProviderConfig(
            provider="google",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-2.5-flash",
            api_key="k",
        )
    )
    assert "".join(provider.stream("hi")) == "AB"
    assert ":streamGenerateContent?alt=sse" in seen["url"]
    assert seen["headers"]["accept"] == "text/event-stream"


def test_google_requires_a_key():
    provider = GoogleProvider(
        ProviderConfig(provider="google", model="gemini-2.5-flash", api_key="")
    )
    with pytest.raises(ProviderConfigurationError, match="requires an API key"):
        provider("hi")


def test_google_endpoint_tolerates_a_full_pasted_url():
    provider = GoogleProvider(
        ProviderConfig(
            provider="google",
            base_url="https://generativelanguage.googleapis.com/v1beta/models/other:generateContent",
            model="gemini-2.5-flash",
        )
    )
    assert (
        provider.endpoint
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash"
    )
