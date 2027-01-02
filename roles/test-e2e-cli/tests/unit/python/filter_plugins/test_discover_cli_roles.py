import importlib.util
import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleFilterError

from utils.roles.mapping import ROLE_FILE_META_TESTS
from utils.roles.meta_lookup import MetaServicesShapeError

from . import PROJECT_ROOT


def _load_plugin_module():
    plugin_path = (
        PROJECT_ROOT
        / "roles"
        / "test-e2e-cli"
        / "filter_plugins"
        / "discover_cli_roles.py"
    )
    if not plugin_path.exists():
        raise FileNotFoundError(f"Could not find plugin: {plugin_path}")

    spec = importlib.util.spec_from_file_location(
        "discover_cli_roles_plugin", plugin_path
    )
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module


_plugin = _load_plugin_module()


class TestDiscoverCliRoles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="discover_cli_roles_")
        self.addCleanup(self.tmp.cleanup)
        self.playbook_dir = Path(self.tmp.name)
        (self.playbook_dir / "roles").mkdir(parents=True, exist_ok=True)

    def _create_role(
        self, role_name: str, with_marker: bool = True, tests_yml: str = ""
    ) -> None:
        role_dir = self.playbook_dir / "roles" / role_name
        templates_dir = role_dir / "templates"
        templates_dir.mkdir(parents=True, exist_ok=True)
        if with_marker:
            (templates_dir / "test.env.j2").write_text("ROLE=test\n", encoding="utf-8")
        if tests_yml:
            tests_file = role_dir / ROLE_FILE_META_TESTS
            tests_file.parent.mkdir(exist_ok=True)
            tests_file.write_text(tests_yml, encoding="utf-8")

    def test_cli_skip_drops_the_role_in_that_mode_only(self):
        self._create_role("web-app-guide", tests_yml="cli:\n  skip:\n    - swarm\n")
        self._create_role("web-app-foo")

        selected = {
            mode: _plugin.discover_cli_roles(str(self.playbook_dir), mode=mode)
            for mode in ("compose", "swarm")
        }
        self.assertEqual(selected["compose"], ["web-app-foo", "web-app-guide"])
        self.assertEqual(selected["swarm"], ["web-app-foo"])

    def test_no_mode_keeps_a_role_with_cli_skip(self):
        self._create_role("web-app-guide", tests_yml="cli:\n  skip:\n    - swarm\n")

        result = _plugin.discover_cli_roles(str(self.playbook_dir))
        self.assertEqual(result, ["web-app-guide"])

    def test_role_level_skip_does_not_gate_the_cli_test(self):
        self._create_role("web-app-guide", tests_yml="skip:\n  - swarm\n")

        result = _plugin.discover_cli_roles(str(self.playbook_dir), mode="swarm")
        self.assertEqual(result, ["web-app-guide"])

    def test_cli_skip_outside_the_known_modes_raises(self):
        self._create_role("web-app-guide", tests_yml="cli:\n  skip:\n    - k8s\n")

        with self.assertRaises(MetaServicesShapeError):
            _plugin.discover_cli_roles(str(self.playbook_dir), mode="compose")

    def test_cli_skip_rejects_host_which_is_no_outer_deploy_mode(self):
        self._create_role("web-app-guide", tests_yml="cli:\n  skip:\n    - host\n")

        with self.assertRaises(MetaServicesShapeError):
            _plugin.discover_cli_roles(str(self.playbook_dir), mode="compose")

    def test_role_level_skip_still_accepts_host(self):
        self._create_role("web-app-guide", tests_yml="skip:\n  - host\n")

        result = _plugin.discover_cli_roles(str(self.playbook_dir), mode="compose")
        self.assertEqual(result, ["web-app-guide"])

    def test_discovers_roles_sorted(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")
        self._create_role("web-app-bar", with_marker=False)

        result = _plugin.discover_cli_roles(str(self.playbook_dir))
        self.assertEqual(result, ["svc-runner", "web-app-foo"])

    def test_group_names_filters_to_host_roles(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=["web-app-foo"],
        )
        self.assertEqual(result, ["web-app-foo"])

    def test_group_names_excludes_roles_not_on_host(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=["svc-runner"],
        )
        self.assertEqual(result, ["svc-runner"])

    def test_group_names_none_includes_all(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=None,
        )
        self.assertEqual(result, ["svc-runner", "web-app-foo"])

    def test_group_names_empty_list_includes_all(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=[],
        )
        self.assertEqual(result, ["svc-runner", "web-app-foo"])

    def test_group_names_accepts_csv_string(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")
        self._create_role("web-app-bar")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names="svc-runner,web-app-bar",
        )
        self.assertEqual(result, ["svc-runner", "web-app-bar"])

    def test_group_names_and_only_roles_combined(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")
        self._create_role("web-app-bar")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=["svc-runner", "web-app-foo"],
            only_roles=["web-app-foo", "web-app-bar"],
        )
        self.assertEqual(result, ["web-app-foo"])

    def test_skip_roles_applied_after_group_filter(self):
        self._create_role("svc-runner")
        self._create_role("web-app-foo")

        result = _plugin.discover_cli_roles(
            str(self.playbook_dir),
            group_names=["svc-runner", "web-app-foo"],
            skip_roles=["web-app-foo"],
        )
        self.assertEqual(result, ["svc-runner"])

    def test_missing_roles_dir_raises(self):
        with self.assertRaises(AnsibleFilterError):
            _plugin.discover_cli_roles(str(self.playbook_dir / "no-such-dir"))

    def test_invalid_group_names_type_raises(self):
        self._create_role("svc-runner")
        with self.assertRaises(AnsibleFilterError):
            _plugin.discover_cli_roles(str(self.playbook_dir), group_names=123)

    def test_filter_module_registers_filter(self):
        registry = _plugin.FilterModule().filters()
        self.assertIn("discover_cli_roles", registry)
        self.assertTrue(callable(registry["discover_cli_roles"]))


if __name__ == "__main__":
    unittest.main()
