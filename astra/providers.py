"""Secure local configuration and OpenAI-compatible chat provider.

The provider is optional: indexing and context retrieval never depend on it.
The API key is never returned by the settings API. At rest it is sealed with
the best backend this machine offers (OS credential store, then Windows DPAPI,
then owner-only file permissions) and the scheme actually used is reported, so
"encrypted" is never implied when it is not true.

Both a blocking completion and an incremental stream are supported; the
dashboard uses the stream so a reader sees tokens as they arrive.
"""
from __future__ import annotations

import json
import contextlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from astra.secrets import (
    SCHEME_ENVIRONMENT,
    SCHEME_PLAIN,
    SecretError,
    forget,
    seal,
    unseal,
)


class _RefuseRedirects(HTTPRedirectHandler):
    """Never forward a bearer token to whatever host a 3xx names."""

    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


class ProviderConfigurationError(ValueError):
    """Invalid provider configuration."""


class ProviderRequestError(RuntimeError):
    """A provider request failed without exposing credentials."""


def urlopen(request: Request, timeout: float):
    """Open a request through an opener that refuses redirects.

    The provider sends the API key in an ``Authorization`` header, and
    urllib's default handler follows a 30x to another host and replays that
    header — handing the key to whoever answered. Redirects are therefore
    refused rather than followed.

    A module-level function (rather than a ClosureCaller or an inline opener)
    so a test can substitute it and observe exactly what was sent.
    """
    opener = build_opener(_RefuseRedirects())
    return opener.open(request, timeout=timeout)


@dataclass(frozen=True)
class ProviderConfig:
    provider: str = "openai-compatible"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    api_key: str = ""
    #: How the stored key is protected: keyring, dpapi, plain, or environment.
    secret_scheme: str = SCHEME_PLAIN

    @property
    def configured(self) -> bool:
        return bool(self.model.strip() and self.base_url.strip())


def _normalize_api_key(value: str) -> str:
    if not isinstance(value, str):
        raise ProviderConfigurationError("API key must be a string")
    normalized = value.strip()
    if len(normalized) > 4096:
        raise ProviderConfigurationError("API key is too long")
    if any(ord(char) < 32 or ord(char) == 127 for char in normalized):
        raise ProviderConfigurationError("API key cannot contain control characters")
    return normalized


def validate_base_url(value: str) -> str:
    if not isinstance(value, str):
        raise ProviderConfigurationError("base_url must be a string")
    value = value.strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ProviderConfigurationError("base_url must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ProviderConfigurationError("base_url cannot contain credentials, query, or fragment")
    if parsed.scheme == "http" and parsed.hostname not in {
        "localhost", "127.0.0.1", "::1"
    }:
        raise ProviderConfigurationError("plain HTTP is allowed only for localhost providers")
    for suffix in (":generateContent", ":streamGenerateContent"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    for suffix in ("/chat/completions", "/messages"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    return value


#: Protocols this module speaks natively. Each has its own endpoint, auth
#: header and response shape; none of them is "OpenAI with a different name".
SUPPORTED_PROVIDERS = ("openai-compatible", "anthropic", "google")

#: Defaults the settings panel offers when a protocol is selected.
PROVIDER_DEFAULTS = {
    "openai-compatible": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "anthropic": {
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-20250514",
    },
    "google": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-2.5-flash",
    },
}


class ProviderConfigStore:
    """Atomic, versioned configuration stored under ASTRA_HOME.

    Version 2 stores ``"api_key": {"scheme": ..., "value": ...}``; version 1
    stored a bare string. A version 1 file is upgraded in place the first time
    it is read, so upgrading the package actually protects an existing key
    instead of leaving it in plain text until the next save.
    """

    VERSION = 2

    def __init__(self, path: str | os.PathLike[str] | None = None):
        home = Path(os.environ.get("ASTRA_HOME", Path.home() / ".astra"))
        self.path = Path(path) if path else home / "providers.json"

    def load(self) -> ProviderConfig:
        legacy = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ProviderConfigurationError("provider config must be a JSON object")
            version = raw.get("version")
            if version not in (1, self.VERSION):
                raise ProviderConfigurationError("unsupported provider config version")
            legacy = version == 1
            api_key, scheme = _read_secret(raw.get("api_key"))
            config = ProviderConfig(
                provider=str(raw.get("provider", "openai-compatible")),
                base_url=validate_base_url(
                    str(raw.get("base_url", "https://api.openai.com/v1"))
                ),
                model=str(raw.get("model", "gpt-4o-mini")).strip(),
                api_key=api_key,
                secret_scheme=scheme,
            )
        except FileNotFoundError:
            config = ProviderConfig()
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            raise ProviderConfigurationError(
                f"could not read provider settings: {exc}"
            ) from exc
        except SecretError as exc:
            raise ProviderConfigurationError(str(exc)) from None

        if legacy and config.api_key:
            config = self._reprotect(config)

        return self._with_environment(config)

    def _with_environment(self, config: ProviderConfig) -> ProviderConfig:
        """Explicit environment variables override the local settings file."""
        scheme = config.secret_scheme
        api_key = config.api_key
        if "ASTRA_API_KEY" in os.environ:
            api_key = _normalize_api_key(os.environ["ASTRA_API_KEY"])
            scheme = SCHEME_ENVIRONMENT if api_key else SCHEME_PLAIN
        return ProviderConfig(
            provider=os.environ.get("ASTRA_PROVIDER", config.provider),
            base_url=validate_base_url(
                os.environ.get("ASTRA_BASE_URL", config.base_url)
            ),
            model=os.environ.get("ASTRA_MODEL", config.model).strip(),
            api_key=api_key,
            secret_scheme=scheme,
        )

    def _reprotect(self, config: ProviderConfig) -> ProviderConfig:
        """Rewrite a legacy plain-text key with the best protection available."""
        scheme, value = seal(config.api_key)
        if scheme == SCHEME_PLAIN:
            return config  # nothing better on this machine; leave the file alone
        self._write(config.provider, config.base_url, config.model, scheme, value)
        return ProviderConfig(
            config.provider,
            config.base_url,
            config.model,
            config.api_key,
            scheme,
        )

    def save(
        self,
        *,
        provider: str,
        base_url: str,
        model: str,
        api_key: str | None,
        clear_api_key: bool = False,
    ) -> ProviderConfig:
        if not isinstance(provider, str) or provider not in SUPPORTED_PROVIDERS:
            raise ProviderConfigurationError(
                "provider must be one of: " + ", ".join(SUPPORTED_PROVIDERS)
            )
        if not isinstance(model, str):
            raise ProviderConfigurationError("model must be a string")
        normalized_url = validate_base_url(base_url)
        model = model.strip()
        if not model or len(model) > 200:
            raise ProviderConfigurationError("model must contain 1–200 characters")
        if len(normalized_url) > 500:
            raise ProviderConfigurationError("base_url is too long")
        try:
            current = self.load()
        except ProviderConfigurationError:
            # The stored key can be unreadable on this machine (for example a
            # keyring entry that belongs to another user). A caller that is
            # supplying a replacement can recover; one that asked to keep the
            # existing key must be told instead of having it silently erased.
            if not clear_api_key and (api_key is None or api_key == ""):
                raise
            current = ProviderConfig()
        if api_key is not None and not isinstance(api_key, str):
            raise ProviderConfigurationError("API key must be a string")
        secret = "" if clear_api_key else (
            current.api_key if api_key is None or api_key == "" else _normalize_api_key(api_key)
        )

        if not secret:
            # "Remove saved API key" must remove the copy in the OS credential
            # store too, not just the reference to it in providers.json.
            forget()
        scheme, value = seal(secret)
        self._write(provider, normalized_url, model, scheme, value)
        return ProviderConfig(provider, normalized_url, model, secret, scheme)

    def _write(
        self,
        provider: str,
        base_url: str,
        model: str,
        scheme: str,
        value: str,
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=".providers-", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with contextlib.suppress(OSError):
                os.chmod(temporary, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(
                    {
                        "version": self.VERSION,
                        "provider": provider,
                        "base_url": base_url,
                        "model": model,
                        "api_key": {"scheme": scheme, "value": value},
                    },
                    stream,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            with contextlib.suppress(OSError):
                os.chmod(self.path, 0o600)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise

    @staticmethod
    def public_view(config: ProviderConfig) -> dict:
        return {
            "provider": config.provider,
            "base_url": config.base_url,
            "model": config.model,
            "configured": config.configured,
            "key_present": bool(config.api_key),
            # "plain" means the key relies on file permissions alone. The UI
            # says so instead of pretending otherwise.
            "key_at_rest": config.secret_scheme,
        }


def _read_secret(raw: object) -> tuple[str, str]:
    """Return ``(api_key, scheme)`` from the stored representation."""
    if raw is None:
        return "", SCHEME_PLAIN
    if isinstance(raw, str):  # a file written before the key was sealed
        return _normalize_api_key(raw), SCHEME_PLAIN
    if not isinstance(raw, dict):
        raise ProviderConfigurationError("api_key must be a string or an object")
    scheme = str(raw.get("scheme", SCHEME_PLAIN))
    value = raw.get("value", "")
    if not isinstance(value, str):
        raise ProviderConfigurationError("api_key value must be a string")
    return _normalize_api_key(unseal(scheme, value)), scheme



_SYSTEM_PROMPT = (
    "You are a careful repository engineering assistant. "
    "Return only the requested JSON edit object. Never claim "
    "to have applied changes."
)


def _iter_sse(response: Iterable, ceiling: int) -> Iterator[dict]:
    """Yield JSON objects from an SSE body, with a total-size ceiling.

    Lines that are not ``data:`` are ignored, which is what makes this work for
    OpenAI, Anthropic and Gemini alike: they differ in the payload, not in the
    framing. A provider error mid-stream is reported as a request error so no
    partial reply is mistaken for a complete one.
    """
    consumed = 0
    for raw_line in response:
        line = (
            raw_line.decode("utf-8", "replace")
            if isinstance(raw_line, bytes)
            else str(raw_line)
        )
        consumed += len(line)
        if consumed > ceiling:
            raise ProviderRequestError("provider stream exceeded 4 MiB")
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            break
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            raise ProviderRequestError("provider stream carried invalid JSON") from None
        if isinstance(event, dict) and "error" in event:
            raise ProviderRequestError("provider reported an error mid-stream")
        if isinstance(event, dict):
            yield event



class BaseProvider:
    """Shared transport for the chat protocols.

    Every subclass differs in three places only: the endpoint, the auth header
    (with the payload it authorises) and how a reply is shaped. Everything that
    is a security decision -- refusing redirects, bounding a response, never
    forwarding a provider error body, rejecting an empty completion -- lives
    here so a new protocol cannot forget one of them.
    """

    #: A completion is bounded because a hostile or broken endpoint must not be
    #: able to exhaust memory; a stream allows more because deltas are small and
    #: chunked, but it still has a ceiling.
    MAX_RESPONSE_BYTES = 1_048_576
    MAX_STREAM_BYTES = 4 * 1_048_576

    #: Anthropic and Gemini reject an anonymous request; OpenAI-compatible
    #: endpoints (a local llama.cpp, for instance) often accept one.
    requires_key = False

    protocol = "openai-compatible"

    def __init__(self, config: ProviderConfig, timeout: float = 90.0):
        self.config = config
        self.timeout = timeout

    # -- protocol hooks ---------------------------------------------------
    @property
    def endpoint(self) -> str:
        raise NotImplementedError

    def _auth_headers(self) -> dict[str, str]:
        if self.config.api_key:
            return {"Authorization": f"Bearer {self.config.api_key}"}
        return {}

    def _payload(self, prompt: str, *, stream: bool) -> dict:
        raise NotImplementedError

    def _parse_completion(self, body: dict) -> str:
        raise NotImplementedError

    def _stream_text(self, event: dict) -> str | None:
        raise NotImplementedError

    # -- transport --------------------------------------------------------
    def _require_configured(self) -> None:
        if not self.config.configured:
            raise ProviderConfigurationError("provider is not configured")
        if self.requires_key and not self.config.api_key:
            raise ProviderConfigurationError(
                f"{self.protocol} requires an API key"
            )

    def _request(self, prompt: str, *, stream: bool) -> Request:
        payload = self._payload(prompt, stream=stream)
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }
        headers.update(self._auth_headers())
        return Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

    def _open(self, request: Request):
        """Open the request, mapping transport failures to safe messages."""
        try:
            return urlopen(request, timeout=self.timeout)
        except HTTPError as exc:
            # Do not forward provider response bodies: they can contain prompt
            # fragments or request metadata. Credentials are never logged.
            if 300 <= exc.code < 400:
                raise ProviderRequestError(
                    "provider attempted a redirect; refusing to forward the request"
                ) from None
            raise ProviderRequestError(f"provider returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderRequestError(
                f"provider connection failed: {type(exc).__name__}"
            ) from None

    def __call__(self, prompt: str) -> str:
        self._require_configured()
        request = self._request(prompt, stream=False)
        try:
            with self._open(request) as response:
                raw = response.read(self.MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderRequestError(
                f"provider connection failed: {type(exc).__name__}"
            ) from None
        if len(raw) > self.MAX_RESPONSE_BYTES:
            raise ProviderRequestError("provider response exceeded 1 MiB")
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ProviderRequestError("provider returned invalid JSON") from None
        if not isinstance(body, dict):
            raise ProviderRequestError("provider response was not a JSON object")
        content = self._parse_completion(body)
        if not isinstance(content, str) or not content.strip():
            raise ProviderRequestError("provider returned an empty completion")
        return content

    def stream(self, prompt: str) -> Iterator[str]:
        """Yield content deltas from a server-sent-events completion."""
        self._require_configured()
        request = self._request(prompt, stream=True)
        response = self._open(request)
        with response:
            yield from self._read_events(response)

    def _read_events(self, response: Iterable) -> Iterator[str]:
        produced = False
        for event in _iter_sse(response, self.MAX_STREAM_BYTES):
            delta = self._stream_text(event)
            if delta:
                produced = True
                yield delta
        if not produced:
            raise ProviderRequestError("provider returned an empty completion")


class OpenAICompatibleProvider(BaseProvider):
    """Chat-completions protocol used by OpenAI and compatible servers."""

    protocol = "openai-compatible"

    @property
    def endpoint(self) -> str:
        return self.config.base_url.rstrip("/") + "/chat/completions"

    def _payload(self, prompt: str, *, stream: bool) -> dict:
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
        }
        if stream:
            payload["stream"] = True
        return payload

    def _parse_completion(self, body: dict) -> str:
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ProviderRequestError(
                "provider response did not contain a chat completion"
            ) from None
        return content if isinstance(content, str) else ""

    def _stream_text(self, event: dict) -> str | None:
        try:
            delta = event["choices"][0]["delta"].get("content")
        except (KeyError, IndexError, AttributeError, TypeError):
            return None
        return delta if isinstance(delta, str) else None


class AnthropicProvider(BaseProvider):
    """Native Anthropic Messages API.

    Unlike an OpenAI-compatible shim, this sends ``x-api-key`` and the required
    ``anthropic-version`` header, puts the system prompt in its own top-level
    field, and requires ``max_tokens``. A reply is a list of content blocks.
    """

    protocol = "anthropic"
    requires_key = True
    API_VERSION = "2023-06-01"
    MAX_TOKENS = 4096

    @property
    def endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        return base if base.endswith("/messages") else base + "/messages"

    def _auth_headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.config.api_key,
            "anthropic-version": self.API_VERSION,
        }

    def _payload(self, prompt: str, *, stream: bool) -> dict:
        payload = {
            "model": self.config.model,
            "max_tokens": self.MAX_TOKENS,
            "system": _SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }
        if stream:
            payload["stream"] = True
        return payload

    def _parse_completion(self, body: dict) -> str:
        if body.get("type") == "error":
            raise ProviderRequestError("provider reported an error")
        blocks = body.get("content")
        if not isinstance(blocks, list):
            raise ProviderRequestError(
                "provider response did not contain a message"
            )
        return "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )

    def _stream_text(self, event: dict) -> str | None:
        if event.get("type") != "content_block_delta":
            return None
        delta = event.get("delta")
        if not isinstance(delta, dict) or delta.get("type") != "text_delta":
            return None
        text = delta.get("text")
        return text if isinstance(text, str) else None


class GoogleProvider(BaseProvider):
    """Native Gemini ``generateContent`` API.

    The model is part of the URL, the key travels in ``x-goog-api-key`` (so it
    never lands in a query string or access log), and a reply is a list of
    content parts. Thinking parts are skipped so only the answer is forwarded.
    """

    protocol = "google"
    requires_key = True

    @property
    def endpoint(self) -> str:
        base = self.config.base_url.rstrip("/")
        marker = "/models/"
        if marker in base:
            base = base[: base.index(marker)]
        if base.endswith("/models"):
            base = base[: -len("/models")]
        model = self.config.model.strip().split("/")[-1]
        return f"{base}/models/{model}"

    def _auth_headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.config.api_key}

    def _payload(self, prompt: str, *, stream: bool) -> dict:
        del stream  # Gemini selects streaming by URL, not by a body flag.
        payload = {
            "systemInstruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1},
        }
        return payload

    def _parse_completion(self, body: dict) -> str:
        try:
            parts = body["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError):
            raise ProviderRequestError(
                "provider response did not contain a candidate"
            ) from None
        if not isinstance(parts, list):
            raise ProviderRequestError("provider response was malformed")
        return "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and not part.get("thought")
        )

    def _stream_text(self, event: dict) -> str | None:
        try:
            parts = event["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError):
            return None
        if not isinstance(parts, list):
            return None
        return "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict)
            and not part.get("thought")
            and isinstance(part.get("text"), str)
        )

    def stream(self, prompt: str) -> Iterator[str]:
        """Gemini streams from ``:streamGenerateContent`` with SSE framing."""
        self._require_configured()
        base = self.config.base_url.rstrip("/")
        marker = "/models/"
        if marker in base:
            base = base[: base.index(marker)]
        if base.endswith("/models"):
            base = base[: -len("/models")]
        model = self.config.model.strip().split("/")[-1]
        url = f"{base}/models/{model}:streamGenerateContent?alt=sse"
        payload = self._payload(prompt, stream=True)
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        headers.update(self._auth_headers())
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        response = self._open(request)
        with response:
            yield from self._read_events(response)


_PROVIDER_CLASSES = {
    "openai-compatible": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "google": GoogleProvider,
}


def build_provider(config: ProviderConfig, timeout: float = 90.0) -> BaseProvider:
    """Return the client for the configured protocol.

    ``None`` is not returned and an unknown name is an error rather than a
    silent fall-back to OpenAI: a settings typo must not send an Anthropic key
    to an OpenAI endpoint.
    """
    cls = _PROVIDER_CLASSES.get(config.provider)
    if cls is None:
        raise ProviderConfigurationError(
            "provider must be one of: " + ", ".join(SUPPORTED_PROVIDERS)
        )
    return cls(config, timeout)
