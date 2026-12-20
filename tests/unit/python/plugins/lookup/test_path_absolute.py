# covers: ansible.cfg
import unittest

from plugins.lookup.path_absolute import LookupModule
from utils import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_ROOT_PLAYBOOK = {"playbook_dir": str(PROJECT_ROOT)}
_LAB_PLAYBOOK = {"playbook_dir": str(PROJECT_ROOT / "playbooks" / "lab")}


class TestPathAbsoluteLookup(unittest.TestCase):
    def setUp(self):
        self.lookup = LookupModule()

    def test_joins_whole_relative_path(self):
        out = self.lookup.run(
            ["roles/sys-svc-compose/tasks/utils/swarm/x.yml"], variables=_ROOT_PLAYBOOK
        )
        self.assertEqual(
            out,
            [str(PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/swarm/x.yml")],
        )

    def test_matches_path_join_filter_result(self):
        whole = self.lookup.run(["roles/a/b.yml"], variables=_ROOT_PLAYBOOK)[0]
        split = self.lookup.run(["roles", "a", "b.yml"], variables=_ROOT_PLAYBOOK)[0]
        self.assertEqual(whole, split)
        self.assertEqual(whole, str(PROJECT_ROOT / "roles/a/b.yml"))

    def test_joins_term_with_variable_segment(self):
        out = self.lookup.run(["roles", "web-app-keycloak"], variables=_ROOT_PLAYBOOK)
        self.assertEqual(out, [str(PROJECT_ROOT / "roles/web-app-keycloak")])

    def test_strips_surrounding_whitespace_and_slashes(self):
        out = self.lookup.run(["  roles/a/b.yml  "], variables=_ROOT_PLAYBOOK)
        self.assertEqual(out, [str(PROJECT_ROOT / "roles/a/b.yml")])

    def test_a_playbook_below_the_root_resolves_under_the_root(self):
        relative = f"roles/svc-net-firewall/{ROLE_FILE_VARS_MAIN}"
        self.assertEqual(
            self.lookup.run([relative], variables=_LAB_PLAYBOOK),
            self.lookup.run([relative], variables=_ROOT_PLAYBOOK),
        )
        self.assertTrue(
            (PROJECT_ROOT / relative).is_file(),
            f"{relative} must exist for this test to prove anything",
        )

    def test_resolves_without_playbook_dir(self):
        out = self.lookup.run(["roles/a.yml"], variables={})
        self.assertEqual(out, [str(PROJECT_ROOT / "roles/a.yml")])


if __name__ == "__main__":
    unittest.main()
