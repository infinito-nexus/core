from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.legal.roles import declaration_problems
from utils.legal.vocabulary import load_vocabulary
from utils.roles.required_by_coverage import role_is_invokable

ROLES_DIR = PROJECT_ROOT / "roles"


def offenders() -> list[str]:
    """
    Returns:
        One line per invokable role whose ``meta/legal.yml`` is missing or
        breaks the schema of ``utils.legal.schema``.
    """
    vocabulary = load_vocabulary(PROJECT_ROOT)
    found: list[str] = []
    for role_dir in sorted(ROLES_DIR.iterdir()):
        if role_dir.is_dir() and role_is_invokable(role_dir.name):
            found.extend(declaration_problems(role_dir, vocabulary))
    return found


class TestLegalDeclared(unittest.TestCase):
    def test_every_invokable_role_declares_its_personal_data_facts(self) -> None:
        found = offenders()
        report = "\n".join(f"  - {problem}" for problem in found)
        self.assertFalse(
            found,
            f"{len(found)} problem(s) with meta/legal.yml, so the legal pages "
            f"cannot cover these roles:\n{report}\n\n"
            "Declare the role's facts in meta/legal.yml with the keys of "
            "roles/web-svc-legal/files/vocabulary.yml; see "
            "docs/contributing/design/role/services/legal.md. Check one role "
            "with `python3 -m cli.contributing.role.legal <role>`.",
        )


if __name__ == "__main__":
    unittest.main()
