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

    def index_repo(self, root):
        self.calls.append(root)
        if self.fail_on is not None and root == self.fail_on:
            raise RuntimeError("disk full")
        for record in self.records:
            if record.root_path == root:
                record.status = SimpleNamespace(value="active")
        return self.records[0]


def _record(root, status):
    return SimpleNamespace(root_path=root, name=root, status=SimpleNamespace(value=status))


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
