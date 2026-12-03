from __future__ import annotations

import hashlib
import hmac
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
        consumer (requirement 136); the base itself authenticates nobody.
    """
    return hmac.new(base.encode(), consumer.encode(), hashlib.sha256).hexdigest()


def authorize_consumer(base: str, consumers: Iterable[str], presented: str) -> str:
    """
    Args:
        base: the provider's own bearer, the derivation key.
        consumers: the client application ids this adapter admits.
        presented: the ``Authorization`` header value the caller sent.

    Returns:
        The consumer whose derived bearer was presented. Every admitted
        consumer is compared in constant time without an early exit, so the
        answer time does not tell which consumer, if any, matched.
    """
    token = presented_token(presented)
    matched = ""
    for consumer in consumers:
        if (
            base
            and token
            and hmac.compare_digest(
                token.encode(), consumer_bearer(base, consumer).encode()
            )
        ):
            matched = consumer
    if not matched:
        raise PermissionError(DENY_UNAUTHENTICATED)
    return matched


def authorize_client(expected: str, presented: str) -> None:
    """Refuse a caller that did not present the expected bearer.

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


def authorize_agent(tokens: Mapping[str, str], agent: str, presented: str) -> None:
    """Refuse a caller whose bearer is not the token of the agent it names.

    Args:
        tokens: agent account name to the token issued to that agent.
        agent: the agent the caller names in ``X-Infinito-Agent``.
        presented: the ``Authorization`` header value the caller sent.

    The bearer is compared against the named agent's token only, in constant
    time, so one agent's token never authenticates another agent.
    """
    authorize_client(tokens.get(agent, ""), presented)
