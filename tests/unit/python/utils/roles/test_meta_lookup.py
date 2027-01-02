# covers: meta/categories.yml meta/distros.yml roles/**
"""Unit tests for utils.roles.meta_lookup.

Covers:
  * service role with run_after / lifecycle on its primary entity;
  * multi-entity role where the primary entity is a metadata-only holder;
  * absent run_after (returns []);
  * absent lifecycle (returns None);
  * malformed meta/services.yml (raises a clear error).
"""

from __future__ import annotations

import textwrap
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.roles.devices import get_role_requires_devices
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import (
    MetaServicesShapeError,
    get_role_architectures,
    get_role_built_services,
    get_role_lifecycle,
    get_role_placement,
    get_role_run_after,
    get_role_skip,
    iter_roles_with_placement,
    stays_on_manager,
)


class _RoleFixtures:
    def __init__(self, root: Path):
        self.root = root

    def write(self, role_name: str, body: str) -> Path:
        role_dir = self.root / role_name
        (role_dir / "meta").mkdir(parents=True, exist_ok=True)
        path = role_dir / ROLE_FILE_META_SERVICES
        path.write_text(textwrap.dedent(body).lstrip("\n"), encoding="utf-8")
        return role_dir


class TestMetaLookup(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fx = _RoleFixtures(Path(self.tmp.name))

    def test_service_role_with_run_after_and_lifecycle(self) -> None:
        role_dir = self.fx.write(
            "web-app-gitea",
            """
            gitea:
              image: gitea/gitea
              run_after:
                - svc-db-postgres
                - web-app-keycloak
              lifecycle: stable
            """,
        )

        self.assertEqual(
            get_role_run_after(role_dir, role_name="web-app-gitea"),
            ["svc-db-postgres", "web-app-keycloak"],
        )
        self.assertEqual(
            get_role_lifecycle(role_dir, role_name="web-app-gitea"),
            "stable",
        )

    def test_multi_entity_metadata_only_primary_holder(self) -> None:
        role_dir = self.fx.write(
            "web-app-bluesky",
            """
            bluesky:
              run_after:
                - web-app-keycloak
              lifecycle: alpha
            api:
              ports:
                local:
                  http: 8030
            web:
              ports:
                local:
                  http: 8031
            """,
        )

        self.assertEqual(
            get_role_run_after(role_dir, role_name="web-app-bluesky"),
            ["web-app-keycloak"],
        )
        self.assertEqual(
            get_role_lifecycle(role_dir, role_name="web-app-bluesky"),
            "alpha",
        )

    def test_returns_empty_list_when_run_after_absent(self) -> None:
        role_dir = self.fx.write(
            "web-app-yourls",
            """
            yourls:
              lifecycle: beta
            """,
        )
        self.assertEqual(
            get_role_run_after(role_dir, role_name="web-app-yourls"),
            [],
        )

    def test_returns_none_when_lifecycle_absent(self) -> None:
        role_dir = self.fx.write(
            "web-app-yourls",
            """
            yourls:
              run_after:
                - svc-db-postgres
            """,
        )
        self.assertIsNone(get_role_lifecycle(role_dir, role_name="web-app-yourls"))

    def test_returns_empty_when_services_file_missing(self) -> None:
        role_dir = self.fx.root / "dsk-something"
        role_dir.mkdir(parents=True)
        self.assertEqual(
            get_role_run_after(role_dir, role_name="dsk-something"),
            [],
        )
        self.assertIsNone(get_role_lifecycle(role_dir, role_name="dsk-something"))

    def test_malformed_yaml_raises_clear_error(self) -> None:
        role_dir = self.fx.root / "web-app-broken"
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / ROLE_FILE_META_SERVICES).write_text(
            "key: value\n:foo: ]invalid[\n  - not\n", encoding="utf-8"
        )
        with self.assertRaises(MetaServicesShapeError):
            get_role_run_after(role_dir, role_name="web-app-broken")

    def test_non_dict_root_raises_clear_error(self) -> None:
        role_dir = self.fx.root / "web-app-listroot"
        (role_dir / "meta").mkdir(parents=True)
        (role_dir / ROLE_FILE_META_SERVICES).write_text(
            "- this\n- is\n- a list\n", encoding="utf-8"
        )
        with self.assertRaises(MetaServicesShapeError):
            get_role_lifecycle(role_dir, role_name="web-app-listroot")

    def test_placement_manager_is_returned(self) -> None:
        role_dir = self.fx.write(
            "svc-registry-cache",
            """
            cache:
              placement: manager
            """,
        )
        self.assertEqual(
            get_role_placement(role_dir, role_name="svc-registry-cache"),
            "manager",
        )

    def test_placement_absent_returns_none(self) -> None:
        role_dir = self.fx.write(
            "web-app-yourls",
            """
            yourls:
              lifecycle: beta
            """,
        )
        self.assertIsNone(get_role_placement(role_dir, role_name="web-app-yourls"))

    def test_a_service_bound_to_the_stack_host_or_a_manager_reaches_no_worker(
        self,
    ) -> None:
        for number, (entry, stays) in enumerate(
            (
                ("placement: manager", True),
                ("stack_host: true", True),
                ("stack_host: false", False),
                ("stack_host: \"{{ 'path' | length > 0 }}\"", False),
                ("placement: worker", False),
                ("lifecycle: beta", False),
            )
        ):
            with self.subTest(entry=entry):
                name = f"web-svc-relay{number}"
                role = self.fx.write(
                    name, f"relay{number}:\n  {entry}\nbeside:\n  stack_host: true\n"
                )
                self.assertEqual(stays_on_manager(role, role_name=name), stays)

    def test_iter_roles_with_placement_filters_correctly(self) -> None:
        self.fx.write(
            "svc-registry-cache",
            "cache:\n  placement: manager\n",
        )
        self.fx.write(
            "svc-registry-docker",
            "docker:\n  placement: manager\n",
        )
        self.fx.write(
            "svc-prx-openresty",
            "openresty:\n  placement: manager\n",
        )
        self.fx.write(
            "web-app-yourls",
            "yourls:\n  lifecycle: beta\n",
        )
        self.fx.write(
            "web-app-only-worker",
            "only-worker:\n  placement: worker\n",
        )

        managers = iter_roles_with_placement("manager", roles_dir=self.fx.root)
        self.assertEqual(
            managers,
            ["svc-prx-openresty", "svc-registry-cache", "svc-registry-docker"],
        )

    def test_iter_roles_with_placement_empty_placement_returns_empty(
        self,
    ) -> None:
        self.fx.write(
            "svc-registry-cache",
            "cache:\n  placement: manager\n",
        )
        self.assertEqual(
            iter_roles_with_placement("", roles_dir=self.fx.root),
            [],
        )

    def test_iter_roles_with_placement_missing_roles_dir(self) -> None:
        self.assertEqual(
            iter_roles_with_placement(
                "manager", roles_dir=self.fx.root / "does-not-exist"
            ),
            [],
        )

    def test_skip_returns_disabled_modes(self) -> None:
        role_dir = self.fx.write(
            "svc-storage-nfs-client",
            """
            nfs-client:
              modes:
                compose:
                  enabled: false
                swarm:
                  enabled: false
            """,
        )
        self.assertEqual(
            get_role_skip(role_dir, role_name="svc-storage-nfs-client"),
            ["compose", "swarm"],
        )

    def test_skip_absent_modes_returns_empty(self) -> None:
        role_dir = self.fx.write(
            "web-app-yourls",
            """
            yourls:
              lifecycle: beta
            """,
        )
        self.assertEqual(get_role_skip(role_dir, role_name="web-app-yourls"), [])

    def test_partial_modes_default_enabled(self) -> None:
        role_dir = self.fx.write(
            "web-app-yourls",
            """
            yourls:
              modes:
                compose:
                  enabled: true
            """,
        )
        self.assertEqual(get_role_skip(role_dir, role_name="web-app-yourls"), [])

    def test_modes_enabled_non_bool_raises(self) -> None:
        role_dir = self.fx.write(
            "web-app-broken",
            """
            broken:
              modes:
                compose:
                  enabled: maybe
            """,
        )
        with self.assertRaises(MetaServicesShapeError):
            get_role_skip(role_dir, role_name="web-app-broken")


class TestRoleArchitectures(unittest.TestCase):
    """``meta/services.yml`` narrows which hardware a role can deploy on."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.fx = _RoleFixtures(Path(self._tmp.name))
        self.addCleanup(self._tmp.cleanup)

    def test_a_declared_subset_is_returned(self) -> None:
        role_dir = self.fx.write(
            "web-app-amd-only",
            """
            amd-only:
              architectures:
                - amd64
            """,
        )
        self.assertEqual(
            get_role_architectures(role_dir, role_name="web-app-amd-only"),
            ["amd64"],
        )

    def test_no_declaration_means_the_role_takes_whatever_the_run_assigns(
        self,
    ) -> None:
        role_dir = self.fx.write(
            "web-app-open",
            """
            open:
              lifecycle: beta
            """,
        )
        self.assertEqual(get_role_architectures(role_dir, role_name="web-app-open"), [])

    def test_a_missing_services_file_means_no_declaration(self) -> None:
        role_dir = Path(self._tmp.name) / "web-app-bare"
        (role_dir / "meta").mkdir(parents=True, exist_ok=True)
        self.assertEqual(get_role_architectures(role_dir, role_name="web-app-bare"), [])

    def test_an_unknown_architecture_raises(self) -> None:
        role_dir = self.fx.write(
            "web-app-typo",
            """
            typo:
              architectures:
                - amd65
            """,
        )
        with self.assertRaises(MetaServicesShapeError):
            get_role_architectures(role_dir, role_name="web-app-typo")

    def test_an_empty_list_raises_instead_of_dropping_every_row(self) -> None:
        role_dir = self.fx.write(
            "web-app-empty",
            """
            empty:
              architectures: []
            """,
        )
        with self.assertRaises(MetaServicesShapeError):
            get_role_architectures(role_dir, role_name="web-app-empty")


class TestRoleBuiltServices(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.fx = _RoleFixtures(Path(self._tmp.name))
        self.addCleanup(self._tmp.cleanup)

    def test_only_the_services_with_a_custom_build_are_named(self) -> None:
        role_dir = self.fx.write(
            "web-app-built",
            """
            built:
              image: debian
              custom: true
            sidecar:
              image: nginx
            """,
        )
        self.assertEqual(
            get_role_built_services(role_dir, role_name="web-app-built"), ["built"]
        )

    def test_a_role_that_pulls_every_image_builds_none(self) -> None:
        role_dir = self.fx.write(
            "web-app-pulled",
            """
            pulled:
              image: nginx
              custom: false
            """,
        )
        self.assertEqual(
            get_role_built_services(role_dir, role_name="web-app-pulled"), []
        )


class TestRoleRequiresDevices(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.fx = _RoleFixtures(Path(self._tmp.name))
        self.addCleanup(self._tmp.cleanup)

    def _declare(self, value: str) -> Path:
        """Args:
            value: the YAML text of ``requires_devices`` on the primary entity.

        Returns:
            The fixture role directory.
        """
        return self.fx.write(
            "svc-virt-box",
            f"""
            box:
              requires_devices: {value}
            """,
        )

    def test_declared_devices_are_returned_in_order(self) -> None:
        role_dir = self._declare("[/dev/kvm, /dev/net/tun]")
        self.assertEqual(
            get_role_requires_devices(role_dir, role_name="svc-virt-box"),
            ["/dev/kvm", "/dev/net/tun"],
        )

    def test_no_declaration_needs_no_device(self) -> None:
        role_dir = self.fx.write(
            "svc-virt-box",
            """
            box:
              lifecycle: alpha
            """,
        )
        self.assertEqual(
            get_role_requires_devices(role_dir, role_name="svc-virt-box"), []
        )

    def test_a_declaration_off_the_primary_entity_is_not_read(self) -> None:
        role_dir = self.fx.write(
            "svc-virt-box",
            """
            box:
              lifecycle: alpha
            sidecar:
              requires_devices: [/dev/kvm]
            """,
        )
        self.assertEqual(
            get_role_requires_devices(role_dir, role_name="svc-virt-box"), []
        )

    def test_a_malformed_declaration_raises(self) -> None:
        malformed = {
            "a scalar": "/dev/kvm",
            "an empty list": "[]",
            "a mapping": "{kvm: /dev/kvm}",
            "a relative path": "[dev/kvm]",
            "a path outside /dev": "[/etc/passwd]",
            "a path that climbs out of /dev": "[/dev/../etc/shadow]",
            "a trailing slash": "[/dev/kvm/]",
            "the bare /dev": "[/dev]",
            "a duplicate": "[/dev/kvm, /dev/kvm]",
            "a number": "[42]",
            "a shell word": '["/dev/kvm; true"]',
        }
        for label, value in malformed.items():
            with self.subTest(label), self.assertRaises(MetaServicesShapeError):
                get_role_requires_devices(
                    self._declare(value), role_name="svc-virt-box"
                )


if __name__ == "__main__":
    unittest.main()
