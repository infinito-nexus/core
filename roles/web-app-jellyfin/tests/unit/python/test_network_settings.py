"""Jellyfin's network settings follow the families of its role network."""

from __future__ import annotations

import json
import unittest

from ansible.plugins.filter.core import FilterModule
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from tests.utils.templating import as_lookup, bind_any
from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-jellyfin"
SETTINGS = "JELLYFIN_NETWORK_SETTINGS"
PROXIES = ["127.0.0.0/8", "10.0.0.0/8"]
FRESH = {"EnableIPv4": True, "EnableIPv6": False, "AutoDiscovery": True}
TRUSTED = {**FRESH, "KnownProxies": PROXIES}
DUAL_STACK = {**TRUSTED, "EnableIPv6": True, "AutoDiscovery": False}


def _write_task() -> dict:
    """The task vars that post the network configuration."""
    tasks = load_yaml_any(str(ROLE / "tasks/00_core/auth.yml"))
    return next(
        step["vars"]
        for task in tasks
        for step in task.get("block", [])
        if step["vars"]["netns_request_result"] == "jellyfin_network_written"
    )


def _converge(current: dict, dual: bool) -> dict | None:
    """What the role posts to a server.

    Args:
        current: the network configuration the server answers with.
        dual: whether the role network is dual-stack.

    Returns:
        The posted configuration, or None when the role skips the write.
    """
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters.update(FilterModule().filters())
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        {"bind_any": bind_any(dual)}[name](*terms, **options)
    )
    values = {
        "application_id": ROLE.name,
        "NETWORK_TRUSTED_PROXY_CIDRS": PROXIES,
        "jellyfin_network": current,
    }
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[SETTINGS]
    values[SETTINGS] = env.from_string(declared).render(values)
    task = _write_task()
    if env.from_string(task["netns_request_skip"]).render(values):
        return None
    body = env.from_string(task["netns_request_body"]).render(values)
    return body if isinstance(body, dict) else json.loads(body)


class TestTheNetworkSettingsFollowTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_only_gets_the_trusted_proxies(self) -> None:
        self.assertEqual(TRUSTED, _converge({**FRESH, "KnownProxies": []}, dual=False))

    def test_a_dual_stack_network_is_served_on_both_families(self) -> None:
        self.assertEqual(DUAL_STACK, _converge(TRUSTED, dual=True))

    def test_a_converged_server_is_left_alone(self) -> None:
        for current, dual in ((TRUSTED, False), (DUAL_STACK, True)):
            with self.subTest(dual=dual):
                self.assertIsNone(_converge(current, dual))


if __name__ == "__main__":
    unittest.main()
