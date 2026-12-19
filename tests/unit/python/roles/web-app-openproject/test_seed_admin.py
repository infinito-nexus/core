from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-openproject"
ENV = ROLE / "templates" / "env.j2"


def seed_settings(text: str) -> dict[str, str]:
    """
    Args:
        text: the env template source.

    Returns:
        The setting name both env spellings resolve to, mapped to its raw
        value.
    """
    found = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        name = key.strip().removeprefix("OPENPROJECT_").replace("__", "_").lower()
        if sep and name.startswith("seed_admin_user_"):
            found[name] = value.strip()
    return found


class TestSeedAdmin(unittest.TestCase):
    def setUp(self):
        self.settings = seed_settings(read_text(str(ENV)))

    def test_no_seeder_run_locks_an_admin(self):
        self.assertNotEqual(
            self.settings.get("seed_admin_user_locked", "false"),
            "true",
            "every seeder run, also a compose restart by sys-ctl-rpr-container-soft, "
            "locks the lowest-id admin, which is the platform administrator once the "
            "role demotes the seeded one",
        )

    def test_the_check_catches_a_lock(self):
        planted = seed_settings("OPENPROJECT_SEED_ADMIN_USER_LOCKED=true\n")
        self.assertEqual(planted["seed_admin_user_locked"], "true")


if __name__ == "__main__":
    unittest.main()
