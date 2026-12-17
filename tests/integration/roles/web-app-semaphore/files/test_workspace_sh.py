from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

from ._semaphore_fake import (
    CHANGELOG,
    SCRIPTS_DIR,
    WORKSPACE_ID,
)

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.test_workspace_sh"
)
KEYCLOAK_REFUSAL = _unit.KEYCLOAK_REFUSAL
OWN_BUILD = _unit.OWN_BUILD
OWN_TAG = _unit.OWN_TAG
example_line = _unit.example_line
PRIVATE = "203.0.113.0/24"
TARGET = "203.0.113.10:22"
PYTHON_STUB = Path(__file__).parent / "fixtures" / "python3.sh"
SHIM = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
handed = Path(next(a[1:] for a in args if a.startswith("@")))
variables = json.loads(handed.read_text())
password = Path(args[args.index("--vault-password-file") + 1])
Path(os.environ["SHIM_RECORD"]).write_text(json.dumps({
    "environment": dict(os.environ),
    "beside_variables": {
        f.name: f.read_text(errors="replace") for f in handed.parent.iterdir() if f.is_file()
    },
    "argv": args,
    "cwd": os.getcwd(),
    "variables": variables,
    "password_mode": password.stat().st_mode & 0o777,
    "password_in_env": "DEPLOY_VAULT_PASSWORD" in os.environ,
    "bao_token": os.environ.get("BAO_TOKEN"),
    "bao_token_file_in_env": "BAO_TOKEN_FILE" in os.environ,
}))
if os.environ["SHIM_MODE"] == "fail":
    print(os.environ["SHIM_REFUSAL"], file=sys.stderr)
    sys.exit(2)
Path(variables["WORKSPACE_RESULT_FILE"]).write_text(os.environ["SHIM_RESULT"])
print("PLAY RECAP")
"""


class ScriptCase:
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name)
        self.bin = self.tmp / "bin"
        self.src = self.tmp / "src"
        self.home = self.tmp / "home"
        self.checkout = self.tmp / "checkout"
        for directory in (self.bin, self.src, self.home, self.checkout):
            directory.mkdir()
        shim = self.bin / "ansible-playbook"
        shim.write_text(SHIM, encoding="utf-8")
        shim.chmod(0o755)
        (self.bin / "python3").symlink_to(PYTHON_STUB)
        for package in ("cli", "utils"):
            (self.src / package).symlink_to(PROJECT_ROOT / package)
        (self.src / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
        (self.checkout / "devices.yml").write_text("all: {}\n", encoding="utf-8")
        self.record = self.tmp / "record.json"

    def run_script(self, env=None, args=(), mode="write", result=None):
        full = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "WORKSPACE": WORKSPACE_ID,
            "WORKSPACE_ACTION": "apply",
            "WORKSPACE_CORE_VERSION": "latest",
            "WORKSPACE_TARGETS": TARGET,
            "WORKSPACE_PLATFORM_TOKENS": "false",
            "WORKSPACE_PRIVATE_TARGETS": json.dumps([PRIVATE]),
            "WORKSPACE_CORE_FLOOR": "17.0.0",
            "WORKSPACE_OWN_BUILD": "",
            "WORKSPACE_OWN_BUILD_VERSION": "",
            "DEPLOY_VAULT_PASSWORD": "vaultpassword",
            "DEPLOY_LOGIN": "root",
            "DEPLOY_KNOWN_HOSTS": "",
            "SSH_AUTH_SOCK": str(self.tmp / "agent.sock"),
            "WORKSPACE_INVENTORY_FILE": "devices.yml",
            "BAO_FIXTURE_ROLE": "",
            "INFINITO_SRC_DIR": str(self.src),
            "STUB_PYTHON": sys.executable,
            "SHIM_MODE": mode,
            "SHIM_RECORD": str(self.record),
            "SHIM_REFUSAL": KEYCLOAK_REFUSAL,
            "SHIM_RESULT": example_line() if result is None else result,
            **(env or {}),
        }
        return subprocess.run(
            ["bash", str(SCRIPTS_DIR / "workspace.sh"), *args],
            cwd=self.checkout,
            env={key: value for key, value in full.items() if value is not None},
            capture_output=True,
            text=True,
            check=False,
        )

    def recorded(self):
        return json.loads(
            self.record.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        )


class WorkspaceScriptTests(ScriptCase, unittest.TestCase):
    def test_workspace_sh_refuses_each_malformed_input(self):
        cases = [
            (
                "uppercase id",
                {"WORKSPACE": WORKSPACE_ID.upper()},
                (),
                "no lowercase UUID",
            ),
            ("no uuid", {"WORKSPACE": "ws-1"}, (), "no lowercase UUID"),
            (
                "action",
                {"WORKSPACE_ACTION": "rebuild"},
                (),
                "neither apply nor destroy",
            ),
            (
                "unreleased version",
                {"WORKSPACE_CORE_VERSION": "99.0.0"},
                (),
                "99.0.0 is no released version",
            ),
            (
                "leading v",
                {"WORKSPACE_CORE_VERSION": "v17.0.0"},
                (),
                "neither latest nor a version",
            ),
            (
                "release below the floor",
                {"WORKSPACE_CORE_VERSION": "16.2.0"},
                (),
                "16.2.0 predates the workspace runner, which ships from 17.0.0 on",
            ),
            (
                "release while none ships the runner",
                {"WORKSPACE_CORE_VERSION": "17.0.0", "WORKSPACE_CORE_FLOOR": ""},
                (),
                "17.0.0 predates the workspace runner, which ships in no release yet",
            ),
            (
                "latest below the floor",
                {"WORKSPACE_CORE_FLOOR": "17.1.0"},
                (),
                "latest finds no release of the workspace runner",
            ),
            (
                "malformed floor",
                {"WORKSPACE_CORE_FLOOR": "v17.0.0"},
                (),
                "WORKSPACE_CORE_FLOOR 'v17.0.0' is no version",
            ),
            (
                "own build on production",
                {"WORKSPACE_CORE_VERSION": OWN_TAG},
                (),
                f"{OWN_TAG!r} is neither latest nor a version",
            ),
            (
                "pair without port",
                {"WORKSPACE_TARGETS": "203.0.113.10"},
                (),
                "malformed pair",
            ),
            (
                "pair with bad port",
                {"WORKSPACE_TARGETS": "203.0.113.10:70000"},
                (),
                "port",
            ),
            (
                "private target",
                {"WORKSPACE_TARGETS": "10.0.0.5:22"},
                (),
                "neither public nor in services.semaphore.workspaces.private_targets",
            ),
            (
                "loopback target",
                {
                    "WORKSPACE_TARGETS": "127.0.0.1:22",
                    "WORKSPACE_PRIVATE_TARGETS": json.dumps(["127.0.0.0/8"]),
                },
                (),
                "neither public nor",
            ),
            (
                "link-local target",
                {
                    "WORKSPACE_TARGETS": "169.254.169.254:80",
                    "WORKSPACE_PRIVATE_TARGETS": json.dumps(["169.254.0.0/16"]),
                },
                (),
                "neither public nor",
            ),
            (
                "destroy with targets",
                {"WORKSPACE_ACTION": "destroy", "WORKSPACE_CORE_VERSION": ""},
                (),
                "WORKSPACE_TARGETS is not taken by destroy",
            ),
            (
                "apply without the platform switch",
                {"WORKSPACE_PLATFORM_TOKENS": ""},
                (),
                "WORKSPACE_PLATFORM_TOKENS '' is neither true nor false",
            ),
            (
                "non-boolean platform switch",
                {"WORKSPACE_PLATFORM_TOKENS": "yes"},
                (),
                "WORKSPACE_PLATFORM_TOKENS 'yes' is neither true nor false",
            ),
            (
                "destroy with the platform switch",
                {
                    "WORKSPACE_ACTION": "destroy",
                    "WORKSPACE_CORE_VERSION": "",
                    "WORKSPACE_TARGETS": "",
                },
                (),
                "WORKSPACE_PLATFORM_TOKENS is not taken by destroy",
            ),
            ("argument", {}, ("extra",), "unexpected argument 'extra'"),
        ]
        for name, env, args, message in cases:
            with self.subTest(name):
                self.record.unlink(missing_ok=True)
                run = self.run_script(env, args)
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertIn("workspace.sh: ", run.stderr)
                self.assertIn(message, run.stderr)
                self.assertFalse(self.record.exists(), "the playbook ran")
                self.assertEqual(run.stdout, "")

    def test_an_alias_without_the_marker_fails_apply_without_a_result(self):
        run = self.run_script(mode="fail")
        self.assertEqual(run.returncode, 2)
        self.assertIn(KEYCLOAK_REFUSAL, run.stderr)
        self.assertNotIn('"templates"', run.stdout)

    def test_apply_hands_the_playbook_the_pinned_operation(self):
        run = self.run_script()
        self.assertEqual(run.returncode, 0, run.stderr)
        record = self.recorded()
        self.assertEqual(Path(record["cwd"]).resolve(), self.src.resolve())
        argv = record["argv"]
        self.assertEqual(argv[0], "-i")
        self.assertEqual(
            Path(argv[1]).resolve(), (self.checkout / "devices.yml").resolve()
        )
        self.assertEqual(argv[2], "playbook-workspace.yml")
        self.assertEqual(record["argv"][record["argv"].index("-u") + 1], "root")
        self.assertEqual(record["password_mode"], 0o400)
        self.assertFalse(record["password_in_env"])
        variables = record["variables"]
        self.assertEqual(variables["WORKSPACE"], WORKSPACE_ID)
        self.assertEqual(variables["WORKSPACE_ACTION"], "apply")
        self.assertEqual(variables["WORKSPACE_CORE_VERSION"], "17.0.0")
        self.assertEqual(variables["WORKSPACE_CORE_BASE"], "")
        self.assertEqual(
            variables["WORKSPACE_TARGETS"],
            [{"host": "203.0.113.10", "port": 22, "address": "203.0.113.10"}],
        )
        self.assertIs(variables["WORKSPACE_PLATFORM_TOKENS"], False)

    def test_apply_hands_the_granted_platform_switch_as_true(self):
        run = self.run_script({"WORKSPACE_PLATFORM_TOKENS": "true"})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIs(self.recorded()["variables"]["WORKSPACE_PLATFORM_TOKENS"], True)

    def test_a_dev_or_ci_apply_builds_on_the_own_build_it_selects(self):
        for selected, floor in ((OWN_TAG, ""), ("latest", "17.0.0")):
            with self.subTest(selected=selected):
                self.record.unlink(missing_ok=True)
                run = self.run_script(
                    {
                        "WORKSPACE_CORE_VERSION": selected,
                        "WORKSPACE_CORE_FLOOR": floor,
                        "WORKSPACE_OWN_BUILD": OWN_BUILD,
                        "WORKSPACE_OWN_BUILD_VERSION": "17.1.0",
                    }
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                variables = self.recorded()["variables"]
                self.assertEqual(variables["WORKSPACE_CORE_VERSION"], "17.1.0")
                self.assertEqual(variables["WORKSPACE_CORE_BASE"], OWN_BUILD)

    def test_apply_ends_with_its_result(self):
        run = self.run_script()
        self.assertEqual(run.returncode, 0, run.stderr)
        last = run.stdout.rstrip("\n").splitlines()[-1]
        self.assertEqual(json.loads(last), json.loads(example_line()))
        self.assertEqual(last, example_line())

    def test_negative_control_a_result_with_another_key_fails_apply(self):
        planted = {**json.loads(example_line()), "token": "x"}
        run = self.run_script(result=json.dumps(planted))
        self.assertEqual(run.returncode, 2)
        self.assertIn("the playbook wrote the result keys", run.stderr)

    def test_negative_control_a_result_of_another_workspace_fails_apply(self):
        planted = {
            **json.loads(example_line()),
            "workspace": "11111111-2222-4333-8444-555555555555",
        }
        run = self.run_script(result=json.dumps(planted))
        self.assertEqual(run.returncode, 2)
        self.assertIn("the result of another workspace", run.stderr)

    def test_negative_control_a_template_without_its_runner_tag_fails_apply(self):
        planted = json.loads(example_line())
        del planted["templates"]["deploy"]["runner_tag"]
        run = self.run_script(result=json.dumps(planted))
        self.assertEqual(run.returncode, 2)
        self.assertIn("for deploy", run.stderr)

    def run_destroy(self, written):
        return self.run_script(
            {
                "WORKSPACE_ACTION": "destroy",
                "WORKSPACE_CORE_VERSION": "",
                "WORKSPACE_TARGETS": "",
                "WORKSPACE_PLATFORM_TOKENS": "",
            },
            result=json.dumps(written),
        )

    def test_destroy_ends_with_its_result(self):
        for stopped in (0, 2):
            with self.subTest(stopped=stopped):
                run = self.run_destroy(
                    {"workspace": WORKSPACE_ID, "stopped_tasks": stopped}
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(
                    run.stdout.splitlines()[-1],
                    f'{{"destroyed": true, "stopped_tasks": {stopped}, '
                    f'"workspace": "{WORKSPACE_ID}"}}',
                )

    def test_negative_control_a_destroy_result_without_a_count_fails_destroy(self):
        cases = [
            ({"workspace": WORKSPACE_ID}, "the playbook wrote the destroy keys"),
            (
                {"workspace": WORKSPACE_ID, "stopped_tasks": True},
                "the stopped task count True",
            ),
            (
                {"workspace": WORKSPACE_ID, "stopped_tasks": -1},
                "the stopped task count -1",
            ),
        ]
        for written, message in cases:
            with self.subTest(written=written):
                run = self.run_destroy(written)
                self.assertEqual(run.returncode, 2)
                self.assertIn(message, run.stderr)
                self.assertNotIn('"destroyed"', run.stdout)

    def test_apply_accepts_an_empty_target_list(self):
        run = self.run_script({"WORKSPACE_TARGETS": ""})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.recorded()["variables"]["WORKSPACE_TARGETS"], [])


class DigestFileStepTests(unittest.TestCase):
    def digest_file_step(self, share):
        """Args:
        share: the text of the core's ``utils/platform_monitoring.py``, None
            for a core without it.

        Returns:
            The exit code of the Dockerfile's digest file step on that core
            and the file it wrote, None when it wrote none.
        """
        dockerfile = read_text(
            str(PROJECT_ROOT / "roles/web-app-semaphore/files/runner/Dockerfile")
        )
        start = dockerfile.index("if grep -qs")
        script = dockerfile[start : dockerfile.index("fi \\", start) + 2]
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp) / "core"
            (core / "utils").mkdir(parents=True)
            if share is not None:
                (core / "utils/platform_monitoring.py").write_text(
                    share, encoding="utf-8"
                )
            out = Path(tmp) / "federation-digest-file"
            rendered = (
                script.replace("\\\n", " ")
                .replace(
                    "/usr/local/share/semaphore-runner/federation-digest-file", str(out)
                )
                .replace("python3 -I", f"{sys.executable} -I")
            )
            done = subprocess.run(
                ["bash", "-euc", rendered],
                env={"INFINITO_SRC_DIR": str(core), "PATH": os.environ["PATH"]},
                capture_output=True,
                text=True,
                check=False,
            )
            if not out.exists():
                return done.returncode, None
            written = out.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            return done.returncode, written

    def test_a_core_without_the_digest_file_command_builds_with_an_empty_one(self):
        self.assertEqual(self.digest_file_step(None), (0, ""))
        self.assertEqual(self.digest_file_step("print('no command')\n"), (0, ""))

    def test_a_core_with_the_command_writes_its_digest_file(self):
        share = 'import sys\nif sys.argv[1] == "digest-file":\n    print("/x/federate.sha256")\n'
        self.assertEqual(self.digest_file_step(share), (0, "/x/federate.sha256\n"))
        real = read_text(str(PROJECT_ROOT / "utils/platform_monitoring.py"))
        self.assertIn('"digest-file"', real)

    def test_negative_control_a_failing_command_fails_the_build(self):
        for share in (
            'import sys\nif sys.argv[1] == "digest-file":\n    sys.exit(1)\n',
            'import sys\nif sys.argv[1] == "digest-file":\n    pass\n',
        ):
            with self.subTest(share=share):
                self.assertNotEqual(self.digest_file_step(share)[0], 0)


if __name__ == "__main__":
    unittest.main()
