# covers: roles/web-app-minio/** roles/web-app-minio/tests/integration/*/** utils/** plugins/**
"""Run every mc command of the role against stand-ins for `container` and `mc`.

The stand-in container offers only the tools the MinIO server image has, so a
command that needs another one, such as grep, fails here.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import jinja2
from ansible.plugins.filter.core import FilterModule as CoreFilters

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-minio"
FIXTURES = Path(__file__).parent / "fixtures"
IMAGE_TOOLS = ("mktemp", "rm", "base64")
CID = "0123456789ab"
PASSWORD = "S3cr3t $HOME €'!\"\\ value"
CLIENT_SECRET = "cl1ent$ecret'x"
ACCOUNT_SECRET = "acc0unt$ecret'x"
POLICY = {"Version": "2012-10-17", "Statement": []}
CONTEXT = {
    "MINIO_LOCAL_CID": CID,
    "OIDC": {
        "CLIENT": {
            "DISCOVERY_DOCUMENT": "https://auth.example/.well-known",
            "ID": "client",
            "SECRET": CLIENT_SECRET,
        },
        "BUTTON_TEXT": "Sign in",
    },
    "RBAC": {"GROUP": {"CLAIM": "groups"}},
    "item": {
        "name": "roles/web-app-minio/administrator",
        "group_dn": "cn=web-app-minio-administrator,ou=roles,dc=example",
        "content": json.dumps(POLICY),
    },
    "_minio_consumer_bucket": "wiki",
    "_minio_consumer_access_key": "wiki",
    "_minio_consumer_secret_key": ACCOUNT_SECRET,
}


def _shell_tasks(tasks: list[dict]) -> list[dict]:
    found = []
    for task in tasks:
        for nested in ("block", "rescue", "always"):
            found += _shell_tasks(task.get(nested, []))
        found += [task] if "ansible.builtin.shell" in task else []
    return found


class TestMcInServerContainer(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.log, self.image_tmp = root / "log", root / "tmp"
        self.host_bin, self.image_bin = root / "host", root / "image"
        for folder in (self.log, self.image_tmp, self.host_bin, self.image_bin):
            folder.mkdir()
        (self.host_bin / "container").symlink_to(FIXTURES / "container.sh")
        (self.image_bin / "mc").symlink_to(FIXTURES / "mc.sh")
        (self.image_bin / "sh").symlink_to(shutil.which("sh"))
        for tool in IMAGE_TOOLS:
            (self.image_bin / tool).symlink_to(FIXTURES / "host_tool.sh")

        self.env = jinja2.Environment(
            undefined=jinja2.StrictUndefined,
            autoescape=jinja2.select_autoescape(default_for_string=False),
        )
        self.env.filters.update(CoreFilters().filters())
        lookups = {
            ("minio", "port"): 9000,
            ("template", "consumer-policy.json.j2"): json.dumps(POLICY),
        }
        self.context = CONTEXT | {
            "application_id": "web-app-minio",
            "lookup": lambda kind, *terms: lookups[(kind, terms[-1])],
        }
        self.context["MINIO_MC_LOGIN"] = self._render(
            load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["MINIO_MC_LOGIN"]
        )
        self.tasks = [
            task
            for name in ("01_oidc", "02_ldap", "03_init_consumer")
            for task in _shell_tasks(load_yaml_any(ROLE / f"tasks/{name}.yml"))
        ]

    def _render(self, text: str) -> str:
        return self.env.from_string(text).render(self.context)

    def _run(
        self, task: dict, *, access: str, account_rc: int
    ) -> subprocess.CompletedProcess[str]:
        """Run the rendered command of a task as the shell module does.

        Args:
            task: a task with ``ansible.builtin.shell``.
            access: what ``mc anonymous get`` reports.
            account_rc: exit code of ``mc admin user svcacct info``.
        """
        for entry in self.log.iterdir():
            entry.unlink()
        args = task.get("args", {})
        environment = {
            key: self._render(value)
            for key, value in task.get("environment", {}).items()
        }
        return subprocess.run(
            [
                args.get("executable", "/bin/sh"),
                "-c",
                self._render(task["ansible.builtin.shell"]),
            ],
            input=self._render(args.get("stdin", "")) + "\n",
            env={
                **environment,
                "PATH": f"{self.host_bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "STUB_CID": CID,
                "STUB_IMAGE_TOOLS": str(self.image_bin),
                "STUB_IMAGE_TMP": str(self.image_tmp),
                "STUB_ROOT_USER": "administrator",
                "STUB_ROOT_PASSWORD": PASSWORD,
                "STUB_ACCESS": access,
                "STUB_ACCOUNT_RC": str(account_rc),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def _task(self, name: str) -> dict:
        (task,) = [task for task in self.tasks if name in task["name"]]
        return task

    def _logged(self, name: str) -> str:
        return (
            self.log / name
        ).read_text()  # nocheck: cache-read  the stub just wrote it

    def test_every_command_logs_in_with_the_password_of_the_server(self) -> None:
        self.assertTrue(self.tasks)
        for task in self.tasks:
            with self.subTest(task=task["name"]):
                done = self._run(task, access="private", account_rc=1)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self._logged("password"), PASSWORD)
                self.assertEqual(
                    self._logged("mc").splitlines()[0],
                    "alias set minio http://127.0.0.1:9000 administrator",
                )

    def test_no_host_command_line_carries_a_secret(self) -> None:
        for task in self.tasks:
            with self.subTest(task=task["name"]):
                self._run(task, access="private", account_rc=1)
                argv = self._logged("container")
                for secret in (PASSWORD, CLIENT_SECRET, ACCOUNT_SECRET):
                    self.assertNotIn(secret, argv)

    def test_no_command_leaves_a_file_in_the_server_container(self) -> None:
        for task in self.tasks:
            with self.subTest(task=task["name"]):
                self._run(task, access="private", account_rc=1)
                self.assertEqual(list(self.image_tmp.iterdir()), [])

    def test_a_policy_document_arrives_on_stdin(self) -> None:
        for name in ("missing RBAC policies", "RBAC policies (LDAP variant)"):
            with self.subTest(task=name):
                self._run(self._task(name), access="private", account_rc=1)
                self.assertEqual(json.loads(self._logged("policy")), POLICY)

    def test_a_policy_is_attached_to_the_group_of_its_role(self) -> None:
        self._run(self._task("LDAP role group"), access="private", account_rc=1)
        self.assertEqual(
            self._logged("mc").splitlines()[-1],
            "admin policy attach minio {name} --group {group_dn}".format(
                **CONTEXT["item"]
            ),
        )

    def test_the_oidc_client_secret_reaches_mc_unchanged(self) -> None:
        self._run(self._task("Register Keycloak"), access="private", account_rc=1)
        self.assertIn(f"client_secret={CLIENT_SECRET} ", self._logged("mc"))

    def test_a_missing_service_account_is_added_with_its_policy(self) -> None:
        task = self._task("Provision bucket")
        self._run(task, access="private", account_rc=1)
        self.assertIn(f"--secret-key {ACCOUNT_SECRET} ", self._logged("mc"))
        self.assertEqual(json.loads(self._logged("policy")), POLICY)

    def test_an_existing_service_account_is_left_alone(self) -> None:
        self._run(self._task("Provision bucket"), access="private", account_rc=0)
        self.assertNotIn("svcacct add", self._logged("mc"))

    def test_a_public_bucket_is_opened_once(self) -> None:
        task = self._task("Allow anonymous downloads")
        for access, output, opened in (
            ("private", "", True),
            ("download", "unchanged\n", False),
        ):
            with self.subTest(access=access):
                done = self._run(task, access=access, account_rc=0)
                self.assertEqual(done.stdout, output)
                self.assertEqual("anonymous set download" in self._logged("mc"), opened)

    def test_a_bucket_named_after_the_permission_is_opened_too(self) -> None:
        self.context["_minio_consumer_bucket"] = "download"
        task = self._task("Allow anonymous downloads")
        self._run(task, access="private", account_rc=0)
        self.assertIn("anonymous set download minio/download", self._logged("mc"))


if __name__ == "__main__":
    unittest.main()
