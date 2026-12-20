# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** Dockerfile
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
RUNNER_TASKS = ROLE / "tasks" / "utils" / "runner.yml"
ROOT_DOCKERFILE = PROJECT_ROOT / "Dockerfile"
BUILD_SCRIPT = "scripts/image/build.sh"
LOCAL_DEFAULT_TARGET = "toolchain"
SOURCE_COPY = "COPY . ${INFINITO_SRC_DIR}"


def base_build_argv(tasks: list[dict]) -> list[str]:
    """Args:
        tasks: the task list of ``tasks/utils/runner.yml``.

    Returns:
        The argv of the task that builds the runner base image.
    """
    for task in tasks:
        argv = (task.get("ansible.builtin.command") or {}).get("argv") or []
        if any(BUILD_SCRIPT in str(arg) for arg in argv):
            return [str(arg) for arg in argv]
    raise AssertionError(f"no task runs {BUILD_SCRIPT}")


def built_target(argv: list[str]) -> str:
    """Args:
        argv: see :func:`base_build_argv`.

    Returns:
        The Dockerfile stage the local build produces.
    """
    if "--target" in argv:
        return argv[argv.index("--target") + 1]
    return LOCAL_DEFAULT_TARGET


def stages(dockerfile: str) -> dict[str, tuple[str, list[str]]]:
    """Args:
        dockerfile: text of a multi-stage Dockerfile.

    Returns:
        Every named stage as ``name -> (parent, its lines)``.
    """
    found: dict[str, tuple[str, list[str]]] = {}
    current = None
    for line in dockerfile.splitlines():
        words = line.split()
        if words[:1] == ["FROM"] and "AS" in words:
            current = words[words.index("AS") + 1]
            found[current] = (words[1], [])
        elif current is not None:
            found[current][1].append(line.strip())
    return found


def carries_source(target: str, dockerfile: str) -> bool:
    """Args:
        target: a stage name.
        dockerfile: see :func:`stages`.

    Returns:
        Whether the stage or one of its ancestors copies the whole checkout.
    """
    known = stages(dockerfile)
    while target in known:
        parent, lines = known[target]
        if any(line.startswith(SOURCE_COPY) for line in lines):
            return True
        target = parent
    return False


class TestRunnerBaseSource(unittest.TestCase):
    def setUp(self) -> None:
        self.argv = base_build_argv(load_yaml_any(str(RUNNER_TASKS)))
        self.dockerfile = read_text(str(ROOT_DOCKERFILE))

    def test_the_local_base_build_carries_the_checkout(self) -> None:
        self.assertTrue(carries_source(built_target(self.argv), self.dockerfile))

    def test_negative_control_a_base_build_without_target_lacks_the_checkout(
        self,
    ) -> None:
        index = self.argv.index("--target")
        planted = self.argv[:index] + self.argv[index + 2 :]
        self.assertFalse(carries_source(built_target(planted), self.dockerfile))


if __name__ == "__main__":
    unittest.main()
