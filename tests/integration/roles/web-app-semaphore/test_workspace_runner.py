from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from jinja2 import Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.test_workspace_runner"
)
ALIAS = _unit.ALIAS
CORE_VERSION_FILE = _unit.CORE_VERSION_FILE
LISTED_RUNNERS = _unit.LISTED_RUNNERS
OTHER_RUNNERS = _unit.OTHER_RUNNERS
OWN_RUNNER = _unit.OWN_RUNNER
RELEASE_ONLY_MATCH = _unit.RELEASE_ONLY_MATCH
RELEASE_RUNNER = _unit.RELEASE_RUNNER
REMOVE = _unit.REMOVE
REMOVE_MATCH = _unit.REMOVE_MATCH
ROLE = _unit.ROLE
RUNNER_BUILD = _unit.RUNNER_BUILD
SECTION_GUARD = _unit.SECTION_GUARD
TOOL_FIRST = _unit.TOOL_FIRST
runner_tag_prefix = _unit.runner_tag_prefix

NO_MATCH_GUARD = ' || [ "$?" -eq 1 ]; }'
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER_STUB = FIXTURES / "workspace_runner" / "container.sh"
FAILING_GREP = FIXTURES / "workspace_runner" / "failing-grep.sh"


def recorded_version(script, pyproject):
    """Args:
    script: the text of the runner build script.
    pyproject: the ``pyproject.toml`` text of a base image's core tree.

    Returns:
        What the script's release step records as the core version of that tree.
    """
    with tempfile.TemporaryDirectory() as scratch:
        src = Path(scratch) / "src"
        src.mkdir()
        (src / "pyproject.toml").write_text(pyproject)
        (src / "CHANGELOG.md").write_text("# Changelog\n")
        build = Path(scratch) / "build.sh"
        build.write_text(script)
        release = Path(scratch) / "release"
        subprocess.run(
            ["bash", str(build), "release", str(release)],
            env={**os.environ, "INFINITO_SRC_DIR": str(src)},
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        version = release / Path(CORE_VERSION_FILE).name
        return version.read_text().strip()  # nocheck: cache-read tempdir


def destroyed_images(shell, variables, listed, failing=""):
    """Args:
    shell: the script of the image step of ``runner/remove.yml``, possibly
        planted.
    variables: the role vars.
    listed: the images ``container image ls`` lists on the stack host.
    failing: ``ls``, ``rm`` or ``grep`` for the command that fails, empty for
        none.

    Returns:
        ``(status, removed)``: the exit status of the step under ``bash`` and
        the listed images a ``destroy`` of the workspace ``ALIAS`` removes.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    script = environment.from_string(shell).render(
        SEMAPHORE_RUNNER_LIST_FORMAT=environment.from_string(
            variables["SEMAPHORE_RUNNER_LIST_FORMAT"]
        ).render(),
        SEMAPHORE_WORKSPACE_RUNNER_TAG_PREFIX=runner_tag_prefix(variables),
        semaphore_workspace_alias=ALIAS,
    )
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        stubs = root / "bin"
        stubs.mkdir()
        (stubs / "container").symlink_to(CONTAINER_STUB)
        if failing == "grep":
            (stubs / "grep").symlink_to(FAILING_GREP)
        (root / "listed").write_text("".join(f"{image}\n" for image in listed))
        status = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
            env={
                "PATH": f"{stubs}:{os.environ['PATH']}",
                "LISTED": str(root / "listed"),
                "REMOVED": str(root / "removed"),
                "FAILING": failing,
            },
        ).returncode
        removed = root / "removed"
        return status, (read_text(str(removed)).split() if removed.exists() else [])


class TestRunnerImageRemoval(unittest.TestCase):
    def setUp(self):
        self.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        steps = load_yaml_str(read_text(str(REMOVE)))
        self.shell = next(
            step["ansible.builtin.shell"]
            for step in steps
            if "ansible.builtin.shell" in step
        )

    def test_destroy_removes_the_runner_images_of_its_workspace_alone(self):
        self.assertEqual(
            destroyed_images(self.shell, self.variables, LISTED_RUNNERS),
            (0, [RELEASE_RUNNER, OWN_RUNNER]),
        )

    def test_negative_control_a_release_only_matcher_misses_an_own_build(self):
        real = REMOVE_MATCH.search(self.shell).group(0)
        planted = self.shell.replace(real, RELEASE_ONLY_MATCH)
        self.assertIn(
            OWN_RUNNER, destroyed_images(self.shell, self.variables, LISTED_RUNNERS)[1]
        )
        self.assertEqual(
            destroyed_images(planted, self.variables, LISTED_RUNNERS),
            (0, [RELEASE_RUNNER]),
        )

    def test_a_destroy_without_images_of_its_workspace_is_a_clean_no_op(self):
        for listed in (OTHER_RUNNERS, []):
            with self.subTest(listed=listed):
                self.assertEqual(
                    destroyed_images(self.shell, self.variables, listed), (0, [])
                )

    def test_negative_control_a_bare_grep_fails_the_repeated_destroy(self):
        planted = self.shell.replace("{ grep", "grep").replace(NO_MATCH_GUARD, "")
        self.assertEqual(
            destroyed_images(planted, self.variables, OTHER_RUNNERS), (1, [])
        )

    def test_a_failing_listing_match_or_removal_fails_the_destroy(self):
        for failing in ("ls", "grep", "rm"):
            with self.subTest(failing=failing):
                status, _ = destroyed_images(
                    self.shell, self.variables, LISTED_RUNNERS, failing
                )
                self.assertNotEqual(status, 0)

    def test_negative_control_a_blanket_true_hides_a_failing_match(self):
        planted = self.shell.replace(NO_MATCH_GUARD, " || true; }")
        self.assertEqual(
            destroyed_images(planted, self.variables, LISTED_RUNNERS, "grep"), (0, [])
        )


class TestWorkspaceRunner(unittest.TestCase):
    def test_the_runner_image_records_the_version_of_its_base_tree(self):
        script = read_text(str(RUNNER_BUILD))
        pyproject = read_text(str(PROJECT_ROOT / "pyproject.toml"))
        self.assertEqual(
            recorded_version(script, pyproject),
            tomllib.loads(pyproject)["project"]["version"],
        )
        self.assertEqual(
            {
                recorded_version(script, TOOL_FIRST.format(version))
                for version in ("17.0.0", "16.2.3")
            },
            {"17.0.0", "16.2.3"},
        )

    def test_negative_control_a_record_without_the_project_table_reads_another(self):
        script = read_text(str(RUNNER_BUILD))
        planted = script.replace(SECTION_GUARD, "", 1)
        self.assertEqual(
            {
                recorded_version(planted, TOOL_FIRST.format(version))
                for version in ("17.0.0", "16.2.3")
            },
            {"0.0.1"},
        )


if __name__ == "__main__":
    unittest.main()
