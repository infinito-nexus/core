from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.legal.facts import collect
from utils.legal.gateway import Sources, load_upstreams, reached, resolved
from utils.legal.pages.build import build_pages
from utils.legal.pages.render import render_all
from utils.legal.pages.sources import register, texts
from utils.legal.providers import named_by_hand, require_processors
from utils.legal.vocabulary import load_vocabulary

KWARGS = (
    "applications",
    "deployed",
    "domains",
    "instance",
    "statistics",
    "popup",
    "gateway",
)


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: none.
            variables: the play variables; ``playbook_dir`` is the repository root.
            **kwargs: ``applications`` (``lookup('applications')``), ``deployed``
                (``group_names``), ``domains`` (``lookup('domains')``),
                ``instance`` (``service_provider``), ``statistics`` (the
                ``services.matomo.tracking`` levels, ``None`` without Matomo),
                ``popup`` (``services.legal.popup``) and ``gateway`` (as in
                ``utils.legal.gateway.Sources``).

        Returns:
            Page name mapped to language mapped to the document
            ``templates/page.html.j2`` renders.
        """
        missing = [name for name in KWARGS if name not in kwargs]
        if terms or missing:
            raise AnsibleError(
                f"lookup('legal_pages') takes no terms and needs {missing}"
            )
        root = Path(str((variables or {})["playbook_dir"]))
        facts = collect(
            kwargs["applications"],
            list(kwargs["deployed"]),
            kwargs["domains"],
            named_by_hand(kwargs["instance"]),
        )
        vocabulary = load_vocabulary(root)
        try:
            require_processors(kwargs["instance"], vocabulary)
            upstreams = load_upstreams(root, vocabulary)
            sources = Sources(
                kwargs["instance"], kwargs["gateway"], upstreams, vocabulary
            )
            state = facts["roles"], kwargs["applications"], sources
            facts |= {
                "reached": reached(*state, facts["shared"]),
                "roles": resolved(*state),
            }
            models = build_pages(
                facts,
                kwargs["instance"],
                kwargs["statistics"],
                vocabulary["eea"],
                popup=bool(kwargs["popup"]),
            )
            return [render_all(models, texts(root), register(root))]
        except (KeyError, TypeError, ValueError) as error:
            raise AnsibleError(f"legal pages: {error}") from error
