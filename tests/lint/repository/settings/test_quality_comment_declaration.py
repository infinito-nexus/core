from __future__ import annotations

import re
import unittest

from utils.annotations.suppress import line_has_rule
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml

from . import PROJECT_ROOT

DECLARATION = PROJECT_ROOT / ".quality" / "comments.yml"
CATALOG = (
    PROJECT_ROOT / "docs" / "contributing" / "actions" / "testing" / "suppression.md"
)
CATALOG_KEY = re.compile(r"^\|\s*`([a-z0-9][a-z0-9-]*)`\s*\|", re.MULTILINE)


def _spellings() -> list[re.Pattern[str]]:
    groups = load_yaml(DECLARATION)["directives"]
    return [re.compile(spelling) for group in groups for spelling in group["spellings"]]


def _declared(comment: str) -> bool:
    body = comment.lstrip("#").strip()
    return any(spelling.fullmatch(body) for spelling in _spellings())


def _catalog_keys() -> list[str]:
    return CATALOG_KEY.findall(read_text(str(CATALOG)))


class TestQualityCommentDeclaration(unittest.TestCase):
    def test_every_catalogued_core_rule_is_a_declared_directive(self) -> None:
        keys = _catalog_keys()
        self.assertTrue(keys)
        for key in keys:
            for comment in (
                f"# nocheck: {key}",
                f"# nocheck: {key} -- names why",
                f"# nocheck: {key}, url",
                f"# nocheck: {key}  Reason: names why",
                f"# nocheck: {key}: names why",
            ):
                with self.subTest(comment=comment):
                    self.assertTrue(line_has_rule(comment, key))
                    self.assertTrue(_declared(comment))

    def test_a_dotted_rule_id_stays_a_quality_waiver(self) -> None:
        for key in _catalog_keys():
            for rule in (f"clean.{key}", f"{key}.{key}"):
                for comment in (
                    f"# nocheck: {rule}",
                    f"# nocheck: {rule} -- names why",
                    f"# nocheck: url, {rule}",
                    f"# nocheck: url , {rule}",
                ):
                    with self.subTest(comment=comment):
                        self.assertFalse(_declared(comment))


if __name__ == "__main__":
    unittest.main()
