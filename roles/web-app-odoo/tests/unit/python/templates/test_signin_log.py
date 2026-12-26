from __future__ import annotations

import ast
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT
from .test_odoo_conf_smtp_auth import _render

ADDONS = PROJECT_ROOT / "roles/web-app-odoo/files/addons"


class TestSigninLogWiring(unittest.TestCase):
    def test_the_server_loads_every_addon_that_hooks_into_its_start(self) -> None:
        hooked = {
            manifest.parent.name
            for manifest in ADDONS.glob("*/__manifest__.py")
            if "post_load" in ast.literal_eval(read_text(str(manifest)))
        }
        self.assertTrue(hooked)
        loaded = _render(auth=False)["server_wide_modules"].split(",")
        self.assertLessEqual(hooked, set(loaded))


if __name__ == "__main__":
    unittest.main()
