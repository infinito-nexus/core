from __future__ import annotations

import hashlib
import hmac
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

DENY_UNAUTHENTICATED = "unauthenticated"
BEARER_PREFIX = "Bearer "


def consumer_bearer(base: str, consumer: str) -> str:
    """Return the bearer one consumer presents to an adapter.

    Args:
        base: the provider's ``mcp_bearer``, the HMAC key.
        consumer: the client's ``application_id``, the HMAC message.

    Returns:
        ``HMAC-SHA256(base, consumer)``, hex-encoded.
    """
    return hmac.new(base.encode(), consumer.encode(), hashlib.sha256).hexdigest()


def parse_clients(raw: str) -> tuple[str, ...]:
    """Return the admitted consumers from ``ADAPTER_CLIENTS``.

    Args:
        raw: a JSON list of client application ids, or empty for none.

    Raises:
        ValueError: the value is not a list of non-empty strings.
    """
    clients = json.loads(raw or "[]")
    if not isinstance(clients, list) or not all(
        isinstance(client, str) and client for client in clients
    ):
        raise ValueError("ADAPTER_CLIENTS must be a JSON list of application ids")
    return tuple(clients)


def presented_token(presented: str) -> bytes:
    """Return the token of an ``Authorization`` header, empty without one.

    Args:
        presented: the ``Authorization`` header value the caller sent.
    """
    if not presented.startswith(BEARER_PREFIX):
        return b""
    return presented[len(BEARER_PREFIX) :].encode()


def verify_bearer(expected: str, presented: str) -> None:
    """Refuse a caller that did not present the expected bearer.

    Args:
        expected: the bearer this instance was issued.
        presented: the ``Authorization`` header value the caller sent.
    """
    token = presented_token(presented)
    if not expected or not token or not hmac.compare_digest(token, expected.encode()):
        raise PermissionError(DENY_UNAUTHENTICATED)


def authorize_client(base: str, clients: Sequence[str], presented: str) -> str:
    """Return the admitted consumer whose derived bearer the caller presented.

    Args:
        base: the provider's ``mcp_bearer``, never accepted as a bearer itself.
        clients: the admitted consumers from ``ADAPTER_CLIENTS``.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        The one consumer whose bearer matched, compared against every admitted
        consumer without an early exit.
    """
    token = presented_token(presented)
    matches = [
        consumer
        for consumer in clients
        if hmac.compare_digest(token, consumer_bearer(base, consumer).encode())
    ]
    if not base or not token or len(matches) != 1:
        raise PermissionError(DENY_UNAUTHENTICATED)
    return matches[0]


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
