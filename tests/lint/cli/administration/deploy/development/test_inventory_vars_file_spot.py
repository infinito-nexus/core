from __future__ import annotations

import unittest
from pathlib import Path

from utils.annotations.covers import text_without_covers
from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text


class TestInventoryVarsFileSpotDriftGuard(unittest.TestCase):
    def test_no_other_caller_hardcodes_the_literal(self):
        literal = "inventories/development/default.yml"
        allowed_relative = {
            "default.env",
            "cli/administration/deploy/development/common.py",
            Path(__file__).relative_to(PROJECT_ROOT).as_posix(),
            "docs/administration/deploy.md",
            "roles/web-app-odoo/tasks/03_oidc.yml",
            "inventories/development/default.yml",
            "tests/lint/filesystem/env/test_no_ansible_env_lookups.py",
        }
        offenders: list[str] = []
        scan_extensions = (".py", ".sh", ".yml", ".yaml", ".j2", ".md")
        for path_str in iter_project_files(extensions=scan_extensions):
            path = Path(path_str)
            try:
                rel = path.relative_to(PROJECT_ROOT).as_posix()
            except ValueError:
                continue
            if rel in allowed_relative:
                continue
            if any(rel.startswith(prefix + "/") for prefix in (".mypy_cache",)):
                continue
            if rel.startswith("docs/requirements/"):
                continue
            try:
                text = read_text(path_str)
            except (OSError, UnicodeDecodeError):
                continue
            if literal in text_without_covers(text):
                offenders.append(rel)
        self.assertFalse(
            offenders,
            "The development inventory vars-file path is hardcoded in "
            "files outside the SPOT whitelist; either route them through "
            "the SPOT or extend the whitelist with a justification: "
            f"{offenders}",
        )


if __name__ == "__main__":
    unittest.main()
