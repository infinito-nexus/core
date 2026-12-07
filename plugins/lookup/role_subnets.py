"""Lookup `role_subnets`: the local subnets other roles declare.

Single SPOT for "which address block does role X own". The block is declared
once, in that role's ``meta/networks.yml``; anything that has to reason about
the deployment's own address space reads it from here instead of repeating the
literal, which is how a CIDR ends up stated twice and then drifts.

Usage:

    {{ lookup('role_subnets', 'web-app-bigbluebutton') }}   # ['10.7.7.0/24']
    {{ lookup('role_subnets', SOME_ROLE_LIST) }}            # per role, in order

Terms may be role ids or lists of them, mixed. Each role yields its IPv4
``subnet``, followed by its IPv6 ``subnet6`` when one is declared. A role that
declares no local subnet raises, because a silently dropped entry would narrow
whatever firewall or trust list consumes the result.

A term may also be the unrendered template text of a group var such as
``NETWORK_ROLE_SUBNET_EXCEPTION_ROLES``, which reaches a lookup as the file
holds it; it is rendered before its role ids are read.
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import trust_as_template

_SUBNET_PATH = "networks.local.subnet"
_SUBNET6_PATH = "networks.local.subnet6"


def _rendered(templar: Any, term: Any) -> Any:
    if isinstance(term, str) and "{{" in term and templar is not None:
        return templar.template(trust_as_template(term))
    return term


def _flattened(terms: list[Any]) -> list[str]:
    roles: list[str] = []
    for term in terms:
        if isinstance(term, (list, tuple)):
            roles.extend(str(entry).strip() for entry in term)
        else:
            roles.append(str(term).strip())
    return [role for role in roles if role]


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        templar = getattr(self, "_templar", None)
        roles = _flattened([_rendered(templar, term) for term in terms or []])
        if not roles:
            raise AnsibleError(
                "lookup('role_subnets', <role id or list of role ids>) expects "
                "at least one role id"
            )
        config = lookup_loader.get(
            "config",
            loader=getattr(self, "_loader", None),
            templar=templar,
        )
        subnets: list[str] = []
        for role in roles:
            value = config.run([role, _SUBNET_PATH], variables=variables)[0]
            text = "" if value is None else str(value).strip()
            if not text:
                raise AnsibleError(f"role_subnets: '{role}' declares no {_SUBNET_PATH}")
            subnets.append(text)
            value6 = config.run([role, _SUBNET6_PATH, ""], variables=variables)[0]
            text6 = "" if value6 is None else str(value6).strip()
            if text6:
                subnets.append(text6)
        return [subnets]
