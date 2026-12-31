from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.legal.consent import consent_question
from utils.legal.facts import collect, roles_at_site


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: the application id a site belongs to.
            variables: the play variables; ``group_names`` is read.
            statistics (kwarg): the levels Matomo measures at ``before`` and
                ``after`` consent.

        Returns:
            What ``utils.legal.consent.consent_question`` returns for the site.
        """
        if len(terms) != 1 or set(kwargs) != {"statistics"}:
            raise AnsibleError(
                "lookup('legal_consent', <application_id>, statistics=<levels>) "
                "expects one application id and the levels of Matomo"
            )
        variables = variables or getattr(self._templar, "available_variables", {}) or {}
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=self._templar
        ).run(
            [],
            variables=variables,
            every_role="the question covers what every role stores",
        )[0]
        facts = collect(applications, list(variables["group_names"]), {}, listed=())
        at_site = roles_at_site(facts, str(terms[0]))
        return [consent_question(facts["roles"], at_site, kwargs["statistics"])]
