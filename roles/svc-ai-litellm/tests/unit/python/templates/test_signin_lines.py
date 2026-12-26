# covers: roles/svc-ai-litellm/meta/services.yml roles/svc-ai-litellm/vars/main.yml roles/svc-ai-litellm/templates/env.j2
from __future__ import annotations

import unittest
from ipaddress import ip_address, ip_network

from jinja2.nativetypes import NativeEnvironment

from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT
from .test_env_sso_redirect import _render

ROLE = PROJECT_ROOT / "roles/svc-ai-litellm"
APPLICATION_ID = "svc-ai-litellm"
LOOPBACK = "127.0.0.1"
VISITOR = "203.0.113.9"
FORGED = "198.51.100.66"
HOPS = ["192.168.80.1", "192.168.200.1"]


def _lookup(kind: str, application_id: str, path: str = "") -> object:
    if application_id != APPLICATION_ID:
        raise AssertionError(f"unexpected lookup {kind} {application_id}")
    if kind == "proxy_hops":
        return HOPS
    node = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
    for part in path.removeprefix("services.").split("."):
        node = node[part]
    return node


def gateway_environment(compose: bool) -> dict[str, str]:
    """
    Args:
        compose: True for a compose deployment, False for a swarm.

    Returns:
        The environment of the gateway container.
    """
    variables = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
    environment = NativeEnvironment()
    environment.filters["bool"] = bool
    return _render(
        False,
        **{
            name: environment.from_string(variables[name]).render(
                lookup=_lookup,
                application_id=APPLICATION_ID,
                IS_COMPOSE_MODE=compose,
                NETWORK_LOOPBACK_IPV4=LOOPBACK,
            )
            for name in ("LITELLM_TRUSTED_PROXIES", "LITELLM_LOG_REQUEST_LENGTH")
        },
    )


def logged_address(compose: bool, peer: str, forwarded_for: str) -> str:
    """
    Args:
        compose: True for a compose deployment, False for a swarm.
        peer: address of the other end of the connection.
        forwarded_for: the ``X-Forwarded-For`` header.

    Returns:
        The address uvicorn writes into the access line.
    """
    allowed = gateway_environment(compose)["FORWARDED_ALLOW_IPS"]
    networks = [ip_network(entry) for entry in allowed.split(",")]

    def trusted(address: str) -> bool:
        return any(ip_address(address) in network for network in networks)

    if not trusted(peer):
        return peer
    entries = [entry.strip() for entry in forwarded_for.split(",")]
    return next(
        (entry for entry in reversed(entries) if not trusted(entry)), entries[0]
    )


class TestTheLineNamesTheVisitor(unittest.TestCase):
    def test_a_request_through_the_proxy(self) -> None:
        for peer in HOPS:
            with self.subTest(peer=peer):
                self.assertEqual(
                    logged_address(True, peer, f"{FORGED}, {VISITOR}"), VISITOR
                )

    def test_a_container_that_sends_the_header_itself(self) -> None:
        for compose in (True, False):
            with self.subTest(compose=compose):
                self.assertEqual(logged_address(compose, VISITOR, FORGED), VISITOR)


if __name__ == "__main__":
    unittest.main()
