from __future__ import annotations

import shlex
import unittest
from itertools import pairwise

from jinja2 import DictLoader, Environment, Undefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_USERS, ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-ai-s1"
DOCKERFILE = ROLE / "files" / "Dockerfile"
CORE_TASKS = ROLE / "tasks" / "00_core.yml"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
USERS = ROLE / ROLE_FILE_META_USERS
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


def _runtime_user() -> tuple[str, str] | None:
    """
    Returns:
        The user and group part of the final stage's last ``USER``.
    """
    users = [rest for keyword, rest in _final_stage() if keyword == "USER"]
    if not users:
        return None
    user, _, group = users[-1].partition(":")
    return user, group


def _useradd_uids() -> list[str | None]:
    uids = []
    for keyword, rest in _final_stage():
        if keyword != "RUN":
            continue
        for command in _commands(rest):
            if command[0] == "useradd":
                options = dict(pairwise(command[1:-1]))
                uids.append(options.get("--uid") or options.get("-u"))
    return uids


def _arg_name(value: str) -> str | None:
    if value.startswith("${") and value.endswith("}"):
        return value[2:-1]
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


def _render(value: object) -> str:
    return _environment().from_string(str(value)).render()


class TestRuntimeUser(unittest.TestCase):
    def test_the_final_stage_runs_as_the_role_passed_user_and_group(self) -> None:
        runtime = _runtime_user()
        self.assertIsNotNone(runtime, "without USER the decider runs as root")
        args = _compose_build_args()
        for part in runtime or ():
            self.assertIn(
                _arg_name(part),
                args,
                "USER must name build args, or the host cannot hand the model "
                "mount to that user",
            )

    def test_the_role_user_is_not_root(self) -> None:
        resolved = get_user_defaults(roles_dir=str(PROJECT_ROOT / "roles"))
        for key in load_yaml_str(read_text(str(USERS))):
            user = resolved[key]
            with self.subTest(user=key):
                self.assertNotIn(str(user["uid"]), ROOT_USERS)
                self.assertNotIn(str(user["gid"]), ROOT_USERS)
                self.assertNotIn(user["username"], ROOT_USERS)

    def _runtime(self) -> tuple[str, str]:
        runtime = _runtime_user()
        self.assertIsNotNone(runtime, f"{DOCKERFILE} sets no USER")
        return runtime

    def test_the_created_user_takes_the_runtime_uid(self) -> None:
        uid, _ = self._runtime()
        self.assertIn(uid, _useradd_uids())

    def test_the_model_mount_is_handed_to_the_runtime_user(self) -> None:
        uid, gid = self._runtime()
        args = _compose_build_args()
        task = _models_dir_task()
        self.assertEqual(_render(task.get("owner", "")), args.get(_arg_name(uid)))
        self.assertEqual(_render(task.get("group", "")), args.get(_arg_name(gid)))


if __name__ == "__main__":
    unittest.main()
