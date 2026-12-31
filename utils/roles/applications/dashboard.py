"""Target and visibility of an application's dashboard card.

A role's ``services.dashboard`` binding MAY name ``card: <key>``, a key of its
``domains.canonical`` mapping. The card, the Apps menu entry and the dashboard
tile-reachability target then point at that domain instead of the role's
primary domain.

``enabled: false`` on the same binding takes the application out of the
dashboard: no card and no Apps menu entry, and the tile-reachability targets
and the CSP frame-ancestors already follow the same flag.

Only a ``web-app-*`` role has a card. Any other ``web-*`` role enables the
binding to let the dashboard embed its pages, and gets no card for it.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from ansible.errors import AnsibleError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader

from utils.networks.reachability import network_of

DASHBOARD_SERVICE = "dashboard"
CARD_ROLE_PREFIX = "web-app-"
CARD_TARGET_KEY = "card"
ENABLED_KEY = "enabled"
ENABLED_PATH = f"services.{DASHBOARD_SERVICE}.{ENABLED_KEY}"


def card_is_displayed(application_id: str, dashboard: Any) -> bool:
    """Return whether the application's dashboard card is shown.

    Args:
        application_id: the role whose binding is read, named in the error.
        dashboard: the role's ``services.dashboard`` binding from the merged
            applications.

    Returns:
        The ``enabled`` flag, or ``True`` when the role declares no binding or
        the binding sets none.

    Raises:
        AnsibleError: the binding sets ``enabled`` to something that is not a
            boolean.
    """
    if not isinstance(dashboard, dict) or ENABLED_KEY not in dashboard:
        return True
    enabled = dashboard[ENABLED_KEY]
    try:
        return boolean(enabled, strict=True)
    except TypeError as exc:
        raise AnsibleError(
            f"{application_id}: {ENABLED_PATH} must be a boolean, got {enabled!r}"
        ) from exc


def card_target_key(application_id: str, dashboard: Any) -> str:
    """Return the ``domains.canonical`` key the dashboard card targets.

    Args:
        application_id: the role whose binding is read, named in the error.
        dashboard: the role's ``services.dashboard`` binding.

    Returns:
        The named key, or ``""`` when the binding names none and the card
        targets the primary domain.

    Raises:
        AnsibleError: the binding names something other than a non-empty
            string.
    """
    if not isinstance(dashboard, dict) or CARD_TARGET_KEY not in dashboard:
        return ""
    key = dashboard[CARD_TARGET_KEY]
    if not isinstance(key, str) or not key.strip():
        raise AnsibleError(
            f"{application_id}: services.{DASHBOARD_SERVICE}.{CARD_TARGET_KEY} "
            f"must name a domains.canonical key, got {key!r}"
        )
    return key.strip()


def card_target_url(
    application_id: str,
    key: str,
    variables: dict[str, Any],
    *,
    loader: Any,
    templar: Any,
) -> str:
    """Return the URL of the named domain a dashboard card points at.

    Args:
        application_id: the role the card belongs to.
        key: the ``domains.canonical`` key from ``card_target_key``.
        variables: the templating variables; with ``domain``, the vhost being
            rendered, the URL moves into the network of that vhost.
        loader: the DataLoader of the calling lookup.
        templar: the templar of the calling lookup.

    Returns:
        ``scheme://host`` without a trailing slash.
    """

    def run(name: str, *terms: str) -> str:
        plugin = lookup_loader.get(name, loader=loader, templar=templar)
        return str(plugin.run(list(terms), variables=variables)[0])

    url = run("canonical_url", application_id, key)
    if "domain" in variables:
        url = run("network_url", url)
    return url.strip().rstrip("/")


def card_fits_frame(
    application_id: str,
    url: str,
    variables: dict[str, Any],
    *,
    loader: Any,
    templar: Any,
) -> bool:
    """Return whether the dashboard page being rendered may show a card in its frame.

    The page admits frames of its own network only, so a card whose URL lies in
    another network, or hands over to one, opens as a plain link instead.

    Args:
        application_id: the role the card belongs to.
        url: the card's URL.
        variables: the templating variables; without ``domain``, the vhost being
            rendered, no page limits the frame.
        loader: the DataLoader of the calling lookup.
        templar: the templar of the calling lookup.

    Returns:
        ``False`` when the page would refuse the frame.
    """
    host = urlsplit(url).hostname
    if not host or "domain" not in variables:
        return True
    if network_of(host) != network_of(str(templar.template(variables["domain"]))):
        return False
    handover = lookup_loader.get("network_handover", loader=loader, templar=templar)
    return not handover.run([application_id, host], variables=variables)[0]


def link_fits_frame(
    application_id: str,
    url: str,
    variables: dict[str, Any],
    *,
    loader: Any,
    templar: Any,
) -> bool:
    """Return whether a menu link of a role opens in the dashboard's frame.

    Args:
        application_id: the role the link belongs to.
        url: the link's URL.
        variables: the templating variables.
        loader: the DataLoader of the calling lookup.
        templar: the templar of the calling lookup.

    Returns:
        ``True`` when the role is deployed with its dashboard service on and
        ``card_fits_frame`` admits the URL.
    """
    if application_id not in variables["group_names"]:
        return False
    config = lookup_loader.get("config", loader=loader, templar=templar)
    enabled = config.run([application_id, ENABLED_PATH], variables=variables)[0]
    return boolean(enabled) and card_fits_frame(
        application_id, url, variables, loader=loader, templar=templar
    )
