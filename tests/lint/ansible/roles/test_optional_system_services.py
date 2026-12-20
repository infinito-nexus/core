from __future__ import annotations

import unittest

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.opt_out import (
    OVERRIDABLE_PROVIDER_PREFIX,
    PER_APP_SERVICE_KEYS,
)
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

from . import PROJECT_ROOT

RULE = "optional-system-services"
ROLES_DIR = PROJECT_ROOT / "roles"


def system_service_keys() -> set[str]:
    registry = build_service_registry_from_roles_dir(ROLES_DIR)
    return {
        key
        for key, entry in registry.items()
        if isinstance(entry, dict)
        and str(entry.get("role", "")).startswith(OVERRIDABLE_PROVIDER_PREFIX)
        and "canonical" not in entry
    }


def _suppressed(lines: list[str], key: str) -> bool:
    spellings = (f"{key}:", f"'{key}':", f'"{key}":')
    return any(
        is_suppressed_at(lines, number, RULE)
        for number, line in enumerate(lines, 1)
        if line.strip().startswith(spellings)
    )


def service_blocks(document: object) -> list[dict]:
    """Args:
        document: a parsed meta/services.yml mapping or meta/variants.yml list.

    Returns:
        The services mappings the file declares: the file root of
        meta/services.yml, the ``services`` of every variant.
    """
    if isinstance(document, dict):
        return [document]
    if not isinstance(document, list):
        return []
    return [
        variant["services"]
        for variant in document
        if isinstance(variant, dict) and isinstance(variant.get("services"), dict)
    ]


def host_only_offenders(
    blocks: list[dict], lines: list[str], host_only: set[str]
) -> list[str]:
    """Args:
        blocks: the services mappings of one file, see service_blocks.
        lines: the same file's lines, for the suppression marker.
        host_only: the host-only system service keys.

    Returns:
        The host-only keys the file switches off with a literal false and no
        marker on any line declaring the key.
    """
    return sorted(
        key
        for key in host_only
        if any(
            isinstance(block.get(key), dict) and block[key].get("enabled") is False
            for block in blocks
        )
        and not _suppressed(lines, key)
    )


class TestOptionalSystemServices(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.system_keys = system_service_keys()
        cls.host_only = cls.system_keys - PER_APP_SERVICE_KEYS

    def test_every_per_app_key_is_provided_by_a_system_service_role(self) -> None:
        missing = sorted(PER_APP_SERVICE_KEYS - self.system_keys)
        self.assertFalse(
            missing,
            f"PER_APP_SERVICE_KEYS names keys no {OVERRIDABLE_PROVIDER_PREFIX}* "
            f"role provides: {missing}",
        )

    def test_host_only_keys_are_not_switched_off_per_role(self) -> None:
        offenders = {}
        for role_dir in sorted(ROLES_DIR.iterdir()):
            for meta_file in (ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS):
                path = role_dir / meta_file
                if not path.is_file():
                    continue
                blocks = service_blocks(load_yaml_any(str(path), default_if_missing={}))
                lines = read_text(str(path)).splitlines()
                keys = host_only_offenders(blocks, lines, self.host_only)
                if keys:
                    offenders[path.relative_to(PROJECT_ROOT)] = keys
        self.assertFalse(
            offenders,
            "Host-only system services are switched off in a role's meta; "
            "switch them off for the host by leaving it out of the provider's "
            "inventory group instead:\n"
            + "\n".join(f"  - {path}: {keys}" for path, keys in offenders.items()),
        )


class TestHostOnlyOffenders(unittest.TestCase):
    def _offenders(self, document: object, lines: list[str]) -> list[str]:
        return host_only_offenders(service_blocks(document), lines, {"hlth_runtime"})

    def test_a_literal_false_on_a_host_only_key_is_reported(self) -> None:
        services = {"hlth_runtime": {"enabled": False}}
        lines = ["hlth_runtime:", "  enabled: false"]
        self.assertEqual(self._offenders(services, lines), ["hlth_runtime"])

    def test_a_literal_false_in_a_variant_is_reported(self) -> None:
        variants = [
            {"services": {"hlth_runtime": {"enabled": True}}},
            {"services": {"hlth_runtime": {"enabled": False}}},
        ]
        lines = [
            "- services:",
            "    hlth_runtime:",
            "      enabled: true",
            "- services:",
            "    hlth_runtime:",
            "      enabled: false",
        ]
        self.assertEqual(self._offenders(variants, lines), ["hlth_runtime"])

    def test_a_per_app_key_is_never_reported(self) -> None:
        services = {"hlth_csp": {"enabled": False}}
        lines = ["hlth_csp:", "  enabled: false"]
        self.assertEqual(self._offenders(services, lines), [])

    def test_a_group_derived_flag_is_not_reported(self) -> None:
        flag = "{{ 'svc-ctl-hlth-runtime' in group_names }}"
        services = {"hlth_runtime": {"enabled": flag}}
        lines = ["hlth_runtime:", f'  enabled: "{flag}"']
        self.assertEqual(self._offenders(services, lines), [])

    def test_a_marker_suppresses_the_finding(self) -> None:
        services = {"hlth_runtime": {"enabled": False}}
        lines = [f"hlth_runtime: # nocheck: {RULE} -- probe sandbox", "  enabled: false"]
        self.assertEqual(self._offenders(services, lines), [])
