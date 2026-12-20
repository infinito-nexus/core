# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import unittest
import unittest.mock as mock

from . import DIR_VAR_LIB, ComposeVolumesCase, call


class TestComposeVolumesStorage(ComposeVolumesCase, unittest.TestCase):
    def test_swarm_nfs_opt_in_renders_driver_opts(self):
        apps = self._base_apps()
        rendered = call(
            apps,
            "app",
            extra_volumes={"images": {"name": "app_images", "nfs": True}},
            deployment_mode="swarm",
            storage={
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        )
        data = self._parse_yaml(rendered)

        vol = data["volumes"]["images"]
        self.assertEqual(vol["name"], "app_images")
        self.assertEqual(vol["driver"], "local")
        self.assertEqual(vol["driver_opts"]["type"], "none")
        self.assertEqual(vol["driver_opts"]["o"], "bind")
        self.assertEqual(vol["driver_opts"]["device"], f"{DIR_VAR_LIB}/app_images")
        self.assertNotIn("nfs", vol)

    def test_swarm_nfs_false_opt_out_stays_plain_local_volume(self):
        apps = self._base_apps()
        rendered = call(
            apps,
            "app",
            extra_volumes={
                "repositories": {"name": "app_repositories", "nfs": False},
                "shared": {"name": "app_shared"},
            },
            deployment_mode="swarm",
            storage={
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        )
        data = self._parse_yaml(rendered)

        repositories = data["volumes"]["repositories"]
        self.assertEqual(repositories, {"name": "app_repositories"})
        shared = data["volumes"]["shared"]
        self.assertEqual(shared["driver"], "local")
        self.assertEqual(shared["driver_opts"]["device"], f"{DIR_VAR_LIB}/app_shared")

    def test_swarm_nfs_false_opt_out_from_meta_volumes(self):
        apps = self._base_apps()
        apps["app"]["volumes"] = {
            "repositories": {
                "type": "volume",
                "name": "app_repositories",
                "nfs": False,
                "mounts": [{"service": "gitaly", "target": "/home/git/repositories"}],
            },
            "shared": {
                "type": "volume",
                "name": "app_shared",
                "mounts": [{"service": "web", "target": "/srv/app/shared"}],
            },
        }
        rendered = call(
            apps,
            "app",
            deployment_mode="swarm",
            storage={
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        )
        data = self._parse_yaml(rendered)

        self.assertEqual(data["volumes"]["repositories"], {"name": "app_repositories"})
        self.assertIn("driver_opts", data["volumes"]["shared"])

    def test_swarm_meta_nfs_false_survives_extra_volume_with_same_key(self):
        apps = self._base_apps()
        apps["app"]["volumes"] = {
            "scratch": {
                "type": "volume",
                "name": "app_scratch",
                "nfs": False,
                "mounts": [{"service": "recorder", "target": "/tmp"}],
            },
            "shared_tmp": {
                "type": "volume",
                "name": "app_shared_tmp",
                "mounts": [{"service": "board", "target": "/tmp"}],
            },
        }
        swarm_nfs = {
            "deployment_mode": "swarm",
            "storage": {
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        }
        stack = self._parse_yaml(
            call(
                apps,
                "app",
                extra_volumes={
                    "scratch": {"name": "app_scratch"},
                    "shared_tmp": {"name": "app_shared_tmp"},
                },
                **swarm_nfs,
            )
        )
        prep = self._parse_yaml(call(apps, "app", **swarm_nfs))

        self.assertEqual(stack["volumes"]["scratch"], {"name": "app_scratch"})
        self.assertEqual(stack["volumes"]["scratch"], prep["volumes"]["scratch"])
        self.assertEqual(
            stack["volumes"]["shared_tmp"]["driver_opts"]["device"],
            f"{DIR_VAR_LIB}/app_shared_tmp",
        )
        self.assertEqual(stack["volumes"]["shared_tmp"], prep["volumes"]["shared_tmp"])

    def test_swarm_nfs_dict_value_keeps_rewrite(self):
        apps = self._base_apps()
        apps["app"]["volumes"] = {
            "data": {
                "type": "volume",
                "name": "app_data",
                "nfs": {"uid": 1000, "gid": 1000, "mode": "0750"},
                "mounts": [{"service": "web", "target": "/data"}],
            },
        }
        rendered = call(
            apps,
            "app",
            deployment_mode="swarm",
            storage={
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        )
        data = self._parse_yaml(rendered)

        vol = data["volumes"]["data"]
        self.assertEqual(vol["driver_opts"]["device"], f"{DIR_VAR_LIB}/app_data")
        self.assertNotIn("nfs", vol)
        self.assertEqual(
            vol["x-infinito-nfs"], {"uid": 1000, "gid": 1000, "mode": "0750"}
        )

    def test_compose_mode_nfs_false_leaves_no_nfs_key(self):
        apps = self._base_apps()
        rendered = call(
            apps,
            "app",
            extra_volumes={"repositories": {"name": "app_repositories", "nfs": False}},
            deployment_mode="compose",
            storage={"backend": "local"},
        )
        data = self._parse_yaml(rendered)

        self.assertEqual(data["volumes"]["repositories"], {"name": "app_repositories"})

    def test_swarm_pinned_role_stays_node_local(self):
        apps = self._base_apps()
        with mock.patch(
            "utils.roles.meta_lookup.get_role_placement",
            return_value="manager",
        ):
            rendered = call(
                apps,
                "app",
                extra_volumes={
                    "images": {"name": "app_images"},
                    "data": {"name": "app_data"},
                },
                deployment_mode="swarm",
                storage={
                    "backend": "nfs",
                    "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
                },
            )
        data = self._parse_yaml(rendered)

        self.assertNotIn("driver_opts", data["volumes"]["images"])
        self.assertNotIn("driver_opts", data["volumes"]["data"])

    def test_compose_mode_ignores_nfs_flag(self):
        apps = self._base_apps()
        rendered = call(
            apps,
            "app",
            extra_volumes={"images": {"name": "app_images", "nfs": True}},
            deployment_mode="compose",
            storage={
                "backend": "nfs",
                "nfs": {"server": "10.0.0.20", "export_base": "/srv/nfs"},
            },
        )
        data = self._parse_yaml(rendered)

        self.assertNotIn("driver_opts", data["volumes"]["images"])
        self.assertNotIn("nfs", data["volumes"]["images"])

    def test_swarm_local_backend_ignores_nfs_flag(self):
        apps = self._base_apps()
        rendered = call(
            apps,
            "app",
            extra_volumes={"images": {"name": "app_images", "nfs": True}},
            deployment_mode="swarm",
            storage={"backend": "local"},
        )
        data = self._parse_yaml(rendered)

        self.assertNotIn("driver_opts", data["volumes"]["images"])
        self.assertNotIn("nfs", data["volumes"]["images"])

    def test_config_with_all_mounts_gated_off_is_not_declared(self):
        apps = self._base_apps()
        apps["app"]["volumes"] = {
            "auth_ldap": {
                "type": "config",
                "source": "/opt/compose/app/volumes/auth_ldap.xml",
                "mounts": [
                    {
                        "service": "backend",
                        "target": "/etc/auth_ldap.xml",
                        "when": False,
                    }
                ],
            },
            "proxy_conf": {
                "type": "config",
                "source": "/opt/compose/app/volumes/default.conf",
                "mounts": [
                    {"service": "proxy", "target": "/etc/nginx/conf.d/default.conf"}
                ],
            },
        }
        rendered = call(apps, "app")
        data = self._parse_yaml(rendered)

        self.assertIn("configs", data)
        self.assertNotIn("auth_ldap", data["configs"])
        self.assertIn("proxy_conf", data["configs"])


if __name__ == "__main__":
    unittest.main()
