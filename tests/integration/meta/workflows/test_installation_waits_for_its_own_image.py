# covers: .github/workflows/call-test-deploy.yml .github/workflows/call-images-build-ci.yml scripts/meta/wait/ci_images.sh scripts/meta/resolve/missing/ci_images.sh scripts/meta/resolve/missing/architectures.sh
from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from tests.utils.ci.registry import Registry
from tests.utils.ci.workflow.expression import render
from tests.utils.ci.workflow.step import environment, steps_running
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.github.installation_stop import WAIT_STEP

if TYPE_CHECKING:
    from collections.abc import Iterator

WORKFLOWS = PROJECT_ROOT / ".github/workflows"
DEPLOY = WORKFLOWS / "call-test-deploy.yml"
BUILD = WORKFLOWS / "call-images-build-ci.yml"
WAIT = "scripts/meta/wait/ci_images.sh"
PUSH = "scripts/image/push_all.sh"
SHA = "a" * 40
GITHUB = {
    "sha": SHA,
    "repository_owner": "Example",
    "event": {"repository": {"name": "core"}},
}


def image(distro: str, tag: str) -> str:
    return f"ghcr.io/example/core/{distro}:{tag}"


class TestInstallationWaitsForItsOwnImage(unittest.TestCase):
    def setUp(self) -> None:
        workflow = load_yaml_any(str(DEPLOY))
        self.workflow = workflow
        self.job = workflow["jobs"]["deploy"]
        [self.step] = steps_running(self.job, WAIT)

    @contextlib.contextmanager
    def registry(self) -> Iterator[Registry]:
        with tempfile.TemporaryDirectory() as raw:
            yield Registry(Path(raw))

    def command(
        self, registry: Registry, distro: str, architecture: str, attempts: int
    ) -> dict:
        context = {
            "github": GITHUB,
            "matrix": {"distro": distro, "architecture": architecture},
            "inputs": {},
            "vars": {},
            "secrets": {},
        }
        seen = environment(context, self.workflow, self.job, self.step)
        kept = {key: os.environ[key] for key in ("HOME",) if key in os.environ}
        return {
            "args": ["bash", "-c", self.step["run"]],
            "cwd": PROJECT_ROOT,
            "env": {
                **kept,
                **seen,
                **registry.env(),
                "WAIT_ATTEMPTS": str(attempts),
                "WAIT_SLEEP_SECONDS": "0.1",
            },
        }

    def waits(
        self, registry: Registry, distro: str, architecture: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            **self.command(registry, distro, architecture, attempts=2),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_slow_second_distribution_holds_back_its_own_rows_only(self) -> None:
        with self.registry() as registry:
            registry.push(image("debian", f"ci-{SHA}-amd64"), "amd64")
            ready = self.waits(registry, "debian", "amd64")
            self.assertEqual(ready.returncode, 0, ready.stderr)
            slow = subprocess.Popen(
                **self.command(registry, "fedora", "amd64", attempts=600),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            with slow:
                for line in slow.stdout:
                    if "still incomplete" in line:
                        break
                self.assertIsNone(slow.poll())
                registry.push(image("fedora", f"ci-{SHA}-amd64"), "amd64")
                self.assertIn("available", slow.stdout.read())
            self.assertEqual(slow.returncode, 0)

    def test_the_other_architecture_does_not_count(self) -> None:
        with self.registry() as registry:
            registry.push(image("debian", f"ci-{SHA}-amd64"), "amd64")
            self.assertEqual(self.waits(registry, "debian", "amd64").returncode, 0)
            self.assertEqual(self.waits(registry, "debian", "arm64").returncode, 1)

    def test_the_build_pushes_the_tag_the_row_deploys(self) -> None:
        build = load_yaml_any(str(BUILD))
        [push] = steps_running(build["jobs"]["build"], PUSH)
        for architecture in ("amd64", "arm64"):
            with self.subTest(architecture=architecture):
                built = environment(
                    {
                        "matrix": {"architecture": architecture},
                        "needs": {"pools": {"outputs": {"image_tag": f"ci-{SHA}"}}},
                    },
                    {
                        "env": {
                            key: push["env"][key] for key in ("IMAGE_TAG", "IMAGE_ARCH")
                        }
                    },
                )
                deployed = render(
                    self.job["env"]["INFINITO_IMAGE_TAG"],
                    {"github": GITHUB, "matrix": {"architecture": architecture}},
                )
                self.assertEqual(
                    f"{built['IMAGE_TAG']}-{built['IMAGE_ARCH']}", deployed
                )

    def test_the_wait_ends_before_its_step_is_killed(self) -> None:
        env = self.step["env"]
        waited = int(env["WAIT_ATTEMPTS"]) * int(env["WAIT_SLEEP_SECONDS"]) / 60
        self.assertLess(waited, self.step["timeout-minutes"])
        self.assertLess(self.step["timeout-minutes"], self.job["timeout-minutes"])

    def test_the_wait_outlasts_a_build_that_hangs_once(self) -> None:
        build = load_yaml_any(str(BUILD))
        [push] = steps_running(build["jobs"]["build"], PUSH)
        attempt = int(push["env"]["ATTEMPT_TIMEOUT"].removesuffix("m"))
        env = self.step["env"]
        waited = int(env["WAIT_ATTEMPTS"]) * int(env["WAIT_SLEEP_SECONDS"]) / 60
        self.assertGreaterEqual(waited, 2 * attempt)

    def test_the_reports_recognise_the_wait_by_its_name(self) -> None:
        self.assertEqual(self.step["name"], WAIT_STEP)

    def test_every_deploy_step_comes_after_the_wait(self) -> None:
        steps = self.job["steps"]
        deploys = steps_running(self.job, "scripts/tests/deploy/job/entry.sh")
        self.assertEqual(len(deploys), 2)
        for deploy in deploys:
            self.assertGreater(steps.index(deploy), steps.index(self.step))


if __name__ == "__main__":
    unittest.main()
