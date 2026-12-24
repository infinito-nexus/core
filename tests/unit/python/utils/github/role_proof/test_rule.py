# covers: utils/github/role_proof/rule.py utils/roles/deploy.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml
from utils.github.role_proof.rule import needs_own_test
from utils.roles.categories import categories_file
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_TESTS


class TestNeedsOwnTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write(
            categories_file(self.root),
            {
                "roles": {
                    "web": {"app": {"title": "Apps", "invokable": True}},
                    "sys": {"title": "System", "ctl": {"title": "Control"}},
                }
            },
        )

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        dump_yaml(path, data)

    def needed(self, name, compose, skip):
        folder = self.root / "roles" / name
        entity = name.rsplit("-", 1)[-1]
        modes = {"compose": {"enabled": compose}, "swarm": {"enabled": False}}
        self.write(folder / ROLE_FILE_META_SERVICES, {entity: {"modes": modes}})
        self.write(folder / ROLE_FILE_META_TESTS, {"skip": skip})
        return self.judged(name, new_categories=False)

    def judged(self, name, new_categories):
        return needs_own_test(name, root=self.root, new_categories=new_categories)

    def test_a_role_ci_can_deploy_needs_its_own_test(self):
        self.assertTrue(self.needed("web-app-one", compose=True, skip=[]))

    def test_a_role_without_a_mode_to_deploy_is_a_helper(self):
        self.assertFalse(self.needed("web-app-two", compose=False, skip=[]))

    def test_a_role_whose_only_mode_ci_skips_is_a_helper(self):
        self.assertFalse(self.needed("web-app-three", compose=True, skip=["compose"]))

    def test_a_category_nobody_can_invoke_holds_helpers(self):
        self.assertFalse(self.needed("sys-ctl-four", compose=True, skip=[]))

    def test_a_new_role_follows_its_category(self):
        self.assertTrue(self.judged("web-app-new", new_categories=False))
        self.assertFalse(self.judged("sys-ctl-new", new_categories=False))

    def test_a_new_role_is_no_helper_when_its_category_can_be_new_too(self):
        self.assertTrue(self.judged("web-shop-new", new_categories=True))
        self.needed("sys-ctl-old", compose=True, skip=[])
        self.assertFalse(self.judged("sys-ctl-old", new_categories=True))


if __name__ == "__main__":
    unittest.main()
