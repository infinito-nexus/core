from __future__ import annotations

import shlex
import unittest
from itertools import pairwise

from jinja2 import DictLoader, Environment, Undefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-ai-s1"
DOCKERFILE = ROLE / "files" / "Dockerfile"
CORE_TASKS = ROLE / "tasks" / "00_core.yml"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
MODELS_DIR = "{{ S1_MODELS_DIR }}"
ROOT_USERS = frozenset({"root", "0"})
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "\n",
}


class _Named(Undefined):
    def __str__(self) -> str:
        return f"<{self._undefined_name}>"


def _environment() -> Environment:
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=_Named,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(INCLUDES),
    )
    env.filters["bool"] = lambda value: value
    env.globals["lookup"] = lambda *_args, **_kwargs: ""
    return env


def _final_stage() -> list[tuple[str, str]]:
    instructions = []
    for line in read_text(str(DOCKERFILE)).replace("\\\n", " ").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            keyword, _, rest = stripped.partition(" ")
            instructions.append((keyword.upper(), rest.strip()))
    starts = [i for i, (keyword, _) in enumerate(instructions) if keyword == "FROM"]
    return instructions[starts[-1] :]


def _commands(run: str) -> list[list[str]]:
    """
    Args:
        run: the shell command of one RUN instruction.

    Returns:
        The argv of each ``&&`` step.
    """
    commands: list[list[str]] = [[]]
    for token in shlex.split(run):
        if token == "&&":
            commands.append([])
        else:
            commands[-1].append(token)
    return [command for command in commands if command]


def _runtime_user() -> str | None:
    users = [rest for keyword, rest in _final_stage() if keyword == "USER"]
    return users[-1].split(":")[0] if users else None


def _uid_arg_of(user: str) -> str | None:
    """
    Args:
        user: login name of the runtime user.

    Returns:
        The build ARG the final stage hands ``useradd`` as the user's uid.
    """
    for keyword, rest in _final_stage():
        if keyword != "RUN":
            continue
        for command in _commands(rest):
            if command[0] != "useradd" or command[-1] != user:
                continue
            options = dict(pairwise(command[1:-1]))
            uid = options.get("--uid") or options.get("-u") or ""
            if uid.startswith("${") and uid.endswith("}"):
                return uid[2:-1]
    return None


def _compose_build_args() -> dict[str, str]:
    rendered = _environment().from_string(read_text(str(COMPOSE))).render()
    return load_yaml_str(rendered)["services"]["s1"]["build"]["args"]


def _models_dir_task() -> dict:
    (task,) = [
        task["ansible.builtin.file"]
        for task in load_yaml_str(read_text(str(CORE_TASKS)))
        if task.get("ansible.builtin.file", {}).get("path") == MODELS_DIR
    ]
    return task


class TestRuntimeUser(unittest.TestCase):
    def test_the_final_stage_runs_as_a_non_root_user(self) -> None:
        user = _runtime_user()
        self.assertIsNotNone(user, "without USER the decider runs as root")
        self.assertNotIn(user, ROOT_USERS)

    def test_the_runtime_user_takes_the_uid_the_role_passes_in(self) -> None:
        uid_arg = _uid_arg_of(_runtime_user() or "")
        self.assertIsNotNone(
            uid_arg,
            "the final stage must create the runtime user with a uid from a build "
            "arg, or the host cannot hand the model mount to that uid",
        )
        self.assertIn(uid_arg, _compose_build_args())

    def test_the_model_mount_is_handed_to_the_runtime_uid(self) -> None:
        uid_arg = _uid_arg_of(_runtime_user() or "")
        task = _models_dir_task()
        owner = _environment().from_string(str(task.get("owner", ""))).render()
        self.assertEqual(owner, _compose_build_args().get(uid_arg))
        self.assertEqual(task.get("group"), task.get("owner"))
        self.assertTrue(
            task.get("recurse"),
            "an upgrade keeps the checkpoint copies a root container wrote into "
            "the mount, and only a recursive owner change hands them over",
        )


if __name__ == "__main__":
    unittest.main()
