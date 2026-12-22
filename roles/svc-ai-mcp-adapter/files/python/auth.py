from __future__ import annotations

import hashlib
import hmac
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

DENY_UNAUTHENTICATED = "unauthenticated"
BEARER_PREFIX = "Bearer "


def presented_token(presented: str) -> str:
    """
    Args:
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        The bearer it carries, or "" for any other header.
    """
    return (
        presented.removeprefix(BEARER_PREFIX)
        if presented.startswith(BEARER_PREFIX)
        else ""
    )


def consumer_bearer(base: str, consumer: str) -> str:
    """
    Args:
        base: the provider's own bearer, the derivation key.
        consumer: the client's application id.

    Returns:
        ``HMAC-SHA256(base, consumer)`` hex-encoded, the bearer of that one
        consumer.
    """
    return hmac.new(base.encode(), consumer.encode(), hashlib.sha256).hexdigest()


def parse_clients(raw: str) -> tuple[str, ...]:
    """
    Args:
        raw: ``ADAPTER_CLIENTS``, a JSON list of client application ids, or
            empty for none.

    Returns:
        The admitted client application ids.

    Raises:
        ValueError: the value is not a list of non-empty strings.
    """
    clients = json.loads(raw or "[]")
    if not isinstance(clients, list) or not all(
        isinstance(client, str) and client for client in clients
    ):
        raise ValueError("ADAPTER_CLIENTS is not a JSON list of application ids")
    return tuple(clients)


def authorize_consumer(base: str, consumers: Iterable[str], presented: str) -> str:
    """
    Args:
        base: the provider's own bearer, the derivation key; never accepted as
            a bearer itself.
        consumers: the client application ids this adapter admits.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        The one consumer whose derived bearer was presented, compared against
        every admitted consumer without an early exit.
    """
    token = presented_token(presented).encode()
    matches = [
        consumer
        for consumer in consumers
        if hmac.compare_digest(token, consumer_bearer(base, consumer).encode())
    ]
    if not base or not token or len(matches) != 1:
        raise PermissionError(DENY_UNAUTHENTICATED)
    return matches[0]


def authorize_client(expected: str, presented: str) -> None:
    """
    Args:
        expected: the bearer the caller must present.
        presented: the ``Authorization`` header value the caller sent.
    """
    token = presented_token(presented)
    if (
        not expected
        or not token
        or not hmac.compare_digest(token.encode(), expected.encode())
    ):
        raise PermissionError(DENY_UNAUTHENTICATED)


def authorize_agent(tokens: Mapping[str, str], agent: str, presented: str) -> str:
    """
    Args:
        tokens: agent account name to the token issued to that agent.
        agent: the agent the caller names in ``X-Infinito-Agent``.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        ``agent``, once its token matched in constant time, so one agent's
        token never authenticates another agent.
    """
    authorize_client(tokens.get(agent, ""), presented)
    return agent
