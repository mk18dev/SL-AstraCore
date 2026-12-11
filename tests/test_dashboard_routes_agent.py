"""Error and framing branches of the agent routes.

`test_provider_dashboard.py` covers the happy path of `/api/agent/run` and
`/api/agent/stream`: a configured provider whose reply anchors cleanly. This
file covers everything around it — the validation that runs before a model is
ever called, the mapping of provider failures to 502/error frames, the
stream's frame contract, and the proposal caps — because those are the paths a
misconfigured deployment actually takes.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

import dashboard_app as da
from astra.providers import ProviderConfigurationError, ProviderRequestError

ANCHORED_REPLY = json.dumps(
    {
        "edits": [
            {
                "path": "billing.py",
                "old_text": "return amount - 1",
                "new_text": "return amount",
                "reason": "off by one",
            }
        ]
    }
)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "billing.py").write_text("def charge(amount):\n    return amount - 1\n", encoding="utf-8")
    da._orchestrator.register_repo(str(root))
    return root


def _sse_frames(body: str) -> list[tuple[str, Any]]:
    """Parse an SSE body into (event, json payload) pairs.

    Each frame is `event: <name>` followed by one `data:` line; sse-starlette
    separates frames with a blank line and uses CRLF, so the parser works off
    lines rather than off a separator.
    """
    frames: list[tuple[str, Any]] = []
    event = ""
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            event = ""
        elif line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            frames.append((event, json.loads(line[len("data:") :].strip())))
    return frames


class _CallableProvider:
    """A provider that answers with a fixed reply, or raises while called."""

    def __init__(self, reply: str = ANCHORED_REPLY, error: Exception | None = None):
        self.reply = reply
        self.error = error

    def __call__(self, _prompt: str) -> str:
        if self.error is not None:
            raise self.error
        return self.reply


class _StreamingProvider:
    """A provider that streams the given chunks and optionally fails mid-reply."""

    def __init__(self, chunks: list[str], error: Exception | None = None):
        self.chunks = chunks
        self.error = error

    def stream(self, _prompt: str):
        yield from self.chunks
        if self.error is not None:
            raise self.error


def _use_provider(monkeypatch, provider) -> None:
    # Patch the factory where it is defined, so the test keeps working whether
    # the route imports it at module scope or inside the handler.
    monkeypatch.setattr("astra.providers.build_provider", lambda _config, _p=provider: _p)


# ── /api/agent/run ─────────────────────────────────────────────────────


def test_run_rejects_a_missing_or_oversized_query(auth_client, repo):
    missing = auth_client.post("/api/agent/run", json={"path": str(repo)})
    assert missing.status_code == 400
    assert "query must contain 1" in missing.json()["detail"]

    oversized = auth_client.post("/api/agent/run", json={"path": str(repo), "query": "q" * 4001})
    assert oversized.status_code == 400
    assert "query must contain 1" in oversized.json()["detail"]


def test_run_rejects_a_non_integer_token_budget(auth_client, repo):
    response = auth_client.post(
        "/api/agent/run",
        json={"path": str(repo), "query": "review charge", "max_tokens": "plenty"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "max_tokens must be an integer"


@pytest.mark.parametrize("budget", [255, 32001])
def test_run_rejects_a_token_budget_outside_the_allowed_range(auth_client, repo, budget):
    response = auth_client.post(
        "/api/agent/run",
        json={"path": str(repo), "query": "review charge", "max_tokens": budget},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "max_tokens must be between 256 and 32000"


def test_run_maps_a_bad_provider_setting_to_502(auth_client, repo, monkeypatch):
    def _explode(_config):
        raise ProviderConfigurationError("provider must be one of: openai-compatible")

    monkeypatch.setattr("astra.providers.build_provider", _explode)

    response = auth_client.post(
        "/api/agent/run",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "provider must be one of: openai-compatible"


def test_run_maps_a_provider_request_failure_to_502(auth_client, repo, monkeypatch):
    _use_provider(monkeypatch, _CallableProvider(error=ProviderRequestError("model endpoint timed out")))

    response = auth_client.post(
        "/api/agent/run",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "model endpoint timed out"


def test_run_refuses_a_path_outside_every_registered_repo(auth_client, tmp_path):
    stray = tmp_path / "stray"
    stray.mkdir()
    response = auth_client.post("/api/agent/run", json={"path": str(stray), "query": "review"})
    assert response.status_code == 403
    assert "outside registered repositories" in response.json()["detail"]


def test_run_answers_200_with_the_operator_token(auth_client, repo, monkeypatch):
    """A reply that is not JSON is still a review: rejected, not an error."""
    _use_provider(monkeypatch, _CallableProvider(reply="I would rather not"))

    response = auth_client.post(
        "/api/agent/run",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["edits"] == []
    assert body["warnings"]
    assert body["context"]["token_budget"] == 2000
    assert body["context"]["nodes"] >= 1


# ── /api/agent/stream ──────────────────────────────────────────────────


def test_stream_rejects_a_missing_or_oversized_query(auth_client, repo):
    missing = auth_client.post("/api/agent/stream", json={"path": str(repo)})
    assert missing.status_code == 400
    assert "query must contain 1" in missing.json()["detail"]

    oversized = auth_client.post("/api/agent/stream", json={"path": str(repo), "query": "q" * 4001})
    assert oversized.status_code == 400
    assert "query must contain 1" in oversized.json()["detail"]


def test_stream_rejects_a_bad_token_budget(auth_client, repo):
    non_integer = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": "plenty"},
    )
    assert non_integer.status_code == 400
    assert non_integer.json()["detail"] == "max_tokens must be an integer"

    out_of_range = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 255},
    )
    assert out_of_range.status_code == 400
    assert out_of_range.json()["detail"] == "max_tokens must be between 256 and 32000"


def test_stream_reports_a_bad_provider_setting_before_it_starts(auth_client, repo, monkeypatch):
    def _explode(_config):
        raise ProviderConfigurationError("no model endpoint configured")

    monkeypatch.setattr("astra.providers.build_provider", _explode)

    response = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "no model endpoint configured"


def test_stream_ends_with_an_error_frame_when_the_provider_fails(auth_client, repo, monkeypatch):
    _use_provider(
        monkeypatch,
        _StreamingProvider(["partial "], error=ProviderRequestError("upstream closed the connection")),
    )

    response = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    frames = _sse_frames(response.text)
    assert [name for name, _payload in frames] == ["context", "delta", "error"]
    assert frames[1][1] == {"text": "partial "}
    assert frames[2][1] == {"detail": "upstream closed the connection"}
    assert "event: review" not in response.text, "a failed stream must not fabricate a review"


def test_stream_still_frames_the_context_when_the_provider_fails(auth_client, repo, monkeypatch):
    """The frame carries the pack size even though no review follows it."""
    _use_provider(monkeypatch, _StreamingProvider([], error=ProviderRequestError("down")))

    response = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 1500},
    )
    frames = dict(_sse_frames(response.text))
    assert set(frames) == {"context", "error"}
    context = frames["context"]
    assert set(context) == {"nodes", "tokens", "token_budget", "model"}
    assert context["token_budget"] == 1500
    assert context["nodes"] >= 1
    assert isinstance(context["tokens"], int)


def test_stream_reports_an_unparseable_reply_as_a_rejected_review(auth_client, repo, monkeypatch):
    _use_provider(monkeypatch, _StreamingProvider(["sorry, ", "no json here"]))

    response = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 200

    frames = _sse_frames(response.text)
    assert [name for name, _payload in frames][-1] == "review"
    review = frames[-1][1]
    assert review["status"] == "rejected"
    assert review["risk"] == "unknown"
    assert review["confidence"] == 0.0
    assert review["downstream"] == 0
    assert review["edits"] == []
    assert review["warnings"]
    assert review["context"]["token_budget"] == 2000

    deltas = [payload["text"] for name, payload in frames if name == "delta"]
    assert "".join(deltas) == "sorry, no json here"


def test_stream_answers_200_with_the_operator_token(auth_client, repo, monkeypatch):
    _use_provider(monkeypatch, _StreamingProvider([ANCHORED_REPLY]))

    response = auth_client.post(
        "/api/agent/stream",
        json={"path": str(repo), "query": "review charge", "max_tokens": 2000},
    )
    assert response.status_code == 200
    frames = _sse_frames(response.text)
    assert [name for name, _payload in frames] == ["context", "delta", "review"]
    assert frames[-1][1]["status"] == "reviewed"
    assert frames[-1][1]["edits"][0]["path"] == "billing.py"


# ── /api/agent/propose ─────────────────────────────────────────────────


def test_propose_requires_a_string_reply(auth_client, repo):
    response = auth_client.post("/api/agent/propose", json={"path": str(repo), "reply": 42})
    assert response.status_code == 400
    assert response.json()["detail"] == "reply must be a string"


def test_propose_refuses_a_reply_over_the_character_cap(auth_client, repo):
    limit = 1_000_000
    response = auth_client.post("/api/agent/propose", json={"path": str(repo), "reply": "x" * (limit + 1)})
    assert response.status_code == 413
    detail = response.json()["detail"]
    assert f"the limit is {limit}" in detail
    assert f"reply is {limit + 1} characters" in detail


def test_propose_refuses_a_path_outside_every_registered_repo(auth_client, tmp_path):
    stray = tmp_path / "stray"
    stray.mkdir()
    response = auth_client.post("/api/agent/propose", json={"path": str(stray), "reply": "{}"})
    assert response.status_code == 403
    assert "outside registered repositories" in response.json()["detail"]


def test_propose_reports_a_reply_that_is_not_json_as_rejected(auth_client, repo):
    response = auth_client.post("/api/agent/propose", json={"path": str(repo), "reply": "sure, here you go"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["edits"] == []
    assert body["warnings"] == ["the reply contained no JSON object"]


def test_propose_answers_200_with_the_operator_token(auth_client, repo):
    response = auth_client.post("/api/agent/propose", json={"path": str(repo), "reply": ANCHORED_REPLY})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "reviewed"
    assert body["edits"][0]["path"] == "billing.py"
    assert body["edits"][0]["reason"] == "off by one"


# ── Auth matrix ────────────────────────────────────────────────────────


AGENT_WRITES = [
    ("/api/agent/run", {"query": "review charge"}),
    ("/api/agent/stream", {"query": "review charge"}),
    ("/api/agent/propose", {"reply": "{}"}),
]


@pytest.mark.parametrize(("path", "payload"), AGENT_WRITES)
def test_agent_writes_refuse_anonymous_callers(path, payload):
    plain = TestClient(da.app, raise_server_exceptions=False)
    response = plain.post(path, json=payload)
    assert response.status_code == 401
    assert "needs an operator token" in response.json()["detail"]


@pytest.mark.parametrize(("path", "payload"), AGENT_WRITES)
def test_agent_writes_refuse_a_wrong_token(auth_client, path, payload):
    response = auth_client.post(path, json=payload, headers={"Authorization": "Bearer not-the-token"})
    assert response.status_code == 401
    assert "needs an operator token" in response.json()["detail"]
