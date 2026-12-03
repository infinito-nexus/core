"""Lookup ``mcp_client_bearer``: the secret one client presents to a provider.

    "{{ lookup('mcp_client_bearer', 'web-app-gitea', 'test-e2e-cli') }}"
    -> the bearer that client sends, or "" when none is minted yet

Which secret that is depends on ``mcp.credential.source``: an adapter fronts
its upstream and issues its own bearer under the role's ``secrets.credentials``,
while a native or plugin provider hands out the token its principal holds in
the store. Reading the wrong one yields a secret that exists, authenticates
something, and is rejected by the endpoint under test. An adapter's own bearer
is only the key every client's consumer bearer is derived from.

The choice is not repeated here: it is ``resolve_credential`` and
``client_token``, the functions ``mcp_servers`` renders every client's
connection with, so a test built on this lookup measures the credential the
deployment actually ships.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.manager.credential_key import CREDENTIALS_KEY, SECRETS_KEY
from utils.roles.applications.mcp import client_token, resolve_credential


def resolve_provider_credential(
    lookup: LookupBase, application_id: str, variables: dict[str, Any]
) -> tuple[str, str, str]:
    """Return ``(token, owner, login)`` as every client renderer resolves them.

    Args:
        lookup: the lookup instance whose loader and templar run the
            ``config`` and ``users`` sub-lookups.
        application_id: the provider role whose credential is wanted.
        variables: the templar variables in scope for those sub-lookups.
    """
    templar = getattr(lookup, "_templar", None)
    config = lookup_loader.get("config", loader=lookup._loader, templar=templar)

    credential = config.run([application_id, "mcp.credential"], variables=variables)[0]
    if not isinstance(credential, dict):
        raise AnsibleError(
            f"mcp credential: {application_id} declares no mcp.credential, "
            f"so no client could authenticate against it"
        )

    owner = str(credential.get("owner") or "").strip()
    users = lookup_loader.get("users", loader=lookup._loader, templar=templar).run(
        [owner, {}], variables=variables
    )[0]

    role_credentials = config.run(
        [application_id, f"{SECRETS_KEY}.{CREDENTIALS_KEY}", {}], variables=variables
    )[0]

    return resolve_credential(
        {"credential": credential},
        {owner: users} if isinstance(users, dict) else {},
        role_credentials if isinstance(role_credentials, dict) else {},
    )


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        terms = [str(term).strip() for term in terms or []]
        if len(terms) != 2 or not all(terms):
            raise AnsibleError(
                "mcp_client_bearer: expected the provider's and the client's "
                "application_id, e.g. lookup('mcp_client_bearer', "
                "'web-app-gitea', 'test-e2e-cli')"
            )
        application_id, consumer = terms
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}

        token, _owner, _login = resolve_provider_credential(self, application_id, vars_)
        implementation = lookup_loader.get(
            "config", loader=self._loader, templar=getattr(self, "_templar", None)
        ).run([application_id, "mcp.implementation", ""], variables=vars_)[0]
        return [client_token(implementation, token, consumer)]
