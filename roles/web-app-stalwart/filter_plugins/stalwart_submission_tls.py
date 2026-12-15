from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError


def stalwart_submission_tls(listeners: Any, port: Any, wanted: Any) -> dict[str, Any]:
    """
    Args:
        listeners: the ``list`` of a live ``x:NetworkListener/get``.
        port: the container port of the submission listener.
        wanted: the ``useTls`` the submission listener must carry.

    Returns:
        ``{id: {"useTls": wanted}}`` for every listener that binds ``port``
        with another ``useTls``, an absent one counting as ``True``; ``{}``
        when none does.

    Raises:
        AnsibleFilterError: ``listeners`` is no list, a listener is no mapping
            or carries no id, ``port`` is no port number, or ``wanted`` is no
            boolean.
    """
    if not isinstance(listeners, list):
        raise AnsibleFilterError(
            f"stalwart NetworkListener: a list is required, got {listeners!r}"
        )
    if not isinstance(wanted, bool):
        raise AnsibleFilterError(
            f"stalwart NetworkListener: useTls must be a boolean, got {wanted!r}"
        )
    try:
        suffix = f":{int(port)}"
    except (TypeError, ValueError) as exc:
        raise AnsibleFilterError(
            f"stalwart NetworkListener: no port number: {port!r}"
        ) from exc
    update: dict[str, Any] = {}
    for listener in listeners:
        if not isinstance(listener, dict) or not listener.get("id"):
            raise AnsibleFilterError(
                f"stalwart NetworkListener: no listener with an id: {listener!r}"
            )
        binds = listener.get("bind") or {}
        if not any(str(address).endswith(suffix) for address in binds):
            continue
        if listener.get("useTls", True) is not wanted:
            update[str(listener["id"])] = {"useTls": wanted}
    return update


class FilterModule:
    def filters(self):
        return {"stalwart_submission_tls": stalwart_submission_tls}
