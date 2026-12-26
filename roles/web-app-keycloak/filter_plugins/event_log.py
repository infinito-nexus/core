from __future__ import annotations

from ansible.errors import AnsibleFilterError

SIGN_IN = "LOGIN"
QUARKUS_DEFAULT = "inherit"


def _refuse_unknown(key: str, named: list[str], known: list[str]) -> None:
    unknown = [name for name in named if name not in known]
    if unknown:
        raise AnsibleFilterError(
            f"services.keycloak.events.log.{key} names {', '.join(unknown)};"
            f" it must hold only {', '.join(known)}"
        )


def kc_event_log_silent_clients(
    client_ids: list[str], sign_in_clients: list[str]
) -> list[str]:
    """
    Args:
        client_ids: every client of the realm the applications sign in to.
        sign_in_clients: those whose successful sign-ins stay in the log.

    Returns:
        The clients whose successful sign-ins are dropped.

    Raises:
        AnsibleFilterError: a client to keep is not one of the realm.
    """
    _refuse_unknown("sign_in_clients", sign_in_clients, client_ids)
    return [client for client in client_ids if client not in sign_in_clients]


def kc_event_log_filter(
    known: list[str],
    written: list[str],
    realm_id: str,
    realm: str,
    silent_clients: list[str],
) -> str:
    """
    Args:
        known: every event type Keycloak raises.
        written: the event types that stay in the log.
        realm_id: id of the realm the applications sign in to; empty while it
            is unknown, which drops every sign-in.
        realm: name of that realm.
        silent_clients: clients of that realm whose sign-ins are dropped.

    Returns:
        The line beginnings Quarkus drops from Keycloak's event log, as
        ``quarkus.log.filter.<category>.if-starts-with`` reads them: comma
        separated, with each comma inside one escaped. Without any it is the
        default of Quarkus, because Keycloak does not start on an empty value.

    Raises:
        AnsibleFilterError: an event type to keep is not one Keycloak raises.
    """
    _refuse_unknown("types", written, known)
    prefixes = [
        f'type="{name}"' for name in known if name not in written and name != SIGN_IN
    ]
    if SIGN_IN not in written:
        sign_in = f'type="{SIGN_IN}"'
        if realm_id:
            prefixes += [
                f'{sign_in}, realmId="{realm_id}", realmName="{realm}", clientId="{client}"'
                for client in silent_clients
            ]
        else:
            prefixes.append(sign_in)
    escaped = [prefix.replace(",", "\\,") for prefix in prefixes]
    return ",".join(escaped) or QUARKUS_DEFAULT


class FilterModule:
    def filters(self):
        return {
            "kc_event_log_filter": kc_event_log_filter,
            "kc_event_log_silent_clients": kc_event_log_silent_clients,
        }
