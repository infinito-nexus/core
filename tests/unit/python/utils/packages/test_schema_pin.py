# covers: meta/distros.yml
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml
from utils.packages.registry import build_registry, resolve
from utils.packages.schema import DISTRO_FAMILY, PackagesShapeError

EXPRESSION = "{{ lookup('config', 'web-app-example', 'services.server.version') }}-1"
SOURCE = {
    "name": "example",
    "description": "Example packages",
    "baseurl": "https://packages.example.org/apt/",
    "gpgkey": "https://packages.example.org/key.asc",
    "fingerprint": "0123456789ABCDEF0123456789ABCDEF01234567",
}
APT_SOURCE = {**SOURCE, "suite": "stable", "components": ["main"]}


class _Declared(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _spec(self, key: str, entry: dict, distro: str):
        meta = self.root / "roles" / "role-a" / "meta"
        meta.mkdir(parents=True, exist_ok=True)
        dump_yaml(str(meta / "packages.yml"), {"example": {key: entry}})
        return resolve(build_registry(self.root)["example"], distro)

    def _refused(self, key: str, entry: dict) -> str:
        distro = next(d for d, family in DISTRO_FAMILY.items() if key in (d, family))
        with self.assertRaises(PackagesShapeError) as caught:
            self._spec(key, entry, distro)
        self.assertIn(f"example.{key}", str(caught.exception))
        return str(caught.exception)


class TestDeclaredVersion(_Declared):
    def _entry(self, version, **further) -> dict:
        return {"names": ["example"], "version": version, **further}

    def test_a_full_version_reaches_the_spec_and_forbids_a_downgrade(self):
        spec = self._spec("Debian", self._entry("1:1.4.2-1"), "ubuntu")
        self.assertEqual((spec.version, spec.allow_downgrade), ("1:1.4.2-1", False))

    def test_an_entry_without_a_version_stays_unpinned(self):
        self.assertIsNone(
            self._spec("Debian", {"names": ["example"]}, "debian").version
        )

    def test_an_expression_is_kept_for_the_deploy(self):
        entry = self._entry(EXPRESSION, allow_downgrade="{{ example_down }}")
        for key, distro in (("RedHat", "fedora"), ("centos", "centos")):
            with self.subTest(key=key):
                spec = self._spec(key, entry, distro)
                self.assertEqual(
                    (spec.version, spec.allow_downgrade),
                    (EXPRESSION, "{{ example_down }}"),
                )

    def test_arch_cannot_hold_a_version(self):
        for key in ("Archlinux", "arch"):
            for version in ("1.4.2-1", EXPRESSION):
                with self.subTest(key=key, version=version):
                    self.assertIn("Archlinux", self._refused(key, self._entry(version)))

    def test_a_version_that_is_not_exact_is_refused(self):
        for key, version in (
            ("Debian", "1.4.*"),
            ("Debian", ""),
            ("Debian", 1.4),
            ("Debian", "0:1.4.2-1"),
            ("Debian", "1.4.2-1 other"),
            ("RedHat", "1.4.2"),
            ("RedHat", "1.4.2-*"),
            ("RedHat", "0:1.4.2-1.el10"),
        ):
            with self.subTest(key=key, version=version):
                self.assertIn("full quoted", self._refused(key, self._entry(version)))

    def test_only_plain_names_can_be_pinned(self):
        for names in ([], ["example", "other=1.0"], ["example:arm64"], ["ex*"]):
            with self.subTest(names=names):
                entry = {"names": names, "version": "1.4.2-1"}
                self.assertIn("plain package names", self._refused("Debian", entry))

    def test_a_source_that_offers_one_version_only_is_refused(self):
        entry = self._entry("1.4.2-1", source="ppa", repo={"ppa": "ppa:example/ppa"})
        self.assertIn("source 'repo'", self._refused("ubuntu", entry))

    def test_a_repository_enabled_for_one_call_cannot_carry_a_pin(self):
        entry = self._entry("1.4.2-1.el10", repo={"enable_existing": "crb"})
        self.assertIn("enable_existing", self._refused("centos", entry))

    def test_the_switch_needs_a_version_and_a_boolean(self):
        self.assertIn(
            "needs a version",
            self._refused("Debian", {"names": ["example"], "allow_downgrade": True}),
        )
        self.assertIn(
            "boolean",
            self._refused("Debian", self._entry("1.4.2-1", allow_downgrade="yes")),
        )


class TestDeclaredSource(_Declared):
    def _entry(self, repo: dict) -> dict:
        return {"names": ["example"], "repo": repo}

    def test_a_source_with_its_fingerprint_is_accepted(self):
        for key, distro, repo in (
            ("Debian", "debian", APT_SOURCE),
            ("RedHat", "fedora", SOURCE),
        ):
            with self.subTest(key=key):
                spec = self._spec(key, self._entry(repo), distro)
                self.assertEqual(spec.repo, repo)

    def test_a_source_without_its_fingerprint_is_refused(self):
        for key, repo in (("Debian", APT_SOURCE), ("RedHat", SOURCE)):
            with self.subTest(key=key):
                unproven = {k: v for k, v in repo.items() if k != "fingerprint"}
                self.assertIn(
                    "missing ['fingerprint']", self._refused(key, self._entry(unproven))
                )

    def test_a_fingerprint_nothing_checks_is_refused(self):
        repo = {
            "managed_externally": "the role adds it",
            "fingerprint": SOURCE["fingerprint"],
        }
        self.assertIn("needs a baseurl", self._refused("Debian", self._entry(repo)))

    def test_the_signature_check_cannot_be_switched_off(self):
        repo = {**SOURCE, "gpgcheck": False}
        self.assertIn(
            "unknown ['gpgcheck']", self._refused("RedHat", self._entry(repo))
        )

    def test_arch_cannot_register_a_source(self):
        self.assertIn("Archlinux", self._refused("Archlinux", self._entry(SOURCE)))

    def test_values_that_would_reach_a_file_unchecked_are_refused(self):
        for change in (
            {"name": "../example"},
            {"baseurl": "http://packages.example.org/apt/"},
            {"baseurl": "https://packages.example.org/apt/\nTrusted: yes"},
            {"gpgkey": "http://packages.example.org/key.asc"},
            {"baseurl": "https://packages.example.org/,http://other.example.org/"},
            {"description": "Example\nTrusted: yes"},
            {"fingerprint": SOURCE["fingerprint"][:-1]},
            {"fingerprint": SOURCE["fingerprint"].lower()},
            {"suite": "stable\nTrusted: yes"},
            {"components": []},
            {"components": ["main\nTrusted: yes"]},
        ):
            with self.subTest(change=change):
                message = self._refused("Debian", self._entry({**APT_SOURCE, **change}))
                self.assertIn(next(iter(change)), message)


if __name__ == "__main__":
    unittest.main()
