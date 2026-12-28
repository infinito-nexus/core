from __future__ import annotations

import json
from collections.abc import Mapping

FETCH_TIMES = ("last_updated_well_known", "last_updated_jwks")


def nextcloud_oidc_login_stale_keys(app_config, issuer_url: str) -> list[str]:
    """The oidc_login keys to delete so the app reads its provider again.

    Args:
      app_config: parsed ``occ config:list --output=json``.
      issuer_url: the ``oidc_login_provider_url`` the role renders.

    Returns:
      The held fetch times when the discovery document the app keeps for a day
      names another issuer than ``issuer_url``, else an empty list.
    """
    apps = app_config["apps"]
    held = apps.get("oidc_login") if isinstance(apps, Mapping) else None
    if not isinstance(held, Mapping) or not held.get("well-known"):
        return []
    document = held["well-known"]
    if isinstance(document, str):
        try:
            document = json.loads(document)
        except json.JSONDecodeError:
            document = None
    if isinstance(document, Mapping) and document.get("issuer") == issuer_url:
        return []
    return [key for key in FETCH_TIMES if key in held]


class FilterModule:
    def filters(self):
        return {"nextcloud_oidc_login_stale_keys": nextcloud_oidc_login_stale_keys}
