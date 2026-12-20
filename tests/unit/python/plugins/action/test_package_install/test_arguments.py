import unittest
import unittest.mock as mock

from ansible.errors import AnsibleActionFail

from utils.packages.calls import GENERIC_PACKAGE, ModuleCall

from . import action_for


class TestPackageIds(unittest.TestCase):
    def test_single_id(self):
        self.assertEqual(action_for({"id": "git"})._package_ids(), ["git"])

    def test_list_of_ids(self):
        self.assertEqual(
            action_for({"id": ["git", "curl"]})._package_ids(), ["git", "curl"]
        )

    def test_whitespace_is_trimmed_and_blanks_dropped(self):
        self.assertEqual(
            action_for({"id": [" git ", "", "  "]})._package_ids(), ["git"]
        )

    def test_missing_id_fails(self):
        with self.assertRaises(AnsibleActionFail):
            action_for({})._package_ids()

    def test_empty_list_fails(self):
        with self.assertRaises(AnsibleActionFail):
            action_for({"id": []})._package_ids()


class TestState(unittest.TestCase):
    def test_defaults_to_present(self):
        self.assertEqual(action_for({"id": "git"})._state(), "present")

    def test_absent_is_accepted(self):
        self.assertEqual(
            action_for({"id": "git", "state": "absent"})._state(), "absent"
        )

    def test_unknown_state_fails(self):
        with self.assertRaises(AnsibleActionFail):
            action_for({"id": "git", "state": "latest"})._state()


class TestOwningRole(unittest.TestCase):
    def setUp(self):
        self.registry = {
            "nfs-ganesha": mock.Mock(role="svc-storage-nfs-server", shared=False),
            "git": mock.Mock(role=None, shared=True),
        }

    def _spec_for(self, package_id, role):
        return action_for({"id": package_id})._spec_for(
            self.registry, package_id, "debian", "Debian", role
        )

    def test_foreign_role_id_fails(self):
        with self.assertRaises(AnsibleActionFail) as caught:
            self._spec_for("nfs-ganesha", "dsk-micro")
        self.assertIn("svc-storage-nfs-server", str(caught.exception))

    def test_unknown_id_fails(self):
        with self.assertRaises(AnsibleActionFail):
            self._spec_for("nope", "dsk-micro")

    def test_own_id_resolves(self):
        with mock.patch(
            "plugins.action.package_install.resolve", return_value="spec"
        ) as resolver:
            spec = self._spec_for("nfs-ganesha", "svc-storage-nfs-server")
        self.assertEqual(spec, "spec")
        resolver.assert_called_once()

    def test_shared_id_resolves_for_any_role(self):
        with mock.patch("plugins.action.package_install.resolve", return_value="spec"):
            spec = self._spec_for("git", "dsk-micro")
        self.assertEqual(spec, "spec")

    def test_no_role_context_skips_the_check(self):
        with mock.patch("plugins.action.package_install.resolve", return_value="spec"):
            spec = self._spec_for("nfs-ganesha", None)
        self.assertEqual(spec, "spec")


class TestModuleName(unittest.TestCase):
    def _module_name(self, module, facts):
        return action_for({})._module_name(ModuleCall(module, {}), facts)

    def test_generic_package_becomes_the_hosts_package_manager(self):
        self.assertEqual(
            self._module_name(GENERIC_PACKAGE, {"pkg_mgr": "pacman"}), "pacman"
        )

    def test_concrete_modules_pass_through(self):
        self.assertEqual(
            self._module_name("community.general.copr", {"pkg_mgr": "dnf"}),
            "community.general.copr",
        )

    def test_missing_pkg_mgr_fails(self):
        with self.assertRaises(AnsibleActionFail):
            self._module_name(GENERIC_PACKAGE, {})


class TestVersionPin(unittest.TestCase):
    def _action(self, task_args, variables):
        from ansible.parsing.dataloader import DataLoader
        from ansible.template import Templar

        action = action_for(task_args)
        action._templar = Templar(loader=DataLoader(), variables=variables)
        return action

    def _wazuh_agent_call(self, distro):
        from utils.cache import PROJECT_ROOT
        from utils.packages.plan import build_plan
        from utils.packages.registry import build_registry, resolve

        spec = resolve(build_registry(PROJECT_ROOT)["wazuh-agent"], distro)
        return build_plan(spec, "present")[0]

    def test_the_wazuh_agent_entry_pins_the_manager_version_on_both_families(self):
        expected = (
            "{{ lookup('config', 'web-app-wazuh', 'services.manager.version') }}-1"
        )
        for distro in ("debian", "fedora"):
            with self.subTest(distro=distro):
                call = self._wazuh_agent_call(distro)
                self.assertEqual(
                    (call.args["name"], call.pin), (["wazuh-agent"], expected)
                )

    def test_a_rendered_pin_installs_the_exact_version_on_apt(self):
        action = self._action({"id": "wazuh-agent"}, {"MANAGER_VERSION": "4.14.6"})
        args = action._manager_args(
            "apt", {"name": ["wazuh-agent"]}, "{{ MANAGER_VERSION }}-1"
        )
        self.assertEqual(args["name"], ["wazuh-agent=4.14.6-1"])
        self.assertTrue(args["allow_change_held_packages"])

    def test_a_rendered_pin_lifts_only_the_given_repo_on_dnf(self):
        action = self._action(
            {"id": "wazuh-agent", "disable_excludes": "wazuh"},
            {"MANAGER_VERSION": "4.14.6"},
        )
        args = action._manager_args(
            "dnf5", {"name": ["wazuh-agent"]}, "{{ MANAGER_VERSION }}-1"
        )
        self.assertEqual(args["name"], ["wazuh-agent-4.14.6-1"])
        self.assertEqual(args["disable_excludes"], "wazuh")

    def test_an_unpinned_call_gets_only_the_managers_fixed_arguments(self):
        action = self._action({"id": "git"}, {})
        args = {"name": ["git"], "state": "present"}
        self.assertEqual(
            action._manager_args("apt", args, None),
            {**args, "install_recommends": False},
        )

    def test_a_version_rendering_empty_fails(self):
        action = self._action({"id": "x"}, {"V": ""})
        with self.assertRaises(AnsibleActionFail):
            action._manager_args("apt", {"name": ["x"]}, "{{ V }}")

    def test_a_pin_on_pacman_fails(self):
        action = self._action({"id": "x"}, {})
        with self.assertRaises(AnsibleActionFail):
            action._manager_args("pacman", {"name": ["x"]}, "1.0-1")


class TestManagerArguments(unittest.TestCase):
    def _args(self, module, facts):
        action = action_for({})
        action._connection = mock.Mock(become=None, transport="local")
        action._execute_module = mock.Mock(return_value={})
        action._execute(ModuleCall(module, {"name": ["wireguard-tools"]}), {}, facts)
        return action._execute_module.call_args.kwargs["module_args"]

    def test_apt_installs_without_recommends(self):
        args = self._args(GENERIC_PACKAGE, {"pkg_mgr": "apt"})
        self.assertFalse(args["install_recommends"])

    def test_other_managers_keep_their_defaults(self):
        args = self._args(GENERIC_PACKAGE, {"pkg_mgr": "dnf"})
        self.assertNotIn("install_recommends", args)

    def test_a_concrete_module_is_left_alone(self):
        args = self._args("ansible.builtin.apt", {"pkg_mgr": "apt"})
        self.assertNotIn("install_recommends", args)


if __name__ == "__main__":
    unittest.main()
