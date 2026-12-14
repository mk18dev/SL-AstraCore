from __future__ import annotations

import json

import dashboard_app as da
from astra.dashboard.routes import agent as agent_routes
from astra.dashboard.routes import providers as provider_routes
from astra.providers import ProviderConfigStore, ProviderConfigurationError


def _patch_provider(monkeypatch, factory):
    """Swap the provider factory wherever the routes resolve it from.

    The route modules import ``build_provider`` inside the handler (so that a
    test can replace it), but that has moved between module scope and handler
    scope before. Patching the definition and both module attributes keeps this
    test honest under either shape.
    """
    patched = lambda config: factory(config)  # noqa: E731 - the route calls it as a function
    monkeypatch.setattr("astra.providers.build_provider", patched)
    monkeypatch.setattr(provider_routes, "build_provider", patched, raising=False)
    monkeypatch.setattr(agent_routes, "build_provider", patched, raising=False)


def _save_test_provider(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_HOME", str(tmp_path / ".astra"))
    ProviderConfigStore().save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="test-model",
        api_key="secret-test-key",
    )


def test_provider_settings_api_never_returns_key(auth_client, monkeypatch, tmp_path):
    _save_test_provider(monkeypatch, tmp_path)

    response = auth_client.get("/api/providers/config")
    assert response.status_code == 200
    body = response.json()
    assert body["key_present"] is True
    assert body["model"] == "test-model"
    assert "api_key" not in body
    assert "secret-test-key" not in response.text

    updated = auth_client.post(
        "/api/providers/config",
        json={
            "provider": "openai-compatible",
            "base_url": "https://api.example.com/v1",
            "model": "new-model",
            "api_key": "",
        },
    )
    assert updated.status_code == 200, updated.text
    assert ProviderConfigStore().load().api_key == "secret-test-key"


def test_provider_settings_reject_insecure_remote_http(auth_client, monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_HOME", str(tmp_path / ".astra"))
    response = auth_client.post(
        "/api/providers/config",
        json={
            "provider": "openai-compatible",
            "base_url": "http://remote.example/v1",
            "model": "model",
            "api_key": "secret",
        },
    )
    assert response.status_code == 400


def test_provider_test_endpoint_reports_connection_without_secret(auth_client, monkeypatch, tmp_path):
    _save_test_provider(monkeypatch, tmp_path)

    class FakeProvider:
        def __init__(self, config):
            assert config.api_key == "secret-test-key"

        def __call__(self, prompt):
            assert "ASTRA_PROVIDER_OK" in prompt
            return "ASTRA_PROVIDER_OK"

    _patch_provider(monkeypatch, FakeProvider)
    response = auth_client.post("/api/providers/test")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "connected"
    assert "secret-test-key" not in response.text


def test_provider_test_endpoint_rejects_a_reply_without_the_probe_phrase(auth_client, monkeypatch, tmp_path):
    """A provider that answers something else must not be reported as connected."""
    _save_test_provider(monkeypatch, tmp_path)

    class ChattyProvider:
        def __init__(self, config):
            pass

        def __call__(self, prompt):
            return "Sure! Here is a friendly answer instead of the probe phrase."

    _patch_provider(monkeypatch, ChattyProvider)
    response = auth_client.post("/api/providers/test")
    assert response.status_code == 502, response.text
    assert "test phrase was missing" in response.json()["detail"]
    assert "secret-test-key" not in response.text


def test_provider_test_endpoint_maps_a_config_error_to_502(auth_client, monkeypatch, tmp_path):
    """A stored config that build_provider refuses is a 502, not an unhandled 500."""
    _save_test_provider(monkeypatch, tmp_path)

    def refuse(config):
        raise ProviderConfigurationError("provider is not configured")

    _patch_provider(monkeypatch, refuse)
    response = auth_client.post("/api/providers/test")
    assert response.status_code == 502, response.text
    assert "not configured" in response.json()["detail"]
    assert "secret-test-key" not in response.text


def test_agent_run_reviews_provider_output_without_applying(auth_client, monkeypatch, tmp_path):
    _save_test_provider(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "billing.py"
    source.write_text(
        "def charge(amount):\n    return amount - 1\n",
        encoding="utf-8",
    )

    class FakeProvider:
        def __init__(self, config):
            pass

        def __call__(self, prompt):
            assert "def charge" in prompt
            return json.dumps(
                {
                    "edits": [
                        {
                            "path": "billing.py",
                            "old_text": "return amount - 1",
                            "new_text": "return amount",
                            "reason": "remove off-by-one subtraction",
                        }
                    ]
                }
            )

    _patch_provider(monkeypatch, FakeProvider)
    da._orchestrator.register_repo(str(repo))
    response = auth_client.post(
        "/api/agent/run",
        json={
            "path": str(repo),
            "query": "fix the off by one error in charge",
            "max_tokens": 2000,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "reviewed", body
    assert body["edits"][0]["path"] == "billing.py"
    assert source.read_text(encoding="utf-8") == ("def charge(amount):\n    return amount - 1\n")


def test_agent_stream_emits_deltas_then_the_same_review(auth_client, monkeypatch, tmp_path):
    """The streaming route must produce the run route's review, not a variant."""
    _save_test_provider(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "billing.py"
    source.write_text("def charge(amount):\n    return amount - 1\n", encoding="utf-8")

    reply = json.dumps(
        {
            "edits": [
                {
                    "path": "billing.py",
                    "old_text": "return amount - 1",
                    "new_text": "return amount",
                    "reason": "remove off-by-one subtraction",
                }
            ]
        }
    )

    class FakeProvider:
        def __init__(self, config):
            pass

        def stream(self, prompt):
            assert "def charge" in prompt
            # Deliberately split: the client must see the reply arrive in parts.
            for start in range(0, len(reply), 25):
                yield reply[start : start + 25]

    _patch_provider(monkeypatch, FakeProvider)
    da._orchestrator.register_repo(str(repo))

    response = auth_client.post(
        "/api/agent/stream",
        json={
            "path": str(repo),
            "query": "fix the off by one error in charge",
            "max_tokens": 2000,
        },
    )
    assert response.status_code == 200, response.text
    body = response.text
    assert "event: context" in body
    assert "event: delta" in body
    assert "event: review" in body
    review = [
        json.loads(line[len("data:") :].strip())
        for line in body.splitlines()
        if line.startswith("data:") and '"status"' in line
    ][-1]
    assert review["status"] == "reviewed", review
    assert review["edits"][0]["path"] == "billing.py"
    assert source.read_text(encoding="utf-8") == ("def charge(amount):\n    return amount - 1\n")
