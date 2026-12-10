"""Role-based access: reads are public, writes are not, and a read-only token
must not be able to write.

The dashboard used to demand a token for everything, which put a password in
front of a page whose whole job is showing a graph. These tests pin the split:
anonymous visitors are viewers, every write needs a token, and a valid token
still cannot do more than its role allows.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import dashboard_app
from astra.auth import (
    ADMIN,
    OPERATOR,
    VIEWER,
    Identity,
    TokenRegistry,
    needs_token,
    required_role,
)


def test_required_role_maps_paths_to_the_least_privilege():
    assert required_role("GET", "/api/status") == VIEWER
    assert required_role("HEAD", "/api/graph") == VIEWER
    assert required_role("POST", "/api/agent/run") == OPERATOR
    assert required_role("POST", "/api/patch/apply") == OPERATOR
    assert required_role("POST", "/api/repos/add") == ADMIN
    assert required_role("GET", "/api/providers/config") == ADMIN
    assert required_role("POST", "/api/providers/config") == ADMIN
    # An unknown write must not silently fall to the weakest role.
    assert required_role("DELETE", "/api/something-new") == OPERATOR


def test_only_writes_and_configuration_reads_need_a_token():
    assert needs_token("GET", "/api/status") is False
    assert needs_token("HEAD", "/api/graph") is False
    assert needs_token("GET", "/api/stream") is False
    assert needs_token("POST", "/api/repos/add") is True
    assert needs_token("POST", "/api/patch/apply") is True
    assert needs_token("DELETE", "/api/something-new") is True
    # Provider configuration names the model endpoint and key presence, so it
    # is private even as a read.
    assert needs_token("GET", "/api/providers/config") is True


def test_identity_rank_is_inclusive():
    assert Identity(name="a", role=ADMIN).allows(VIEWER)
    assert Identity(name="o", role=OPERATOR).allows(VIEWER)
    assert not Identity(name="v", role=VIEWER).allows(OPERATOR)


def test_registry_ignores_empty_and_unknown_roles():
    registry = TokenRegistry({"": ADMIN, "x": "root", "ok": VIEWER})
    assert registry.identify("") is None
    assert registry.identify("x") is None
    assert registry.identify("ok").role == VIEWER


def test_registry_never_downgrades_a_duplicate_token():
    registry = TokenRegistry({"same": ADMIN})
    registry.add("same", VIEWER)
    assert registry.identify("same").role == ADMIN


def test_registry_returns_no_identity_for_a_wrong_token():
    registry = TokenRegistry({"right": ADMIN})
    assert registry.identify("wrong") is None
    assert registry.identify("") is None


def test_registry_from_environment_reads_the_optional_tokens(monkeypatch):
    monkeypatch.setenv("ASTRA_OPERATOR_TOKEN", "operator-token")
    monkeypatch.setenv("ASTRA_READONLY_TOKEN", "viewer-token")
    registry = TokenRegistry.from_environment("admin-token")
    assert registry.identify("admin-token").role == ADMIN
    assert registry.identify("operator-token").role == OPERATOR
    assert registry.identify("viewer-token").role == VIEWER
    assert set(registry.roles) == {ADMIN, OPERATOR, VIEWER}


@pytest.fixture()
def roles(monkeypatch):
    monkeypatch.setenv("ASTRA_OPERATOR_TOKEN", "operator-token")
    monkeypatch.setenv("ASTRA_READONLY_TOKEN", "viewer-token")
    monkeypatch.setattr(dashboard_app.state, "token", "admin-token")
    return {
        ADMIN: "admin-token",
        OPERATOR: "operator-token",
        VIEWER: "viewer-token",
    }


def _client():
    return TestClient(dashboard_app.app)


def test_anonymous_visitor_can_read_status(roles):
    response = _client().get("/api/status")
    assert response.status_code == 200


def test_anonymous_visitor_cannot_write(roles):
    response = _client().post("/api/repos/add", json={"path": "."})
    assert response.status_code == 401
    # A refused write says why, so the page can ask for the write token.
    assert "operator token" in response.text


def test_anonymous_visitor_cannot_read_provider_config(roles):
    assert _client().get("/api/providers/config").status_code == 401


def test_viewer_can_read_status_but_not_provider_config(roles):
    client = _client()
    headers = {"Authorization": f"Bearer {roles[VIEWER]}"}
    assert client.get("/api/status", headers=headers).status_code == 200
    assert client.get("/api/providers/config", headers=headers).status_code == 403


def test_viewer_cannot_write(roles):
    client = _client()
    headers = {"Authorization": f"Bearer {roles[VIEWER]}"}
    response = client.post("/api/repos/add", headers=headers, json={"path": "."})
    assert response.status_code == 403
    response = client.post("/api/agent/run", headers=headers, json={"query": "x"})
    assert response.status_code == 403


def test_operator_can_act_but_not_administer(roles):
    client = _client()
    headers = {"Authorization": f"Bearer {roles[OPERATOR]}"}
    # A bad payload is rejected by the handler (400), which proves the role
    # check let the request through instead of returning 403.
    response = client.post(
        "/api/executions/replay",
        headers=headers,
        json={"from_sequence": "not-an-int"},
    )
    assert response.status_code == 400
    assert client.post("/api/providers/config", headers=headers, json={}).status_code == 403
    assert client.post("/api/repos/add", headers=headers, json={"path": "Z:/nope"}).status_code == 403


def test_admin_keeps_every_role(roles):
    client = _client()
    headers = {"Authorization": f"Bearer {roles[ADMIN]}"}
    assert client.get("/api/providers/config", headers=headers).status_code == 200
    response = client.post("/api/repos/add", headers=headers, json={"path": "Z:/nope"})
    assert response.status_code == 400
