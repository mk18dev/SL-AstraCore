"""The two advisory reads the dashboard makes around a model call.

Both decide whether a broken provider file or an unreachable storage backend
takes the page down with it. They must not: the repository list still has to
render, and the downstream count is a hint in a review card, not a gate.
"""

from astra.dashboard import services


def test_a_broken_provider_file_reads_as_no_model(monkeypatch):
    """The shell asks for the configured model on every repo list. A provider
    file that cannot be read must read as "no model", not as a 500."""
    from astra.providers import ProviderConfigurationError

    class BrokenStore:
        def load(self):
            raise ProviderConfigurationError("the provider file is not valid json")

    monkeypatch.setattr(services, "provider_store", lambda: BrokenStore())

    assert services.configured_model() is None


def test_an_unreachable_storage_backend_counts_as_zero(monkeypatch):
    """`dependent_count` feeds a review card. If storage is down, the card says
    zero dependents; it must not fail the proposal the user is reading."""

    def boom(_root):
        raise RuntimeError("the storage backend is unreachable")

    monkeypatch.setattr(services, "get_or_create", boom)

    assert services.dependent_count("/repo", "src/app.py") == 0
