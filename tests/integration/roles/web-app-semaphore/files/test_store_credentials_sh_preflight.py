from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest

from tests.utils.openbao_stub import OpenBaoStub
from utils.cache.files import read_text
from utils.openbao_client import OpenBaoError, login

from ._semaphore_fake import SCRIPTS_DIR
from .test_workspace_sh import ScriptCase
from .test_workspace_sh_preflight import FIXTURE_ROLE, HOST_VARS, VALUE

STORE_CREDENTIALS_ROLE = "store-credentials"
ROTATION_JWT = "eyJ.rotation-task.sig"
UNBOUND_JWT = "eyJ.rotation-task-the-reader-is-not-bound-to.sig"
STORE_TOKEN = "s.store-credentials-writer"
FIXTURE_TOKEN = "s.fixture-reader-of-the-rotation"
PLAY_END = "the play stand-in ends the run before the Semaphore side"
TOKEN_FILE_LINE = 'token_file="${token_dir}/bao-token"\n'
SEMAPHORE_SIDE = {
    "SEMAPHORE_DB_HOST": "semaphore-db",
    "SEMAPHORE_DB_PORT": "5432",
    "SEMAPHORE_DB": "semaphore",
    "SEMAPHORE_DB_USER": "semaphore",
    "SEMAPHORE_DB_PASS": "db-password-only-the-rotation-needs",
}
ROTATION_RECORDER = """import json, os, sys
from pathlib import Path
if sys.argv[1] == "plan":
    print(json.dumps({"WORKSPACE_RESULT_FILE": str(Path(sys.argv[2]) / "result.json")}))
else:
    Path(os.environ["ROTATION_RECORD"]).write_text(json.dumps(dict(os.environ)))
"""


class StoreCredentialsPreflightTests(ScriptCase, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stub = OpenBaoStub(
            tokens={
                STORE_TOKEN: ["platform/store/"],
                FIXTURE_TOKEN: ["platform/fixture/"],
            },
            logins={
                (STORE_CREDENTIALS_ROLE, ROTATION_JWT): STORE_TOKEN,
                (FIXTURE_ROLE, ROTATION_JWT): FIXTURE_TOKEN,
                (STORE_CREDENTIALS_ROLE, UNBOUND_JWT): STORE_TOKEN,
            },
        )
        cls.stub.put(
            "platform/fixture/platform/users/platform_administrator",
            {"password": VALUE},
        )
        cls.addClassCleanup(cls.stub.close)

    def setUp(self):
        super().setUp()
        host_vars = self.checkout / "host_vars"
        host_vars.mkdir()
        (host_vars / "platform.yml").write_text(HOST_VARS, encoding="utf-8")
        (self.checkout / "devices.yml").write_text(
            "all:\n  hosts:\n    platform: {}\n", encoding="utf-8"
        )
        self.logins = self.stub.login_count

    def run_rotation(self, directory=SCRIPTS_DIR, **overrides):
        """Args:
        directory: the folder holding ``store-credentials.sh`` and ``lib.sh``.
        overrides: task variables to set; None drops one.

        Returns:
            The completed ``store-credentials.sh``, whose play stand-in records
            its environment and then ends the run with ``PLAY_END``.
        """
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "DEPLOY_VAULT_PASSWORD": "vaultpassword",
            "DEPLOY_LOGIN": "root",
            "DEPLOY_KNOWN_HOSTS": "",
            "SSH_AUTH_SOCK": str(self.tmp / "agent.sock"),
            "WORKSPACE_INVENTORY_FILE": "devices.yml",
            "INFINITO_SRC_DIR": str(self.src),
            "STUB_PYTHON": sys.executable,
            "SHIM_MODE": "fail",
            "SHIM_RECORD": str(self.record),
            "SHIM_REFUSAL": PLAY_END,
            "BAO_ADDR": self.stub.addr,
            "BAO_CACERT": self.stub.cafile,
            "BAO_ROLE": "members",
            "BAO_STORE_CREDENTIALS_ROLE": STORE_CREDENTIALS_ROLE,
            "BAO_FIXTURE_ROLE": FIXTURE_ROLE,
            "SEMAPHORE_JWT": ROTATION_JWT,
        }
        env.update(overrides)
        return subprocess.run(
            ["bash", str(directory / "store-credentials.sh")],
            cwd=self.checkout,
            env={key: value for key, value in env.items() if value is not None},
            capture_output=True,
            text=True,
            check=False,
        )

    def planted_export(self):
        """Returns:
        A copy of the scripts folder whose ``store-credentials.sh`` exports
        the path of its writer token before the play, beside the real
        ``files/python``.
        """
        files = self.tmp / "planted" / "files"
        planted = files / "shell" / "repository"
        shutil.copytree(SCRIPTS_DIR, planted)
        (files / "python").symlink_to(SCRIPTS_DIR.parent.parent / "python")
        script = planted / "store-credentials.sh"
        text = read_text(str(script))
        if TOKEN_FILE_LINE not in text:
            raise AssertionError("store-credentials.sh no longer names its token file")
        script.write_text(
            text.replace(
                TOKEN_FILE_LINE,
                TOKEN_FILE_LINE + 'export BAO_TOKEN_FILE="${token_file}"\n',
            ),
            encoding="utf-8",
        )
        return planted

    def recorded_rotation(self):
        """Returns:
        A copy of the scripts folder whose ``rotate_store_credentials.py``
        hands the play a result file on ``plan`` and records its environment
        on ``rotate``, beside the real ``files/python`` modules.
        """
        files = self.tmp / "recorded" / "files"
        shutil.copytree(SCRIPTS_DIR, files / "shell" / "repository")
        python = files / "python"
        python.mkdir()
        for module in (SCRIPTS_DIR.parent.parent / "python").iterdir():
            if module.name != "rotate_store_credentials.py":
                (python / module.name).symlink_to(module)
        (python / "rotate_store_credentials.py").write_text(
            ROTATION_RECORDER, encoding="utf-8"
        )
        return files / "shell" / "repository"

    def test_only_the_rotation_holds_the_semaphore_database(self):
        rotation = self.tmp / "rotation.json"
        run = self.run_rotation(
            directory=self.recorded_rotation(),
            SHIM_MODE="write",
            SHIM_RESULT="{}",
            ROTATION_RECORD=str(rotation),
            **SEMAPHORE_SIDE,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        played = self.recorded()["environment"]
        self.assertEqual(sorted(set(SEMAPHORE_SIDE) & set(played)), [])
        rotated = json.loads(
            rotation.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        )
        self.assertEqual(
            {name: rotated.get(name) for name in SEMAPHORE_SIDE}, SEMAPHORE_SIDE
        )

    def test_the_play_resolves_the_fixture_with_the_fixture_reader_login(self):
        run = self.run_rotation()
        self.assertIn(PLAY_END, run.stderr)
        self.assertEqual(self.recorded()["bao_token"], FIXTURE_TOKEN)
        self.assertEqual(self.stub.login_count, self.logins + 2)
        self.assertNotIn(VALUE, run.stdout + run.stderr)

    def test_the_play_gets_no_path_to_the_writer_token(self):
        run = self.run_rotation()
        self.assertIn(PLAY_END, run.stderr)
        self.assertFalse(self.recorded()["bao_token_file_in_env"])

    def test_negative_control_an_exported_writer_token_path_is_caught(self):
        run = self.run_rotation(directory=self.planted_export())
        self.assertIn(PLAY_END, run.stderr)
        self.assertTrue(self.recorded()["bao_token_file_in_env"])

    def writer_login_of_the_play(self):
        """Returns:
        The token a login to the writer role with the task token the play's
        environment holds earns, None when OpenBao grants none.
        """
        played = self.recorded()["environment"]
        try:
            return login(
                {
                    "BAO_ADDR": self.stub.addr,
                    "BAO_CACERT": self.stub.cafile,
                    "BAO_ROLE": STORE_CREDENTIALS_ROLE,
                    "SEMAPHORE_JWT": played.get("SEMAPHORE_JWT", ""),
                }
            ).token
        except OpenBaoError:
            return None

    def test_the_play_cannot_log_in_as_the_writer(self):
        run = self.run_rotation()
        self.assertIn(PLAY_END, run.stderr)
        self.assertIsNone(self.writer_login_of_the_play())
        self.assertNotIn("BAO_STORE_CREDENTIALS_ROLE", self.recorded()["environment"])

    def test_no_file_beside_the_plan_holds_the_writer_token(self):
        run = self.run_rotation()
        self.assertIn(PLAY_END, run.stderr)
        beside = self.recorded()["beside_variables"]
        self.assertIn("plan.json", beside)
        self.assertNotIn(STORE_TOKEN, "".join(beside.values()))

    def test_an_environment_without_the_fixture_role_variable_is_refused(self):
        run = self.run_rotation(BAO_FIXTURE_ROLE=None)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("SEMAPHORE_WORKSPACES_VARIABLES", run.stderr)
        self.assertFalse(self.record.exists(), "the play ran")

    def test_negative_control_without_the_fixture_role_the_play_never_starts(self):
        run = self.run_rotation(BAO_FIXTURE_ROLE="")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no OpenBao login", run.stderr)
        self.assertNotIn(PLAY_END, run.stderr)
        self.assertFalse(self.record.exists(), "the play ran without a fixture login")

    def test_negative_control_a_jwt_the_fixture_reader_refuses_stops_the_play(self):
        run = self.run_rotation(SEMAPHORE_JWT=UNBOUND_JWT)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(f"role {FIXTURE_ROLE}", run.stderr)
        self.assertFalse(self.record.exists(), "the play ran")

    def test_a_reference_outside_the_fixture_stops_the_play(self):
        (self.checkout / "host_vars" / "platform.yml").write_text(
            HOST_VARS.replace("platform/fixture/", "platform/store/"),
            encoding="utf-8",
        )
        run = self.run_rotation()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("users.platform_administrator.password", run.stderr)
        self.assertFalse(self.record.exists(), "the play ran")

    def test_an_inventory_without_references_plays_without_a_fixture_login(self):
        (self.checkout / "host_vars" / "platform.yml").write_text(
            "users: {}\n", encoding="utf-8"
        )
        run = self.run_rotation(BAO_FIXTURE_ROLE="")
        self.assertIn(PLAY_END, run.stderr)
        self.assertEqual(self.stub.login_count, self.logins + 1)
        self.assertIsNone(self.recorded()["bao_token"])


if __name__ == "__main__":
    unittest.main()
