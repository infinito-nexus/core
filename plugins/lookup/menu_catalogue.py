from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.menu.document import MenuLabelError, merge_catalogues, with_prefix

MENU_SOURCE = ("menu_bar", "roles/web-svc-menu/files/menu_i18n.yml")
LEGAL_ROLE = "roles/web-svc-legal"
LEGAL_SOURCE = ("legal", f"{LEGAL_ROLE}/locale/legal.yml")
LEGAL_PREFIX = "legal_"


class LookupModule(LookupBase):
    """
    Usage:
      {{ lookup('menu_catalogue') }}

    Returns the labels of the menu definition per language: the menu labels
    of the ``core`` catalogs and the ``legal_`` labels of the catalogs of
    ``web-svc-legal``, as ``{code: {key: text, "dir": direction}}``.
    """

    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        if terms:
            raise AnsibleError("lookup('menu_catalogue') takes no terms")
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        catalogue = lookup_loader.get(
            "i18n_catalogue", loader=self._loader, templar=self._templar
        )
        legal_root = f"{variables['playbook_dir']}/{LEGAL_ROLE}"
        try:
            return [
                merge_catalogues(
                    catalogue.run(list(MENU_SOURCE), variables=variables)[0],
                    with_prefix(
                        catalogue.run(
                            list(LEGAL_SOURCE), variables=variables, catalogs=legal_root
                        )[0],
                        LEGAL_PREFIX,
                    ),
                )
            ]
        except MenuLabelError as exc:
            raise AnsibleError(f"lookup('menu_catalogue'): {exc}") from exc
