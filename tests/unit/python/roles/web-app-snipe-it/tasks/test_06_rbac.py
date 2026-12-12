from __future__ import annotations

import copy
import itertools
import os
import pwd
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_USERS,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles/web-app-snipe-it"
RBAC_TASKS = ROLE / "tasks/06_rbac.yml"
DOCKERFILE = ROLE / "files/Dockerfile"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
WEB_USER = "SNIPE_IT_WEB_USER"
WEB_USER_LOOKUP = re.compile(r"\{\{ lookup\('users', '([^']+)'\)\.username \}\}")
CONVERGE_EXEC = "container exec -i {{ SNIPE_IT_LOCAL_CID | quote }} sh -s --"
CONVERGE_ARGS = (
    "{{ SNIPE_IT_WEB_USER | quote }} {{ SNIPE_IT_LDAP_LOG_PATH | quote }} "
    "{{ SNIPE_IT_FILE_CACHE_PATH | quote }}"
)
CONVERGE_SCRIPT = re.compile(r"^\{\{ lookup\('file', '([^']+)'\) \}\}$")
STACK_HOST_GATE = "IS_STACK_HOST | bool"


def _converge_index(tasks: list[dict]) -> int | None:
    return next(
        (
            index
            for index, task in enumerate(tasks)
            if CONVERGE_EXEC in task.get("ansible.builtin.shell", {}).get("cmd", "")
        ),
        None,
    )


def _hook_index(tasks: list[dict]) -> int | None:
    return next(
        (
            index
            for index, task in enumerate(tasks)
            if "rbac_sync_script" in task.get("vars", {})
        ),
        None,
    )


def ldap_log_converge_problems(tasks: list[dict]) -> list[str]:
    """
    Args:
      tasks: the tasks of tasks/06_rbac.yml.

    Returns:
      Why an ldap.log or a file cache entry a root hook left behind would still
      block the web user's sync: no converge step, one after the hook, one off
      the stack host, one that hands them to another user or reports a change
      it did not make.
    """
    converge = _converge_index(tasks)
    if converge is None:
        return ["no task hands an existing ldap.log to the web user"]
    task = tasks[converge]
    problems = []
    hook = _hook_index(tasks)
    if hook is None or converge > hook:
        problems.append("the ldap.log owner converges after the hook registers")
    if STACK_HOST_GATE not in str(task.get("when", "")):
        problems.append("the container exec is not gated on the stack host")
    if CONVERGE_ARGS not in task["ansible.builtin.shell"]["cmd"]:
        problems.append(
            "the converge does not hand ldap.log and the file cache to the web user"
        )
    if task.get("changed_when") != f"{task.get('register')}.stdout | trim == 'changed'":
        problems.append("the converge reports a change it did not make")
    return problems


def _rbac_tasks() -> list[dict]:
    return load_yaml_any(str(RBAC_TASKS), default_if_missing=[])


def _converge_script() -> Path:
    tasks = _rbac_tasks()
    stdin = tasks[_converge_index(tasks)]["args"]["stdin"]
    return ROLE / "files" / CONVERGE_SCRIPT.match(stdin).group(1)


def _run_converge(owner: str, log: Path, cache: Path) -> subprocess.CompletedProcess:
    """
    Args:
      owner: the user the converge must hand the log and the cache to.
      log: path of the LDAP log inside the container.
      cache: path of the file cache the CLI and the web process share.

    Returns:
      The finished converge script.
    """
    return subprocess.run(
        ["sh", "-s", "--", owner, str(log), str(cache)],
        input=read_text(str(_converge_script())),
        capture_output=True,
        text=True,
        check=False,
    )


class TestLdapLogConverge(unittest.TestCase):
    def test_an_existing_ldap_log_is_handed_to_the_web_user_before_the_hook(
        self,
    ) -> None:
        self.assertEqual([], ldap_log_converge_problems(_rbac_tasks()))

    def test_negative_control_a_converge_after_the_hook_is_rejected(self) -> None:
        tasks = _rbac_tasks()
        reordered = [tasks[_hook_index(tasks)], tasks[_converge_index(tasks)]]
        self.assertEqual(
            ["the ldap.log owner converges after the hook registers"],
            ldap_log_converge_problems(reordered),
        )

    def test_negative_control_an_ungated_converge_is_rejected(self) -> None:
        tasks = copy.deepcopy(_rbac_tasks())
        tasks[_converge_index(tasks)].pop("when")
        self.assertEqual(
            ["the container exec is not gated on the stack host"],
            ldap_log_converge_problems(tasks),
        )

    def test_negative_control_a_missing_converge_is_rejected(self) -> None:
        tasks = _rbac_tasks()
        self.assertEqual(
            ["no task hands an existing ldap.log to the web user"],
            ldap_log_converge_problems([tasks[_hook_index(tasks)]]),
        )

    def test_an_absent_log_and_cache_are_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            finished = _run_converge(
                "nobody", Path(directory) / "ldap.log", Path(directory) / "cache"
            )
        self.assertEqual((0, ""), (finished.returncode, finished.stdout))

    def test_a_log_and_cache_the_web_user_owns_report_no_change(self) -> None:
        owner = pwd.getpwuid(os.getuid()).pw_name
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "ldap.log"
            log.touch()
            lock = Path(directory) / "cache" / "08" / "21"
            lock.mkdir(parents=True)
            (lock / "0821c2ca").touch()
            finished = _run_converge(owner, log, Path(directory) / "cache")
        self.assertEqual((0, ""), (finished.returncode, finished.stdout))

    def test_negative_control_a_log_another_user_owns_is_chowned(self) -> None:
        stranger = "snipe-it-web-user-that-does-not-exist"
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "ldap.log"
            log.touch()
            finished = _run_converge(stranger, log, Path(directory) / "cache")
        self.assertNotEqual(0, finished.returncode)
        self.assertIn(stranger, finished.stderr)

    def test_negative_control_a_cache_entry_another_user_owns_is_chowned(
        self,
    ) -> None:
        stranger = "snipe-it-web-user-that-does-not-exist"
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "cache" / "08" / "21"
            lock.mkdir(parents=True)
            finished = _run_converge(
                stranger, Path(directory) / "ldap.log", Path(directory) / "cache"
            )
        self.assertNotEqual(0, finished.returncode)
        self.assertIn(stranger, finished.stderr)


def _instructions(dockerfile: str) -> list[tuple[str, list[str]]]:
    """
    Args:
        dockerfile: the text of a Dockerfile.

    Returns:
        ``(KEYWORD, arguments)`` per instruction line, comments left out.
    """
    return [
        (parts[0].upper(), parts[1:])
        for parts in (line.split() for line in dockerfile.splitlines())
        if parts and not parts[0].startswith("#")
    ]


def _build_args(compose: str) -> dict[str, str]:
    """
    Args:
        compose: the text of the role's compose template.

    Returns:
        The ``args:`` mapping of its build section, parsed as YAML.
    """
    lines = compose.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "args:") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = itertools.takewhile(
        lambda line: line.startswith(" " * indent), lines[start:]
    )
    return load_yaml_str("\n".join(line.strip() for line in block))


class TestWebUser(unittest.TestCase):
    def test_the_web_user_is_the_user_the_image_builds_the_code_as(self) -> None:
        instructions = _instructions(read_text(str(DOCKERFILE)))
        build_arg = f"${{{WEB_USER}}}"
        self.assertIn(("ARG", [WEB_USER]), instructions)
        self.assertEqual(
            [[build_arg]],
            [args for key, args in instructions if key == "USER" and args != ["root"]],
        )
        self.assertEqual(
            [f"--chown={build_arg}:{build_arg}"],
            [
                arg
                for key, args in instructions
                if key == "COPY"
                for arg in args
                if arg.startswith("--chown=")
            ],
        )
        self.assertEqual(
            f"{{{{ {WEB_USER} }}}}", _build_args(read_text(str(COMPOSE)))[WEB_USER]
        )

    def test_the_web_user_is_a_container_user_the_role_declares(self) -> None:
        declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[WEB_USER]
        lookup = WEB_USER_LOOKUP.fullmatch(declared)
        self.assertIsNotNone(lookup, declared)
        key = lookup.group(1)
        self.assertIn(key, load_yaml_any(str(ROLE / ROLE_FILE_META_USERS)))
        self.assertTrue(get_user_defaults()[key]["username"])


if __name__ == "__main__":
    unittest.main()
