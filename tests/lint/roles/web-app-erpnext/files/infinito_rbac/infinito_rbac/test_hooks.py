from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-erpnext.files.infinito_rbac.infinito_rbac"
)
APP_PACKAGE = _unit.APP_PACKAGE


class TestHooks(unittest.TestCase):
    def test_the_module_listed_in_modules_txt_exists_as_a_package(self) -> None:
        modules = read_text(str(APP_PACKAGE / "modules.txt")).split()
        module = "_".join(modules).lower()

        self.assertTrue((APP_PACKAGE / module / "__init__.py").is_file(), module)


if __name__ == "__main__":
    unittest.main()
