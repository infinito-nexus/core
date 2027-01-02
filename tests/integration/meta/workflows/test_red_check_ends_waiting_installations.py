# covers: .github/workflows/call-test-deploy.yml .github/workflows/call-lint.yml .github/workflows/call-test.yml .github/workflows/call-images-build-ci.yml .github/actions/installation-stop/action.yml .github/actions/installation-stop-mark/action.yml scripts/github/gate/installation_stop/mark.sh scripts/github/gate/installation_stop/mark_images.sh scripts/github/gate/installation_stop/refuse.sh utils/github/installation_stop.py
from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.expression import evaluate, render, truthy
from tests.utils.ci.workflow.step import environment
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.github.installation_stop import STOP_STEP

if TYPE_CHECKING:
    from collections.abc import Mapping

WORKFLOWS = PROJECT_ROOT / ".github/workflows"
ACTION = "./.github/actions/installation-stop"
MARK = f"{ACTION}-mark"
UPLOAD = "actions/upload-artifact@"
DOWNLOAD = "actions/download-artifact@"
RED = {"failure": lambda: True, "cancelled": lambda: False, "always": lambda: True}
GREEN = {**RED, "failure": lambda: False}


def job_of(workflow: str, job: str) -> dict[str, Any]:
    return load_yaml_any(str(WORKFLOWS / workflow))["jobs"][job]


def steps_of(action: str) -> list[dict[str, Any]]:
    return load_yaml_any(str(PROJECT_ROOT / action / "action.yml"))["runs"]["steps"]


def leaves_marks(step: Mapping[str, Any]) -> bool:
    name = str((step.get("with") or {}).get("name", ""))
    return (
        step.get("uses") == MARK
        or step.get("id") == "stop"
        or name.startswith("installation-stop-")
    )


class Run:
    """
    Args:
        root: empty directory the steps of a faked run use.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.attempt = 1
        self.artifacts: dict[str, list[str]] = {}
        (root / "scripts").symlink_to(PROJECT_ROOT / "scripts")
        self.marks = root / "build" / "installation-stop"

    def _context(self, **more: Any) -> dict[str, Any]:
        return {"github": {"run_attempt": self.attempt}, **more}

    def _bash(self, script: str, env: Mapping[str, str]) -> int:
        return subprocess.run(
            ["bash", "-c", script],
            cwd=self.root,
            env={"PATH": os.environ["PATH"], **env},
            capture_output=True,
            check=False,
        ).returncode

    def end(
        self,
        job: Mapping[str, Any],
        matrix: Mapping[str, Any],
        *,
        red: bool,
        env: Mapping[str, str] | None = None,
    ) -> None:
        """
        Args:
            job: the job that ends and may leave marks.
            matrix: its matrix row.
            red: whether the step that runs its check failed.
            env: what the marking step sees instead of its own ``env``.
        """
        status = RED if red else GREEN
        outcome = {"outcome": "failure" if red else "success"}
        steps = {"lint": outcome, "suite": outcome}
        for step in filter(leaves_marks, job["steps"]):
            seen = self._context(matrix=matrix, steps=steps)
            if not truthy(evaluate(step["if"], seen, status)):
                continue
            if step.get("uses") == MARK:
                check = render(step["with"]["check"], seen)
                inside = self._context(inputs={"check": check})
                leave, hand_over = steps_of(MARK)
                self._bash(leave["run"], environment(inside, leave))
                self._keep(hand_over, inside)
            elif step.get("id") == "stop":
                code = self._bash(step["run"], env or {})
                steps["stop"] = {"outcome": "failure" if code else "success"}
            else:
                self._keep(step, seen)
        shutil.rmtree(self.marks, ignore_errors=True)

    def _keep(self, step: Mapping[str, Any], seen: Mapping[str, Any]) -> None:
        assert step["uses"].startswith(UPLOAD)
        given = step["with"]
        self.artifacts[render(given["name"], seen)] = sorted(
            path.name for path in self.root.glob(f"{given['path']}*")
        )

    def starts(self, distro: str, architecture: str) -> bool:
        """
        Args:
            distro: the distribution of the installation.
            architecture: its architecture.

        Returns:
            Whether an installation that reads the marks now goes on.
        """
        deploy = job_of("call-test-deploy.yml", "deploy")
        call = next(step for step in deploy["steps"] if step.get("uses") == ACTION)
        row = {"distro": distro, "architecture": architecture}
        inputs = {
            name: render(value, self._context(matrix=row))
            for name, value in call["with"].items()
        }
        fetch, refuse = steps_of(ACTION)
        assert fetch["uses"].startswith(DOWNLOAD)
        seen = self._context(inputs=inputs)
        target = self.root / fetch["with"]["path"]
        shutil.rmtree(target, ignore_errors=True)
        for name, files in self.artifacts.items():
            if fnmatch.fnmatch(name, render(fetch["with"]["pattern"], seen)):
                target.mkdir(parents=True, exist_ok=True)
                for file in files:
                    (target / file).touch()
        return self._bash(refuse["run"], environment(seen, refuse)) == 0


class TestRedCheckEndsWaitingInstallations(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.run_ = Run(Path(scratch.name))

    def legs(self) -> dict[str, dict[str, Any]]:
        include = job_of("call-test.yml", "test")["strategy"]["matrix"]["include"]
        return {leg["suite"]: leg for leg in include}

    def build_fails(self, *delivered: str) -> None:
        digests = self.run_.root / "digests"
        digests.mkdir()
        for image in delivered:
            (digests / image).write_text("sha256:probe")
        self.run_.end(
            job_of("call-images-build-ci.yml", "build"),
            {"architecture": "amd64"},
            red=True,
            env={
                "INFINITO_DISTROS": "debian fedora",
                "IMAGE_ARCH": "amd64",
                "IMAGE_DIGEST_DIR": str(digests),
            },
        )

    def test_nothing_ends_while_every_check_is_green(self) -> None:
        self.run_.end(job_of("call-lint.yml", "lint"), {}, red=False)
        for leg in self.legs().values():
            self.run_.end(job_of("call-test.yml", "test"), leg, red=False)
        self.assertEqual(self.run_.artifacts, {})
        self.assertTrue(self.run_.starts("debian", "amd64"))

    def test_a_red_lint_ends_every_installation(self) -> None:
        self.assertTrue(self.run_.starts("debian", "amd64"))
        self.run_.end(job_of("call-lint.yml", "lint"), {}, red=True)
        for image in (("debian", "amd64"), ("fedora", "arm64")):
            with self.subTest(image=image):
                self.assertFalse(self.run_.starts(*image))

    def test_only_the_unit_and_the_lint_suite_end_installations(self) -> None:
        for suite, leg in self.legs().items():
            with self.subTest(suite=suite):
                self.run_.artifacts.clear()
                self.run_.end(job_of("call-test.yml", "test"), leg, red=True)
                ends = suite in ("unit", "lint")
                self.assertEqual(self.run_.starts("debian", "amd64"), not ends)

    def test_a_missing_image_ends_its_own_installations_only(self) -> None:
        self.build_fails("debian.amd64")
        self.assertFalse(self.run_.starts("fedora", "amd64"))
        self.assertTrue(self.run_.starts("debian", "amd64"))
        self.assertTrue(self.run_.starts("fedora", "arm64"))

    def test_a_build_that_delivered_everything_ends_nothing(self) -> None:
        self.build_fails("debian.amd64", "fedora.amd64")
        self.assertTrue(self.run_.starts("debian", "amd64"))
        self.assertTrue(self.run_.starts("fedora", "amd64"))

    def test_a_repeated_run_ignores_the_marks_of_the_attempt_before(self) -> None:
        self.run_.end(job_of("call-lint.yml", "lint"), {}, red=True)
        self.assertFalse(self.run_.starts("debian", "amd64"))
        self.run_.attempt = 2
        self.assertTrue(self.run_.starts("debian", "amd64"))


class TestWhereAnInstallationReadsTheMarks(unittest.TestCase):
    def setUp(self) -> None:
        self.steps = job_of("call-test-deploy.yml", "deploy")["steps"]
        self.stops = [
            index for index, step in enumerate(self.steps) if step.get("uses") == ACTION
        ]

    def index(self, text: str) -> int:
        return next(
            index
            for index, step in enumerate(self.steps)
            if text in str(step.get("uses", "")) + str(step.get("run", ""))
        )

    def test_the_first_look_comes_before_the_costly_set_up(self) -> None:
        self.assertLess(self.stops[0], self.index("free-disk-space"))
        self.assertLess(self.stops[0], self.index("mount_spare_disk.sh"))

    def test_an_early_end_uploads_no_foreign_folder(self) -> None:
        self.assertGreater(
            self.stops[0], self.index("INFINITO_RESCUE_DIAGNOSTICS_BASE=")
        )

    def test_the_marks_are_read_right_before_and_right_after_the_wait(self) -> None:
        wait = self.index("wait/ci_images.sh")
        self.assertEqual(self.stops[1:], [wait - 1, wait + 1])
        self.assertLess(self.stops[-1], self.index("scripts/tests/deploy/job/entry.sh"))

    def test_the_reports_recognise_the_step_by_its_name(self) -> None:
        self.assertEqual(
            {self.steps[index]["name"] for index in self.stops}, {STOP_STEP}
        )


if __name__ == "__main__":
    unittest.main()
