from __future__ import annotations

import os
import shlex
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-gitea"
SECRET = "s3cr3t-Value-0123456789"
CONTAINER_STUB = """#!/bin/sh
shift
while [ $# -gt 0 ]; do
  case "$1" in
    -i) shift ;;
    -e|--user) shift 2 ;;
    *) break ;;
  esac
done
shift
if [ "$1" = sh ] && [ "$2" = -lc ]; then
  exec sh -c "$3"
fi
exec "$@"
"""
GITEA_STUB = """#!/bin/sh
printf '%s\\n' "$@" > "$RECORD_DIR/argv"
printf '%s\\n' "$GITEA_LDAP_BIND_PASSWORD" > "$RECORD_DIR/ldap_env"
printf '%s\\n' "$GITEA_OIDC_CLIENT_SECRET" > "$RECORD_DIR/oidc_env"
"""


class Anything(dict):
    def __missing__(self, key: str) -> str:
        return f"value-of-{key}"


def _jinja() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["quote"] = lambda value: shlex.quote(str(value))
    env.filters["bool"] = lambda value: str(value).lower() == "true"
    return env


def _task(path: Path, name_part: str) -> dict:
    tasks = load_yaml_str(read_text(str(path)))
    return next(task for task in tasks if name_part in task["name"])


def _recorded(tmp: str, name: str) -> str:
    with (Path(tmp) / name).open(encoding="utf-8") as fh:
        return fh.read()


def _run_task(path: Path, name_part: str, variables: dict, secret: str) -> dict:
    """
    Args:
        path: the task file.
        name_part: part of the task name that picks the task.
        variables: the role variables the task renders against.
        secret: the credential the task's stdin carries.

    Returns:
        The recorded ``argv`` lines of gitea and the two secret env values.
    """
    role_vars = load_yaml_str(read_text(str(ROLE_DIR / ROLE_FILE_VARS_MAIN)))
    env = _jinja()
    context = dict(variables)
    for key in ("GITEA_LDAP_AUTH_ARGS", "GITEA_OIDC_AUTH_ARGS"):
        context[key] = [
            env.from_string(arg).render(
                GITEA_LDAP_SOURCE=Anything(),
                GITEA_OAUTH_SOURCE=Anything(),
                GITEA_LDAP_SOURCE_NAME="LDAP",
                GITEA_OIDC_SOURCE_NAME="SSO",
            )
            for arg in role_vars[key]
        ]
    task = _task(path, name_part)
    command = env.from_string(task["shell"]).render(**context)
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        for name, body in (("container", CONTAINER_STUB), ("gitea", GITEA_STUB)):
            stub = bin_dir / name
            stub.write_text(body)
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
        result = subprocess.run(
            ["/bin/sh", "-c", command],
            input=secret + "\n",
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "RECORD_DIR": tmp,
            },
        )
        if result.returncode != 0:
            raise AssertionError(result.stderr)
        return {
            "argv": _recorded(tmp, "argv").splitlines(),
            "ldap_env": _recorded(tmp, "ldap_env").strip(),
            "oidc_env": _recorded(tmp, "oidc_env").strip(),
        }


class TestAuthSecretsStayOffTheGiteaArgv(unittest.TestCase):
    def _assert_secret_in_env_only(self, run: dict, env_key: str) -> None:
        self.assertEqual(SECRET, run[env_key])
        for arg in run["argv"]:
            self.assertNotIn(SECRET, arg)
        self.assertNotIn("--bind-password", run["argv"])
        self.assertNotIn("--secret", run["argv"])

    def _ldap(self, name_part: str, keep: str) -> dict:
        return _run_task(
            ROLE_DIR / "tasks" / "setup" / "ldap.yml",
            name_part,
            {
                "GITEA_USER": "git",
                "GITEA_LOCAL_CID": "cid",
                "ldap_source_plan": {"keep": keep},
            },
            SECRET,
        )

    def _oidc(self, name_part: str) -> dict:
        return _run_task(
            ROLE_DIR / "tasks" / "setup" / "oidc.yml",
            name_part,
            {
                "GITEA_USER": "git",
                "GITEA_LOCAL_CID": "cid",
                "oidc_source_id_raw": {"stdout": "4"},
            },
            SECRET,
        )

    def test_add_ldap_takes_the_bind_password_from_the_environment(self) -> None:
        run = self._ldap("Add LDAP", "")
        self.assertEqual(["admin", "auth", "add-ldap"], run["argv"][:3])
        self._assert_secret_in_env_only(run, "ldap_env")

    def test_update_ldap_takes_the_bind_password_from_the_environment(self) -> None:
        run = self._ldap("Update LDAP", "3")
        self.assertEqual(["admin", "auth", "update-ldap"], run["argv"][:3])
        self._assert_secret_in_env_only(run, "ldap_env")

    def test_add_oauth_takes_the_client_secret_from_the_environment(self) -> None:
        run = self._oidc("Add Keycloak")
        self.assertEqual(["admin", "auth", "add-oauth"], run["argv"][:3])
        self._assert_secret_in_env_only(run, "oidc_env")

    def test_update_oauth_takes_the_client_secret_from_the_environment(self) -> None:
        run = self._oidc("Update Keycloak")
        self.assertEqual(["admin", "auth", "update-oauth"], run["argv"][:3])
        self._assert_secret_in_env_only(run, "oidc_env")


if __name__ == "__main__":
    unittest.main()
