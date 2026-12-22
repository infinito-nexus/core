"""The errors the Kubernetes backend raises."""

from __future__ import annotations


class RenderError(ValueError):
    """A role cannot be rendered for Kubernetes; the message says what to change."""


class CapacityError(ValueError):
    """The cluster cannot hold what a deploy requests; nothing was applied."""


def unsupported(role: str, service: str, key: str, reason: str) -> RenderError:
    """
    Args:
        role: the role id.
        service: the Compose service name.
        key: the Compose key without a translation.
        reason: why there is none.

    Returns:
        The error, ready to raise.
    """
    return RenderError(f"{role}: service {service!r}: key {key!r}: {reason}")
