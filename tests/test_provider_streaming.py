"""Streaming completions: what is forwarded, what is refused.

The stream is the path the dashboard uses, so the assertions here are about
behaviour a reader sees: deltas in order, a bounded total size, and no provider
error body or credential ever reaching the caller.
"""

from __future__ import annotations

import json
from urllib.error import HTTPError

import pytest

from astra.providers import (
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderConfigurationError,
    ProviderRequestError,
)


class FakeStreamResponse:
    def __init__(self, lines):
        self._lines = lines
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def __iter__(self):
        return iter(self._lines)


def _frame(text: str) -> bytes:
    return (
        b"data: "
        + json.dumps({"choices": [{"delta": {"content": text}}]}).encode()
        + b"\n\n"
    )


def test_stream_yields_deltas_in_order(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["payload"] = json.loads(request.data)
        seen["accept"] = request.get_header("Accept")
        return FakeStreamResponse(
            [
                b": keep-alive\n\n",
                _frame("{"),
                _frame('"edits"'),
                b"data: [DONE]\n\n",
            ]
        )

    monkeypatch.setattr("astra.providers.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider(
        ProviderConfig(api_key="secret-value"), timeout=9
    )

    assert "".join(provider.stream("hi")) == '{"edits"'
    assert seen["payload"]["stream"] is True
    assert seen["accept"] == "text/event-stream"


def test_stream_rejects_an_empty_stream(monkeypatch):
    monkeypatch.setattr(
        "astra.providers.urlopen",
        lambda request, timeout: FakeStreamResponse([b"data: [DONE]\n\n"]),
    )
    with pytest.raises(ProviderRequestError, match="empty completion"):
        list(OpenAICompatibleProvider(ProviderConfig()).stream("hi"))


def test_stream_reports_a_provider_error_frame_without_its_body(monkeypatch):
    line = b'data: {"error": {"message": "secret-value leaked in a body"}}\n\n'
    monkeypatch.setattr(
        "astra.providers.urlopen",
        lambda request, timeout: FakeStreamResponse([line]),
    )
    with pytest.raises(ProviderRequestError) as exc:
        list(OpenAICompatibleProvider(ProviderConfig()).stream("hi"))
    assert "mid-stream" in str(exc.value)
    assert "secret-value" not in str(exc.value)


def test_stream_rejects_invalid_json_frames(monkeypatch):
    monkeypatch.setattr(
        "astra.providers.urlopen",
        lambda request, timeout: FakeStreamResponse([b"data: not-json\n\n"]),
    )
    with pytest.raises(ProviderRequestError, match="invalid JSON"):
        list(OpenAICompatibleProvider(ProviderConfig()).stream("hi"))


def test_stream_is_bounded(monkeypatch):
    monkeypatch.setattr(
        "astra.providers.urlopen",
        lambda request, timeout: FakeStreamResponse([b"x" * 4000]),
    )
    provider = OpenAICompatibleProvider(ProviderConfig())
    monkeypatch.setattr(provider, "MAX_STREAM_BYTES", 1024)
    with pytest.raises(ProviderRequestError, match="exceeded 4 MiB"):
        list(provider.stream("hi"))


def test_stream_refuses_redirects(monkeypatch):
    def redirect(request, timeout):
        raise HTTPError(request.full_url, 302, "found", hdrs=None, fp=None)

    monkeypatch.setattr("astra.providers.urlopen", redirect)
    with pytest.raises(ProviderRequestError, match="redirect"):
        list(OpenAICompatibleProvider(ProviderConfig()).stream("hi"))


def test_stream_requires_a_configured_provider():
    provider = OpenAICompatibleProvider(ProviderConfig(model="", base_url=""))
    with pytest.raises(ProviderConfigurationError, match="not configured"):
        list(provider.stream("hi"))
