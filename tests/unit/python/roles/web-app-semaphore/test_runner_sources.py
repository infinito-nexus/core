# covers: roles/web-app-semaphore/** utils/**
from __future__ import annotations

import posixpath
import re
import unittest
from pathlib import Path

from jinja2 import Environment, select_autoescape

from utils.cache.files import PROJECT_ROOT, iter_non_ignored_files, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
DOCKERFILE = ROLE / "files" / "runner" / "Dockerfile"
MOUNT = re.compile(r"--mount=type=bind,from=sources,source=(\S+?),target=(\S+)")
ADDED = re.compile(r"^ADD\s+(\S+)\s+/\s*$", re.MULTILINE)
BUILD_DIR = "/opt/compose/semaphore/runner"


def packed(paths: list[str], skip: str) -> list[str]:
    """Args:
        paths: role-relative paths of the files below the role.
        skip: ``SEMAPHORE_RUNNER_SOURCE_SKIP``.

    Returns:
        The paths the deploy packs and digests, as ``SEMAPHORE_RUNNER_SOURCE_PATHS``
        selects them.
    """
    return sorted(path for path in paths if not re.search(skip, path))


def role_files() -> list[str]:
    """Returns:
    The role-relative paths of every role file ``.gitignore`` keeps.
    """
    return [
        Path(path).relative_to(ROLE).as_posix()
        for path in iter_non_ignored_files()
        if Path(path).is_relative_to(ROLE)
    ]


def mount_findings(dockerfile: str) -> list[str]:
    """Args:
        dockerfile: the text of the runner Dockerfile, possibly planted.

    Returns:
        Every bind mount of the packed role that names no directory of the role
        or lands elsewhere than its own path below the root of the first mount,
        where the build scripts find their sibling files.
    """
    mounts = MOUNT.findall(dockerfile)
    source, target = mounts[0]
    root = target.removesuffix("/" + source)
    return [
        f"{source} -> {target}"
        for source, target in mounts
        if not (ROLE / source).is_dir() or target != posixpath.join(root, source)
    ]


def unpacked_mounts(dockerfile: str, files: list[str]) -> list[str]:
    """Args:
        dockerfile: the text of the runner Dockerfile, possibly planted.
        files: the role-relative paths the deploy packs.

    Returns:
        Every bind-mount source no packed file lies below.
    """
    return [
        source
        for source, _ in MOUNT.findall(dockerfile)
        if not any(path.startswith(f"{source}/") for path in files)
    ]


def script_findings(dockerfile: str) -> list[str]:
    """Args:
        dockerfile: the text of the runner Dockerfile, possibly planted.

    Returns:
        Every script a ``RUN`` line starts from the mounted role that is no file
        of the role or lies in no mounted directory.
    """
    mounts = MOUNT.findall(dockerfile)
    source, target = mounts[0]
    root = target.removesuffix("/" + source)
    mounted = [source for source, _ in mounts]
    scripts = re.findall(rf"bash {re.escape(root)}/(\S+)", dockerfile)
    return [
        script
        for script in scripts
        if not (ROLE / script).is_file()
        or not any(script.startswith(f"{source}/") for source in mounted)
    ] + ([] if scripts else ["no script run from the mounted role"])


class TestRunnerSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        cls.skip = cls.variables["SEMAPHORE_RUNNER_SOURCE_SKIP"]
        cls.dockerfile = read_text(str(DOCKERFILE))

    def test_every_kept_role_file_is_packed(self) -> None:
        files = role_files()
        self.assertTrue(files)
        self.assertEqual(packed(files, self.skip), sorted(files))

    def test_build_leftovers_are_not_packed(self) -> None:
        leftovers = [
            "files/python/__pycache__/workspace.cpython-312.pyc",
            "filter_plugins/semaphore_runner.pyc",
            "files/opentofu/roots/scs/.terraform/modules/modules.json",
        ]
        kept = ROLE_FILE_TASKS_MAIN
        self.assertEqual(packed([*leftovers, kept], self.skip), [kept])

    def test_negative_control_a_broad_skip_drops_role_files(self) -> None:
        files = role_files()
        self.assertNotEqual(packed(files, r"\.py$"), sorted(files))

    def test_every_build_stage_mount_is_a_packed_role_directory_at_its_own_path(
        self,
    ) -> None:
        files = packed(role_files(), self.skip)
        self.assertEqual(mount_findings(self.dockerfile), [])
        self.assertEqual(unpacked_mounts(self.dockerfile, files), [])

    def test_negative_control_a_mount_without_packed_files_is_reported(self) -> None:
        source, _ = MOUNT.findall(self.dockerfile)[0]
        files = [
            path
            for path in packed(role_files(), self.skip)
            if not path.startswith(f"{source}/")
        ]
        self.assertEqual(unpacked_mounts(self.dockerfile, files), [source])

    def test_every_script_a_build_stage_runs_comes_from_a_mounted_directory(
        self,
    ) -> None:
        self.assertEqual(script_findings(self.dockerfile), [])

    def test_negative_control_a_mount_beside_its_role_path_is_reported(self) -> None:
        source, target = MOUNT.findall(self.dockerfile)[1]
        moved = posixpath.join(posixpath.dirname(target), "elsewhere")
        planted = self.dockerfile.replace(f"target={target}", f"target={moved}", 1)
        self.assertEqual(mount_findings(planted), [f"{source} -> {moved}"])

    def test_negative_control_a_script_outside_the_mounts_is_reported(self) -> None:
        source, target = MOUNT.findall(self.dockerfile)[0]
        root = target.removesuffix("/" + source)
        planted = self.dockerfile.replace(
            f"bash {root}/", f"bash {root}/files/missing/", 1
        )
        self.assertEqual(len(script_findings(planted)), 1)

    def test_the_build_unpacks_the_archive_the_deploy_stages(self) -> None:
        environment = Environment(
            autoescape=select_autoescape(default_for_string=False)
        )
        environment.filters["path_join"] = lambda parts: posixpath.join(*parts)
        staged = environment.from_string(
            self.variables["SEMAPHORE_RUNNER_SOURCES_ARCHIVE"]
        ).render(SEMAPHORE_RUNNER_BUILD_DIR=BUILD_DIR)
        added = ADDED.findall(self.dockerfile)
        self.assertEqual([posixpath.join(BUILD_DIR, name) for name in added], [staged])


if __name__ == "__main__":
    unittest.main()
