import unittest

from utils.packages.calls import STATE_ABSENT, STATE_PRESENT
from utils.packages.installed import deb_pin_argv
from utils.packages.plan import build_plan
from utils.packages.schema import SOURCE_DOWNLOAD, SOURCE_FLATPAK, PackageSpec
from utils.packages.sources import (
    DOWNLOAD_CACHE_DIR,
    FLATPAK_COMMAND_DIR,
    FLATPAK_EXPORT_DIR,
)


def _only(plan, module):
    calls = [call for call in plan if call.module == module]
    assert len(calls) == 1, f"{module} appears {len(calls)} times"
    return calls[0]


_DEB = {
    "url": "https://vendor.example/pool/editor_1.2.3_amd64.deb",
    "checksum": "sha256:" + "a" * 64,
}
_RPM = {
    "url": "https://vendor.example/pool/editor-1.2.3.el8.x86_64.rpm",
    "checksum": "sha256:" + "b" * 64,
}


def _modules(plan):
    return [call.module for call in plan]


class TestDownloadSource(unittest.TestCase):
    def test_the_deb_is_fetched_with_its_checksum_then_installed(self):
        plan = build_plan(
            PackageSpec(("editor",), source=SOURCE_DOWNLOAD, download=_DEB),
            STATE_PRESENT,
        )
        self.assertEqual(
            _modules(plan),
            [
                "ansible.builtin.package",
                "ansible.builtin.file",
                "ansible.builtin.get_url",
                "ansible.builtin.apt",
                "ansible.builtin.package",
            ],
        )
        tools, cache, fetch, install, confirm = plan
        self.assertEqual(tools.args["name"], ["xz-utils"])
        self.assertEqual(cache.args["path"], DOWNLOAD_CACHE_DIR)
        self.assertEqual(cache.args["owner"], "root")
        self.assertEqual(confirm.args["name"], ["editor"])
        self.assertEqual(fetch.args["url"], _DEB["url"])
        self.assertEqual(fetch.args["checksum"], _DEB["checksum"])
        self.assertEqual(
            fetch.args["dest"], f"{DOWNLOAD_CACHE_DIR}/editor_1.2.3_amd64.deb"
        )
        self.assertEqual(install.args, {"deb": fetch.args["dest"]})

    def test_the_deb_install_is_the_call_the_minimum_check_reads(self):
        plan = build_plan(
            PackageSpec(("editor",), source=SOURCE_DOWNLOAD, download=_DEB),
            STATE_PRESENT,
        )
        install = _only(plan, "ansible.builtin.apt")
        self.assertEqual(
            deb_pin_argv(install),
            [
                "dpkg-deb",
                "--field",
                f"{DOWNLOAD_CACHE_DIR}/editor_1.2.3_amd64.deb",
                "Package",
                "Version",
            ],
        )

    def test_the_rpm_is_installed_from_the_fetched_path(self):
        plan = build_plan(
            PackageSpec(("editor",), source=SOURCE_DOWNLOAD, download=_RPM),
            STATE_PRESENT,
        )
        self.assertEqual(
            _modules(plan),
            [
                "ansible.builtin.file",
                "ansible.builtin.get_url",
                "ansible.builtin.dnf",
                "ansible.builtin.package",
            ],
        )
        _cache, fetch, install, confirm = plan
        self.assertEqual(install.args["name"], [fetch.args["dest"]])
        self.assertEqual(install.args["state"], STATE_PRESENT)
        self.assertEqual(confirm.args["name"], ["editor"])

    def test_declared_repo_files_are_removed_before_the_confirm(self):
        repo_file = "/etc/yum.repos.d/editor.repo"
        plan = build_plan(
            PackageSpec(
                ("editor",),
                source=SOURCE_DOWNLOAD,
                download={**_RPM, "repo_files": [repo_file]},
            ),
            STATE_PRESENT,
        )
        self.assertEqual(
            _modules(plan),
            [
                "ansible.builtin.file",
                "ansible.builtin.get_url",
                "ansible.builtin.dnf",
                "ansible.builtin.file",
                "ansible.builtin.package",
            ],
        )
        self.assertEqual(plan[3].args, {"path": repo_file, "state": "absent"})

    def test_an_unsupported_artefact_is_refused(self):
        spec = PackageSpec(
            ("editor",),
            source=SOURCE_DOWNLOAD,
            download={"url": "https://vendor.example/editor.AppImage", "checksum": "x"},
        )
        with self.assertRaises(ValueError) as caught:
            build_plan(spec, STATE_PRESENT)
        self.assertIn(".AppImage", str(caught.exception))

    def test_a_query_string_does_not_hide_the_artefact_type(self):
        spec = PackageSpec(
            ("editor",),
            source=SOURCE_DOWNLOAD,
            download={**_DEB, "url": _DEB["url"] + "?token=abc"},
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertIn("ansible.builtin.apt", _modules(plan))
        fetch = _only(plan, "ansible.builtin.get_url")
        self.assertEqual(
            fetch.args["dest"], f"{DOWNLOAD_CACHE_DIR}/editor_1.2.3_amd64.deb"
        )

    def test_the_source_without_its_block_is_refused(self):
        spec = PackageSpec(("editor",), source=SOURCE_DOWNLOAD)
        with self.assertRaises(ValueError):
            build_plan(spec, STATE_PRESENT)

    def test_the_fetch_is_retried(self):
        plan = build_plan(
            PackageSpec(("editor",), source=SOURCE_DOWNLOAD, download=_DEB),
            STATE_PRESENT,
        )
        self.assertIsNotNone(_only(plan, "ansible.builtin.get_url").retry)

    def test_removal_goes_through_the_host_manager(self):
        plan = build_plan(
            PackageSpec(("editor",), source=SOURCE_DOWNLOAD, download=_DEB),
            STATE_ABSENT,
        )
        self.assertEqual(_modules(plan), ["ansible.builtin.package"])
        self.assertEqual(plan[0].args["name"], ["editor"])


class TestFlatpakSource(unittest.TestCase):
    def test_the_runtime_and_remote_come_before_the_application(self):
        spec = PackageSpec(("org.blender.Blender",), source=SOURCE_FLATPAK)
        self.assertEqual(
            _modules(build_plan(spec, STATE_PRESENT)),
            [
                "ansible.builtin.package",
                "community.general.flatpak_remote",
                "community.general.flatpak",
            ],
        )

    def test_a_declared_command_is_linked_onto_the_path(self):
        spec = PackageSpec(
            ("org.blender.Blender",),
            source=SOURCE_FLATPAK,
            flatpak={"command": "blender"},
        )
        link = build_plan(spec, STATE_PRESENT)[-1]
        self.assertEqual(link.module, "ansible.builtin.file")
        self.assertEqual(link.args["state"], "link")
        self.assertEqual(link.args["dest"], f"{FLATPAK_COMMAND_DIR}/blender")
        self.assertEqual(link.args["src"], f"{FLATPAK_EXPORT_DIR}/org.blender.Blender")

    def test_without_a_command_nothing_is_linked(self):
        spec = PackageSpec(("org.blender.Blender",), source=SOURCE_FLATPAK)
        self.assertNotIn(
            "ansible.builtin.file", _modules(build_plan(spec, STATE_PRESENT))
        )

    def test_the_remote_and_the_install_are_retried(self):
        spec = PackageSpec(("org.blender.Blender",), source=SOURCE_FLATPAK)
        retried = {
            call.module for call in build_plan(spec, STATE_PRESENT) if call.retry
        }
        self.assertEqual(
            retried,
            {
                "ansible.builtin.package",
                "community.general.flatpak_remote",
                "community.general.flatpak",
            },
        )

    def test_removal_goes_through_the_host_manager(self):
        spec = PackageSpec(("org.blender.Blender",), source=SOURCE_FLATPAK)
        self.assertEqual(
            _modules(build_plan(spec, STATE_ABSENT)), ["ansible.builtin.package"]
        )


if __name__ == "__main__":
    unittest.main()
