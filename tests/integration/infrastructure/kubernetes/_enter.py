from __future__ import annotations

import importlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
from collections import Counter
from contextlib import suppress
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from ansible.errors import AnsibleError
from ansible.template import trust_as_template

from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.modes import KUBERNETES

from . import _render

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

FIXTURES = Path(__file__).with_name("fixtures") / "enter"
TOOLS = (
    "base64",
    "bash",
    "cat",
    "grep",
    "head",
    "python3",
    "sed",
    "sh",
    "tail",
    "timeout",
    "tr",
)
SHELL = ("ansible.builtin.shell", "shell")
COMMAND = ("ansible.builtin.command", "command")
INCLUDES = (
    "ansible.builtin.include_tasks",
    "include_tasks",
    "ansible.builtin.import_tasks",
    "import_tasks",
)
OWN_TASKS = "{{ role_path }}/tasks/"
RUN_ONCE = "run_once_"
DATABASE_CLIENT = "'client')"
VERBS = (
    "cp",
    "exec",
    "inspect",
    "kill",
    "logs",
    "ps",
    "restart",
    "rm",
    "run",
    "service",
    "start",
    "stop",
    "update",
    "volume",
)
LINES = "a-line-of-the-input\n" * 5


class Call(NamedTuple):
    """
    Args:
        file: the file of the task, from the folder of the role.
        name: the name of the task.
        done: the ended command, or None where the task does not run on Kubernetes.
        asked: what the command asked of the cluster, one line per request.
        entered: the services in whose pods the command would have started.
    """

    file: str
    name: str
    done: subprocess.CompletedProcess[str] | None
    asked: list[str]
    entered: list[str]


def _tasks(
    node: Any, when: tuple[Any, ...] = (), given: Mapping[str, Any] | None = None
) -> Iterator[tuple[dict, tuple]]:
    """
    Args:
        node: the content of a file with tasks, or a part of it.
        when: the conditions of the blocks around it.
        given: the variables of the blocks around it.

    Yields:
        Each task with all its variables, and all its conditions.
    """
    if isinstance(node, list):
        for item in node:
            yield from _tasks(item, when, given)
    elif isinstance(node, dict):
        own = node.get("when", [])
        both = (*when, *(own if isinstance(own, list) else [own]))
        known = {**(given or {}), **(node.get("vars") or {})}
        yield {**node, "vars": known}, both
        for key in ("block", "rescue", "always"):
            yield from _tasks(node.get(key), both, known)


def _command(task: dict) -> tuple[Any, bool]:
    """
    Args:
        task: one task.

    Returns:
        Its command, as a text or as a list, and whether a shell runs it.
    """
    for key in (*SHELL, *COMMAND):
        given = task.get(key)
        if isinstance(given, dict):
            given = given.get("argv") or given.get("cmd")
        if given:
            return given, key in SHELL
    return None, False


def _included(task: dict, path: Path, home: Path) -> Path | None:
    """
    Args:
        task: one task.
        path: its file.
        home: the folder with all tasks of the role.

    Returns:
        The file of the same role that it includes.
    """
    for key in INCLUDES:
        given = task.get(key)
        if isinstance(given, dict):
            given = given.get("file")
        if not given:
            continue
        for folder in (path.parent, home):
            target = folder / str(given).replace(OWN_TASKS, "")
            if target.is_file():
                return target
    return None


def _calls_a_container(command: Any) -> bool:
    if isinstance(command, str) and DATABASE_CLIENT in command:
        return True
    words = command.split() if isinstance(command, str) else command or []
    return any(
        first.rsplit("(", 1)[-1] == "container" and second in VERBS
        for first, second in pairwise(words)
        if isinstance(first, str)
    )


class EnterCase:
    """Mix it into a ``unittest.TestCase``.

    Attributes:
        role: the role.
        variant: which of its variants.
        pods: the service behind each variable that a task sets to the address of a pod.
        facts: the other values that only a deploy knows, by variable.
        accounts: the users the image knows by name, with their numbers.
        elsewhere: how many calls of each file do not run on Kubernetes.
    """

    role: ClassVar[str]
    variant: ClassVar[int] = 0
    pods: ClassVar[Mapping[str, str]] = {}
    facts: ClassVar[Mapping[str, Any]] = {}
    accounts: ClassVar[Mapping[str, int]] = {}
    elsewhere: ClassVar[Mapping[str, int]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        _, _, result = _render.render((cls.role, cls.variant))
        if "error" in result:
            raise AssertionError(result["error"])
        cls.users = {
            name: rule.user for name, rule in result["rights"].items() if rule.user
        }
        cls.composed = load_yaml_str(result["text"])["services"]
        cls.rights = result["rights"]
        cls.named = {
            name: cls.users.get(name) or service.get("user")
            for name, service in cls.composed.items()
        }
        cls.templar = _render._templar(cls.role, cls.variant, KUBERNETES)
        cls.templar.available_variables = {
            **cls.templar.available_variables,
            **{name: f"{cls.role}/{pod}" for name, pod in cls.pods.items()},
            **cls.facts,
        }

    def setUp(self) -> None:
        super().setUp()
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.log = self.folder / "kubectl.log"
        _installed.install(self.folder)
        for name in TOOLS:
            (self.folder / name).symlink_to(shutil.which(name))
        for name in ("kubectl", "id", "reached"):
            (self.folder / name).symlink_to(FIXTURES / f"{name}.sh")
        (self.folder / "pods.json").write_text(
            json.dumps({"items": [_pods.pod("a-pod")]})
        )
        (self.folder / "deployment").mkdir()
        for service, user in self.users.items():
            workload = _pods.deployment()
            workload["metadata"].update(name=service, namespace=self.role)
            answer = self.folder / "deployment" / f"{service}.json"
            answer.write_text(json.dumps(workload))
            (self.folder / f"{service}.user").write_text(user.split(":")[0])
        for name, number in self.accounts.items():
            (self.folder / f"{name}.account").write_text(str(number))

    def ask(
        self, command: Sequence[str], **variables: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str], list[str]]:
        """
        Args:
            command: what the host runs.
            variables: the environment of the command.

        Returns:
            The ended command, what it asked of the cluster, and the services in
            whose pods it would have started a program.
        """
        pods = self.folder / "entered"
        for kept in (self.log, pods):
            kept.write_text("")
        done = subprocess.run(
            list(command),
            input=LINES,
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
            env={
                "PATH": str(self.folder),
                "KUBECTL_LOG": str(self.log),
                "KUBECTL_ANSWERS": str(self.folder),
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
                **variables,
            },
        )
        asked, entered = (
            kept.read_text()  # nocheck: cache-read  the test writes it anew
            for kept in (self.log, pods)
        )
        return done, asked.splitlines(), entered.splitlines()

    def _holds(self, when: tuple) -> bool:
        """
        Args:
            when: the conditions of an include.

        Returns:
            False when one of them is false; one that reads what only a deploy
            knows counts as true.
        """
        for condition in when:
            if RUN_ONCE in str(condition):
                continue
            with suppress(AnsibleError):
                if not self.templar.evaluate_conditional(
                    trust_as_template(str(condition))
                ):
                    return False
        return True

    def _files(self) -> list[Path]:
        """
        Returns:
            Every file with tasks of the role.
        """
        globs = (f"roles/{self.role}/tasks/**",)
        found = iter_project_files(extensions=(".yml",), globs=globs)
        return sorted(map(Path, found))

    def _closed(self, home: Path) -> set[Path]:
        """
        Args:
            home: the folder with all tasks of the role.

        Returns:
            The files that a deploy on Kubernetes never includes.
        """
        ways: dict[Path, list[tuple[Path, bool]]] = {}
        for path in self._files():
            for task, when in _tasks(load_yaml_any(str(path))):
                target = _included(task, path, home)
                if target:
                    ways.setdefault(target, []).append((path, self._holds(when)))
        closed: set[Path] = set()
        while (
            more := {
                target
                for target, known in ways.items()
                if all(path in closed or not holds for path, holds in known)
            }
            - closed
        ):
            closed |= more
        return closed

    def calls(self) -> list[Call]:
        """
        Returns:
            One entry per task of the role that calls a container.
        """
        home, found = _render.ROLES / self.role, []
        closed = self._closed(home / "tasks")
        for path in self._files():
            for task, when in _tasks(load_yaml_any(str(path))):
                command, in_shell = _command(task)
                if not _calls_a_container(command):
                    continue
                where = str(path.relative_to(home)), str(task.get("name"))
                if path in closed:
                    found.append(Call(*where, None, [], []))
                    continue
                with self.subTest(where):
                    own = {
                        name: _render._trusted(value)
                        for name, value in task["vars"].items()
                    }
                    found.append(
                        Call(*where, *self._play(own, command, in_shell, when))
                    )
        return found

    def _play(
        self, own: dict, command: Any, in_shell: bool, when: tuple
    ) -> tuple[subprocess.CompletedProcess[str] | None, list[str], list[str]]:
        templar = self.templar.copy_with_new_env(
            available_variables={**self.templar.available_variables, **own}
        )
        if not all(
            templar.evaluate_conditional(trust_as_template(str(condition)))
            for condition in when
        ):
            return None, [], []
        words = templar.template(_render._trusted(command))
        if in_shell:
            return self.ask(["bash", "-c", words])
        return self.ask(
            shlex.split(words) if isinstance(words, str) else map(str, words)
        )

    def test_every_service_names_a_user_other_than_root(self) -> None:
        for service, user in self.named.items():
            with self.subTest(service=service):
                self.assertIsNotNone(user, "its image names the user")
                self.assertNotIn(str(user).split(":")[0], ("0", "root"))

    def entered(self) -> set[str]:
        """
        Returns:
            The services whose pods the tasks of the role enter, after it is
            sure that every call reached the cluster as the user of its pod and
            that no other call than ``elsewhere`` names was left out.
        """
        found = self.calls()
        left_out = Counter(call.file for call in found if not call.done)
        self.assertEqual(left_out, self.elsewhere)
        calls = [call for call in found if call.done]
        self.assertTrue(calls, "no task calls a pod")
        for call in calls:
            with self.subTest(file=call.file, task=call.name):
                self.assertNotIn("[container]", call.done.stderr)
                self.assertEqual(call.done.returncode, 0, call.done.stderr)
                self.assertTrue(call.asked, call.done.stderr)
                wanted = [line for line in call.asked if line.startswith("exec ")]
                self.assertEqual(len(call.entered), len(wanted), call.done.stderr)
        return {service for call in calls for service in call.entered}
