from __future__ import annotations

import importlib
import json
import shlex
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module("roles.web-app-lam.tests.unit.python.test_config_form")
APPLICATION = _unit.APPLICATION
VARS = _unit.VARS
_drift_tasks = _unit._drift_tasks
_render = _unit._render

PRETTY_CONF = """{
    "ServerURL": "ldap:\\/\\/edited:389",
    "Passwd": "{SSHA}held-hash",
    "Admins": "cn=admin,dc=example,dc=test",
    "defaultLanguage": "de_DE.utf8",
    "loginSearchSuffix": "ou=users,dc=example,dc=test",
    "loginSearchFilter": "(uid=\\"%USER%\\")",
    "loginSearchDN": "uid=directorylookup,ou=users,dc=example,dc=test",
    "loginSearchPassword": "held-bind-value",
    "typeSettings": {
        "suffix_user": "ou=people,dc=example,dc=test",
        "suffix_group": "dc=example,dc=test"
    }
}
"""
HELD = {
    "serverurl": "ldap://edited:389",
    "admins": "cn=admin,dc=example,dc=test",
    "lang": "de_DE.utf8",
    "loginSearchSuffix": "ou=users,dc=example,dc=test",
    "loginSearchFilter": '(uid="%USER%")',
    "loginSearchDN": "uid=directorylookup,ou=users,dc=example,dc=test",
    "suffix_user": "ou=people,dc=example,dc=test",
    "suffix_group": "dc=example,dc=test",
}


class _Address(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        if list(terms) != [APPLICATION, "lam"]:
            raise AssertionError(f"addressed {terms}")
        return ["lam"]


def _held_lines(conf: str) -> list[str]:
    read = _drift_tasks()[0]
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "container_address":
            return _Address()
        return real_get(name, *args, **kwargs)

    variables = load_yaml_any(str(VARS))
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        command = _render(
            read["ansible.builtin.shell"]["cmd"],
            application_id=APPLICATION,
            LAM_CONFIG_PROFILE_FIELDS=variables["LAM_CONFIG_PROFILE_FIELDS"],
            LAM_CONFIG_PROFILE_FILE=variables["LAM_CONFIG_PROFILE_FILE"],
            LAM_CONFIG_PROFILE_VALUE=variables["LAM_CONFIG_PROFILE_VALUE"],
        )
    argv = shlex.split(command)
    if argv[:3] != ["container", "exec", "lam"]:
        raise AssertionError(f"the read runs {argv[:3]}")
    with tempfile.TemporaryDirectory() as tmp:
        conf_path = Path(tmp) / "lam.conf"
        conf_path.write_text(conf, encoding="utf-8")
        result = subprocess.run(
            [*argv[3:-1], str(conf_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    return result.stdout.splitlines()


class TestConfigForm(unittest.TestCase):
    def test_the_drift_read_takes_only_the_managed_settings(self) -> None:
        for conf in (PRETTY_CONF, json.dumps(json.loads(PRETTY_CONF))):
            with self.subTest(pretty=conf == PRETTY_CONF):
                lines = _held_lines(conf)
                self.assertEqual(8, len(lines))
                held = "\n".join(lines)
                self.assertNotIn("held-hash", held)
                self.assertNotIn("held-bind-value", held)
                report = _drift_tasks()[1]
                profile = _render(
                    report["vars"]["lam_config_profile"],
                    lam_config_held={"stdout_lines": lines},
                )
                self.assertEqual(
                    HELD,
                    _render(
                        report["vars"]["forms_drift_current"]["config"],
                        lam_config_profile=profile,
                        LAM_CONFIG_PROFILE_FIELDS=load_yaml_any(str(VARS))[
                            "LAM_CONFIG_PROFILE_FIELDS"
                        ],
                    ),
                )


if __name__ == "__main__":
    unittest.main()
