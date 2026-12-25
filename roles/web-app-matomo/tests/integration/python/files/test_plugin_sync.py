import base64
import unittest

from utils import PROJECT_ROOT

from ._plugin_case import PLUGIN, PluginCase

SCRIPT = PROJECT_ROOT / "roles/web-app-matomo/files/shell/plugin_sync.sh"
FILES = {
    "plugin.json": '{"name": "Design"}\n',
    "stylesheets/theme.less": '@brand: "it\'s $HOME";\n\n' + "a { color: red }\n" * 9,
}


def payload(files):
    return "".join(
        f"{name} {base64.b64encode(content.encode()).decode()}\n"
        for name, content in files.items()
    )


class TestPluginSync(PluginCase, unittest.TestCase):
    def sync(self, state, stdin, fail):
        done = self.run_script(SCRIPT, state, PLUGIN, stdin=stdin, fail=fail)
        return done.returncode, done.stdout, self.calls()

    def test_a_plugin_arrives_byte_by_byte_and_is_activated_once(self):
        self.assertEqual(
            self.sync("present", payload(FILES), fail=""),
            (
                0,
                "CHANGED\n",
                [f"plugin:activate {PLUGIN}, files there", "core:clear-caches"],
            ),
        )
        self.assertEqual(self.installed(), FILES)
        self.assertEqual(self.sync("present", payload(FILES), fail=""), (0, "", []))

    def test_a_file_the_new_version_dropped_does_not_stay_behind(self):
        self.sync("present", payload({**FILES, "Old.php": "<?php"}), fail="")
        self.assertEqual(
            self.sync("present", payload(FILES), fail="")[:2], (0, "CHANGED\n")
        )
        self.assertEqual(self.installed(), FILES)

    def test_a_damaged_payload_keeps_the_installed_plugin(self):
        self.sync("present", payload(FILES), fail="")
        code, output, calls = self.sync("present", "plugin.json not*base64\n", fail="")
        self.assertNotEqual(code, 0)
        self.assertEqual((output, calls), ("", []))
        self.assertEqual(self.installed(), FILES)

    def test_a_plugin_is_deactivated_before_its_files_go(self):
        self.sync("present", payload(FILES), fail="")
        self.assertEqual(
            self.sync("absent", stdin="", fail=""),
            (
                0,
                "CHANGED\n",
                [f"plugin:deactivate {PLUGIN}, files there", "core:clear-caches"],
            ),
        )
        self.assertFalse(self.target.exists())
        self.assertEqual(self.sync("absent", stdin="", fail=""), (0, "", []))

    def test_a_plugin_matomo_cannot_deactivate_keeps_its_files(self):
        self.sync("present", payload(FILES), fail="")
        self.assertNotEqual(
            self.sync("absent", fail="plugin:deactivate", stdin="")[0], 0
        )
        self.assertEqual(self.installed(), FILES)


if __name__ == "__main__":
    unittest.main()
