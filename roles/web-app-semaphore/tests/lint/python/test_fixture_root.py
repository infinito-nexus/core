from __future__ import annotations

import importlib
import os
import re
import unittest
from pathlib import Path

from utils.cache import ROLES_DIR
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_VARS_MAIN

gated_tasks = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python._gates"
).gated_tasks

ROLE = ROLES_DIR / "web-app-semaphore"
ROOT = ROLE / "tasks" / "utils" / "project" / "fixture" / "root.yml"
WRITE = ROLE / "tasks" / "utils" / "project" / "fixture" / "root" / "write.yml"
SECRETS = ROLE / ROLE_FILE_META_SECRETS
APP_CONTROL_VARS = ROLES_DIR / "sys-svc-app-control" / ROLE_FILE_VARS_MAIN
GATE = "SEMAPHORE_DEPLOY_FIXTURE_ENABLED | bool"
ROOT_WRITES = re.compile(
    r"SEMAPHORE_DEPLOY_FIXTURE_ROOT_(?:PUBLIC_KEY|KEYS_FILE|DROPIN)\b"
)
PRIVATE_READ = re.compile(
    r"SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY\b|\bfixture_ssh_key\b"
)
CREDENTIAL = re.compile(r"secrets\.credentials\.([a-z0-9_]+)")
PRIVATE_READERS = {
    "SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY",
    "SEMAPHORE_DEPLOY_FIXTURE_ROOT_PUBLIC_KEY",
    "SEMAPHORE_WORKSPACES_PRIVATE_KEY",
}


def ungated_writes(tasks):
    """Args:
        tasks: parsed task files.

    Returns:
        The name of every task that writes the fixture key or its sshd
        drop-in without the gate ``SEMAPHORE_DEPLOY_FIXTURE_ENABLED``.
    """
    found = []
    for task in tasks:
        body = {
            k: v
            for k, v in task.items()
            if k not in ("name", "when", "block", "rescue", "always")
        }
        if not ROOT_WRITES.search(str(body)) or "state" in str(
            body.get("ansible.builtin.file") or ""
        ):
            continue
        if "ansible.builtin.assert" in task:
            continue
        when = task.get("when")
        conditions = when if isinstance(when, list) else [when]
        if GATE not in conditions:
            found.append(task.get("name"))
    return found


def private_findings(role_dir):
    """Args:
        role_dir: the role directory.

    Returns:
        Every file and var outside ``PRIVATE_READERS`` that reads the private
        half of the fixture key.
    """
    found = []
    prefix = f"{role_dir}{os.sep}"
    for path in sorted(
        Path(p) for p in iter_project_files(exclude_tests=True) if p.startswith(prefix)
    ):
        if not path.is_file() or path.suffix not in (
            ".yml",
            ".j2",
            ".sh",
            ".py",
            ".js",
        ):
            continue
        if path.name == "secrets.yml" or path == role_dir / ROLE_FILE_VARS_MAIN:
            continue
        if PRIVATE_READ.search(read_text(str(path))):
            found.append(str(path.relative_to(role_dir)))
    variables = load_yaml_any(str(role_dir / ROLE_FILE_VARS_MAIN))
    found.extend(
        name
        for name, value in variables.items()
        if name not in PRIVATE_READERS and PRIVATE_READ.search(str(value))
    )
    return found


def credential(expression):
    match = CREDENTIAL.search(str(expression))
    return match[1] if match else None


def distinct_findings(variables, app_control):
    """Args:
        variables: the role vars.
        app_control: the vars of ``sys-svc-app-control``.

    Returns:
        One message per key the fixture key shares its source with.
    """
    fixture = credential(variables["SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY"])
    others = {
        "deploy": credential(variables["SEMAPHORE_DEPLOY_PRIVATE_KEY"]),
        "app-control": credential(variables["SEMAPHORE_APP_CONTROL_PRIVATE_KEY"]),
        "app-control account": app_control["APP_CONTROL_SSH_KEY_CREDENTIAL"],
    }
    findings = [
        f"the fixture key reads the {name} credential"
        for name, other in others.items()
        if other == fixture
    ]
    if fixture is None or "INFINITO_TARGET_KEY" in str(
        variables["SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY"]
    ):
        findings.append("the fixture key is no credential of its own")
    return findings


class TestFixtureRoot(unittest.TestCase):
    def setUp(self):
        self.vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.root = list(gated_tasks(load_yaml_any(str(ROOT))))

    def test_every_write_of_the_root_key_is_gated_by_the_fixture(self):
        self.assertTrue(self.root)
        self.assertEqual(ungated_writes(self.root), [])

    def test_negative_control_an_ungated_key_write_is_caught(self):
        planted = {
            "name": "planted",
            "ansible.builtin.copy": {
                "content": "{{ SEMAPHORE_DEPLOY_FIXTURE_ROOT_PUBLIC_KEY }}",
                "dest": "/root/.ssh/x",
            },
        }
        self.assertEqual(ungated_writes([*self.root, planted]), ["planted"])

    def test_negative_control_an_include_that_drops_the_gate_is_caught(self):
        ungated = [
            {k: v for k, v in t.items() if k != "when"}
            if "ansible.builtin.include_tasks" in t
            else t
            for t in load_yaml_any(str(ROOT))
        ]
        self.assertEqual(
            ungated_writes(list(gated_tasks(ungated))),
            [t["name"] for t in load_yaml_any(str(WRITE))],
        )

    def test_the_fixture_key_is_a_generated_key_of_its_own(self):
        secrets = load_yaml_any(str(SECRETS))["credentials"]
        self.assertEqual(
            secrets["fixture_ssh_key"]["algorithm"],
            secrets["deploy_ssh_key"]["algorithm"],
        )
        self.assertEqual(
            distinct_findings(self.vars, load_yaml_any(str(APP_CONTROL_VARS))), []
        )

    def test_negative_control_a_fixture_key_equal_to_app_control_or_target_is_caught(  # nocheck: test.text-presence -- runs distinct_findings on planted vars
        self,
    ):
        app_control = load_yaml_any(str(APP_CONTROL_VARS))
        for planted in (
            "{{ lookup('config', application_id, 'secrets.credentials.app_control_ssh_key') }}",
            "{{ lookup('config', application_id, 'secrets.credentials.deploy_ssh_key') }}",
            "{{ lookup('file', INFINITO_TARGET_KEY) }}",
        ):
            with self.subTest(planted=planted):
                variables = {
                    **self.vars,
                    "SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY": planted,
                }
                self.assertNotEqual(distinct_findings(variables, app_control), [])

    def test_the_private_half_stays_in_the_workspaces_key(self):
        self.assertEqual(private_findings(ROLE), [])

    def test_negative_control_a_private_half_read_elsewhere_is_caught(self):
        variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        planted = {
            **variables,
            "PLANTED": "{{ SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY }}",
        }
        self.assertEqual(
            [
                name
                for name, value in planted.items()
                if name not in PRIVATE_READERS and PRIVATE_READ.search(str(value))
            ],
            ["PLANTED"],
        )


if __name__ == "__main__":
    unittest.main()
