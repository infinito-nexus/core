import tempfile
import unittest
from pathlib import Path

from utils.github.variant.pools import ARCHITECTURES
from utils.packages.registry import build_registry, resolve
from utils.packages.schema import SOURCE_AUR, PackagesShapeError

from .test_registry import _write_role


class TestRegistryEntryFields(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _declaration(self, package_id: str):
        return build_registry(self.root)[package_id]

    def _versioned(self, entry) -> None:
        _write_role(self.root, "role-a", {"agent": {"Debian": entry}})

    def test_a_literal_version_is_carried(self):
        self._versioned({"names": ["agent"], "version": "4.14.6-1"})
        self.assertEqual(
            resolve(self._declaration("agent"), "debian").version, "4.14.6-1"
        )

    def test_a_jinja_version_is_carried_unrendered(self):
        self._versioned({"names": ["agent"], "version": "{{ AGENT_VERSION }}"})
        self.assertEqual(
            resolve(self._declaration("agent"), "debian").version, "{{ AGENT_VERSION }}"
        )

    def test_an_entry_without_version_has_none(self):
        self._versioned(["agent"])
        self.assertIsNone(resolve(self._declaration("agent"), "debian").version)

    def test_an_empty_version_raises(self):
        self._versioned({"names": ["agent"], "version": " "})
        with self.assertRaisesRegex(PackagesShapeError, "must be a non-empty string"):
            resolve(self._declaration("agent"), "debian")

    def test_a_non_string_version_raises(self):
        self._versioned({"names": ["agent"], "version": 4.14})
        with self.assertRaises(PackagesShapeError):
            resolve(self._declaration("agent"), "debian")

    def test_a_version_for_several_names_raises(self):
        self._versioned({"names": ["agent", "helper"], "version": "1"})
        with self.assertRaisesRegex(PackagesShapeError, "pins exactly one name, got 2"):
            resolve(self._declaration("agent"), "debian")

    def test_a_version_outside_the_repo_source_raises(self):
        self._versioned({"names": ["agent"], "source": SOURCE_AUR, "version": "1"})
        with self.assertRaisesRegex(PackagesShapeError, "version needs source 'repo'"):
            resolve(self._declaration("agent"), "debian")

    def test_download_without_a_checksum_raises(self):
        _write_role(
            self.root,
            "role-a",
            {
                "editor": {
                    "Debian": {
                        "names": ["editor"],
                        "source": "download",
                        "download": {"url": "https://vendor.example/editor.deb"},
                    }
                }
            },
        )
        with self.assertRaises(PackagesShapeError) as ctx:
            resolve(self._declaration("editor"), "debian")
        self.assertIn("checksum", str(ctx.exception))

    def test_download_rejects_a_weak_digest(self):
        _write_role(
            self.root,
            "role-a",
            {
                "editor": {
                    "Debian": {
                        "names": ["editor"],
                        "source": "download",
                        "download": {
                            "url": "https://vendor.example/editor.deb",
                            "checksum": "md5:" + "a" * 32,
                        },
                    }
                }
            },
        )
        with self.assertRaises(PackagesShapeError):
            resolve(self._declaration("editor"), "debian")

    def test_download_rejects_a_plaintext_url(self):
        _write_role(
            self.root,
            "role-a",
            {
                "editor": {
                    "Debian": {
                        "names": ["editor"],
                        "source": "download",
                        "download": {
                            "url": "http://vendor.example/editor.deb",
                            "checksum": "sha256:" + "a" * 64,
                        },
                    }
                }
            },
        )
        with self.assertRaises(PackagesShapeError) as ctx:
            resolve(self._declaration("editor"), "debian")
        self.assertIn("https", str(ctx.exception))

    def test_download_source_without_its_block_raises(self):
        _write_role(
            self.root,
            "role-a",
            {"editor": {"Debian": {"names": ["editor"], "source": "download"}}},
        )
        with self.assertRaises(PackagesShapeError):
            resolve(self._declaration("editor"), "debian")

    def test_a_pinned_download_resolves(self):
        _write_role(
            self.root,
            "role-a",
            {
                "editor": {
                    "Debian": {
                        "names": ["editor"],
                        "source": "download",
                        "download": {
                            "url": "https://vendor.example/editor.deb",
                            "checksum": "sha256:" + "a" * 64,
                        },
                    }
                }
            },
        )
        spec = resolve(self._declaration("editor"), "debian")
        self.assertEqual(spec.source, "download")
        self.assertEqual(spec.download["url"], "https://vendor.example/editor.deb")

    def _download_repo_files(self, repo_files):
        _write_role(
            self.root,
            "role-a",
            {
                "editor": {
                    "RedHat": {
                        "names": ["editor"],
                        "source": "download",
                        "download": {
                            "url": "https://vendor.example/editor.rpm",
                            "checksum": "sha256:" + "a" * 64,
                            "repo_files": repo_files,
                        },
                    }
                }
            },
        )
        return resolve(self._declaration("editor"), "fedora")

    def test_download_repo_files_under_a_repo_dir_resolve(self):
        spec = self._download_repo_files(["/etc/yum.repos.d/editor.repo"])
        self.assertEqual(spec.download["repo_files"], ["/etc/yum.repos.d/editor.repo"])

    def test_download_repo_files_outside_a_repo_dir_raise(self):
        for repo_files in (
            ["/etc/passwd"],
            ["/etc/yum.repos.d/../shadow"],
            ["/etc/yum.repos.d"],
            ["etc/yum.repos.d/editor.repo"],
            "/etc/yum.repos.d/editor.repo",
        ):
            with self.subTest(repo_files=repo_files):
                with self.assertRaises(PackagesShapeError) as ctx:
                    self._download_repo_files(repo_files)
                self.assertIn("repo_files", str(ctx.exception))

    def _architectures(self, value):
        entry = {"names": ["org.example.App"], "source": "flatpak"}
        if value is not None:
            entry["architectures"] = value
        _write_role(self.root, "role-a", {"app": {"centos": entry}})
        return resolve(self._declaration("app"), "centos").architectures

    def test_an_entry_without_architectures_takes_every_one(self):
        self.assertEqual(self._architectures(None), ARCHITECTURES)

    def test_an_entry_narrows_to_its_declared_architectures(self):
        self.assertEqual(self._architectures(["amd64"]), ("amd64",))

    def test_an_unknown_entry_key_is_refused(self):
        _write_role(
            self.root,
            "role-a",
            {"app": {"centos": {"names": ["app"], "architecture": ["amd64"]}}},
        )
        with self.assertRaises(PackagesShapeError) as ctx:
            resolve(self._declaration("app"), "centos")
        self.assertIn("architecture", str(ctx.exception))

    def test_an_entry_key_beside_the_distro_keys_is_refused(self):
        _write_role(
            self.root,
            "role-a",
            {"app": {"centos": ["app"], "architectures": ["amd64"]}},
        )
        with self.assertRaises(PackagesShapeError) as ctx:
            build_registry(self.root)
        self.assertIn("architectures", str(ctx.exception))

    def test_architectures_reject_what_no_host_can_match(self):
        for value in ("amd64", [], ["x86_64"]):
            with (
                self.subTest(value=value),
                self.assertRaises(PackagesShapeError) as ctx,
            ):
                self._architectures(value)
            self.assertIn("architectures", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
