from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-peertube"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
PINNED = "pinned-upload-password"
DATABASE_PASSWORD = "secret-of-the-database"
ROOT_TOKEN = "token-of-root"
UNCHANGED = {"changed": [], "problems": []}
FILMS = {"user": "films", "channel": "platform_films", "storage": "1G"}
UNPINNED = {"films": {"username": "films", "accounts": []}}
USERS = {"films": {**UNPINNED["films"], "password": PINNED}}


def write_container(base: Path, answer: dict | None) -> None:
    (base / "bin").mkdir()
    container = base / "bin/container"
    shutil.copy(Path(__file__).with_name("_container.py"), container)
    container.chmod(0o755)
    if answer is not None:
        (base / "bin/answer.json").write_text(json.dumps(answer), encoding="utf-8")


def write_playbook(base: Path) -> None:
    (base / "roles").symlink_to(PROJECT_ROOT / "roles")
    files = ("utils/stack/guard.yml", "07_upload_accounts.yml")
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
        "tasks": [
            {"ansible.builtin.include_tasks": str(ROLE / "tasks" / file)}
            for file in files
        ],
    }
    dump_yaml(base / "play.yml", [play])


def write_inventory(base: Path, accounts: list, users: dict) -> None:
    peertube = {
        "services": {"peertube": {"uploaders": accounts}},
        "secrets": {"credentials": {"database_password": DATABASE_PASSWORD}},
    }
    inventory = {
        "application_id": "web-app-peertube",
        "applications": {"web-app-peertube": peertube},
        "users": users,
        "DOMAIN_PRIMARY": "infinito.test",
        "DIR_COMPOSITIONS": str(base / "compose"),
        "MASK_CREDENTIALS_IN_LOGS": True,
        "PEERTUBE_LOCAL_CID": "peertube",
        "PEERTUBE_HOST_NODE": "localhost",
        "peertube_design_headers": {"Authorization": f"Bearer {ROOT_TOKEN}"},
        "ansible_python_interpreter": sys.executable,
    }
    (base / "vars.json").write_text(json.dumps(inventory), encoding="utf-8")


def ansible_environment(base: Path) -> dict[str, str]:
    lookups = [str(PROJECT_ROOT / "plugins/lookup"), str(ROLE / "lookup_plugins")]
    filters = [str(PROJECT_ROOT / "plugins/filter"), str(ROLE / "filter_plugins")]
    return {
        **os.environ,
        "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
        "ANSIBLE_LOOKUP_PLUGINS": os.pathsep.join(lookups),
        "ANSIBLE_FILTER_PLUGINS": os.pathsep.join(filters),
        "ANSIBLE_HOME": str(base / "ansible-home"),
        "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
        "ANSIBLE_NOCOLOR": "1",
        "ANSIBLE_INJECT_INVOCATION": "1",
    }


def deploy(accounts: list, users: dict, answer: dict | None) -> dict:
    """Run the upload tasks of the role with a container CLI that records its call.

    Args:
        accounts: ``services.peertube.uploaders`` of the inventory.
        users: ``users`` of the inventory.
        answer: outcome the program prints; None runs the program itself.

    Returns:
        ``rc``, the most verbose ``output`` and the ``call`` of the container CLI, None without one.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        write_container(base, answer)
        write_playbook(base)
        write_inventory(base, accounts, users)
        command = [str(PLAYBOOK), "-vvv", "--diff", "-i", "localhost,"]
        command += ["-e", f"@{base / 'vars.json'}", str(base / "play.yml")]
        result = subprocess.run(
            command,
            cwd=str(base),
            env=ansible_environment(base),
            capture_output=True,
            text=True,
            check=False,
        )
        call = base / "bin/call.json"
        return {
            "rc": result.returncode,
            "output": result.stdout + result.stderr,
            "call": json.loads(read_text(str(call))) if call.is_file() else None,
        }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestUploadAccountsDeploy(unittest.TestCase):
    def test_the_program_gets_every_secret_on_stdin_and_the_log_shows_none(
        self,
    ) -> None:
        run = deploy([FILMS], USERS, UNCHANGED)
        self.assertEqual(run["rc"], 0, run["output"])
        payload = json.loads(run["call"]["stdin"])
        self.assertEqual(payload["accounts"][0]["password"], PINNED)
        self.assertEqual(payload["database"]["password"], DATABASE_PASSWORD)
        self.assertEqual(payload["headers"]["Authorization"], f"Bearer {ROOT_TOKEN}")
        for name in ("role", "timeout_ms"):
            self.assertIsInstance(payload[name], int)
        for secret in (PINNED, DATABASE_PASSWORD, ROOT_TOKEN):
            self.assertNotIn(secret, " ".join(run["call"]["argv"]))
            self.assertNotIn(secret, run["output"])
        self.assertIn("changed=0", run["output"])

    def test_an_outcome_with_a_change_reports_one(self) -> None:
        answer = {"changed": ["films created"], "problems": []}
        run = deploy([FILMS], USERS, answer)
        self.assertEqual(run["rc"], 0, run["output"])
        self.assertIn("changed=1", run["output"])

    def test_a_refused_account_stops_the_deploy_and_is_named(self) -> None:
        reason = "films: the PeerTube account films belongs to somebody else"
        run = deploy(
            [FILMS],
            USERS,
            {"changed": [], "problems": [reason]},
        )
        self.assertNotEqual(run["rc"], 0)
        self.assertIn(reason, run["output"])
        self.assertNotIn(PINNED, run["output"])

    def test_the_program_itself_stops_the_deploy_when_it_cannot_work(self) -> None:
        run = deploy([FILMS], USERS, None)
        self.assertNotEqual(run["rc"], 0)
        self.assertIn("the reconciliation stopped: MODULE_NOT_FOUND", run["output"])
        self.assertNotIn(PINNED, run["output"])

    def test_wrong_entries_stop_the_deploy_before_the_container_is_touched(
        self,
    ) -> None:
        identity = {"username": "clips", "password": PINNED, "accounts": ["identity"]}
        run = deploy(
            [FILMS, {**FILMS, "user": "clips"}],
            {**UNPINNED, "clips": identity},
            UNCHANGED,
        )
        self.assertNotEqual(run["rc"], 0)
        self.assertIn("users.films has no pinned password", run["output"])
        self.assertIn("users.clips lists an account of the platform", run["output"])
        self.assertNotIn(PINNED, run["output"])
        self.assertIsNone(run["call"])

    def test_without_a_list_the_program_still_runs_to_block_who_left(self) -> None:
        run = deploy([], {}, UNCHANGED)
        self.assertEqual(run["rc"], 0, run["output"])
        self.assertEqual(json.loads(run["call"]["stdin"])["accounts"], [])


if __name__ == "__main__":
    unittest.main()
