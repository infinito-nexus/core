# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError, AnsibleFilterError

from . import ComposeVolumesCase, call


class TestComposeVolumesServices(ComposeVolumesCase, unittest.TestCase):
    def test_none_applications_raises(self):
        with self.assertRaises(AnsibleFilterError):
            call(None, "app")  # type: ignore[arg-type]

    def test_non_dict_applications_raises(self):
        with self.assertRaises(AnsibleFilterError):
            call(["not-a-dict"], "app")  # type: ignore[arg-type]

    def test_empty_application_id_raises(self):
        apps = self._base_apps()
        with self.assertRaises(AnsibleFilterError):
            call(apps, "")  # type: ignore[arg-type]

    def test_unknown_application_id_raises(self):
        apps = self._base_apps()
        with self.assertRaises(AnsibleFilterError):
            call(apps, "missing-app")

    def test_renders_volumes_key_even_when_empty(self):
        apps = self._base_apps()
        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)
        self.assertEqual(data["volumes"], {})

    def test_database_enabled_not_shared_derives_database_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["mariadb"]["enabled"] = True
        apps["app"]["services"]["mariadb"]["shared"] = False

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertEqual(data["volumes"]["database"]["name"], "app_database")

    def test_database_enabled_shared_true_does_not_add_database_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["mariadb"]["enabled"] = True
        apps["app"]["services"]["mariadb"]["shared"] = True

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertNotIn("database", data["volumes"])

    def test_database_enabled_shared_null_treated_as_not_shared(self):
        apps = self._base_apps()
        apps["app"]["services"]["mariadb"]["enabled"] = True
        apps["app"]["services"]["mariadb"]["shared"] = None

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("database", data["volumes"])
        self.assertEqual(data["volumes"]["database"]["name"], "app_database")

    def test_redis_enabled_adds_redis_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["redis"]["enabled"] = True

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("redis", data["volumes"])
        self.assertEqual(data["volumes"]["redis"]["name"], "app_redis")

    def test_sso_oauth2_flavor_enabled_adds_redis_volume_when_redis_disabled(self):
        apps = self._base_apps()
        apps["app"]["services"]["redis"]["enabled"] = False
        apps["app"]["services"]["sso"]["enabled"] = True

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("redis", data["volumes"])
        self.assertEqual(data["volumes"]["redis"]["name"], "app_redis")

    def test_sso_oidc_flavor_does_not_add_redis_if_redis_disabled(self):
        apps = self._base_apps()
        apps["app"]["services"]["redis"]["enabled"] = False
        apps["app"]["services"]["sso"]["enabled"] = True
        apps["app"]["services"]["sso"]["flavor"] = "oidc"

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertNotIn("redis", data["volumes"])

    def test_sso_null_does_not_add_redis_if_redis_disabled(self):
        apps = self._base_apps()
        apps["app"]["services"]["redis"]["enabled"] = False
        apps["app"]["services"]["sso"]["enabled"] = None

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertNotIn("redis", data["volumes"])

    def test_extra_volumes_are_added(self):
        apps = self._base_apps()

        rendered = call(
            apps,
            "app",
            extra_volumes={"data": {"name": "pg_data_vol"}},
        )
        data = self._parse_yaml(rendered)

        self.assertIn("data", data["volumes"])
        self.assertEqual(data["volumes"]["data"]["name"], "pg_data_vol")

    def test_extra_volumes_override_auto(self):
        apps = self._base_apps()
        apps["app"]["services"]["redis"]["enabled"] = True

        rendered = call(
            apps,
            "app",
            extra_volumes={"redis": {"name": "custom_redis"}},
        )
        data = self._parse_yaml(rendered)

        self.assertEqual(data["volumes"]["redis"]["name"], "custom_redis")

    def test_extra_secret_without_name_gets_the_content_hashed_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two = Path(tmp) / "one.yaml", Path(tmp) / "two.yaml"
            one.write_text("as_token: one\n", encoding="utf-8")
            two.write_text("as_token: two\n", encoding="utf-8")
            secrets = self._parse_yaml(
                call(
                    self._base_apps(),
                    "app",
                    extra_secrets={
                        "cfg": {"file": str(one)},
                        "other": {"file": str(two)},
                        "named": {"name": "kept", "file": str(one)},
                    },
                )
            )["secrets"]

        self.assertEqual(secrets["cfg"]["file"], str(one))
        self.assertRegex(secrets["cfg"]["name"], r"^app_cfg_[0-9a-f]{8}$")
        self.assertRegex(secrets["other"]["name"], r"^app_other_[0-9a-f]{8}$")
        self.assertNotEqual(secrets["cfg"]["name"][-8:], secrets["other"]["name"][-8:])
        self.assertEqual(secrets["named"]["name"], "kept")

    def test_config_with_an_empty_source_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "__init__.py"
            empty.write_text("", encoding="utf-8")
            apps = self._base_apps()
            apps["app"]["volumes"] = {
                "pkg_init": {
                    "type": "config",
                    "source": str(empty),
                    "mounts": [{"service": "app", "target": "/app/pkg/__init__.py"}],
                }
            }
            with self.assertRaisesRegex(AnsibleError, "empty source"):
                call(apps, "app")

    def test_database_enabled_not_shared_shared_provider_name_used_when_present(self):
        apps = self._base_apps()
        apps["app"]["services"]["mariadb"]["enabled"] = True
        apps["app"]["services"]["mariadb"]["shared"] = True
        apps["svc-db-mariadb"] = {"services": {"mariadb": {"name": "mariadb-central"}}}

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertNotIn("database", data["volumes"])

    def test_database_simultaneous_postgres_and_mariadb_raises(self):
        apps = self._base_apps()
        apps["app"]["services"]["mariadb"] = {"enabled": True, "shared": False}
        apps["app"]["services"]["postgres"] = {"enabled": True, "shared": False}
        with self.assertRaisesRegex(
            AnsibleFilterError,
            "Simultaneous postgres \\+ mariadb",
        ):
            call(apps, "app")

    def test_seaweedfs_enabled_not_shared_adds_seaweedfs_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["seaweedfs"] = {"enabled": True, "shared": False}

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("seaweedfs", data["volumes"])
        self.assertEqual(data["volumes"]["seaweedfs"]["name"], "app_seaweedfs")

    def test_seaweedfs_enabled_shared_true_does_not_add_seaweedfs_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["seaweedfs"] = {"enabled": True, "shared": True}

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertNotIn("seaweedfs", data["volumes"])

    def test_minio_enabled_not_shared_adds_minio_volume(self):
        apps = self._base_apps()
        apps["app"]["services"]["minio"] = {"enabled": True, "shared": False}

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("minio", data["volumes"])
        self.assertEqual(data["volumes"]["minio"]["name"], "app_minio")

    def test_objstore_engines_disabled_add_no_volumes(self):
        apps = self._base_apps()
        apps["app"]["services"]["seaweedfs"] = {"enabled": False, "shared": False}
        apps["app"]["services"]["minio"] = {"enabled": False, "shared": False}

        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertEqual(data["volumes"], {})

    def test_extra_volume_with_none_name_serializes_to_null(self):
        apps = self._base_apps()

        rendered = call(
            apps,
            "app",
            extra_volumes={"data": {"name": None}},
        )
        data = self._parse_yaml(rendered)

        self.assertIsNone(data["volumes"]["data"]["name"])


if __name__ == "__main__":
    unittest.main()
