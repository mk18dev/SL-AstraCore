"""Role-based access control for the dashboard.

Reading is public; writing is not. The observatory exists to show the indexed
tree, so a visitor without a token is a viewer: status, graph, explorer,
context and the event stream are served to anyone who can reach the server.
Everything that changes state - registering a repository, applying a patch,
running the agent, editing provider settings - needs a token, which is what
stops a stray page or a stranger on a tunnel from writing.

Tokens are supplied by the environment, so nothing is persisted and the
operator controls the lifetime:

- ``ASTRA_TOKEN`` (or the token generated at startup) - admin.
- ``ASTRA_OPERATOR_TOKEN`` - may run the agent, apply patches and replay the
  journal, but may not change provider settings or add/remove repositories.
- ``ASTRA_READONLY_TOKEN`` - a viewer token, for clients that want to prove
  they are deliberate. It grants exactly what an anonymous read already has.

Roles are checked with ``hmac.compare_digest`` and every candidate is compared
even after a match, so a wrong token does not short-circuit the search.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass

VIEWER = "viewer"
OPERATOR = "operator"
ADMIN = "admin"

#: Higher rank includes the lower one.
RANK = {VIEWER: 1, OPERATOR: 2, ADMIN: 3}

#: Paths whose configuration may not be read by non-admins either: they name
#: the model endpoint and whether a key exists.
_ADMIN_PREFIXES = ("/api/providers",)
_ADMIN_WRITE_PREFIXES = ("/api/repos",)


def needs_token(method: str, path: str) -> bool:
    """Whether this request may not proceed anonymously.

    Reads are public and writes are not; provider configuration is private even
    to read, because it names the model endpoint and whether a key exists.
    """
    if path.startswith(_ADMIN_PREFIXES):
        return True
    return method.upper() not in {"GET", "HEAD", "OPTIONS"}


def required_role(method: str, path: str) -> str:
    """The least role allowed to make this request.

    Reads need only a viewer, which an anonymous caller already is; writes need
    an operator; repository and provider administration needs an admin. A write
    to an unknown path stays at operator rather than silently defaulting to the
    weakest role.
    """
    method = method.upper()
    if path.startswith(_ADMIN_PREFIXES):
        return ADMIN
    if method in {"GET", "HEAD", "OPTIONS"}:
        return VIEWER
    if path.startswith(_ADMIN_WRITE_PREFIXES):
        return ADMIN
    return OPERATOR


@dataclass(frozen=True)
class Identity:
    """Who authenticated; the name is only for logs, never for authorisation."""

    name: str
    role: str

    def allows(self, role: str) -> bool:
        return RANK[self.role] >= RANK[role]


class TokenRegistry:
    """Token-to-role mapping held in memory.

    Empty or duplicate tokens are ignored: an empty token would authenticate
    every request, which is worse than having no optional role at all.
    """

    def __init__(self, tokens: dict[str, str] | None = None):
        self._tokens: dict[str, Identity] = {}
        for secret, role in (tokens or {}).items():
            self.add(secret, role)

    @classmethod
    def from_environment(cls, primary: str) -> TokenRegistry:
        registry = cls()
        registry.add(primary, ADMIN)
        registry.add(os.environ.get("ASTRA_OPERATOR_TOKEN", ""), OPERATOR)
        registry.add(os.environ.get("ASTRA_READONLY_TOKEN", ""), VIEWER)
        return registry

    def identify(self, presented: str) -> Identity | None:
        """Match a presented token without leaking which candidate was close."""
        found: Identity | None = None
        if not presented:
            return None
        for secret, identity in self._tokens.items():
            if hmac.compare_digest(presented, secret):
                found = identity
        return found

    def add(self, secret: str, role: str) -> None:
        """Add a token; a duplicate never lowers the role already granted."""
        if not secret or role not in RANK:
            return
        existing = self._tokens.get(secret)
        if existing is None or RANK[role] > RANK[existing.role]:
            self._tokens[secret] = Identity(name=role, role=role)

    @property
    def roles(self) -> dict[str, str]:
        """A redacted view for startup output: role -> configured? never tokens."""
        return {identity.role: "configured" for identity in self._tokens.values()}
