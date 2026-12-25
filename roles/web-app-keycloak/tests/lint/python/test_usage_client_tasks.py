from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files
from utils.cache.yaml import dump_yaml, load_yaml_any

UPDATE = PROJECT_ROOT / "roles/web-app-keycloak" / "tasks/update"
KCADM = "kcadm.sh"
COMMAND_MODULES = {
    "ansible.builtin.shell",
    "shell",
    "ansible.builtin.command",
    "command",
    "ansible.builtin.raw",
    "raw",
    "ansible.builtin.script",
    "script",
}
MODULE_COMMAND_PARAMS = {
    "keycloak_kcadm_update": ("kcadm_exec", "cid_resolve_cmd", "current_cid")
}
STDIN_PARAMS = {"stdin", "stdin_add_newline"}
CREDENTIAL = (
    r"\bKEYCLOAK_USAGE_CLIENT(?:_SECRET)?\b",
    r"\busage_client_secret\b",
)
PLANTED = [
    {
        "name": "secret on the command line",
        "ansible.builtin.shell": "{{ KEYCLOAK_EXEC_KCADM }} update clients/x -s secret={{ KEYCLOAK_USAGE_CLIENT_SECRET }}",
    },
    {
        "name": "credential in the environment",
        "ansible.builtin.shell": f"{KCADM} config credentials",
        "environment": {"KC_CLIENT_SECRET": "{{ KEYCLOAK_USAGE_CLIENT_SECRET }}"},
    },
    {
        "name": "client on stdin",
        "ansible.builtin.shell": {
            "cmd": "{{ KEYCLOAK_EXEC_KCADM }} create clients -f -",
            "stdin": "{{ KEYCLOAK_USAGE_CLIENT | to_json }}",
        },
    },
]
PLANTED_ON_A_COMMAND_LINE = [
    "secret on the command line",
    "credential in the environment",
]


def command_texts(task: dict) -> list[str]:
    """Return every text of ``task`` that ends up on a command line or in its environment.

    Args:
        task: one task of a task file.
    """
    texts = []
    for module, params in task.items():
        if module in COMMAND_MODULES:
            if isinstance(params, dict):
                texts += [
                    json.dumps(v, default=str)
                    for k, v in params.items()
                    if k not in STDIN_PARAMS
                ]
            elif params is not None:
                texts.append(str(params))
        if isinstance(params, dict):
            texts += [
                str(params[k])
                for k in MODULE_COMMAND_PARAMS.get(module, ())
                if k in params
            ]
    if task.get("environment"):
        texts.append(json.dumps(task["environment"], default=str))
    return texts


def credential_findings(root: Path, files: list[Path]) -> list[str]:
    """
    Args:
        root: a tree of task files, such as ``tasks/update``.
        files: the task files below ``root`` to scan.

    Returns:
        ``<file>: <task name>`` of every task whose command text carries the
        usage client credential.
    """
    return [
        f"{path.relative_to(root).as_posix()}: {inner.get('name')}"
        for path in sorted(files)
        for task in load_yaml_any(str(path)) or []
        for inner in [task, *(task.get("block") or [])]
        if any(
            re.search(pattern, text)
            for text in command_texts(inner)
            for pattern in CREDENTIAL
        )
    ]


def update_files(root: Path) -> list[Path]:
    """
    Args:
        root: where the files of ``tasks/update`` sit, the role's own or a copy.

    Returns:
        Every task file of ``tasks/update``, below ``root``.
    """
    update = f"{UPDATE}{os.sep}"
    return [
        root / Path(path).relative_to(UPDATE)
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(update)
    ]


class TestUsageClientCredentialStaysOffTheCommandLine(unittest.TestCase):
    def test_no_update_task_puts_the_credential_on_a_command_line(self) -> None:
        self.assertEqual(credential_findings(UPDATE, update_files(UPDATE)), [])

    def test_the_scan_catches_every_planted_command_line_and_only_those(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "update"
            shutil.copytree(UPDATE, root)
            planted = root / "99_planted.yml"
            dump_yaml(planted, PLANTED)
            self.assertEqual(
                credential_findings(root, [*update_files(root), planted]),
                [f"99_planted.yml: {name}" for name in PLANTED_ON_A_COMMAND_LINE],
            )


if __name__ == "__main__":
    unittest.main()
