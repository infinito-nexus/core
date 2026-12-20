from __future__ import annotations

import importlib
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

from ._fake_opentofu_build import (
    EXTRA_PROVIDER,
    FLAVORS,
    HELD_DIRECTORY,
    OPENTOFU,
    SKIP_DOWNLOAD,
    Build,
    plant_flavor_provider,
    roots,
)

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.test_runner_build"
)
BUILD = _unit.BUILD
EXPORT_TOOLS = _unit.EXPORT_TOOLS
OLD = _unit.OLD
ROLE = _unit.ROLE
RUNNER = _unit.RUNNER
installation_methods = _unit.installation_methods
resolve = _unit.resolve

RUNNER_SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-semaphore"
    / "files"
    / "shell"
    / "runner"
    / "build.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"
FAKE_TOFU = read_text(str(FIXTURES / "tofu.sh"))
FAKE_AGE = read_text(str(FIXTURES / "age.sh"))
FAKE_KEEPASSXC = read_text(str(FIXTURES / "keepassxc-cli.sh"))


def run_runner_script(
    *args: str, src: str, script: Path = RUNNER_SCRIPT
) -> subprocess.CompletedProcess:
    """Args:
        args: subcommand and arguments of the runner build script.
        src: checkout the script reads as INFINITO_SRC_DIR.
        script: the runner build script, whose role files are those beside it.

    Returns:
        The finished script run.
    """
    return subprocess.run(
        ["bash", str(script), *args],
        env={**os.environ, "INFINITO_SRC_DIR": src},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@unittest.skipUnless(shutil.which("setpriv"), "setpriv is not installed")
class TestRunnerScript(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.entry = scratch / "bin" / "runner-entry"
        self.empty = scratch / "empty"
        self.empty.mkdir()

    def test_the_sandbox_entry_starts_the_spawner_of_the_checkout(self) -> None:
        result = run_runner_script("sandbox", str(self.entry), src=str(PROJECT_ROOT))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.access(self.entry, os.X_OK))
        command = read_text(str(self.entry)).splitlines()[1].split()
        self.assertTrue(Path(command[command.index("-s") + 1]).is_file())

    def test_the_sandbox_entry_starts_the_spawner_beside_the_script(self) -> None:
        result = run_runner_script("sandbox", str(self.entry), src=str(self.empty))
        self.assertEqual(result.returncode, 0, result.stderr)
        command = read_text(str(self.entry)).splitlines()[1].split()
        self.assertEqual(
            Path(command[command.index("-s") + 1]),
            RUNNER_SCRIPT.parents[2] / "python" / "sandbox" / "spawner.py",
        )

    def test_negative_control_sources_without_the_spawner_fail(self) -> None:
        script = self.empty / "shell" / "runner" / "build.sh"
        script.parent.mkdir(parents=True)
        shutil.copyfile(RUNNER_SCRIPT, script)
        result = run_runner_script(
            "sandbox", str(self.entry), src=str(PROJECT_ROOT), script=script
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.entry.exists())

    def test_an_unknown_step_is_refused(self) -> None:
        result = run_runner_script("unknown", src=str(PROJECT_ROOT))
        self.assertEqual(result.returncode, 2)


class TestRunnerRelease(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.release = scratch / "release"

    def test_the_release_step_copies_the_changelog_of_its_tree(self) -> None:
        result = run_runner_script("release", str(self.release), src=str(PROJECT_ROOT))
        self.assertEqual(result.returncode, 0, result.stderr)
        copy = self.release / "CHANGELOG.md"
        self.assertEqual(
            copy.read_text(),  # nocheck: cache-read tempdir
            read_text(str(PROJECT_ROOT / "CHANGELOG.md")),
        )

    def test_negative_control_a_release_without_a_target_fails(self) -> None:
        result = run_runner_script("release", src=str(PROJECT_ROOT))
        self.assertNotEqual(result.returncode, 0)


class TestOpenTofuLayer(unittest.TestCase):
    def setUp(self) -> None:
        self.build = Build(RUNNER["opentofu_version"])
        self.addCleanup(self.build.close)

    def built(self):
        mirrored = self.build.run("mirror", str(self.build.opentofu), "linux_amd64")
        self.assertEqual(mirrored.returncode, 0, mirrored.stderr)
        mirror_calls = self.build.calls()
        validated = self.build.run("validate", str(self.build.opentofu))
        return mirror_calls, validated

    def test_the_build_pins_and_verifies_opentofu(self) -> None:
        args = resolve(primary=[ROLE], tag=OLD)["SEMAPHORE_RUNNER_BUILD_ARGS"]
        self.assertEqual(
            args["SEMAPHORE_OPENTOFU_URL"],
            RUNNER["opentofu_url_amd64"].replace(
                "{version}", RUNNER["opentofu_version"]
            ),
        )
        self.assertRegex(args["SEMAPHORE_OPENTOFU_SHA256"], r"^[0-9a-f]{64}$")
        archive, digest = self.build.archive(FAKE_TOFU)
        binary = self.build.prefix() / "bin" / "tofu"
        for wrong in ("0" * 64, digest[:-1], "not-a-sum"):
            with self.subTest(sum=wrong):
                result = self.build.run("install", str(archive), wrong, str(binary))
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(binary.exists())
        result = self.build.run("install", str(archive), digest, str(binary))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OpenTofu v1.13.9", result.stdout)

    def test_the_build_initialises_every_root_offline(self) -> None:
        mirror_calls, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertTrue(all(call["cli_config"] is None for call in mirror_calls))
        inits = [c for c in self.build.calls() if c["argv"][0] == "init"]
        self.assertEqual(len(inits), len(roots()) * len(FLAVORS))
        for call in self.build.calls():
            self.assertEqual(call["cli_config"], str(self.build.opentofu / "tofurc"))
        for call in inits:
            self.assertIn("-backend=false", call["argv"])
            self.assertIn("-lockfile=readonly", call["argv"])

    def test_the_validated_record_lists_every_pair_in_root_order(self) -> None:
        _, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        names = [
            *sorted(path.name for path in (OPENTOFU / "roots").iterdir()),
            "records",
            "zone",
        ]
        self.assertEqual(
            [
                line
                for line in validated.stdout.splitlines()
                if line.startswith("validated ")
            ],
            [f"validated {name} with {flavor}" for name in names for flavor in FLAVORS],
        )

    def test_a_broken_pair_fails_validate_and_shows_its_error(self) -> None:
        broken = self.mirror_of(
            skip='  if [[ "$3" != knot ]]; then\n', flavor_only=EXTRA_PROVIDER
        )
        validated = broken.run("validate", str(broken.opentofu))
        self.assertNotEqual(validated.returncode, 0)
        self.assertIn(
            f"provider {EXTRA_PROVIDER} is not in the mirror", validated.stderr
        )
        self.assertIn("validated", validated.stdout)

    def test_negative_control_a_lane_that_drops_its_status_hides_a_broken_pair(
        self,
    ) -> None:
        broken = self.mirror_of(
            skip='  if [[ "$3" != knot ]]; then\n', flavor_only=EXTRA_PROVIDER
        )
        script = broken.directory / "blind.sh"
        script.write_text(
            read_text(str(BUILD)).replace("wait -n || failed=1", "wait -n || true"),
            encoding="utf-8",
        )
        broken.script = script
        validated = broken.run("validate", str(broken.opentofu))
        self.assertEqual(validated.returncode, 0, validated.stderr)

    def test_the_cli_config_installs_from_the_mirror_only(self) -> None:
        _, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertTrue(self.build.mirrored())
        inits = [c for c in self.build.calls() if c["argv"][0] == "init"]
        self.assertTrue(inits)
        for call in inits:
            self.assertEqual(
                installation_methods(call["cli_config_text"]),
                [("filesystem_mirror", str(self.build.mirror))],
            )

    def test_the_mirror_installs_the_module_tree_of_every_root_first(self) -> None:
        mirror_calls, _ = self.built()
        gets = [call for call in mirror_calls if call["argv"] == ["get"]]
        self.assertEqual(
            sorted((roots()[get["main"]], get["dns"]) for get in gets),
            sorted((root, dns) for root in roots().values() for dns in self.dns()),
        )
        self.assertTrue(all(get["cli_config"] is None for get in gets))
        for before, call in itertools.pairwise(mirror_calls):
            if call["argv"][:2] == ["providers", "mirror"]:
                self.assertEqual(before["argv"], ["get"])
                self.assertEqual(before["main"], call["main"])

    def dns(self):
        return [
            read_text(str(OPENTOFU / "modules" / f"dns-{flavor}" / "main.tf.json"))
            for flavor in FLAVORS
        ]

    def mirror_of(self, skip=SKIP_DOWNLOAD, flavor_only=None):
        """Args:
            skip: the line of ``build.sh`` that decides whether a pair skips its download.
            flavor_only: a provider only the ``route53`` flavor requires, pinned by every root lock.

        Returns:
            The :class:`Build` after a successful ``mirror``.
        """
        build = Build(RUNNER["opentofu_version"])
        self.addCleanup(build.close)
        if flavor_only:
            plant_flavor_provider(build.opentofu, flavor_only)
        script = build.directory / "build.sh"
        script.write_text(
            read_text(str(BUILD)).replace(SKIP_DOWNLOAD, skip), encoding="utf-8"
        )
        build.script = script
        result = build.run("mirror", str(build.opentofu), "linux_amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        return build

    def test_the_mirror_equals_one_download_per_root_and_flavor(self) -> None:
        every = self.mirror_of(skip="  if false; then\n")
        skipped = self.mirror_of()
        self.assertEqual(skipped.mirrored(), every.mirrored())
        self.assertLess(len(skipped.downloads()), len(every.downloads()))
        self.assertEqual(set(skipped.downloads()), set(every.downloads()))
        validated = skipped.run("validate", str(skipped.opentofu))
        self.assertEqual(validated.returncode, 0, validated.stderr)

    def second_platform(self, check):
        """Args:
            check: the unpacked directory ``build.sh`` looks for, in place of ``HELD_DIRECTORY``.

        Returns:
            ``(downloads of linux_arm64 alone, downloads of linux_arm64 after linux_amd64)``.
        """
        alone = Build(RUNNER["opentofu_version"])
        self.addCleanup(alone.close)
        result = alone.run("mirror", str(alone.opentofu), "linux_arm64")
        self.assertEqual(result.returncode, 0, result.stderr)
        both = self.mirror_of()
        script = both.directory / "second.sh"
        script.write_text(
            read_text(str(BUILD)).replace(HELD_DIRECTORY, check), encoding="utf-8"
        )
        both.script = script
        result = both.run("mirror", str(both.opentofu), "linux_arm64")
        self.assertEqual(result.returncode, 0, result.stderr)
        return sorted(alone.downloads()), sorted(both.downloads())

    def test_packages_of_another_platform_never_count_as_mirrored(self) -> None:
        alone, after = self.second_platform(HELD_DIRECTORY)
        self.assertEqual(after, alone)

    def test_negative_control_a_check_blind_to_the_platform_skips_its_packages(
        self,
    ) -> None:
        alone, after = self.second_platform('"${MIRROR}/${address}/${version}"')
        self.assertNotEqual(after, alone)

    def unpacked(self, build):
        """Args:
            build: a :class:`Build` after a successful ``mirror``.

        Returns:
            ``{provider/version/platform}`` of every file its mirror holds.
        """
        return {str(Path(path).parent) for path in build.mirrored()}

    def test_the_mirror_holds_every_package_unpacked_and_runnable(self) -> None:
        build = self.mirror_of()
        packages = {"/".join(line.split()) for line in build.downloads()}
        self.assertTrue(packages)
        self.assertEqual(self.unpacked(build), packages)
        for path in build.mirrored():
            mode = (build.mirror / path).stat().st_mode
            self.assertEqual(mode & 0o555, 0o555, path)

    def test_negative_control_a_mirror_left_packed_misses_the_layout(self) -> None:
        build = Build(RUNNER["opentofu_version"])
        self.addCleanup(build.close)
        script = build.directory / "packed.sh"
        script.write_text(
            read_text(str(BUILD)).replace("      unpack_mirror\n", ""),
            encoding="utf-8",
        )
        build.script = script
        result = build.run("mirror", str(build.opentofu), "linux_amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        packages = {"/".join(line.split()) for line in build.downloads()}
        self.assertNotEqual(self.unpacked(build), packages)

    def test_a_provider_of_one_flavor_alone_is_still_mirrored(self) -> None:
        every = self.mirror_of(skip="  if false; then\n", flavor_only=EXTRA_PROVIDER)
        skipped = self.mirror_of(flavor_only=EXTRA_PROVIDER)
        self.assertEqual(skipped.mirrored(), every.mirrored())
        self.assertTrue(
            any(path.startswith(EXTRA_PROVIDER) for path in skipped.mirrored())
        )
        validated = skipped.run("validate", str(skipped.opentofu))
        self.assertEqual(validated.returncode, 0, validated.stderr)

    def test_negative_control_skipping_by_flavor_loses_a_provider(self) -> None:
        every = self.mirror_of(skip="  if false; then\n", flavor_only=EXTRA_PROVIDER)
        by_flavor = self.mirror_of(
            skip='  if [[ "$3" != knot ]]; then\n', flavor_only=EXTRA_PROVIDER
        )
        self.assertNotEqual(by_flavor.mirrored(), every.mirrored())
        validated = by_flavor.run("validate", str(by_flavor.opentofu))
        self.assertNotEqual(validated.returncode, 0)

    def test_the_lock_installs_the_module_tree_first(self) -> None:
        root = self.build.opentofu / "roots" / "hetzner"
        result = self.build.run(
            "lock", str(self.build.opentofu), str(root), "linux_amd64"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        steps = [call["argv"][:2] for call in self.build.calls()]
        self.assertEqual(steps, [["get"], ["providers", "lock"]])

    def test_the_lock_takes_a_bumped_pin_over_the_committed_lock(self) -> None:
        root = self.build.opentofu / "roots" / "hetzner"
        versions = root / "versions.tf.json"
        config = json.loads(read_text(str(versions)))
        config["terraform"]["required_providers"]["cloudflare"]["version"] = "5.30.0"
        versions.write_text(json.dumps(config), encoding="utf-8")
        result = self.build.run(
            "lock", str(self.build.opentofu), str(root), "linux_amd64"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'provider "registry.opentofu.org/cloudflare/cloudflare" {\n'
            '  version     = "5.30.0"',
            read_text(str(root / ".terraform.lock.hcl")),
        )

    def test_negative_control_a_mirror_without_the_module_tree_fails(self) -> None:
        script = read_text(str(BUILD))
        step = '  install_modules "$1"\n'
        unfixed = self.build.directory / "build.sh"
        unfixed.write_text(script.replace(step, ""), encoding="utf-8")
        self.build.script = unfixed
        result = self.build.run("mirror", str(self.build.opentofu), "linux_amd64")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Module not installed", result.stderr)

    def test_a_provider_missing_from_the_mirror_fails_the_build(self) -> None:
        _, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        lock = self.build.opentofu / "roots" / "hetzner" / ".terraform.lock.hcl"
        with lock.open("a", encoding="utf-8") as handle:
            handle.write('\nprovider "registry.opentofu.org/example/absent" {\n}\n')
        result = self.build.run("validate", str(self.build.opentofu))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("example/absent is not in the mirror", result.stderr)

    def test_the_build_validates_every_root_with_each_dns_flavor(self) -> None:
        _, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        modules = OPENTOFU / "modules"
        dns = {
            read_text(str(modules / f"dns-{flavor}" / "main.tf.json")): flavor
            for flavor in FLAVORS
        }
        names = roots()
        seen = []
        for call in self.build.calls():
            if call["argv"][0] != "validate":
                continue
            flavor = dns[call["dns"]]
            seen.append((names[call["main"]], flavor))
            self.assertEqual(json.loads(call["catalog"]), {})
            zone_id = json.loads(call["workspace"])["dns"]["zone_id"]
            self.assertEqual(zone_id == "", flavor == "knot")
        expected = sorted(
            (root, flavor) for root in names.values() for flavor in FLAVORS
        )
        self.assertEqual(sorted(seen), expected)
        self.assertEqual(len(validated.stdout.splitlines()), len(expected))

    def test_the_build_stages_every_file_a_dns_module_reads(self) -> None:
        _, validated = self.built()
        self.assertEqual(validated.returncode, 0, validated.stderr)

    def test_negative_control_a_build_without_the_broker_stand_in_fails(self) -> None:
        script = read_text(str(BUILD))
        step = '"${target}/modules/dns/broker.json"\n'
        unfixed = self.build.directory / "build.sh"
        unfixed.write_text(
            script.replace(step, '"${target}/unstaged.json"\n'), encoding="utf-8"
        )
        self.build.script = unfixed
        _, validated = self.built()
        self.assertNotEqual(validated.returncode, 0)
        self.assertIn('no file exists at "modules/dns/broker.json"', validated.stderr)


class TestExportTools(unittest.TestCase):
    def setUp(self) -> None:
        self.build = Build(RUNNER["opentofu_version"])
        self.addCleanup(self.build.close)

    def releases(self):
        """Returns:
        ``{tool: (archive, sha256, binary, version line)}`` of release-shaped fakes.
        """
        prefix = self.build.prefix()
        age, age_sum = self.build.archive(FAKE_AGE, "age/age")
        kpx, kpx_sum = self.build.appimage("keepassxc-cli", FAKE_KEEPASSXC)
        return {
            "age": (age, age_sum, prefix / "bin" / "age", "v1.3.2"),
            "keepassxc": (kpx, kpx_sum, prefix / "bin" / "keepassxc-cli", "2.8.0"),
        }

    def assert_sum_gates_the_install(self) -> None:
        for tool, (archive, digest, binary, line) in self.releases().items():
            for wrong in ("0" * 64, digest[:-1], "not-a-sum"):
                result = self.build.run("install", str(archive), wrong, str(binary))
                self.assertNotEqual(result.returncode, 0, f"{tool} took {wrong}")
                self.assertFalse(binary.is_symlink() or binary.exists(), tool)
            result = self.build.run("install", str(archive), digest, str(binary))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(line, result.stdout)

    def test_the_build_pins_keepassxc_and_age(self) -> None:
        args = resolve(primary=[ROLE], tag=OLD)["SEMAPHORE_RUNNER_BUILD_ARGS"]
        for tool, arg in EXPORT_TOOLS.items():
            with self.subTest(tool=tool):
                self.assertEqual(
                    args[f"{arg}_URL"],
                    RUNNER[f"{tool}_url_amd64"].replace(
                        "{version}", RUNNER[f"{tool}_version"]
                    ),
                )
                self.assertRegex(args[f"{arg}_SHA256"], r"^[0-9a-f]{64}$")
                self.assertEqual(args[f"{arg}_SHA256"], RUNNER[f"{tool}_sha256_amd64"])
        self.assert_sum_gates_the_install()

    def test_the_appimage_lands_beside_its_binary(self) -> None:
        archive, digest, binary, _ = self.releases()["keepassxc"]
        result = self.build.run("install", str(archive), digest, str(binary))
        self.assertEqual(result.returncode, 0, result.stderr)
        appdir = binary.parent.parent / "lib" / "keepassxc-cli"
        self.assertEqual(binary.resolve(), appdir / "usr" / "bin" / "keepassxc-cli")

    def test_negative_control_an_installer_without_the_sum_check_installs(
        self,
    ) -> None:
        text = read_text(str(BUILD))
        check = "| sha256sum --check --strict --quiet -\n"
        planted = self.build.directory / "build.sh"
        planted.write_text(text.replace(check, "| cat >/dev/null\n"), encoding="utf-8")
        self.build.script = planted
        archive, _digest = self.build.archive(FAKE_AGE, "age/age")
        binary = self.build.prefix() / "bin" / "age"
        result = self.build.run("install", str(archive), "0" * 64, str(binary))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(binary.is_file())


if __name__ == "__main__":
    unittest.main()
