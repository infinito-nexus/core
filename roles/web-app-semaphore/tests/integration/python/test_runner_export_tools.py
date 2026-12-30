from __future__ import annotations

import importlib
import unittest.mock
from pathlib import Path

from ansible.errors import AnsibleError

from utils.cache.files import read_text

from ._fake_opentofu_build import Build

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_runner_build"
)
BUILD = _unit.BUILD
EXPORT_TOOLS = _unit.EXPORT_TOOLS
OLD = _unit.OLD
ROLE = _unit.ROLE
RUNNER = _unit.RUNNER
resolve = _unit.resolve

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_AGE = read_text(str(FIXTURES / "age.sh"))
FAKE_KEEPASSXC = read_text(str(FIXTURES / "keepassxc-cli.sh"))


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

    def test_negative_control_a_missing_sum_fails_the_build_arguments(self) -> None:
        for key in (
            "age_sha256_amd64",
            "keepassxc_sha256_amd64",
            "age_url_amd64",
            "keepassxc_version",
        ):
            with self.subTest(key=key), unittest.mock.patch.dict(RUNNER):
                del RUNNER[key]
                with self.assertRaises(AnsibleError):
                    resolve(primary=[ROLE], tag=OLD)


if __name__ == "__main__":
    unittest.main()
