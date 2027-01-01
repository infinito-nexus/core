"""The ways a message leaves the indexer of Wazuh."""

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING, Any

from ansible.module_utils.parsing.convert_bool import boolean

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TO_ALERTMANAGER, TO_PERSON = "infinito-alertmanager", "infinito-messages"


def denied_except(ranges: Sequence[str], address: str) -> list[str]:
    """
    Args:
        ranges: the networks a webhook may not reach.
        address: the one address it may.

    Returns:
        The networks without that address, sorted by the order given.
    """
    spot = ipaddress.ip_network(address)
    left = []
    for text in ranges:
        network = ipaddress.ip_network(text)
        inside = network.version == spot.version and spot.subnet_of(network)
        parts = network.address_exclude(spot) if inside else [network]
        left += [str(part) for part in sorted(parts)]
    return left


def stays_inside(server: Mapping[str, Any], receiver: str) -> bool:
    """
    Args:
        server: ``external`` and ``domain`` as the lookup ``email`` returns them.
        receiver: the address that gets the messages.

    Returns:
        Whether the mailbox lies on the instance: its mail provider runs there
        and the address is one of its own domain.
    """
    domain = receiver.rpartition("@")[2]
    return boolean(server["external"]) and domain.lower() == server["domain"].lower()


def mail_channels(
    server: Mapping[str, Any], account: str, receiver: str
) -> dict[str, dict[str, Any]]:
    """
    Args:
        server: ``host``, ``port``, ``tls``, ``start_tls`` and ``from`` of the
            mail server.
        account: the name under which the indexer holds its password.
        receiver: the address that gets the messages.

    Returns:
        The channels of Wazuh's own mail by their id, the server first.
    """
    encrypted = "start_tls" if boolean(server["start_tls"]) else "ssl"
    return {
        account: {
            "name": account,
            "description": "",
            "config_type": "smtp_account",
            "is_enabled": True,
            "smtp_account": {
                "host": server["host"],
                "port": int(server["port"]),
                "method": encrypted if boolean(server["tls"]) else "none",
                "from_address": server["from"],
            },
        },
        TO_PERSON: {
            "name": TO_PERSON,
            "description": "",
            "config_type": "email",
            "is_enabled": True,
            "email": {
                "email_account_id": account,
                "recipient_list": [{"recipient": receiver}],
                "email_group_id_list": [],
            },
        },
    }


def alertmanager_channels(address: str) -> dict[str, dict[str, Any]]:
    """
    Args:
        address: ``<host>:<port>`` of the Alertmanager.

    Returns:
        The channel that reaches it by its id.
    """
    return {
        TO_ALERTMANAGER: {
            "name": TO_ALERTMANAGER,
            "description": "",
            "config_type": "webhook",
            "is_enabled": True,
            "webhook": {
                "url": f"http://{address}/api/v2/alerts",
                "header_params": {"Content-Type": "application/json"},
                "method": "POST",
            },
        }
    }
