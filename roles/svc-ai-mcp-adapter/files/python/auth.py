from __future__ import annotations

import hmac
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

DENY_UNAUTHENTICATED = "unauthenticated"
SHARED_CLIENT = "shared-bearer"


def verify_bearer(expected: str, presented: str) -> None:
    """Refuse a caller that did not present the expected bearer.

    Args:
        expected: the bearer this instance was issued.
        presented: the ``Authorization`` header value the caller sent.

    The upstream credential authenticates the adapter *to* the provider. It
    says nothing about who called the adapter, which is exactly the gap the
    project-owned MCP sidecars leave open.
    """
    prefix = "Bearer "
    token = presented[len(prefix) :] if presented.startswith(prefix) else ""
    if (
        not expected
        or not token
        or not hmac.compare_digest(token.encode(), expected.encode())
    ):
        raise PermissionError(DENY_UNAUTHENTICATED)


def authorize_client(expected: str, presented: str) -> str:
    """Return the consumer the provider's shared bearer proves.

    Args:
        expected: the bearer this instance was issued.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        ``SHARED_CLIENT``: every admitted client holds the same bearer, so it
        proves membership and no single application id.
    """
    verify_bearer(expected, presented)
    return SHARED_CLIENT


def authorize_agent(tokens: Mapping[str, str], agent: str, presented: str) -> str:
    """Return the agent whose own token the caller presented.

    Args:
        tokens: agent account name to the token issued to that agent.
        agent: the agent the caller names in ``X-Infinito-Agent``.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        ``agent``, once its token matched in constant time, so one agent's
        token never authenticates another agent.
    """
    verify_bearer(tokens.get(agent, ""), presented)
    return agent
