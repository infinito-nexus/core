from __future__ import annotations

import re
import unittest

from ansible.parsing.dataloader import DataLoader

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles/web-app-shopware"


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})


def _vars() -> dict:
    return DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )


def _mounts(volume: str) -> list[dict]:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))[volume]["mounts"]


def _tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks/setup/oidc.yml"), default_if_missing=[])


def _position(fragment: str) -> int:
    return next(i for i, task in enumerate(_tasks()) if fragment in task["name"])


def _client_script() -> str:
    return read_text(str(ROLE / "files/php/oidc/client.php"))


class TestPluginConfig(unittest.TestCase):
    def test_the_static_file_is_mounted_where_the_package_config_finds_its_plugin(
        self,
    ):
        root = _vars()["SHOPWARE_ROOT"]
        plugin = _vars()["SHOPWARE_OIDC_PLUGIN"]
        self.assertEqual(
            {f"{root}/config/infinito/static_system_config/{plugin}.yaml"},
            {mount["target"] for mount in _mounts("static_system_config")},
        )
        self.assertEqual(
            {f"{root}/config/packages/plugin_static_config.php"},
            {mount["target"] for mount in _mounts("plugin_static_config")},
        )

    def test_the_form_names_each_static_key(self):
        plugin = _vars()["SHOPWARE_OIDC_PLUGIN"]
        fields = _forms()["plugin_config"]["fields"]
        self.assertTrue(fields)
        for field, spec in fields.items():
            with self.subTest(field=field):
                self.assertEqual(f'[name="{plugin}.config.{field}"]', spec["selector"])


class TestClient(unittest.TestCase):
    def test_the_script_nests_exactly_the_provider_fields_in_config(self):
        listed = re.search(r"const CONFIG_FIELDS = \[([^\]]*)\];", _client_script())
        self.assertEqual(
            {
                field
                for field, spec in _forms()["client"]["fields"].items()
                if spec["selector"].startswith('[name="config.')
            },
            set(re.findall(r"'([^']+)'", listed[1])),
        )


class TestClientConverge(unittest.TestCase):
    def test_the_drift_report_runs_between_the_read_and_the_write(self):
        self.assertLess(_position("Read the stored"), _position("Report the managed"))
        self.assertLess(
            _position("Report the managed"), _position("Ensure the Keycloak login")
        )


if __name__ == "__main__":
    unittest.main()
