"""Shared test configuration.

Two jobs, both about isolation and realism:

* ``ASTRA_HOME`` points at a throwaway directory so no test touches the real
  ``~/.astra`` state (journal, repo registry, backups).
* The dashboard mints an access token and refuses requests without it. Tests
  pin a known token and send it, so they exercise the real guard rather than
  switching it off.
"""

from __future__ import annotations

import os
import tempfile

if not os.environ.get("ASTRA_HOME"):
    os.environ["ASTRA_HOME"] = tempfile.mkdtemp(prefix="astra-tests-")
os.environ.setdefault("ASTRA_TOKEN", "test-token")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_astra_home(tmp_path, monkeypatch):
    """A fresh runtime home per test, so a durable registry starts empty."""
    home = tmp_path / "astra-home"
    home.mkdir()
    monkeypatch.setenv("ASTRA_HOME", str(home))
    yield home


@pytest.fixture
def auth_client():
    """A TestClient that authenticates every request."""
    from fastapi.testclient import TestClient

    import dashboard_app as da

    da._ACCESS_TOKEN = os.environ["ASTRA_TOKEN"]

    class _AuthedClient(TestClient):
        def request(self, method, url, **kwargs):
            headers = dict(kwargs.pop("headers", {}) or {})
            headers.setdefault("Authorization", f"Bearer {da._ACCESS_TOKEN}")
            return super().request(method, url, headers=headers, **kwargs)

    return _AuthedClient(da.app, raise_server_exceptions=False)
