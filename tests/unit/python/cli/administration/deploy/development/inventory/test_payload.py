# covers: ansible.cfg meta/distros.yml
"""Unit tests for `cli.administration.deploy.development.inventory.payload`."""

from __future__ import annotations

import unittest
from typing import ClassVar
from unittest.mock import MagicMock, patch

from cli.administration.deploy.development.inventory import (
    _bake_overrides,
    _resolve_variant_payloads,
)


class TestResolveVariantPayloads(unittest.TestCase):
    @patch(
        "cli.administration.deploy.development.inventory.payload.get_variant_overrides_only",
        autospec=True,
    )
    def test_app_without_meta_collapses_to_variant_zero_payload(
        self, get_overrides_mock: MagicMock
    ) -> None:
        get_overrides_mock.return_value = {"web-app-foo": [{}]}

        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["web-app-foo"],
            active_variants={},
        )
        self.assertEqual(resolved, {"web-app-foo": {}})

    @patch(
        "cli.administration.deploy.development.inventory.payload.get_variant_overrides_only",
        autospec=True,
    )
    def test_active_variants_picks_named_variant(
        self, get_overrides_mock: MagicMock
    ) -> None:
        get_overrides_mock.return_value = {
            "web-app-multi": [{"variant": 0}, {"variant": 1}],
        }
        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["web-app-multi"],
            active_variants={"web-app-multi": 1},
        )
        self.assertEqual(resolved, {"web-app-multi": {"variant": 1}})

    @patch(
        "cli.administration.deploy.development.inventory.payload.get_variant_overrides_only",
        autospec=True,
    )
    def test_out_of_range_index_falls_back_to_variant_zero(
        self, get_overrides_mock: MagicMock
    ) -> None:
        get_overrides_mock.return_value = {
            "web-app-multi": [{"variant": 0}, {"variant": 1}],
        }
        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["web-app-multi"],
            active_variants={"web-app-multi": 99},
        )
        self.assertEqual(resolved, {"web-app-multi": {"variant": 0}})


@patch(
    "cli.administration.deploy.development.inventory.payload.build_service_registry_from_roles_dir",
    autospec=True,
    return_value={"docs": {"role": "web-app-docs"}},
)
@patch(
    "cli.administration.deploy.development.inventory.payload.get_variant_overrides_only",
    autospec=True,
)
class TestGuideEdgeBake(unittest.TestCase):
    OVERRIDES: ClassVar[dict] = {
        "svc-db-postgres": [{"services": {"docs": {"enabled": True}, "tor": {}}}],
        "web-app-docs": [{}],
    }

    def test_an_edge_to_an_undeployed_guide_host_is_not_baked(
        self, get_overrides_mock: MagicMock, _registry: MagicMock
    ) -> None:
        get_overrides_mock.return_value = self.OVERRIDES
        resolved = _resolve_variant_payloads(
            roles_dir="/roles", include=["svc-db-postgres"], active_variants={}
        )
        self.assertEqual(resolved, {"svc-db-postgres": {"services": {"tor": {}}}})

    def test_the_edge_stays_while_the_round_deploys_the_guide_host(
        self, get_overrides_mock: MagicMock, _registry: MagicMock
    ) -> None:
        get_overrides_mock.return_value = self.OVERRIDES
        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["svc-db-postgres", "web-app-docs"],
            active_variants={},
        )
        self.assertEqual(
            resolved["svc-db-postgres"]["services"]["docs"], {"enabled": True}
        )


@patch(
    "cli.administration.deploy.development.inventory.payload.build_service_registry_from_roles_dir",
    autospec=True,
    return_value={
        "docs": {"role": "web-app-docs"},
        "semaphore": {"role": "web-app-semaphore"},
    },
)
@patch(
    "cli.administration.deploy.development.inventory.payload.get_variant_overrides_only",
    autospec=True,
)
class TestSemaphoreEdgeBake(unittest.TestCase):
    OVERRIDES: ClassVar[dict] = {
        "web-app-chess": [
            {
                "services": {
                    "docs": {"enabled": True},
                    "semaphore": {"enabled": True},
                    "tor": {},
                }
            }
        ],
        "web-app-docs": [{}],
        "web-app-semaphore": [{}],
    }

    def test_an_edge_to_an_undeployed_semaphore_is_not_baked(
        self, get_overrides_mock: MagicMock, _registry: MagicMock
    ) -> None:
        get_overrides_mock.return_value = self.OVERRIDES
        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["web-app-chess", "web-app-docs"],
            active_variants={},
        )
        self.assertEqual(
            resolved["web-app-chess"],
            {"services": {"docs": {"enabled": True}, "tor": {}}},
        )

    def test_the_edge_stays_while_the_round_deploys_semaphore(
        self, get_overrides_mock: MagicMock, _registry: MagicMock
    ) -> None:
        get_overrides_mock.return_value = self.OVERRIDES
        resolved = _resolve_variant_payloads(
            roles_dir="/roles",
            include=["web-app-chess", "web-app-semaphore"],
            active_variants={},
        )
        self.assertEqual(
            resolved["web-app-chess"],
            {"services": {"semaphore": {"enabled": True}, "tor": {}}},
        )


class TestBakeOverrides(unittest.TestCase):
    def test_user_supplied_applications_override_wins_over_variant_payload(self):
        baked = _bake_overrides(
            base_overrides={
                "STORAGE_CONSTRAINED": False,
                "RUNTIME": "dev",
                "applications": {
                    "web-app-foo": {"feature_flag": True},
                },
            },
            variant_payloads={
                "web-app-foo": {"feature_flag": False, "image": "v1"},
            },
        )
        self.assertEqual(
            baked["applications"]["web-app-foo"],
            {"feature_flag": True, "image": "v1"},
        )

    def test_user_supplied_services_merge_into_the_variant_services(self):
        baked = _bake_overrides(
            base_overrides={
                "applications": {
                    "web-app-foo": {
                        "services": {
                            "quality-check": {"scan": True},
                            "proxy": {"version": "local"},
                        },
                    },
                },
            },
            variant_payloads={
                "web-app-foo": {
                    "services": {
                        "docs": {"enabled": True},
                        "quality-check": {"access": "anonymous"},
                        "sso": {"enabled": False},
                    },
                },
            },
        )
        self.assertEqual(
            baked["applications"]["web-app-foo"]["services"],
            {
                "docs": {"enabled": True},
                "quality-check": {"access": "anonymous", "scan": True},
                "sso": {"enabled": False},
                "proxy": {"version": "local"},
            },
        )

    def test_no_variant_payloads_yields_unchanged_base(self):
        base = {"STORAGE_CONSTRAINED": False, "RUNTIME": "dev"}
        baked = _bake_overrides(base_overrides=base, variant_payloads={})
        self.assertEqual(baked, base)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
