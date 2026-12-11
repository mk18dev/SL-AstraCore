"""The provider edges: bad settings, broken bodies and the protocol hooks.

`test_provider_protocols.py` and `test_provider_streaming.py` cover the happy
wire formats. What is left here is everything else: a key that is not text, a
base URL with a pasted ``:generateContent`` suffix, a write that fails, a
transport read that dies after the connection was opened, and each protocol's
answer to a body or event that does not have the shape it expects.
"""

from __future__ import annotations

from urllib.error import URLError

import pytest

import astra.providers as providers
from astra.providers import (
    AnthropicProvider,
    BaseProvider,
    GoogleProvider,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderConfigStore,
    ProviderConfigurationError,
    ProviderRequestError,
    _normalize_api_key,
    _read_secret,
    validate_base_url,
)


class FakeResponse:
    def __init__(self, body: bytes = b"", read_error: Exception | None = None):
        self._body = body
        self._read_error = read_error

    def read(self, size: int = -1) -> bytes:
        if self._read_error is not None:
            raise self._read_error
        return self._body if size < 0 else self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class FakeStreamResponse:
    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def __iter__(self):
        return iter(self._lines)


def _serve(monkeypatch, response):
    seen: dict[str, str] = {}

    def fake(request, timeout):
        seen["url"] = request.full_url
        return response

    monkeypatch.setattr(providers, "urlopen", fake)
    return seen


def _google(base_url: str) -> GoogleProvider:
    return GoogleProvider(ProviderConfig(provider="google", base_url=base_url, model="gemini-2.5-flash", api_key="k"))


# ── settings validation ────────────────────────────────────────────────────


def test_an_api_key_that_is_not_text_is_refused():
    with pytest.raises(ProviderConfigurationError, match="API key must be a string"):
        _normalize_api_key(42)  # type: ignore[arg-type]


def test_validate_base_url_strips_a_pasted_generate_content_suffix():
    assert (
        validate_base_url("https://generativelanguage.googleapis.com/v1beta/models/gemini:generateContent")
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini"
    )
    assert (
        validate_base_url("https://generativelanguage.googleapis.com/v1beta/models/gemini:streamGenerateContent")
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini"
    )


def test_save_refuses_a_base_url_over_the_length_limit(tmp_path):
    store = ProviderConfigStore(tmp_path / "providers.json")

    with pytest.raises(ProviderConfigurationError, match="base_url is too long"):
        store.save(
            provider="openai-compatible",
            base_url="https://api.example.com/" + "p" * 500,
            model="test-model",
            api_key="k",
        )


def test_a_failed_write_removes_its_temporary_file(tmp_path, monkeypatch):
    store = ProviderConfigStore(tmp_path / "providers.json")
    before = set(tmp_path.iterdir())

    def refuse(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(providers.os, "replace", refuse)

    with pytest.raises(OSError, match="disk full"):
        store.save(
            provider="openai-compatible",
            base_url="https://api.example.com/v1",
            model="test-model",
            api_key="a-real-key",
        )

    assert set(tmp_path.iterdir()) == before, "a failed write leaves no .tmp behind"


def test_a_missing_stored_key_is_read_as_no_key_at_all():
    assert _read_secret(None) == ("", providers.SCHEME_PLAIN)
    assert _read_secret("  legacy-key  ") == ("legacy-key", providers.SCHEME_PLAIN)


def test_a_stored_key_of_the_wrong_shape_is_refused():
    with pytest.raises(ProviderConfigurationError, match="string or an object"):
        _read_secret(7)
    with pytest.raises(ProviderConfigurationError, match="value must be a string"):
        _read_secret({"scheme": "plain", "value": 7})


# ── the base transport ─────────────────────────────────────────────────────


def test_the_base_transport_declares_no_protocol_of_its_own():
    base = BaseProvider(ProviderConfig())

    with pytest.raises(NotImplementedError):
        _ = base.endpoint
    with pytest.raises(NotImplementedError):
        base._payload("hi", stream=False)
    with pytest.raises(NotImplementedError):
        base._parse_completion({})
    with pytest.raises(NotImplementedError):
        base._stream_text({})


def test_a_read_that_dies_after_the_connection_opened_is_a_request_error(monkeypatch):
    _serve(monkeypatch, FakeResponse(read_error=URLError("connection reset")))
    provider = OpenAICompatibleProvider(ProviderConfig())

    with pytest.raises(ProviderRequestError, match="provider connection failed: URLError"):
        provider("hi")


def test_a_body_that_is_not_a_json_object_is_refused(monkeypatch):
    _serve(monkeypatch, FakeResponse(b"[1, 2, 3]"))
    provider = OpenAICompatibleProvider(ProviderConfig())

    with pytest.raises(ProviderRequestError, match="not a JSON object"):
        provider("hi")


# ── protocol-specific malformed answers ────────────────────────────────────


def test_an_openai_stream_event_without_a_choice_is_skipped():
    provider = OpenAICompatibleProvider(ProviderConfig())

    assert provider._stream_text({"choices": []}) is None
    assert provider._stream_text({"choices": [{"delta": None}]}) is None
    assert provider._stream_text({"choices": [{"delta": {"content": "ok"}}]}) == "ok"


def test_an_anthropic_body_without_a_content_list_is_refused():
    provider = AnthropicProvider(ProviderConfig(provider="anthropic", model="claude", api_key="k"))

    with pytest.raises(ProviderRequestError, match="did not contain a message"):
        provider._parse_completion({"content": "not a list"})

    assert provider._parse_completion({"content": [{"type": "text", "text": "a"}, "loose"]}) == "a"


def test_an_anthropic_event_that_is_not_a_text_delta_is_skipped():
    provider = AnthropicProvider(ProviderConfig(provider="anthropic", model="claude", api_key="k"))

    assert provider._stream_text({"type": "message_start"}) is None
    assert provider._stream_text({"type": "content_block_delta", "delta": "text"}) is None
    assert provider._stream_text({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "t"}}) == "t"


def test_a_google_endpoint_drops_a_models_suffix_the_operator_pasted():
    expected = "https://g.example.com/v1beta/models/gemini-2.5-flash"

    assert _google("https://g.example.com/v1beta/models").endpoint == expected
    assert _google("https://g.example.com/v1beta").endpoint == expected


def test_a_google_body_without_a_candidate_is_refused():
    provider = _google("https://g.example.com/v1beta")

    with pytest.raises(ProviderRequestError, match="did not contain a candidate"):
        provider._parse_completion({"candidates": []})
    with pytest.raises(ProviderRequestError, match="was malformed"):
        provider._parse_completion({"candidates": [{"content": {"parts": "nope"}}]})

    assert (
        provider._parse_completion(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "answer"},
                                {"text": "thinking", "thought": True},
                                "loose",
                            ]
                        }
                    }
                ]
            }
        )
        == "answer"
    )


def test_a_google_event_without_a_candidate_is_skipped():
    provider = _google("https://g.example.com/v1beta")

    assert provider._stream_text({"candidates": []}) is None
    assert provider._stream_text({"candidates": [{"content": {"parts": "nope"}}]}) is None
    assert provider._stream_text({"candidates": [{"content": {"parts": [{"text": "a"}]}}]}) == "a"


@pytest.mark.parametrize(
    "base_url",
    ["https://g.example.com/v1beta/models/other", "https://g.example.com/v1beta/models"],
)
def test_a_google_stream_url_is_rebuilt_from_a_pasted_base(monkeypatch, base_url):
    frame = b'data: {"candidates": [{"content": {"parts": [{"text": "a"}]}}]}\n\n'
    seen = _serve(monkeypatch, FakeStreamResponse([frame]))

    assert "".join(_google(base_url).stream("hi")) == "a"
    assert seen["url"] == "https://g.example.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
