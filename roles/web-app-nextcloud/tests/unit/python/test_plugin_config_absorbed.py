# covers: roles/web-app-nextcloud/** tests/unit/*/roles/web-app-nextcloud/** utils/** group_vars/** plugins/** library/** templates/** roles/**
import unittest

from utils.cache import PROJECT_ROOT
from utils.cache import applications as cache_apps

FORMER_PLUGIN_IDS = (
    "bbb",
    "onlyoffice",
    "richdocuments",
    "sociallogin",
    "spreed",
    "user_ldap",
    "whiteboard",
    "xwiki",
)


class TestPluginConfigAbsorbedIntoAddons(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        defaults = cache_apps.get_application_defaults(roles_dir=PROJECT_ROOT / "roles")
        cls.addons = defaults["web-app-nextcloud"]["addons"]

    def test_every_former_plugin_payload_lives_under_its_addon_config(self):
        for addon_id in FORMER_PLUGIN_IDS:
            with self.subTest(addon=addon_id):
                config = self.addons[addon_id]["config"]
                self.assertIsInstance(config, dict)
                self.assertTrue(config)


if __name__ == "__main__":
    unittest.main()
