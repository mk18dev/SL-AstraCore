"""Protect the stored provider API key at rest.

Three backends, tried in this order:

1. ``keyring`` — the operating system's credential store (Windows Credential
   Manager, macOS Keychain, Secret Service on Linux), when the optional
   ``keyring`` package is installed and a backend answers.
2. Windows DPAPI — ``CryptProtectData`` ties the ciphertext to the current
   Windows account, so copying ``providers.json`` to another machine or user
   yields nothing readable.
3. Plain text with owner-only file permissions, reported as such so the caller
   can warn instead of implying protection that is not there.

``seal`` never raises for a backend that is merely unavailable: refusing to
save settings would be worse than saving them with weaker protection the API
describes honestly. ``unseal`` does raise, because a key that cannot be read
must not look like "no key configured".
"""

from __future__ import annotations

import base64
import contextlib
import ctypes
import sys
from typing import Any

SCHEME_KEYRING = "keyring"
SCHEME_DPAPI = "dpapi"
SCHEME_PLAIN = "plain"

KEYRING_SERVICE = "sl-astracore"
KEYRING_ACCOUNT = "provider-api-key"

#: Reported by ``ProviderConfigStore.public_view`` when the key came from the
#: process environment rather than the settings file.
SCHEME_ENVIRONMENT = "environment"


class SecretError(RuntimeError):
    """A stored secret exists but cannot be read back on this machine."""


def _keyring_module() -> Any | None:
    """The optional ``keyring`` package, or None when it is not installed."""
    try:
        import keyring  # noqa: PLC0415 - optional dependency
    except ImportError:
        return None
    return keyring


def dpapi_available() -> bool:
    """True where the Windows data-protection API can be used."""
    return sys.platform == "win32"


def _dpapi_transform(payload: bytes, *, protect: bool) -> bytes:
    """Run CryptProtectData / CryptUnprotectData over raw bytes."""
    # Imported here so this module still imports on Linux and macOS.
    from ctypes import (  # noqa: PLC0415
        POINTER,
        Structure,
        byref,
        c_char,
        c_uint32,
        cast,
        create_string_buffer,
    )

    # ``ctypes.windll`` is a Windows-only attribute, and mypy checks this file
    # with the platform of the CI runner, so it is resolved at runtime instead
    # of being imported by name.
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        raise OSError("Windows data protection is not available on this platform")

    class DataBlob(Structure):
        _fields_ = [("cbData", c_uint32), ("pbData", POINTER(c_char))]

    buffer = create_string_buffer(payload, len(payload))
    source = DataBlob(len(payload), cast(buffer, POINTER(c_char)))
    result = DataBlob()

    crypt32 = windll.crypt32
    if protect:
        ok = crypt32.CryptProtectData(
            byref(source), None, None, None, None, 0x1, byref(result)
        )
    else:
        ok = crypt32.CryptUnprotectData(
            byref(source), None, None, None, None, 0x1, byref(result)
        )
    if not ok:
        raise OSError("Windows data protection refused the operation")
    try:
        return bytes(result.pbData[: result.cbData])
    finally:
        windll.kernel32.LocalFree(result.pbData)


def _dpapi_protect(secret: str) -> str:
    return base64.b64encode(
        _dpapi_transform(secret.encode("utf-8"), protect=True)
    ).decode("ascii")


def _dpapi_unprotect(value: str) -> str:
    raw = base64.b64decode(value.encode("ascii"), validate=True)
    return _dpapi_transform(raw, protect=False).decode("utf-8")


def _keyring_seal(secret: str) -> str | None:
    """Store in the OS credential store; None when it is not usable."""
    module = _keyring_module()
    if module is None:
        return None
    try:
        module.set_password(KEYRING_SERVICE, KEYRING_ACCOUNT, secret)
        stored = module.get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
    except Exception:  # noqa: BLE001 - any backend failure means "unavailable"
        return None
    # An empty value in the file is the marker: the secret lives in keyring.
    return "" if stored == secret else None


def seal(secret: str) -> tuple[str, str]:
    """Return ``(scheme, value)`` for a secret; value is ``""`` for keyring."""
    if not secret:
        return SCHEME_PLAIN, ""
    if _keyring_seal(secret) is not None:
        return SCHEME_KEYRING, ""
    if dpapi_available():
        try:
            return SCHEME_DPAPI, _dpapi_protect(secret)
        except (OSError, ValueError):
            pass
    return SCHEME_PLAIN, secret


def forget() -> None:
    """Drop the stored keyring entry, if any. Best effort by design.

    Clearing a key in the settings panel should not leave the old secret in the
    OS credential store where nothing references it any more. A backend that
    refuses the delete is not an error: the file no longer points at the entry.
    """
    module = _keyring_module()
    if module is None:
        return
    with contextlib.suppress(Exception):
        module.delete_password(KEYRING_SERVICE, KEYRING_ACCOUNT)


def unseal(scheme: str, value: str) -> str:
    """Recover a secret, or raise ``SecretError`` with a usable reason."""
    if scheme == SCHEME_PLAIN:
        return value
    if scheme == SCHEME_KEYRING:
        module = _keyring_module()
        if module is None:
            raise SecretError(
                "the saved API key lives in the OS credential store, but the "
                "'keyring' package is not installed here"
            )
        try:
            stored = module.get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
        except Exception as exc:  # noqa: BLE001 - backend-specific failures
            raise SecretError(
                f"the OS credential store could not be read: {type(exc).__name__}"
            ) from None
        if not stored:
            raise SecretError(
                "the OS credential store has no entry for this API key; "
                "enter the key again to restore it"
            )
        return str(stored)
    if scheme == SCHEME_DPAPI:
        if not dpapi_available():
            raise SecretError(
                "this API key was encrypted with Windows data protection and "
                "cannot be read on this operating system; enter it again"
            )
        try:
            return _dpapi_unprotect(value)
        except (OSError, ValueError):
            raise SecretError(
                "the encrypted API key could not be decrypted for this user "
                "account; enter the key again"
            ) from None
    raise SecretError(f"unknown key protection scheme {scheme!r}")
