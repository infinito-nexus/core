"""Ansible filter ``active_syncs``: the syncs the applications of a host declare and switch on."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleFilterError

from plugins.filter.cookie_scope import domain_strings
from utils.roles.required_by_coverage import role_is_invokable

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

SWITCH = "enabled"
PARTNER = "partner"
PEERS = "peers"


def _declared(application: Mapping[str, Any]) -> Mapping[str, Any]:
    engine = (application.get("services") or {}).get("nodered") or {}
    return (engine.get("syncs") or {}) if engine.get(SWITCH) else {}


def active_syncs(
    applications: Mapping[str, Mapping[str, Any]], deployed: Collection[str]
) -> list[dict[str, Any]]:
    """Return every sync whose setting is on and whose two applications are deployed.

    An owner that no inventory can name belongs to every host, so it counts as deployed.

    Args:
        applications: merged configuration per application id.
        deployed: ids of the applications the host deploys.

    Returns:
        One mapping per sync with its ``id``, its ``owner``, its ``partner``, the deployed ``peers`` its rules
        call besides these two, and its ``settings``, sorted by id.
    """
    found: dict[str, dict[str, Any]] = {}
    for owner, application in sorted(applications.items()):
        if owner not in deployed and role_is_invokable(owner):
            continue
        for sync_id, declaration in _declared(application).items():
            if PARTNER not in declaration:
                raise AnsibleFilterError(
                    f"{owner}: services.nodered.syncs.{sync_id} names no {PARTNER}"
                )
            if not declaration.get(SWITCH) or declaration[PARTNER] not in deployed:
                continue
            if sync_id in found:
                raise AnsibleFilterError(
                    f"{sync_id} is declared by {found[sync_id]['owner']} and by {owner}"
                )
            found[sync_id] = {
                "id": sync_id,
                "owner": owner,
                "partner": declaration[PARTNER],
                "peers": [
                    peer for peer in declaration.get(PEERS, []) if peer in deployed
                ],
                "settings": {
                    key: value
                    for key, value in declaration.items()
                    if key not in (SWITCH, PARTNER, PEERS)
                },
            }
    return [found[sync_id] for sync_id in sorted(found)]


def sync_hosts(
    syncs: Collection[Mapping[str, Any]], domains: Mapping[str, Any]
) -> list[str]:
    """Return every name the rules of these syncs call.

    Args:
        syncs: what ``active_syncs`` returned.
        domains: the canonical domains per application id, as ``lookup('domains')`` gives them.

    Returns:
        The domains of the owner, the partner and the peers of each sync, sorted. An application without a domain adds none.
    """
    called = {
        application_id
        for sync in syncs
        for application_id in (sync["owner"], sync["partner"], *sync["peers"])
    }
    return sorted(
        {
            host
            for application_id in called
            for host in domain_strings(domains.get(application_id))
        }
    )


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {"active_syncs": active_syncs, "sync_hosts": sync_hosts}
