"""Lookup ``menu_frame``: whether a menu link of a role opens in the dashboard's frame."""

from __future__ import annotations

from typing import Any

from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.roles.applications.dashboard import card_fits_frame


class LookupModule(LookupBase):
    """
    Usage:
      {{ lookup('menu_frame', application_id, url) }}

    Returns True when ``application_id`` is deployed with its dashboard service
    on and the page being rendered may show ``url`` in its frame.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        application_id, url = terms
        if application_id not in variables["group_names"]:
            return [False]
        config = lookup_loader.get("config", loader=self._loader, templar=self._templar)
        enabled = config.run(
            [application_id, "services.dashboard.enabled"], variables=variables
        )[0]
        return [
            boolean(enabled)
            and card_fits_frame(
                application_id,
                url,
                variables,
                loader=self._loader,
                templar=self._templar,
            )
        ]
