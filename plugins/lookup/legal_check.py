from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.check import spec_facts
from utils.legal.facts import collect
from utils.legal.vocabulary import load_vocabulary
from utils.roles.applications.services.sso import gates_path, get_sso_config

VHOST_ROUTES = ("selector", "redirect")
SIGNED_IN_ROUTE = "signed_in"


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: the application id whose Playwright run checks its site.
            variables: the play variables; ``group_names``, ``playbook_dir``
                and ``domain``, the vhost of the pass, are read.
            **kwargs: ``legal``, the page addresses, ``service_provider.legal``;
                ``consent_cookie``, ``{name, domains}`` of the visitor's answer
                to the consent popup.

        Returns:
            The facts ``utils.legal.check.spec_facts`` returns for the role.
            ``entries`` of a route the vhost renders (``VHOST_ROUTES``) lie in
            the network of ``domain``; route ``setting`` writes one address
            into the application, the same in every network. A role whose
            entry differs from that declares ``native_entry.per_network``.
            ``route`` is
            ``SIGNED_IN_ROUTE`` instead of ``selector`` where the sign-in proxy
            hides the page of the entry from a visitor without a session: the
            shared guest check rests, and the role's own spec checks
            ``selector`` after the sign-in.
        """
        if len(terms) != 1 or not {"legal", "consent_cookie"} <= kwargs.keys():
            raise AnsibleError(
                "lookup('legal_check', <application_id>, legal=<service_provider.legal>, "
                "consent_cookie=<name and domains>) expects one application id"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the check covers what every role declares",
        )[0]
        domains = lookup_loader.get(
            "domains", loader=self._loader, templar=self._templar
        ).run([], variables=variables)[0]
        legal = kwargs["legal"] if isinstance(kwargs["legal"], dict) else {}
        root = Path(str(variables["playbook_dir"]))
        facts = collect(
            applications, list(variables["group_names"]), domains, listed=()
        )
        application_id = str(terms[0])
        spec = spec_facts(facts, application_id, legal, load_vocabulary(root))
        native = facts["roles"].get(application_id, {}).get("native_entry") or {}
        if native.get("per_network", spec["route"] in VHOST_ROUTES):
            network_url = lookup_loader.get(
                "network_url", loader=self._loader, templar=self._templar
            )
            spec["entries"] = [
                {
                    **entry,
                    "url": network_url.run([entry["url"]], variables=variables)[0],
                }
                for entry in spec["entries"]
            ]
        if spec["route"] == "selector" and gates_path(
            get_sso_config(applications, application_id), spec["page"] or "/"
        ):
            spec["route"] = SIGNED_IN_ROUTE
        return [{**spec, "consent_cookie": kwargs["consent_cookie"]}]
