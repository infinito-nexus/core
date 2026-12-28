# covers: ** reason: observe recorded it reading the repository as a whole
import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from cli.administration.inventory.validate.__main__ import main
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
    ROLE_FILE_META_VARIANTS,
)

from . import PROJECT_ROOT

SCRIPT_PATH = str(
    (
        PROJECT_ROOT
        / "cli"
        / "administration"
        / "inventory"
        / "validate"
        / "__main__.py"
    ).resolve()
)


class TestValidateInventory(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.roles_dir = Path(self.temp_dir) / "roles"
        (self.roles_dir / "app1" / "meta").mkdir(parents=True)
        (self.roles_dir / "identity" / "meta").mkdir(parents=True)
        self.inventory_dir = Path(self.temp_dir) / "inventory"
        self.inventory_dir.mkdir()

        (self.roles_dir / "app1" / ROLE_FILE_META_SERVICES).write_text(
            dump_yaml_str(
                {"port": 8080, "enabled": True, "settings": {"theme": "dark"}}
            ),
            encoding="utf-8",
        )
        (self.roles_dir / "identity" / ROLE_FILE_META_USERS).write_text(
            dump_yaml_str({"alice": {"email": "alice@example.com"}}),
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def run_script(self, expected_code=0):
        argv = [
            SCRIPT_PATH,
            str(self.inventory_dir),
            "--roles-dir",
            str(self.roles_dir),
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            contextlib.chdir(self.temp_dir),
            unittest.mock.patch.object(sys, "argv", argv),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as raised,
        ):
            main()
        result = subprocess.CompletedProcess(
            argv, raised.exception.code, stdout.getvalue(), stderr.getvalue()
        )
        if result.returncode != expected_code:
            print("STDOUT:", result.stdout)
            print("STDERR:", result.stderr)
        return result

    def test_valid_inventory(self):
        (self.inventory_dir / "group_vars.yml").write_text(
            dump_yaml_str(
                {
                    "applications": {
                        "app1": {
                            "services": {
                                "port": 8080,
                                "enabled": True,
                                "settings": {"theme": "dark"},
                            }
                        }
                    },
                    "users": {
                        "alice": {
                            "email": "alice@example.com",
                            "password": "secret",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=0)
        self.assertIn("Inventory directory is valid against defaults", result.stdout)

    def test_unknown_user_warning(self):
        (self.inventory_dir / "invalid_users.yml").write_text(
            dump_yaml_str({"users": {"bob": {"email": "bob@example.com"}}}),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=0)
        self.assertIn("Warning", result.stderr)

    def test_missing_user_key_fails(self):
        (self.inventory_dir / "invalid_key.yml").write_text(
            dump_yaml_str(
                {
                    "users": {
                        "alice": {
                            "email": "alice@example.com",
                            "extra": "unexpected",
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=1)
        self.assertIn("Missing default for user 'alice': key 'extra'", result.stderr)

    def test_a_removed_role_gets_its_own_message_alone(self):
        (self.inventory_dir / "devices.yml").write_text(
            dump_yaml_str(
                {
                    "all": {"children": {"web-app-minio": {"hosts": {"server": {}}}}},
                    "applications": {"app1": {"services": {"minio": {}, "other": 1}}},
                }
            ),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("devices.yml: group web-app-minio", result.stderr)
        self.assertIn("applications.app1.services.minio", result.stderr)

    def test_missing_application_key_fails(self):
        (self.inventory_dir / "missing_key.yml").write_text(
            dump_yaml_str(
                {
                    "applications": {
                        "app1": {
                            "services": {
                                "port": 8080,
                                "enabled": True,
                                "settings": {"theme": "dark"},
                                "extra_setting": True,
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=1)
        self.assertIn("Missing default for app1: services.extra_setting", result.stdout)

    def test_a_host_without_a_pinned_password_fails(self):
        (self.inventory_dir / "devices.yml").write_text(
            dump_yaml_str({"all": {"children": {"app1": {"hosts": {"echo": {}}}}}}),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=1)
        self.assertIn("- echo: no pinned password for users.alice;", result.stdout)

    def test_a_host_with_every_password_pinned_passes(self):
        (self.inventory_dir / "devices.yml").write_text(
            dump_yaml_str({"all": {"children": {"app1": {"hosts": {"echo": {}}}}}}),
            encoding="utf-8",
        )
        (self.inventory_dir / "host_vars").mkdir()
        (self.inventory_dir / "host_vars" / "echo.yml").write_text(
            dump_yaml_str({"users": {"alice": {"password": "secret"}}}),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=0)
        self.assertIn("Inventory directory is valid against defaults", result.stdout)

    def test_a_partial_swarm_override_fails(self):
        (self.inventory_dir / "group_vars").mkdir()
        (self.inventory_dir / "group_vars" / "all.yml").write_text(
            dump_yaml_str({"swarm": {"network": {"encryption": False}}}),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=1)
        self.assertIn("'swarm.registry.host' is missing", result.stdout)

    def test_variants_only_key_is_accepted(self):
        """Regression for web-opt-rdr-www failure on run 26428083128:
        variants.yml declares service-keys absent from meta/services.yml,
        the matrix-deploy bake floats those keys into host_vars, and the
        validator must treat them as legal because variants.yml is part
        of the role contract."""
        (self.roles_dir / "app1" / ROLE_FILE_META_VARIANTS).write_text(
            dump_yaml_str(
                [
                    {"services": {"dashboard": {"enabled": True, "shared": True}}},
                    {"services": {"dashboard": {"enabled": False, "shared": False}}},
                ]
            ),
            encoding="utf-8",
        )

        (self.inventory_dir / "variants_only.yml").write_text(
            dump_yaml_str(
                {
                    "applications": {
                        "app1": {
                            "services": {
                                "port": 8080,
                                "enabled": True,
                                "settings": {"theme": "dark"},
                                "dashboard": {"enabled": True, "shared": True},
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

        result = self.run_script(expected_code=0)
        self.assertNotIn("Missing default", result.stdout)


if __name__ == "__main__":
    unittest.main()
