from __future__ import annotations

from collections.abc import Mapping

from ansible.errors import AnsibleFilterError


def aaaa_published(global_address, ipv6_active, unanswered) -> bool:
    """Whether this deploy publishes the host's AAAA records.

    Args:
        global_address: whether the host's ``ip6`` is a global address,
            ``NETWORK_AAAA_ENABLED``.
        ipv6_active: whether the host runs the ``standard`` flavor,
            ``NETWORK_IPV6_ACTIVE``.
        unanswered: mapping of every name whose IPv6 probe got no response in
            this deploy to its error, ``None`` while no probe ran.

    Returns:
        ``False`` without a global address. With one, ``True`` in ``legacy``,
        and in ``standard`` only after a probe in which every name answered.
    """
    if not isinstance(global_address, bool) or not isinstance(ipv6_active, bool):
        raise AnsibleFilterError(
            "aaaa_published: global_address and ipv6_active must be booleans, "
            f"got {global_address!r} and {ipv6_active!r}"
        )
    if unanswered is not None and not isinstance(unanswered, Mapping):
        raise AnsibleFilterError(
            f"aaaa_published: unanswered must be a mapping or None, got {unanswered!r}"
        )
    if not global_address:
        return False
    if not ipv6_active:
        return True
    return unanswered is not None and not unanswered


class FilterModule:
    def filters(self):
        return {"aaaa_published": aaaa_published}
