from __future__ import annotations

import copy
import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import iter_project_files
from utils.networks.wireguard_provider import APPLICATION_ID, violations
from utils.networks.wireguard_provider_roles import scope_role_refusals
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT, ROLES_DIR, load_role_meta

EXAMPLES = PROJECT_ROOT / "inventories" / "examples"
PLACEHOLDER_KEY = "A" * 43 + "="


def _merged(base: Any, override: Any) -> Any:
    if isinstance(base, Mapping) and isinstance(override, Mapping):
        merged = dict(base)
        for key, value in override.items():
            merged[key] = _merged(base.get(key), value)
        return merged
    return copy.deepcopy(override)


def _context() -> dict[str, Any]:
    networks = load_role_meta(PROJECT_ROOT / "group_vars" / "all" / "08_networks.yml")
    internal = (
        NativeEnvironment()
        .from_string(networks["NETWORK_INTERNAL_CIDRS"])
        .render(**networks)
    )
    declared = load_role_meta(ROLES_DIR / APPLICATION_ID / ROLE_FILE_VARS_MAIN)
    return {
        "interface": declared["WIREGUARD_PROVIDER_INTERFACE"],
        "mesh_pool": networks["NETWORK_MESH_POOL"],
        "internal_cidrs": list(internal),
        "dns_port": int(networks["NETWORK_DNS_PORT"]),
    }


def _role_subnets(profile: Any) -> dict[str, Any]:
    scope = profile.get("scope") if isinstance(profile, Mapping) else None
    roles = scope.get("roles") if isinstance(scope, Mapping) else None
    subnets = {}
    for role in roles if isinstance(roles, list) else []:
        local = (
            load_role_meta(ROLES_DIR / str(role) / ROLE_FILE_META_NETWORKS) or {}
        ).get("local")
        subnets[str(role)] = local.get("subnet") if isinstance(local, Mapping) else None
    return subnets


def findings(
    profile: Any,
    private_key: Any = PLACEHOLDER_KEY,
    meshes: Mapping[str, Any] | None = None,
) -> list[str]:
    subnets = _role_subnets(profile)
    return violations(
        profile,
        private_key=private_key,
        preshared_key="",
        meshes=dict(meshes or {}),
        role_subnets=subnets,
        role_refusals=scope_role_refusals(subnets),
        **_context(),
    )


def _own(document: Any) -> Mapping[str, Any]:
    applications = (
        document.get("applications") if isinstance(document, Mapping) else None
    )
    own = (
        applications.get(APPLICATION_ID) if isinstance(applications, Mapping) else None
    )
    return own if isinstance(own, Mapping) else {}


def _blocks(base: Mapping[str, Any]) -> Iterator[tuple[str, Any, Any, dict[str, Any]]]:
    role = ROLES_DIR / APPLICATION_ID
    yield ROLE_FILE_META_NETWORKS, base, "", {}
    variants = load_role_meta(role / ROLE_FILE_META_VARIANTS)
    for index, variant in enumerate(variants if isinstance(variants, list) else []):
        override = ((variant or {}).get("networks") or {}).get("provider")
        if isinstance(override, Mapping):
            yield f"{ROLE_FILE_META_VARIANTS}[{index}]", _merged(base, override), "", {}
    prefix = EXAMPLES.as_posix() + "/"
    for path in iter_project_files(extensions=(".yml", ".yaml")):
        if not Path(path).as_posix().startswith(prefix):
            continue
        own = _own(load_role_meta(Path(path)))
        override = (own.get("networks") or {}).get("provider")
        if not isinstance(override, Mapping):
            continue
        credential = ((own.get("secrets") or {}).get("credentials") or {}).get(
            "provider_private_key", ""
        )
        meshes = {
            entry.get("name"): entry
            for entry in (own.get("networks") or {}).get("interfaces") or []
            if isinstance(entry, Mapping)
        }
        key = credential if isinstance(credential, str) else PLACEHOLDER_KEY
        rel = Path(path).relative_to(PROJECT_ROOT).as_posix()
        yield rel, _merged(base, override), key, meshes


def _shipped() -> Mapping[str, Any]:
    return load_role_meta(ROLES_DIR / APPLICATION_ID / ROLE_FILE_META_NETWORKS)[
        "provider"
    ]


def _clean() -> dict[str, Any]:
    return _merged(
        _shipped(),
        {
            "enabled": True,
            "address": "10.150.20.30/32",
            "public_key": PLACEHOLDER_KEY,
            "endpoint": {"host": "vpn.example.org", "port": 1637},
            "dns": ["10.128.0.1"],
            "scope": {
                "roles": [],
                "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
            },
            "forwards": [
                {
                    "port": 51413,
                    "protocol": "tcp",
                    "target": "192.168.243.10",
                    "target_port": 51413,
                }
            ],
            "lan_ports": [{"port": 8080, "protocol": "tcp"}],
            "lan_egress": [
                {"address": "192.168.1.20", "port": 8123, "protocol": "tcp"}
            ],
            "mesh": [
                {"mesh": "wg0", "host": "central", "port": 4000, "protocol": "tcp"}
            ],
        },
    )


MESHES = {
    "wg0": {"name": "wg0", "peers": [{"host": "central", "address": "10.100.0.1"}]}
}


class TestWireguardProviderProfile(unittest.TestCase):
    def test_every_shipped_block_is_clean(self) -> None:
        for source, profile, key, meshes in _blocks(_shipped()):
            with self.subTest(source=source):
                self.assertEqual([], findings(profile, key, meshes), source)

    def test_the_lint_catches_what_it_guards(self) -> None:
        self.assertEqual(
            [], findings(_clean(), meshes=MESHES), "the base must be clean"
        )

        def case(**override) -> dict[str, Any]:
            return _merged(_clean(), override)

        missing = _clean()
        del missing["lan_egress"]
        unscoped = {
            "scope": {"roles": [], "bridges": []},
            "lan_egress": [],
            "lan_ports": [],
        }
        cases = {
            "unknown-key": (case(scope={"host": True}), PLACEHOLDER_KEY, MESHES),
            "missing-key": (missing, PLACEHOLDER_KEY, MESHES),
            "ipv6": (case(allowed_ips=["0.0.0.0/0", "::/0"]), PLACEHOLDER_KEY, MESHES),
            "malformed-key": (case(public_key="not-a-key"), PLACEHOLDER_KEY, MESHES),
            "no-private-key": (_clean(), "", MESHES),
            "endpoint-port": (case(endpoint={"port": 70000}), PLACEHOLDER_KEY, MESHES),
            "scope-subnet": (
                case(
                    scope={"bridges": [{"name": "agentbr0", "subnet": "10.100.3.0/24"}]}
                ),
                PLACEHOLDER_KEY,
                MESHES,
            ),
            "scope-without-dns": (case(dns=[]), PLACEHOLDER_KEY, MESHES),
            "dns-outside-allowed": (
                case(allowed_ips=["10.64.0.0/16"]),
                PLACEHOLDER_KEY,
                MESHES,
            ),
            "forward-outside-scope": (
                case(
                    forwards=[
                        {
                            "port": 1,
                            "protocol": "tcp",
                            "target": "192.168.9.9",
                            "target_port": 1,
                        }
                    ]
                ),
                PLACEHOLDER_KEY,
                MESHES,
            ),
            "lan-egress-dns": (
                case(
                    lan_egress=[
                        {"address": "192.168.1.1", "port": 53, "protocol": "udp"}
                    ]
                ),
                PLACEHOLDER_KEY,
                MESHES,
            ),
            "allowlist-without-scope": (case(**unscoped), PLACEHOLDER_KEY, MESHES),
            "shared-net-role": (
                case(scope={"roles": ["web-app-nextcloud"]}),
                PLACEHOLDER_KEY,
                MESHES,
            ),
            "mesh-without-peer": (_clean(), PLACEHOLDER_KEY, {}),
            "mesh-named-like-provider": (
                case(mesh=[]),
                PLACEHOLDER_KEY,
                {"wg-provider": MESHES["wg0"]},
            ),
        }
        for name, (profile, key, meshes) in cases.items():
            with self.subTest(case=name):
                self.assertTrue(findings(profile, key, meshes), name)


if __name__ == "__main__":
    unittest.main()
