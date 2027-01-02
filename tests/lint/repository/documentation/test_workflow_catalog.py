# covers: docs/contributing/tools/github/actions/workflows.md .github/workflows/**
"""Lint: the catalog of the workflows holds every workflow once, under its name."""

from __future__ import annotations

import re
import unittest
from pathlib import PurePosixPath

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml

from . import PROJECT_ROOT

_CATALOG = PROJECT_ROOT / "docs/contributing/tools/github/actions/workflows.md"
_WORKFLOWS = PROJECT_ROOT / ".github/workflows"
_ROW_RE = re.compile(
    r"^\| \[(?P<file>[^\]]+)\]\((?P<target>[^)]+)\): `(?P<name>[^`]+)` \|", re.MULTILINE
)


class TestWorkflowCatalog(unittest.TestCase):
    def test_every_workflow_has_one_row_with_its_name(self) -> None:
        rows = [match.groupdict() for match in _ROW_RE.finditer(read_text(_CATALOG))]
        listed = sorted((row["file"], row["name"]) for row in rows)
        present = sorted(
            (path.name, load_yaml(path)["name"]) for path in _WORKFLOWS.glob("*.yml")
        )
        self.assertEqual(listed, present)
        for row in rows:
            with self.subTest(row=row["file"]):
                self.assertEqual(PurePosixPath(row["target"]).name, row["file"])


if __name__ == "__main__":
    unittest.main()
