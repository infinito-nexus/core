import unittest

from utils import PROJECT_ROOT

from ._plugin_case import PLUGIN, PluginCase

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/core_plugin_state.sh"
ACTIVATE = f"plugin:activate {PLUGIN}, files gone"
DEACTIVATE = f"plugin:deactivate {PLUGIN}, files gone"


class TestCorePluginState(PluginCase, unittest.TestCase):
    def switch(self, state, fail):
        done = self.run_script(SCRIPT, state, PLUGIN, fail=fail, stdin="")
        return done.returncode, done.stdout, self.calls()

    def test_a_plugin_that_is_only_installed_is_activated_once(self):
        self.assertEqual(
            self.switch("present", fail=""),
            (0, "CHANGED\n", [ACTIVATE, "core:clear-caches"]),
        )
        self.assertEqual(self.switch("present", fail=""), (0, "", []))

    def test_an_active_plugin_is_deactivated_once(self):
        self.switch("present", fail="")
        self.assertEqual(
            self.switch("absent", fail=""),
            (0, "CHANGED\n", [DEACTIVATE, "core:clear-caches"]),
        )
        self.assertEqual(self.switch("absent", fail=""), (0, "", []))

    def test_a_refused_activation_fails_and_reports_no_change(self):
        code, output, _calls = self.switch("present", fail="plugin:activate")
        self.assertNotEqual(code, 0)
        self.assertEqual(output, "")

    def test_an_unknown_state_fails_instead_of_leaving_the_plugin_off(self):
        code, _output, calls = self.switch("enabled", fail="")
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
