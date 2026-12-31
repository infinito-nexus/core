from __future__ import annotations

import unittest

from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT
from utils.roles.applications.variants import resolve_round

ROLES = PROJECT_ROOT / "roles"
LEGAL = "web-svc-legal"
SPEC = "tests/e2e/playwright/test-legal-entry.js"


class TestSpecRound(unittest.TestCase):
    def test_every_legal_spec_of_a_role_meets_the_legal_pages_in_a_round(self) -> None:
        variants = get_variants(roles_dir=str(ROLES), readonly=True)
        idle = [
            role
            for role, entries in sorted(variants.items())
            if (ROLES / role / SPEC).is_file()
            and not any(
                LEGAL
                in resolve_round(
                    roles_dir=str(ROLES),
                    round_index=index,
                    primary_app_variants={role: index},
                    variants_per_app=variants,
                ).include
                for index in range(len(entries))
            )
        ]
        self.assertEqual(
            idle,
            [],
            "without web-svc-legal the legal spec of these roles skips in every "
            "round, so nothing proves their place",
        )


if __name__ == "__main__":
    unittest.main()
