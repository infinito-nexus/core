from __future__ import annotations

import copy
import importlib
import json
import os
import subprocess
import tempfile
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.template import trust_as_template

from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.kubernetes.compose import parse_env_file
from utils.modes import KUBERNETES

from . import _render

if TYPE_CHECKING:
    import unittest
    from collections.abc import Iterator, Mapping, Sequence

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

FIXTURES = Path(__file__).parent / "fixtures"
DATABASE_PASSWORD = "a-database-password"
SHELL = ("ansible.builtin.shell", "shell", "ansible.builtin.command", "command")


@cache
def _know_full_names() -> None:
    init_plugin_loader()


def _conditions(task: Mapping[str, Any]) -> list[Any]:
    given = task.get("when", [])
    return given if isinstance(given, list) else [given]


def _flat(tasks: Sequence[Mapping[str, Any]]) -> Iterator[Mapping[str, Any]]:
    """
    Args:
        tasks: the tasks of a file or of a block.

    Returns:
        Every task, those of a block before it and with its variables and conditions.
    """
    for task in tasks:
        around = task.get("vars") or {}
        for part in ("block", "rescue", "always"):
            for inner in _flat(task.get(part) or ()):
                yield {
                    **inner,
                    "vars": {**around, **(inner.get("vars") or {})},
                    "when": [*_conditions(task), *_conditions(inner)],
                }
        yield task


def load(path: Path) -> Any:
    """
    Args:
        path: a file of tasks or variables.

    Returns:
        What it holds, with templates that may be rendered.
    """
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def settings(role: str, variables: Mapping[str, Any] | None = None) -> dict[str, str]:
    """
    Args:
        role: a role with ``templates/env.j2``.
        variables: what the test puts in place of variables of the role.

    Returns:
        The environment the role gives its container in a Kubernetes deploy.
    """
    templar = _render._templar(role, 0, KUBERNETES)
    templar.available_variables = {
        **templar.available_variables,
        **(variables or {}),
    }
    text = _render._text(templar, _render.ROLES / role / "templates" / "env.j2")
    return parse_env_file(text, "")


def mounted(job: tuple[str, int], service: str) -> dict[str, str]:
    """
    Args:
        job: the role and the index of its variant.
        service: a service of the role.

    Returns:
        The files the service gets from the host in a Kubernetes deploy, by their path in the pod.
    """
    _, _, given = _render.render(job)
    model = load_yaml_str(given["text"])
    return {
        item["target"]: model["configs"][item["source"]]["file"]
        for item in model["services"][service]["configs"]
    }


class PodTasks:
    """The tasks of one role, and the pod they enter.

    Args:
        case: the running test, which cleans up.
        job: the role and the index of its variant.
        user: name and number of the user the pod runs as, as ``NAME:NUMBER``.
        variables: what the test puts in place of variables of the role.
    """

    def __init__(
        self,
        case: unittest.TestCase,
        job: tuple[str, int],
        user: str,
        variables: Mapping[str, Any],
    ) -> None:
        scratch = tempfile.TemporaryDirectory()
        case.addCleanup(scratch.cleanup)
        _know_full_names()
        self.case = case
        self.role, variant = job
        self.root = Path(scratch.name)
        self.templar = _render._templar(self.role, variant, KUBERNETES)
        given = self.templar.available_variables
        own = copy.deepcopy(given["applications"][self.role])
        own["secrets"]["credentials"]["database_password"] = DATABASE_PASSWORD
        self.templar.available_variables = {
            **given,
            "applications": {**given["applications"], self.role: own},
            **variables,
        }
        _installed.install(self.root)
        kubectl = self.root / "kubectl"
        kubectl.write_text(_pods.KUBECTL)
        kubectl.chmod(0o755)
        for name in ("docker", "id"):
            (self.root / name).symlink_to(FIXTURES / f"{name}.sh")
        answers = {
            "KUBECTL_ANSWER": _pods.deployment(),
            "KUBECTL_PODS": {"items": [_pods.pod("app-a")]},
            "KUBECTL_JOBS": {"items": []},
        }
        for name, answer in answers.items():
            (self.root / name).write_text(json.dumps(answer))
        name, number = user.split(":")
        self.env = {
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "KUBECTL_LOG": str(self.root / "calls"),
            **{name: str(self.root / name) for name in answers},
            "POD_USER_NAME": name,
            "POD_USER": number,
        }

    def render(self, value: str) -> Any:
        """
        Args:
            value: a template.

        Returns:
            What it says with the variables of the role in a Kubernetes deploy.
        """
        return self.templar.template(trust_as_template(value))

    def _skipped(self, task: Mapping[str, Any]) -> bool:
        return any(
            "IS_KUBERNETES_MODE" in str(when) and not self.render(f"{{{{ {when} }}}}")
            for when in _conditions(task)
        )

    def includes(self, file: str) -> list[str]:
        """
        Args:
            file: a task file below ``tasks`` of the role.

        Returns:
            The task files it includes in a Kubernetes deploy.
        """
        path = _render.ROLES / self.role / "tasks" / file
        return [
            str(task[name])
            for task in _flat(load_yaml_any(str(path)))
            for name in ("include_tasks", "ansible.builtin.include_tasks")
            if name in task and not self._skipped(task)
        ]

    def staged(self, file: str) -> dict[str, Mapping[str, str]]:
        """
        Args:
            file: a task file below ``tasks`` of the role.

        Returns:
            What the tasks say of each file they write on the host, by its path.
        """
        found: dict[str, Mapping[str, str]] = {}
        for task in _flat(load(_render.ROLES / self.role / "tasks" / file)):
            if self._skipped(task):
                continue
            files = [task[name] for name in ("stack_host_template",) if name in task]
            files += (task.get("vars") or {}).get("role_templates") or []
            found |= {str(self.render(item["dest"])): item for item in files}
        return found

    def _environment(self, task: Mapping[str, Any]) -> dict[str, str]:
        given = task.get("environment") or {}
        return {name: str(self.render(value)) for name, value in given.items()}

    def _command(self, options: Mapping[str, Any]) -> list[str]:
        argv = options.get("argv")
        if argv is None:
            return ["/bin/sh", "-c", str(self.render(options["cmd"]))]
        given = self.render(argv) if isinstance(argv, str) else map(self.render, argv)
        return list(map(str, given))

    def run(self, file: str) -> list[tuple[str, subprocess.CompletedProcess[str]]]:
        """
        Args:
            file: a task file below ``tasks`` of the role.

        Returns:
            The name and the ended command of every task that enters the container.
        """
        ended = []
        known = self.templar.available_variables
        for task in _flat(load(_render.ROLES / self.role / "tasks" / file)):
            given = next((task[name] for name in SHELL if name in task), None)
            if given is None or self._skipped(task):
                continue
            self.templar.available_variables = {**known, **(task.get("vars") or {})}
            options = {"cmd": given} if isinstance(given, str) else given
            options = {**options, **(task.get("args") or {})}
            command = self._command(options)
            if "container" not in " ".join(command).split():
                continue
            done = subprocess.run(
                command,
                input=f"{self.render(options.get('stdin', ''))}\n",
                env={**self.env, **self._environment(task)},
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )
            ended.append((task["name"], done))
        self.templar.available_variables = known
        return ended

    def succeed(self, file: str, *without: str) -> str:
        """
        Args:
            file: a task file below ``tasks`` of the role, whose tasks have to succeed.
            without: words in the names of the tasks the test leaves out.

        Returns:
            What the tasks printed.
        """
        ended = [
            (name, done)
            for name, done in self.run(file)
            if not any(word in name for word in without)
        ]
        self.case.assertTrue(ended, file)
        for name, done in ended:
            with self.case.subTest(name):
                self.case.assertEqual(0, done.returncode, done.stderr)
        return "".join(done.stdout for _, done in ended)
