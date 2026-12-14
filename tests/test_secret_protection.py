"""The API key at rest must be sealed, and the scheme must be honest.

These tests inject a fake ``keyring`` module and a fake DPAPI switch instead of
depending on the machine's credential store, so the same branches run on Linux
CI and on a developer's Windows box. A real DPAPI round-trip runs only where
the API exists.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from astra import secrets
from astra.providers import ProviderConfigStore, ProviderConfigurationError


class FakeKeyring(types.ModuleType):
    """A minimal stand-in with the two calls the store makes."""

    def __init__(self, store: dict | None = None, *, broken: bool = False):
        super().__init__("keyring")
        self.store = store if store is not None else {}
        self.broken = broken
        self.calls = 0

    def set_password(self, service, username, password):
        self.calls += 1
        if self.broken:
            raise RuntimeError("no backend")
        self.store[(service, username)] = password

    def get_password(self, service, username):
        if self.broken:
            raise RuntimeError("no backend")
        return self.store.get((service, username))

    def delete_password(self, service, username):
        if self.broken:
            raise RuntimeError("no backend")
        self.store.pop((service, username), None)


def _use_keyring(monkeypatch, module):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: module)
    return module


def test_keyring_is_preferred_and_the_file_stores_no_secret(monkeypatch, tmp_path):
    keyring = _use_keyring(monkeypatch, FakeKeyring())
    path = tmp_path / "providers.json"
    store = ProviderConfigStore(path)

    saved = store.save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="m",
        api_key="super-secret",
    )
    assert saved.secret_scheme == "keyring"
    assert keyring.store[(secrets.KEYRING_SERVICE, secrets.KEYRING_ACCOUNT)] == "super-secret"
    raw = path.read_text(encoding="utf-8")
    assert "super-secret" not in raw
    assert json.loads(raw)["api_key"] == {"scheme": "keyring", "value": ""}

    assert store.load().api_key == "super-secret"
    assert store.public_view(store.load())["key_at_rest"] == "keyring"


def test_broken_keyring_falls_back_to_plain_and_says_so(monkeypatch, tmp_path):
    _use_keyring(monkeypatch, FakeKeyring(broken=True))
    monkeypatch.setattr(secrets, "dpapi_available", lambda: False)
    store = ProviderConfigStore(tmp_path / "providers.json")

    saved = store.save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="m",
        api_key="plain-secret",
    )
    assert saved.secret_scheme == "plain"
    view = store.public_view(saved)
    assert view["key_at_rest"] == "plain"
    assert store.load().api_key == "plain-secret"


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")
def test_dpapi_round_trip_binds_the_ciphertext_to_this_user():
    sealed = secrets._dpapi_protect("dpapi-secret")
    assert "dpapi-secret" not in sealed
    assert secrets._dpapi_unprotect(sealed) == "dpapi-secret"


def test_dpapi_ciphertext_is_rejected_off_windows(monkeypatch):
    monkeypatch.setattr(secrets, "dpapi_available", lambda: False)
    with pytest.raises(secrets.SecretError, match="Windows"):
        secrets.unseal("dpapi", "AAAA")


def test_keyring_secret_is_readable_only_with_keyring_installed(monkeypatch):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: None)
    with pytest.raises(secrets.SecretError, match="keyring"):
        secrets.unseal("keyring", "")


def test_a_keyring_backend_failure_is_reported_as_an_unreadable_store(monkeypatch):
    """A backend that errors must not look like a missing password."""
    _use_keyring(monkeypatch, FakeKeyring(broken=True))
    with pytest.raises(secrets.SecretError, match="credential store could not be read"):
        secrets.unseal("keyring", "")


def test_sealing_falls_back_to_plain_when_dpapi_refuses(monkeypatch):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: None)
    monkeypatch.setattr(secrets, "dpapi_available", lambda: True)

    def refuse(_secret):
        raise OSError("simulated DPAPI refusal")

    monkeypatch.setattr(secrets, "_dpapi_protect", refuse)
    assert secrets.seal("plain-secret") == ("plain", "plain-secret")


def test_a_ciphertext_this_account_cannot_decrypt_asks_for_the_key_again(monkeypatch):
    monkeypatch.setattr(secrets, "dpapi_available", lambda: True)

    def fail(_value):
        raise ValueError("simulated decrypt failure")

    monkeypatch.setattr(secrets, "_dpapi_unprotect", fail)
    with pytest.raises(secrets.SecretError, match="enter the key again"):
        secrets.unseal("dpapi", "AAAA")


def test_unknown_scheme_is_reported_not_ignored():
    with pytest.raises(secrets.SecretError, match="unknown"):
        secrets.unseal("rot13", "encoded")


def test_legacy_plain_text_file_is_upgraded_on_first_read(monkeypatch, tmp_path):
    keyring = _use_keyring(monkeypatch, FakeKeyring())
    path = tmp_path / "providers.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "provider": "openai-compatible",
                "base_url": "https://api.example.com/v1",
                "model": "old-model",
                "api_key": "legacy-secret",
            }
        ),
        encoding="utf-8",
    )

    loaded = ProviderConfigStore(path).load()
    assert loaded.api_key == "legacy-secret"
    assert loaded.secret_scheme == "keyring"

    raw = path.read_text(encoding="utf-8")
    assert "legacy-secret" not in raw
    assert json.loads(raw)["version"] == 2
    assert keyring.store[(secrets.KEYRING_SERVICE, secrets.KEYRING_ACCOUNT)] == "legacy-secret"


def test_legacy_file_is_left_alone_when_no_backend_exists(monkeypatch, tmp_path):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: None)
    monkeypatch.setattr(secrets, "dpapi_available", lambda: False)
    path = tmp_path / "providers.json"
    original = json.dumps(
        {
            "version": 1,
            "provider": "openai-compatible",
            "base_url": "https://api.example.com/v1",
            "model": "old-model",
            "api_key": "legacy-secret",
        }
    )
    path.write_text(original, encoding="utf-8")

    assert ProviderConfigStore(path).load().api_key == "legacy-secret"
    assert path.read_text(encoding="utf-8") == original


def test_a_secret_that_cannot_be_read_is_an_error_not_an_empty_key(monkeypatch, tmp_path):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: None)
    path = tmp_path / "providers.json"
    path.write_text(
        json.dumps(
            {
                "version": 2,
                "provider": "openai-compatible",
                "base_url": "https://api.example.com/v1",
                "model": "m",
                "api_key": {"scheme": "keyring", "value": ""},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ProviderConfigurationError, match="credential store"):
        ProviderConfigStore(path).load()


def test_environment_key_reports_the_environment_scheme(monkeypatch, tmp_path):
    monkeypatch.setattr(secrets, "_keyring_module", lambda: None)
    monkeypatch.setattr(secrets, "dpapi_available", lambda: False)
    monkeypatch.setenv("ASTRA_API_KEY", "from-env")
    config = ProviderConfigStore(tmp_path / "missing.json").load()
    assert config.api_key == "from-env"
    assert config.secret_scheme == "environment"


def _unreadable_file(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text(
        json.dumps(
            {
                "version": 2,
                "provider": "openai-compatible",
                "base_url": "https://api.example.com/v1",
                "model": "m",
                "api_key": {"scheme": "keyring", "value": ""},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_an_unreadable_key_can_be_replaced_from_the_settings_panel(monkeypatch, tmp_path):
    """The settings panel must not dead-end on a key it cannot decrypt; the
    whole point of the field is to let the user enter a fresh one."""
    keyring = _use_keyring(monkeypatch, FakeKeyring())
    path = _unreadable_file(tmp_path)
    store = ProviderConfigStore(path)

    # No entry in the (fake) credential store: load() reports that the key
    # cannot be recovered, which is correct and not an empty key.
    with pytest.raises(ProviderConfigurationError, match="no entry"):
        store.load()

    saved = store.save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="m",
        api_key="replacement",
    )
    assert saved.api_key == "replacement"
    assert store.load().api_key == "replacement"
    assert keyring.store[(secrets.KEYRING_SERVICE, secrets.KEYRING_ACCOUNT)] == "replacement"


def test_saving_without_a_new_key_does_not_erase_an_unreadable_one(monkeypatch, tmp_path):
    _use_keyring(monkeypatch, FakeKeyring())
    path = _unreadable_file(tmp_path)
    original = path.read_text(encoding="utf-8")
    store = ProviderConfigStore(path)

    with pytest.raises(ProviderConfigurationError, match="no entry"):
        store.save(
            provider="openai-compatible",
            base_url="https://api.example.com/v1",
            model="m",
            api_key=None,
        )
    assert path.read_text(encoding="utf-8") == original, (
        "a save that could not read the old key overwrote the file anyway"
    )


def test_clearing_the_key_removes_it_from_the_credential_store(monkeypatch, tmp_path):
    """After "Remove saved API key" the old secret must not remain readable in
    the OS store; keeping a reference-free copy contradicts the UI."""
    keyring = _use_keyring(monkeypatch, FakeKeyring())
    path = tmp_path / "providers.json"
    store = ProviderConfigStore(path)
    entry = (secrets.KEYRING_SERVICE, secrets.KEYRING_ACCOUNT)

    store.save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="m",
        api_key="super-secret",
    )
    assert keyring.store[entry] == "super-secret"

    cleared = store.save(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="m",
        api_key=None,
        clear_api_key=True,
    )
    assert cleared.api_key == ""
    assert entry not in keyring.store
    assert store.load().api_key == ""
