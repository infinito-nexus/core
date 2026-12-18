import re
import unittest
from typing import ClassVar

from utils.packages.calls import STATE_ABSENT, STATE_PRESENT
from utils.packages.installed import deb_pin_argv
from utils.packages.plan import (
    HOST_ARCHITECTURE_VAR,
    build_plan,
    ensure_published,
    merge_plans,
)
from utils.packages.schema import (
    SOURCE_AUR,
    SOURCE_BUILD,
    SOURCE_COPR,
    SOURCE_DOWNLOAD,
    SOURCE_FLATPAK,
    PackageSpec,
)
from utils.packages.sources import (
    AUR_BUILDER_USER,
    DOWNLOAD_CACHE_DIR,
    FLATPAK_COMMAND_DIR,
    FLATPAK_EXPORT_DIR,
    PACMAN_CONF,
)


def _only(plan, module):
    """Return the single call to *module*, failing when it is not unique."""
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


class TestExternalFetchRetries(unittest.TestCase):
    """Every call that fetches over the network carries a retry policy, the
    distribution's own repositories included: their mirror pools degrade
    independently of whatever retries the package manager does internally."""

    def _retried(self, plan):
        return {call.module for call in plan if call.retry is not None}

    def test_the_aur_build_is_retried(self):
        plan = build_plan(
            PackageSpec(("nfs-ganesha",), source=SOURCE_AUR), STATE_PRESENT
        )
        self.assertEqual(
            self._retried(plan), {"kewlfft.aur.aur", "ansible.builtin.package"}
        )

    def test_the_build_command_is_retried(self):
        spec = PackageSpec(("tool",), source=SOURCE_BUILD, build={"command": "make"})
        self.assertEqual(
            self._retried(build_plan(spec, STATE_PRESENT)),
            {"ansible.builtin.command", "ansible.builtin.package"},
        )

    def test_enabling_a_copr_is_retried(self):
        spec = PackageSpec(("pkg",), source=SOURCE_COPR, repo={"copr": "user/proj"})
        self.assertEqual(
            self._retried(build_plan(spec, STATE_PRESENT)),
            {"community.general.copr", "ansible.builtin.package"},
        )

    def test_adding_a_ppa_is_retried(self):
        spec = PackageSpec(("pkg",), repo={"ppa": "ppa:x/y"})
        self.assertEqual(
            self._retried(build_plan(spec, STATE_PRESENT)),
            {"ansible.builtin.apt_repository", "ansible.builtin.package"},
        )

    def test_a_plain_repository_install_is_retried(self):
        plan = build_plan(PackageSpec(("git",)), STATE_PRESENT)
        self.assertEqual(self._retried(plan), {"ansible.builtin.package"})


def _modules(plan):
    return [call.module for call in plan]


class TestBuildPlan(unittest.TestCase):
    def test_plain_repo_is_a_single_call(self):
        plan = build_plan(PackageSpec(("git",)), STATE_PRESENT)
        self.assertEqual(_modules(plan), ["ansible.builtin.package"])
        self.assertEqual(plan[0].args["state"], STATE_PRESENT)

    def test_empty_names_produce_no_calls(self):
        self.assertEqual(build_plan(PackageSpec(()), STATE_PRESENT), [])

    def test_a_version_pins_the_install_call_and_keeps_the_plain_name(self):
        spec = PackageSpec(
            ("wazuh-agent",),
            repo={"managed_externally": "x"},
            version="{{ WAZUH_AGENT_PACKAGE_VERSION }}",
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(plan[0].args["name"], ["wazuh-agent"])
        self.assertEqual(plan[0].pin, "{{ WAZUH_AGENT_PACKAGE_VERSION }}")

    def test_without_a_version_the_call_is_unpinned(self):
        self.assertIsNone(build_plan(PackageSpec(("git",)), STATE_PRESENT)[0].pin)

    def test_a_version_pins_only_its_own_name_not_a_bootstrap_package(self):
        spec = PackageSpec(
            ("micro",), repo={"bootstrap_package": "epel-release"}, version="1.0-1"
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual([call.pin for call in plan], [None, "1.0-1"])

    def test_a_version_without_a_plain_install_raises(self):
        spec = PackageSpec(("micro",), repo={"enable_existing": "crb"}, version="1.0-1")
        with self.assertRaises(ValueError):
            build_plan(spec, STATE_PRESENT)

    def test_absent_never_needs_the_source(self):
        spec = PackageSpec(("nfs-ganesha",), source="aur")
        plan = build_plan(spec, STATE_ABSENT)
        self.assertEqual(_modules(plan), ["ansible.builtin.package"])
        self.assertEqual(plan[0].args["state"], STATE_ABSENT)

    def test_aur_bootstraps_a_build_user_then_builds(self):
        plan = build_plan(PackageSpec(("nfs-ganesha",), source="aur"), STATE_PRESENT)
        self.assertEqual(
            _modules(plan),
            [
                "ansible.builtin.package",
                "ansible.builtin.user",
                "ansible.builtin.lineinfile",
                "kewlfft.aur.aur",
            ],
        )
        self.assertEqual(plan[-1].become_user, AUR_BUILDER_USER)

    def test_copr_enables_before_installing(self):
        spec = PackageSpec(("foo",), source="copr", repo={"copr": "user/project"})
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(
            _modules(plan), ["community.general.copr", "ansible.builtin.package"]
        )

    def test_ppa_adds_the_repository_before_installing(self):
        spec = PackageSpec(("foo",), source="ppa", repo={"ppa": "ppa:user/foo"})
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(
            _modules(plan),
            ["ansible.builtin.apt_repository", "ansible.builtin.package"],
        )

    def test_copr_without_repo_raises(self):
        with self.assertRaises(ValueError):
            build_plan(PackageSpec(("foo",), source="copr"), STATE_PRESENT)

    def test_build_installs_depends_then_runs_the_command(self):
        spec = PackageSpec(
            ("foo",),
            source="build",
            build={
                "command": "make install",
                "depends": ["gcc"],
                "creates": "/usr/bin/foo",
            },
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(
            _modules(plan), ["ansible.builtin.package", "ansible.builtin.command"]
        )
        self.assertEqual(plan[1].args["cmd"], "make install")

    def test_build_without_block_raises(self):
        with self.assertRaises(ValueError):
            build_plan(PackageSpec(("foo",), source="build"), STATE_PRESENT)

    def test_bootstrap_package_repo_installs_the_enabler_first(self):
        spec = PackageSpec(("micro",), repo={"bootstrap_package": "epel-release"})
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(plan[0].args["name"], ["epel-release"])
        self.assertEqual(plan[1].args["name"], ["micro"])

    def test_enable_existing_uses_dnf_with_the_repo(self):
        spec = PackageSpec(
            ("libntirpc",),
            repo={"enable_existing": "updates-testing", "state": "latest"},
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(_modules(plan), ["ansible.builtin.dnf"])
        self.assertEqual(plan[0].args["enablerepo"], "updates-testing")

    def test_pacman_section_is_uncommented_before_the_install(self):
        spec = PackageSpec(("steam",), repo={"pacman_section": "multilib"})
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(
            _modules(plan), ["ansible.builtin.replace", "community.general.pacman"]
        )
        self.assertEqual(plan[0].args["path"], PACMAN_CONF)
        self.assertIn("multilib", plan[0].args["regexp"])
        self.assertTrue(plan[1].args["update_cache"])
        self.assertEqual(plan[1].args["name"], ["steam"])

    def test_pacman_section_regex_matches_the_stock_pacman_conf(self):
        spec = PackageSpec(("steam",), repo={"pacman_section": "multilib"})
        call = build_plan(spec, STATE_PRESENT)[0]
        stock = "#[multilib]\n#Include = /etc/pacman.d/mirrorlist\n"
        enabled = re.sub(
            call.args["regexp"],
            call.args["replace"].replace("\\n", "\n"),
            stock,
            flags=re.MULTILINE,
        )
        self.assertEqual(enabled, "[multilib]\nInclude = /etc/pacman.d/mirrorlist\n")
        self.assertEqual(
            re.sub(
                call.args["regexp"],
                call.args["replace"].replace("\\n", "\n"),
                enabled,
                flags=re.MULTILINE,
            ),
            enabled,
        )

    def test_externally_managed_repo_only_installs(self):
        spec = PackageSpec(("docker-ce",), repo={"managed_externally": "role does it"})
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(_modules(plan), ["ansible.builtin.package"])

    def test_full_repo_definition_is_rendered_first(self):
        spec = PackageSpec(
            ("nfs-ganesha",),
            repo={
                "name": "sig",
                "description": "SIG",
                "baseurl": "https://example/",
                "gpgkey": "https://example/key",
            },
        )
        plan = build_plan(spec, STATE_PRESENT)
        self.assertEqual(
            _modules(plan),
            ["ansible.builtin.yum_repository", "ansible.builtin.package"],
        )


class TestDownloadSource(unittest.TestCase):
    """A vendor artefact is fetched against its pin and installed from disk,
    so what the package manager receives is the file the registry describes."""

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
    """A Flatpak id is installed from a remote and exposed under the name the
    role actually invokes."""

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


class TestEnsurePublished(unittest.TestCase):
    """A host the source publishes nothing for is refused by name, before the
    remote answers with an anonymous ``Nothing matches``."""

    SPEC = PackageSpec(
        ("org.blender.Blender",), source=SOURCE_FLATPAK, architectures=("amd64",)
    )
    BY_KERNEL: ClassVar[dict[str, str]] = {"x86_64": "amd64", "aarch64": "arm64"}

    def _ensure(self, kernel, spec=SPEC, distribution="centos"):
        ensure_published("blender", distribution, kernel, self.BY_KERNEL, spec)

    def test_an_unpublished_architecture_names_package_distro_and_arch(self):
        with self.assertRaises(ValueError) as caught:
            self._ensure("aarch64")
        for word in ("blender", "centos", "arm64", "org.blender.Blender", "amd64"):
            with self.subTest(word=word):
                self.assertIn(word, str(caught.exception))

    def test_a_published_architecture_passes(self):
        self._ensure("x86_64")

    def test_an_unmapped_kernel_architecture_fails_loud(self):
        for kernel in ("riscv64", ""):
            with (
                self.subTest(kernel=kernel),
                self.assertRaises(ValueError) as caught,
            ):
                self._ensure(kernel)
            self.assertIn(HOST_ARCHITECTURE_VAR, str(caught.exception))

    def test_an_entry_without_architectures_passes_everywhere(self):
        for kernel in ("aarch64", "riscv64"):
            with self.subTest(kernel=kernel):
                self._ensure(kernel, PackageSpec(("blender",)), "fedora")


def _plan(*names, **spec):
    return build_plan(PackageSpec(tuple(names), **spec), STATE_PRESENT)


def _names(call):
    return call.args["name"]


class TestMergePlans(unittest.TestCase):
    def test_plain_plans_share_one_call(self):
        merged = merge_plans([_plan("git"), _plan("curl", "jq")])
        self.assertEqual(len(merged), 1)
        self.assertEqual([_names(call) for call in merged[0]], [["git", "curl", "jq"]])

    def test_a_name_requested_twice_is_installed_once(self):
        merged = merge_plans([_plan("git"), _plan("git")])
        self.assertEqual(_names(merged[0][0]), ["git"])

    def test_bootstrap_packages_install_before_every_name(self):
        epel = {"repo": {"bootstrap_package": "epel-release"}}
        merged = merge_plans(
            [_plan("git"), _plan("micro", **epel), _plan("jq", **epel)]
        )
        self.assertEqual(
            [_names(call) for call in merged[0]],
            [["epel-release"], ["git", "micro", "jq"]],
        )

    def test_a_plan_with_other_modules_runs_unchanged_after_the_merged_one(self):
        aur = _plan("caffeine", source=SOURCE_AUR)
        merged = merge_plans([aur, _plan("git")])
        self.assertEqual([_names(call) for call in merged[0]], [["git"]])
        self.assertEqual(merged[1], aur)

    def test_plans_of_different_states_never_merge(self):
        absent = build_plan(PackageSpec(("postfix",)), STATE_ABSENT)
        merged = merge_plans([_plan("git"), absent])
        self.assertEqual(
            [(call.args["state"], _names(call)) for plan in merged for call in plan],
            [(STATE_PRESENT, ["git"]), (STATE_ABSENT, ["postfix"])],
        )

    def test_no_plans_merge_to_nothing(self):
        self.assertEqual(merge_plans([]), [])

    def test_the_merged_call_keeps_the_retry_policy(self):
        merged = merge_plans([_plan("git"), _plan("curl")])
        self.assertIsNotNone(merged[0][0].retry)


if __name__ == "__main__":
    unittest.main()
