from __future__ import annotations

import importlib
import unittest

from utils.github.variant.pools import ARCHITECTURES

from ._fake_opentofu_build import Build

RUNNER = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_runner_build"
).RUNNER


class TestMirrorPlatform(unittest.TestCase):
    def setUp(self) -> None:
        self.build = Build(RUNNER["opentofu_version"])
        self.addCleanup(self.build.close)

    def test_the_mirror_fetches_the_providers_of_the_given_platform(self) -> None:
        for arch in ARCHITECTURES:
            with self.subTest(arch=arch):
                result = self.build.run(
                    "mirror", str(self.build.opentofu), f"linux_{arch}"
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                mirrors = [
                    call["argv"]
                    for call in self.build.calls()
                    if call["argv"][:2] == ["providers", "mirror"]
                ]
                self.assertTrue(mirrors)
                for argv in mirrors:
                    self.assertIn(f"-platform=linux_{arch}", argv)
                    self.assertFalse(
                        any(
                            a.startswith("-platform=")
                            and a != f"-platform=linux_{arch}"
                            for a in argv
                        )
                    )

    def test_negative_control_a_mirror_without_a_platform_is_refused(self) -> None:
        for platform in ((), ("",), ("amd64",)):
            with self.subTest(platform=platform):
                result = self.build.run("mirror", str(self.build.opentofu), *platform)
                self.assertEqual(result.returncode, 2, result.stderr)


if __name__ == "__main__":
    unittest.main()
