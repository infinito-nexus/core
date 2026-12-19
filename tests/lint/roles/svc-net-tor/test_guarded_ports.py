from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/svc-net-tor"
SERVICES = ROLE / ROLE_FILE_META_SERVICES
VARS = ROLE / ROLE_FILE_VARS_MAIN
FRAGMENT = ROLE / "templates/nftables.conf.j2"

_VARIABLE = re.compile(r"\{\{\s*([A-Z][A-Z0-9_]*)\s*\}\}")
_PORT_KEY = re.compile(r"services\.tor\.ports\.local\.([a-z0-9_]+)")
_DROP_RULE = re.compile(r"^\s*(?!#).*\b(?P<protocol>tcp|udp)\s+dport\b.*\bdrop\b")


def _declared_ports() -> dict[str, int]:
    return load_yaml_any(str(SERVICES))["tor"]["ports"]["local"]


def _port_variables() -> dict[str, str]:
    """Maps each ``TOR_*_PORT`` variable to the port key it reads."""
    declared = load_yaml_any(str(VARS))
    names = {}
    for name, value in declared.items():
        if not isinstance(value, str):
            continue
        key = _PORT_KEY.search(value)
        if key is not None:
            names[name] = key.group(1)
    return names


def _guarded_keys() -> set[str]:
    """Port keys that reach a drop rule, through the vars list or the template."""
    variables = _port_variables()
    guarded: set[str] = set()

    for entry in load_yaml_any(str(VARS))["TOR_EGRESS_GUARDED_PORTS"]:
        name = _VARIABLE.search(str(entry["port"]))
        if name is not None and name.group(1) in variables:
            guarded.add(variables[name.group(1)])

    for line in read_text(str(FRAGMENT)).splitlines():
        if _DROP_RULE.match(line) is None:
            continue
        for name in _VARIABLE.findall(line):
            if name in variables:
                guarded.add(variables[name])

    return guarded


class TestGuardedPorts(unittest.TestCase):
    def test_every_locally_bound_port_reaches_a_drop_rule(self) -> None:
        declared = _declared_ports()
        self.assertTrue(declared, f"{SERVICES} declares no local ports")

        unguarded = sorted(set(declared) - _guarded_keys())
        self.assertEqual(
            unguarded,
            [],
            "these ports are bound on the node but no guard rule drops a "
            "foreign source for them, so they answer everything that can route "
            f"to the node: {', '.join(f'{key} ({declared[key]})' for key in unguarded)}",
        )


if __name__ == "__main__":
    unittest.main()
