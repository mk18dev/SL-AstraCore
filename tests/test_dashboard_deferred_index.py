"""The deferred index: registration is cheap, the scan is not.

The hosted entry point registers the deployed tree at import time and leaves the
walk to the first data endpoint. These tests pin the three properties that make
that safe: it indexes only what is registered-but-unindexed, it never repeats
work, and a failing repo cannot take the page down with it.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from astra.dashboard import services
from astra.dashboard.state import state


class _FakeOrchestrator:
    def __init__(self, records, fail_on=None):
        self.records = records
        self.fail_on = fail_on
        self.calls = []

    def list_repos(self):
        return list(self.records)

    def get_repo(self, root):
        for record in self.records:
            if record.root_path == root:
                return record
        return None

    def index_repo(self, root):
        self.calls.append(root)
        if self.fail_on is not None and root == self.fail_on:
            raise RuntimeError("disk full")
        for record in self.records:
            if record.root_path == root:
                record.status = SimpleNamespace(value="active")
        return self.records[0]


def _record(root, status):
    return SimpleNamespace(
        root_path=root,
        name=root,
        status=SimpleNamespace(value=status),
        db_path=f"{root}/graph.db",
        storage_backend="sqlite",
    )


@pytest.fixture()
def orchestrator(monkeypatch):
    def install(records, fail_on=None):
        fake = _FakeOrchestrator(records, fail_on=fail_on)
        monkeypatch.setattr(state, "orchestrator", fake)
        return fake

    return install


def test_indexes_a_registered_repository(orchestrator):
    fake = orchestrator([_record("/repo", "registered")])

    services.ensure_indexed()

    assert fake.calls == ["/repo"]


def test_leaves_an_active_repository_alone(orchestrator):
    fake = orchestrator([_record("/repo", "active")])

    services.ensure_indexed()

    assert fake.calls == []


def test_indexes_each_pending_repository_once(orchestrator):
    fake = orchestrator([_record("/a", "registered"), _record("/b", "registered")])

    services.ensure_indexed()
    services.ensure_indexed()

    assert fake.calls == ["/a", "/b"], "a second call must not re-scan"


def test_a_failing_repository_does_not_raise(orchestrator):
    fake = orchestrator([_record("/bad", "registered")], fail_on="/bad")

    services.ensure_indexed()

    assert fake.calls == ["/bad"]


class _AdoptingOrchestrator(_FakeOrchestrator):
    def __init__(self, records, fail_on=None):
        super().__init__(records, fail_on=fail_on)
        self.adopted = []

    def adopt_snapshot(self, root, **counts):
        self.adopted.append((root, counts))
        for record in self.records:
            if record.root_path == root:
                record.status = SimpleNamespace(value="active")
                record.node_count = counts.get("node_count", 0)


def _install_adopting(monkeypatch, records):
    fake = _AdoptingOrchestrator(records)
    monkeypatch.setattr(state, "orchestrator", fake)
    return fake


def test_the_shipped_snapshot_replaces_the_scan(monkeypatch):
    fake = _install_adopting(monkeypatch, [_record("/repo", "registered")])
    monkeypatch.setattr(
        "astra.runtime.snapshot.restore",
        lambda *a, **k: {"node_count": 41, "edge_count": 7, "file_count": 3},
    )

    services.ensure_indexed()

    assert fake.adopted == [("/repo", {"node_count": 41, "edge_count": 7, "file_count": 3})]
    assert fake.calls == [], "adopting a snapshot must not walk the tree"


def test_the_snapshot_is_used_by_any_data_endpoint_and_not_only_status(monkeypatch, tmp_path):
    """The page loads seven endpoints at once; none of them may start a scan.

    `get_or_create` indexed a registered repo directly, so a cold instance that
    served /api/explorer or /api/graph/sample first scanned the tree and the
    snapshot shipped with the deployment was never adopted (measured in
    production: adoption at 22:22:27, a full scan finished at 22:22:29).
    """
    root = str(tmp_path)
    fake = _install_adopting(monkeypatch, [_record(root, "registered")])
    monkeypatch.setattr(
        "astra.runtime.snapshot.restore",
        lambda *a, **k: {"node_count": 41, "edge_count": 7, "file_count": 3},
    )

    record = services.get_or_create(root)

    assert fake.adopted == [(root, {"node_count": 41, "edge_count": 7, "file_count": 3})]
    assert fake.calls == [], "the first data endpoint must not walk the tree"
    assert record is not None


def test_a_missing_snapshot_falls_back_to_the_scan(monkeypatch):
    fake = _install_adopting(monkeypatch, [_record("/repo", "registered")])
    monkeypatch.setattr("astra.runtime.snapshot.restore", lambda *a, **k: None)

    services.ensure_indexed()

    assert fake.adopted == []
    assert fake.calls == ["/repo"]


def test_a_snapshot_that_raises_falls_back_to_the_scan(monkeypatch):
    fake = _install_adopting(monkeypatch, [_record("/repo", "registered")])

    def boom(*args, **kwargs):
        raise RuntimeError("snapshot unreadable")

    monkeypatch.setattr("astra.runtime.snapshot.restore", boom)

    services.ensure_indexed()

    assert fake.adopted == []
    assert fake.calls == ["/repo"]


def test_the_snapshot_is_looked_for_next_to_the_deployed_page(monkeypatch):
    """`restore` gets the directory that also holds dashboard_real.html."""
    seen = {}

    def record(project_root, root_path, db_path, backend):
        seen.update(project_root=project_root, root_path=root_path, db_path=db_path, backend=backend)
        return

    monkeypatch.setattr("astra.runtime.snapshot.restore", record)
    _install_adopting(monkeypatch, [_record("/repo", "registered")])

    services.ensure_indexed()

    assert str(seen["project_root"]) == str(services.PROJECT_ROOT)
    assert seen["root_path"] == "/repo"
