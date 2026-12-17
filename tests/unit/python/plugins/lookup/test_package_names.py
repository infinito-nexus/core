# covers: ansible.cfg meta/distros.yml
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup.package_names import LookupModule

REGISTRY = """\
runtime:
  Archlinux:
    - docker
  Debian:
    names:
      - containerd.io
      - docker-ce
  ubuntu:
    names:
      - docker.io
  RedHat:
    names:
      - containerd.io
      - docker-ce
  batch: false
cli:
  Archlinux:
    - docker-compose
  Debian:
    names:
      - docker-compose-plugin
  RedHat:
    names:
      - docker-compose-plugin
  batch: false
"""


def facts(distribution, os_family):
    return {"ansible_facts": {"distribution": distribution, "os_family": os_family}}


class TestPackageNamesLookup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        meta = Path(tmp.name) / "roles" / "owner" / "meta"
        meta.mkdir(parents=True)
        (meta / "packages.yml").write_text(REGISTRY)
        patcher = unittest.mock.patch(
            "plugins.lookup.package_names.project_root_from_env",
            return_value=Path(tmp.name),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def names(self, terms, variables):
        return LookupModule().run(terms, variables=variables)

    def test_a_distribution_outside_the_matrix_resolves_through_its_family(self):
        self.assertEqual(
            self.names(["runtime"], facts("Rocky", "RedHat")),
            [["containerd.io", "docker-ce"]],
        )

    def test_a_distribution_override_wins_over_its_family(self):
        self.assertEqual(
            self.names(["runtime"], facts("Ubuntu", "Debian")), [["docker.io"]]
        )

    def test_several_ids_join_in_term_order(self):
        self.assertEqual(
            self.names(["cli", "runtime"], facts("Archlinux", "Archlinux")),
            [["docker-compose", "docker"]],
        )

    def test_an_undeclared_id_fails(self):
        with self.assertRaises(AnsibleError):
            self.names(["podman"], facts("Fedora", "RedHat"))

    def test_an_unmapped_family_fails(self):
        with self.assertRaises(AnsibleError):
            self.names(["runtime"], facts("openSUSE Leap", "Suse"))

    def test_missing_facts_fail(self):
        with self.assertRaises(AnsibleError):
            self.names(["runtime"], {"ansible_facts": {}})


if __name__ == "__main__":
    unittest.main()
