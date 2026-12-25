import unittest

from utils import PROJECT_ROOT

from ._plugin_case import PLUGIN, PluginCase

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/oidc_plugin_sync.sh"
SHIPPED = {"plugin.json": '{"version": "2"}', "lang/en.json": "{}"}


class TestOidcPluginSync(PluginCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.shipped = self.app.parent / "shipped plugin"
        self.write(self.shipped, SHIPPED)

    def sync(self, state):
        done = self.run_script(
            SCRIPT, state, PLUGIN, str(self.shipped), stdin="", fail=""
        )
        return done.returncode, done.stdout, self.calls()

    def test_the_shipped_version_replaces_the_former_one_and_is_activated_once(self):
        self.write(self.target, {"plugin.json": "{}", "dropped.php": "<?php"})
        self.assertEqual(
            self.sync("present"),
            (
                0,
                "CHANGED\n",
                [f"plugin:activate {PLUGIN}, files there", "core:clear-caches"],
            ),
        )
        self.assertEqual(self.installed(), SHIPPED)
        self.assertEqual(self.sync("present"), (0, "", []))

    def test_new_files_of_an_active_plugin_clear_the_caches(self):
        self.sync("present")
        self.write(self.shipped, {"plugin.json": '{"version": "3"}'})
        self.assertEqual(self.sync("present"), (0, "CHANGED\n", ["core:clear-caches"]))
        self.assertEqual(self.installed()["plugin.json"], '{"version": "3"}')

    def test_switching_the_sign_in_off_deactivates_the_plugin_and_keeps_it(self):
        self.sync("present")
        code, output, calls = self.sync("absent")
        self.assertEqual((code, output), (0, "CHANGED\n"))
        self.assertIn(f"plugin:deactivate {PLUGIN}, files there", calls)
        self.assertEqual(self.installed(), SHIPPED)
        self.assertEqual(self.sync("absent"), (0, "", []))

    def test_an_unknown_state_fails_and_leaves_the_plugin_as_it_is(self):
        self.write(self.target, {"plugin.json": "{}"})
        code, _output, calls = self.sync("enabled")
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertEqual(self.installed(), {"plugin.json": "{}"})


if __name__ == "__main__":
    unittest.main()
