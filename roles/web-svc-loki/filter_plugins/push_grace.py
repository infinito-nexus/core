"""Filter ``loki_push_grace``: the replaced push tokens the gateway keeps accepting."""

from __future__ import annotations

import re

_ACCEPTED = re.compile(r'\["(?P<digest>[0-9a-f]{64})"\]\s*=\s*(?P<expiry>true|[0-9]+)')


def loki_push_grace(
    deployed_vhost: str, current: str, now: int, grace: int, leaked: bool
) -> dict[str, int]:
    """Pick the digests a rotation keeps accepting, each with its absolute expiry.

    Args:
        deployed_vhost: the gateway vhost an earlier deploy left, empty without one.
        current: the digest of the push token this deploy presents.
        now: the current time in epoch seconds.
        grace: seconds a token the rotation just replaced stays accepted.
        leaked: the rotation answers a leak, so no replaced token stays accepted.

    Returns:
        ``{digest: expiry}`` in digest order. The token the deployed vhost
        accepted without expiry gets ``now + grace``; a token it already
        carried keeps its own expiry and is dropped once that has passed.
    """
    if leaked:
        return {}
    carried: dict[str, int] = {}
    for match in _ACCEPTED.finditer(deployed_vhost):
        digest, expiry = match.group("digest"), match.group("expiry")
        if digest == current:
            continue
        until = now + grace if expiry == "true" else int(expiry)
        if until > now:
            carried[digest] = until
    return dict(sorted(carried.items()))


class FilterModule:
    def filters(self):
        return {"loki_push_grace": loki_push_grace}
