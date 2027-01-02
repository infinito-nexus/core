# covers: cli/meta/ci/iterate/imports.py
from __future__ import annotations

import unittest

from cli.meta.ci.iterate.imports import RELATIVE_IMPORT, imported


class TestImported(unittest.TestCase):
    def test_every_block_that_can_hold_an_import_is_searched(self) -> None:
        importing = "import utils.base"
        blocks = {
            "function": f"def f():\n    {importing}\n",
            "coroutine": f"async def f():\n    async with x:\n        {importing}\n",
            "method": f"class C:\n    def f(self):\n        {importing}\n",
            "branch": f"if a:\n    pass\nelif b:\n    pass\nelse:\n    {importing}\n",
            "loop": f"for a in b:\n    pass\nelse:\n    {importing}\n",
            "body": f"while a:\n    with b:\n        {importing}\n",
            "attempt": f"try:\n    {importing}\nfinally:\n    pass\n",
            "handler": f"try:\n    pass\nexcept OSError:\n    {importing}\n",
            "group": f"try:\n    pass\nexcept* OSError:\n    {importing}\n",
            "last": f"try:\n    pass\nfinally:\n    {importing}\n",
            "case": f"match a:\n    case 1:\n        {importing}\n",
            "same line": f"x = 1; {importing}\n",
        }
        for name, text in blocks.items():
            with self.subTest(name):
                self.assertEqual({"utils.base"}, imported(text, ""))

    def test_the_names_an_import_may_load(self) -> None:
        cases = {
            "import a.b as c, d": {"a.b", "d"},
            "from a import b, c": {"a", "a.b", "a.c"},
            "from . import b": {"utils.pkg", "utils.pkg.b"},
            "from .b import c": {"utils.pkg.b", "utils.pkg.b.c"},
            "from ..b import c": {"utils.b", "utils.b.c"},
            "from ansible.module_utils.b import c": {"utils.b", "utils.b.c"},
            "x = 'import a'": set(),
        }
        for text, names in cases.items():
            with self.subTest(text):
                self.assertEqual(names, imported(text, "utils.pkg"))

    def test_a_source_that_does_not_parse_raises(self) -> None:
        with self.assertRaises(SyntaxError):
            imported("import (", "")

    def test_every_relative_import_is_recognised_in_the_text(self) -> None:
        for text in ("from . import a", "from .a import b", "from\\\n  ..a import b"):
            with self.subTest(text):
                self.assertTrue(RELATIVE_IMPORT.search(text))
        self.assertIsNone(RELATIVE_IMPORT.search("from a.b import c"))


if __name__ == "__main__":
    unittest.main()
