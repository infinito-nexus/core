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

_gates = importlib.import_module("roles.web-app-semaphore.tests.unit.python._gates")
conditions = _gates.conditions
gated_tasks = _gates.gated_tasks
included = _gates.included
_commit = importlib.import_module(
    "roles.web-app-semaphore.tests.lint.python.test_fixture_commit"
)
credential_reads = _commit.credential_reads
fixture_scope = _commit.fixture_scope

ROLE = ROLES_DIR / "web-app-semaphore"
FIXTURE = ROLE / "tasks" / "utils" / "project" / "fixture.yml"
INPUTS = ROLE / "tasks" / "utils" / "project" / "inputs.yml"
WRITER = "tasks/utils/project/fixture/credentials.yml"
GATE = "SEMAPHORE_DEPLOY_FIXTURE_ENABLED | bool"
CREDENTIAL = "fixture_workspace_ssh_key"
PRIVATE = "SEMAPHORE_DEPLOY_FIXTURE_WORKSPACE_PRIVATE_KEY"
PUBLIC = "SEMAPHORE_DEPLOY_FIXTURE_WORKSPACE_PUBLIC_KEY"
READS = re.compile(r"SEMAPHORE_DEPLOY_FIXTURE_WORKSPACE_|\bfixture_workspace_ssh_key\b")
PRIVATE_READ = re.compile(rf"\b{PRIVATE}\b|\b{CREDENTIAL}\b")
CREDENTIAL_NAME = re.compile(r"secrets\.credentials\.([a-z0-9_]+)")
PRIVATE_READERS = {PUBLIC}
OTHER_KEYS = {
    "root": "SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY",
    "deploy": "SEMAPHORE_DEPLOY_PRIVATE_KEY",
    "app-control": "SEMAPHORE_APP_CONTROL_PRIVATE_KEY",
}
TARGET_VARS = "SEMAPHORE_DEPLOY_FIXTURE_TARGET_VARS"


def source_findings(variables):
    """Args:
        variables: the role vars.

    Returns:
        One message per key the workspace fixture key shares its credential
        with, and one when it reads no generated credential of its own.
    """
    own = CREDENTIAL_NAME.search(str(variables[PRIVATE]))
    if own is None or own[1] != CREDENTIAL:
        return [f"{PRIVATE} reads no {CREDENTIAL} credential"]
    return [
        f"the workspace fixture key reads the {name} credential"
        for name, var in OTHER_KEYS.items()
        if (other := CREDENTIAL_NAME.search(str(variables[var]))) and other[1] == own[1]
    ]


def private_findings(role_dir, variables):
    """Args:
        role_dir: the role directory.
        variables: the role vars.

    Returns:
        Every file and var beside the writer, the secrets schema and
        ``PRIVATE_READERS`` that reads the private half.
    """
    prefix = f"{role_dir}{os.sep}"
    found = [
        str(path.relative_to(role_dir))
        for path in sorted(
            Path(p)
            for p in iter_project_files(exclude_tests=True)
            if p.startswith(prefix)
        )
        if path.is_file()
        and path.suffix in (".yml", ".j2", ".sh", ".py", ".js")
        and path
        not in (
            role_dir / ROLE_FILE_VARS_MAIN,
            role_dir / ROLE_FILE_META_SECRETS,
            role_dir / WRITER,
        )
        and PRIVATE_READ.search(read_text(str(path)))
    ]
    found.extend(
        name
        for name, value in variables.items()
        if name != PRIVATE
        and name not in PRIVATE_READERS
        and PRIVATE_READ.search(str(value))
    )
    return found


def ungated_includes(inputs, role_dir):
    """Args:
        inputs: the parsed ``tasks/utils/project/inputs.yml``.
        role_dir: the role directory.

    Returns:
        Every task file of the role that reads the workspace fixture key and
        is neither included from ``inputs`` under the fixture gate nor
        reached through such a file.
    """
    tasks_dir = role_dir / "tasks"
    gated = {
        str(target.relative_to(tasks_dir))
        for task in gated_tasks(inputs)
        if (target := included(task)) is not None and GATE in conditions(task)
    }
    readers = sorted(
        str(Path(path).relative_to(tasks_dir))
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(f"{tasks_dir}{os.sep}") and READS.search(read_text(path))
    )
    return [reader for reader in readers if reader not in gated]


class TestTheWorkspaceFixtureKey(unittest.TestCase):
    def setUp(self):
        self.vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))

    def test_the_key_is_a_generated_ed25519_credential_of_its_own(self):
        secrets = load_yaml_any(str(ROLE / ROLE_FILE_META_SECRETS))["credentials"]
        self.assertEqual(
            secrets[CREDENTIAL]["algorithm"], secrets["deploy_ssh_key"]["algorithm"]
        )
        self.assertEqual(source_findings(self.vars), [])

    def test_negative_control_a_key_shared_with_root_or_deploy_is_caught(self):
        for credential in ("fixture_ssh_key", "deploy_ssh_key", "app_control_ssh_key"):
            with self.subTest(credential=credential):
                planted = {
                    **self.vars,
                    PRIVATE: f"{{{{ lookup('config', application_id, 'secrets.credentials.{credential}') }}}}",
                }
                self.assertNotEqual(source_findings(planted), [])

    def test_every_task_reading_the_key_waits_for_the_fixture(self):
        self.assertEqual(ungated_includes(load_yaml_any(str(INPUTS)), ROLE), [])

    def test_negative_control_an_ungated_include_is_caught(self):
        inputs = [
            {k: v for k, v in t.items() if k != "when"} if included(t) == FIXTURE else t
            for t in load_yaml_any(str(INPUTS))
        ]
        self.assertNotEqual(ungated_includes(inputs, ROLE), [])

    def test_the_target_vars_the_specs_commit_read_no_credential(self):
        scope = fixture_scope()
        self.assertEqual(credential_reads(f"{{{{ {TARGET_VARS} }}}}", scope), [])
        planted = {
            **scope,
            "SEMAPHORE_DEPLOY_FIXTURE_VARS": {
                **scope["SEMAPHORE_DEPLOY_FIXTURE_VARS"],
                "planted": f"{{{{ {PRIVATE} }}}}",
            },
        }
        self.assertNotEqual(credential_reads(f"{{{{ {TARGET_VARS} }}}}", planted), [])

    def test_the_private_half_is_read_by_the_writer_alone(self):
        self.assertEqual(private_findings(ROLE, self.vars), [])

    def test_negative_control_a_private_half_read_elsewhere_is_caught(self):
        planted = {**self.vars, "PLANTED": f"{{{{ {PRIVATE} }}}}"}
        self.assertEqual(private_findings(ROLE, planted), ["PLANTED"])


if __name__ == "__main__":
    unittest.main()
