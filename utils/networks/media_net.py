"""Bridges on the stack host that carry media between a provider and its consumers.

A provider declares ``overlay.media_net`` with a ``subnet``. In every mode of
``overlay.modes`` it shares ``<entity>-media`` with the consumers' services that
ask for it, and nothing else joins it. :mod:`utils.networks.render` documents
the schema.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.networks.attachments import MEDIA_NET, _media_net_attachment

if TYPE_CHECKING:
    from collections.abc import Callable


def media_networks(
    *,
    application_id: str,
    deployment_mode: str,
    registry: dict[str, dict[str, Any]],
    lookup_config: Callable[[str, str, Any], Any],
    lookup_database: Callable[[str, str], Any],
) -> list[dict[str, str]]:
    """Media networks the compose file of ``application_id`` defines.

    Args:
        application_id: the rendering role, a provider or a consumer.
        deployment_mode: compose or swarm, after any per-role override.
        registry: service registry built from the merged applications.
        lookup_config: config value accessor.
        lookup_database: database value accessor.

    Returns:
        One dict per media network in registry order: ``name``
        (``<entity>-media``) and the provider's pinned ``media_net.subnet``.

    Raises:
        ValueError: a provider pins no ``media_net.subnet``.
    """
    networks: list[dict[str, str]] = []
    for entry in registry.values():
        if "canonical" in entry:
            continue
        attachment = _media_net_attachment(
            entry, application_id, deployment_mode, lookup_config, lookup_database
        )
        if not attachment:
            continue
        subnet = str(entry["overlay"][MEDIA_NET].get("subnet") or "").strip()
        if not subnet:
            raise ValueError(f"{entry['role']}: overlay.{MEDIA_NET} needs a subnet")
        networks.append({"name": attachment["network"], "subnet": subnet})
    return networks
