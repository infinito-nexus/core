from __future__ import annotations

import re
import unittest
from pathlib import Path

from ansible.plugins.test.core import TestModule as AnsibleTests
from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_ROLE = Path(PROJECT_ROOT) / "roles" / "web-app-openpost"
_VARS = load_yaml_any(str(_ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
_ENV = read_text(str(_ROLE / "templates" / "env.j2"))
_SUBNET = "192.88.99.0/24"
_SUBNET6 = "fd3f:6fa1:8374:54::/64"
_PROXIES = ["127.0.0.1", "::1", "10.192.0.0/10"]


def _environment(subnet6: str) -> NativeEnvironment:
    def lookup(name, *terms, **kwargs):
        if name != "role_subnets" or terms != ("web-app-openpost",) or kwargs:
            raise AssertionError(f"unexpected lookup {name}{terms}")
        return [_SUBNET, subnet6] if subnet6 else [_SUBNET]

    env = NativeEnvironment(undefined=StrictUndefined)
    env.tests.update(AnsibleTests().tests())
    env.globals["lookup"] = lookup
    return env


def _var(name: str, subnet6: str):
    return (
        _environment(subnet6)
        .from_string(_VARS[name])
        .render(
            application_id="web-app-openpost",
            NETWORK_TRUSTED_PROXY_CIDRS=_PROXIES,
        )
    )


def _env_lines(allowed: list[str]) -> list[str]:
    block = re.search(
        r"^\{% if OPENPOST_ALLOWED_PRIVATE_CIDRS .*?^\{% endif %\}\n",
        _ENV,
        re.MULTILINE | re.DOTALL,
    )
    if block is None:
        raise AssertionError("env.j2 renders no guarded OPENPOST_ALLOWED_PRIVATE_CIDRS")
    rendered = (
        Environment(
            undefined=StrictUndefined,
            trim_blocks=True,
            autoescape=select_autoescape(default_for_string=False),
        )
        .from_string(block.group(0))
        .render(OPENPOST_ALLOWED_PRIVATE_CIDRS=allowed)
    )
    return rendered.splitlines()


class TestAllowedPrivateCidrs(unittest.TestCase):
    def test_an_ipv4_network_allows_no_private_range(self):
        self.assertEqual(_var("OPENPOST_ALLOWED_PRIVATE_CIDRS", ""), [])

    def test_a_dual_stack_network_allows_exactly_its_own_64(self):
        self.assertEqual(_var("OPENPOST_ALLOWED_PRIVATE_CIDRS", _SUBNET6), [_SUBNET6])

    def test_an_empty_list_renders_no_env_line(self):
        self.assertEqual(_env_lines([]), [])

    def test_the_64_renders_one_env_line(self):
        self.assertEqual(
            _env_lines([_SUBNET6]), [f"OPENPOST_ALLOWED_PRIVATE_CIDRS={_SUBNET6}"]
        )


class TestTrustedProxyCidrs(unittest.TestCase):
    def test_an_ipv4_network_trusts_the_proxies_and_its_subnet(self):
        self.assertEqual(
            _var("OPENPOST_TRUSTED_PROXY_CIDRS", ""),
            ["127.0.0.1/32", "::1/128", "10.192.0.0/10", _SUBNET],
        )

    def test_a_dual_stack_network_also_trusts_its_64(self):
        self.assertEqual(
            _var("OPENPOST_TRUSTED_PROXY_CIDRS", _SUBNET6),
            ["127.0.0.1/32", "::1/128", "10.192.0.0/10", _SUBNET, _SUBNET6],
        )


if __name__ == "__main__":
    unittest.main()
