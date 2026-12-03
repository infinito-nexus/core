from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import oidc

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

EMAIL_CLAIM = "email"
EMAIL_VERIFIED_CLAIM = "email_verified"
SUBJECT_CLAIM = "sub"
SUBJECT_PREFIX = "sub:"
LEGACY_OWNER = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)


@dataclass(frozen=True)
class Caller:
    username: str
    subject: str
    client: str
    agent: bool
    claims: Mapping[str, Any] = field(repr=False)

    @property
    def is_agent(self) -> bool:
        return self.agent

    def holds(self, group_path: str, groups_claim: str) -> bool:
        """
        Args:
            group_path: a full RBAC group path such as ``/roles/<app>/<role>``.
            groups_claim: the claim carrying the caller's group paths.

        Returns:
            Whether the verified token lists that group.
        """
        return oidc.holds_group(self.claims, group_path, groups_claim)


def caller(headers: Mapping[str, str], verifier: oidc.Verifier) -> Caller:
    """
    Args:
        headers: the request headers.
        verifier: checks the bearer against the realm and the broker audience.

    Returns:
        The caller the verified token names. Every header other than
        ``Authorization`` is ignored, so no header can name another user.
    """
    claims = verifier.verify(oidc.bearer(headers.get("Authorization") or ""))
    username = claims.get(oidc.USERNAME_CLAIM)
    if not isinstance(username, str) or not username:
        raise oidc.RefusedError(f"{oidc.BEARER_ERROR}: no username")
    subject = claims.get(SUBJECT_CLAIM)
    if not isinstance(subject, str) or not subject:
        raise oidc.RefusedError(f"{oidc.BEARER_ERROR}: no subject")
    client = str(claims.get("azp") or "")
    return Caller(
        username=username,
        subject=subject,
        client=client,
        agent=verifier.is_agent(client),
        claims=claims,
    )


class OwnerConflictError(RuntimeError):
    pass


def _legacy_owner(caller: Caller, aliases: Mapping[str, str]) -> str | None:
    if caller.claims.get(EMAIL_VERIFIED_CLAIM) is not True:
        return None
    email = caller.claims.get(EMAIL_CLAIM)
    if not isinstance(email, str):
        return None
    folded = {address.lower(): legacy for address, legacy in aliases.items()}
    return folded.get(email.lower())


def subject_key(caller: Caller) -> str:
    """
    Args:
        caller: the verified caller.

    Returns:
        The owner key derived from the token's immutable ``sub``, so a later
        account that reuses a deleted username never inherits its agents.
    """
    return f"{SUBJECT_PREFIX}{caller.subject}"


def owner_of(caller: Caller, aliases: Mapping[str, str]) -> str:
    """
    Args:
        caller: the verified caller.
        aliases: verified e-mail address to the Open WebUI user id that named
            the caller's agents before the broker verified tokens; matched
            case-insensitively and only when the token marks the address
            verified.

    Returns:
        The adopted legacy owner id, else :func:`subject_key`.
    """
    return _legacy_owner(caller, aliases) or subject_key(caller)


def owner_key(
    caller: Caller, aliases: Mapping[str, str], exists: Callable[[str], bool]
) -> str:
    """
    Args:
        caller: the verified caller.
        aliases: the adoption table of :func:`owner_of`.
        exists: whether an agent named for an owner key already exists.

    Returns:
        :func:`owner_of`. Raises :class:`OwnerConflictError` when an adopted
        legacy id applies and an agent under :func:`subject_key` exists too,
        instead of picking one.
    """
    owner = owner_of(caller, aliases)
    if owner != subject_key(caller) and exists(subject_key(caller)):
        raise OwnerConflictError(owner)
    return owner


class NotEntitledError(PermissionError):
    """
    Args:
        owners: every owner key of the caller, whose running agents stop.
    """

    def __init__(self, owners: list[str]) -> None:
        super().__init__("not entitled")
        self.owners = owners


def owner_keys(caller: Caller, aliases: Mapping[str, str]) -> list[str]:
    """
    Args:
        caller: the verified caller.
        aliases: the adoption table of :func:`owner_of`.

    Returns:
        :func:`subject_key`, then the adopted legacy owner id when one applies.
    """
    legacy = _legacy_owner(caller, aliases)
    return [subject_key(caller)] + ([legacy] if legacy else [])


def entitled_owner(
    caller: Caller,
    group_path: str,
    groups_claim: str,
    aliases: Mapping[str, str],
    exists: Callable[[str], bool],
) -> str:
    """
    Args:
        caller: the verified caller.
        group_path: the group the platform requires.
        groups_claim: the claim carrying the caller's group paths.
        aliases: the adoption table of :func:`owner_of`.
        exists: whether an agent named for an owner key already exists.

    Returns:
        :func:`owner_key`, decided only after the group check, so a caller
        without the group gets :class:`NotEntitledError` and never an
        :class:`OwnerConflictError`.
    """
    if not caller.holds(group_path, groups_claim):
        raise NotEntitledError(owner_keys(caller, aliases))
    return owner_key(caller, aliases, exists)


def unadopted(owners: Iterable[str], aliases: Mapping[str, str]) -> list[str]:
    """
    Args:
        owners: the owner label of every existing agent.
        aliases: the adoption table of :func:`owner_of`.

    Returns:
        Every legacy Open WebUI user id that still owns an agent but no alias
        adopts, so a deploy reports those agents instead of orphaning them
        silently. Owners of the form :func:`subject_key` are never legacy.
    """
    adopted = set(aliases.values())
    return sorted({o for o in owners if LEGACY_OWNER.fullmatch(o) and o not in adopted})
