r"""Cross-origin requests must not be able to drive the dashboard.

Every state-changing route is a GET with a `path` parameter, which auto-registered
and indexed an arbitrary directory. Any page the user happened to have open could
then pull e.g. C:\ into the graph (`<img src="http://localhost:8780/api/context?path=C:/">`)
and, because /api/patch/apply is confined to *registered* roots, write into it.
Registration is now explicit and foreign Origins are refused.
"""

import pytest
from fastapi.testclient import TestClient

import dashboard_app as da


@pytest.fixture
def client(auth_client):
    return auth_client


def test_foreign_origin_is_refused(client, tmp_path):
    for endpoint in ("/api/status", "/api/repos", "/api/explorer", "/api/context"):
        response = client.get(endpoint, params={"path": str(tmp_path)}, headers={"origin": "http://evil.example"})
        assert response.status_code == 403, f"{endpoint} accepted a cross-origin request"
        assert "cross-origin" in response.text


def test_local_origin_is_allowed(client):
    assert client.get("/api/status", headers={"origin": "http://localhost:8780"}).status_code == 200
    assert client.get("/api/status", headers={"origin": "http://127.0.0.1:8780"}).status_code == 200


def test_no_origin_header_is_allowed(client):
    """A direct navigation (curl, address bar) sends no Origin; that is legitimate."""
    assert client.get("/api/status").status_code == 200


def test_same_host_origin_is_allowed_behind_a_proxy(client):
    """A tunnel or a real hostname serves the SPA from its own origin, so the
    browser sends that Origin on every POST. The request's Host defines it."""
    for method_path in ("/api/status", "/api/repos"):
        response = client.get(
            method_path,
            headers={"origin": "https://astra.example.ts.net", "host": "astra.example.ts.net"},
        )
        assert response.status_code == 200, response.text
    lookalike = client.get(
        "/api/status",
        headers={"origin": "https://astra.example.ts.net.evil", "host": "astra.example.ts.net"},
    )
    assert lookalike.status_code == 403


def test_get_endpoints_do_not_register_unknown_paths(client, tmp_path):
    probe = tmp_path / "secret.txt"
    probe.write_text("sensitive", encoding="utf-8")
    before = len(da._orchestrator.list_repos())

    for endpoint in ("/api/context", "/api/execution", "/api/graph/sample", "/api/graph/node"):
        response = client.get(endpoint, params={"path": str(tmp_path), "query": "x", "node_id": "x"})
        assert response.status_code == 404, f"{endpoint} registered an unregistered repo"

    assert len(da._orchestrator.list_repos()) == before, "a GET created a repo registration"


def test_explicit_registration_still_works(client, tmp_path):
    (tmp_path / "main.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    added = client.post("/api/repos/add", json={"path": str(tmp_path)})
    assert added.status_code == 200, added.text
    body = added.json()
    assert body["status"] == "active"
    assert body["files"] == 1

    # and it is now readable through the GET endpoints
    assert client.get("/api/context", params={"path": str(tmp_path), "query": "main"}).status_code == 200


# The dashboard is public to read and private to write. A stranger on a
# tunnel may see the graph; registering a repository, applying a patch,
# running the agent or editing provider settings needs the token. These
# tests pin both halves of that split.


def test_every_write_route_requires_a_token():
    from fastapi.routing import APIRoute

    unguarded = []
    plain = TestClient(da.app, raise_server_exceptions=False)
    for route in da.app.routes:
        if not isinstance(route, APIRoute):
            continue
        writes = sorted(set(getattr(route, "methods", set())) - {"GET", "HEAD", "OPTIONS"})
        for method in writes:
            response = plain.request(method, route.path)
            if response.status_code != 401:
                unguarded.append(f"{method} {route.path}")
    assert not unguarded, f"write routes reachable without a token: {unguarded}"


def test_read_routes_are_public_except_provider_config():
    """The observatory opens; the model endpoint and key presence do not."""
    plain = TestClient(da.app, raise_server_exceptions=False)
    for path in (
        "/api/status",
        "/api/health",
        "/api/repos",
        "/api/metrics/snapshot",
        "/api/logs",
        "/api/timeline",
    ):
        assert plain.get(path).status_code == 200, path
    assert plain.get("/api/providers/config").status_code == 401


def test_a_wrong_token_is_anonymous_not_privileged():
    plain = TestClient(da.app, raise_server_exceptions=False)
    headers = {"Authorization": "Bearer nope"}
    assert plain.get("/api/status", headers=headers).status_code == 200
    assert plain.post("/api/repos/add", headers=headers, json={"path": "."}).status_code == 401


def test_valid_token_is_accepted(auth_client):
    assert auth_client.get("/api/status").status_code == 200


def test_shell_is_public_without_disclosing_the_token():
    """The SPA shell is public; the token is only for writes and never in the page."""
    plain = TestClient(da.app, raise_server_exceptions=False)
    response = plain.get("/")
    assert response.status_code == 200
    assert da._ACCESS_TOKEN not in response.text


def test_query_parameter_cannot_authenticate_a_write():
    plain = TestClient(da.app, raise_server_exceptions=False)
    response = plain.post("/api/repos/add", params={"token": da.state.token}, json={"path": "."})
    assert response.status_code == 401


def test_disable_auth_environment_flag_is_ignored(monkeypatch):
    monkeypatch.setenv("ASTRA_DISABLE_AUTH", "1")
    _token, required = da._resolve_token()
    assert required is True


def test_assets_stay_public():
    plain = TestClient(da.app, raise_server_exceptions=False)
    assert plain.get("/manifest.webmanifest").status_code == 200
    assert plain.get("/favicon.ico").status_code == 200


def test_server_binds_to_loopback_by_default(monkeypatch):
    monkeypatch.delenv("ASTRA_HOST", raising=False)
    assert da._server_host() == "127.0.0.1"


def test_server_network_binding_requires_explicit_configuration(monkeypatch):
    monkeypatch.setenv("ASTRA_HOST", "0.0.0.0")
    assert da._server_host() == "0.0.0.0"


def test_cli_server_uses_dashboard_host_policy(monkeypatch):
    from astra.cli import _server_host as cli_server_host

    monkeypatch.delenv("ASTRA_HOST", raising=False)
    assert cli_server_host() == "127.0.0.1"
    monkeypatch.setenv("ASTRA_HOST", "0.0.0.0")
    assert cli_server_host() == "0.0.0.0"
