from __future__ import annotations

import base64
import importlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from ._fake_pve import PERL, run_script

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-proxmox.files.test_access"
)
CONFIG = _unit.CONFIG
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
GRANTED = _unit.GRANTED
GROUP = _unit.GROUP
LOCAL_LOOP = _unit.LOCAL_LOOP
LOCAL_REALMS = _unit.LOCAL_REALMS
LOCAL_TFA = _unit.LOCAL_TFA
LOCKED_LOCAL = _unit.LOCKED_LOCAL
OPEN_LOCAL = _unit.OPEN_LOCAL
REALM = _unit.REALM
ROLE_NAME = _unit.ROLE_NAME
SCRIPT = _unit.SCRIPT
SECRET = _unit.SECRET
TASK = _unit.TASK
VARS = _unit.VARS
_converged = _unit._converged
_env = _unit._env
_leaks = _unit._leaks
_state = _unit._state
open_local_realms = _unit.open_local_realms


@unittest.skipUnless(PERL, "perl is not installed")
class TestAccessScript(unittest.TestCase):
    def test_first_run_creates_realm_group_and_grant(self):
        run = run_script(SCRIPT, _state(), _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        methods = [call["method"] for call in run.calls]
        self.assertEqual(
            methods,
            [
                "PVE::API2::Domains->create",
                *["PVE::API2::Domains->update"] * len(LOCAL_REALMS),
                "PVE::API2::Group->create_group",
                "PVE::API2::ACL->update_acl",
            ],
        )
        realm = run.calls[0]["param"]
        self.assertEqual(realm["realm"], REALM)
        self.assertEqual(realm["type"], "openid")
        self.assertEqual(realm["client-key"], SECRET)
        for key, value in CONFIG.items():
            self.assertEqual(realm[key], value, key)
        self.assertEqual(
            run.calls[-1]["param"],
            {"path": "/", "groups": GROUP, "roles": ROLE_NAME, "propagate": 1},
        )
        self.assertEqual(run.stdout.count("[CHANGED]"), 3 + len(LOCAL_REALMS))

    def test_converged_state_writes_nothing(self):
        run = run_script(SCRIPT, _converged(), _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.calls, [])
        self.assertNotIn("[CHANGED]", run.stdout)

    def test_negative_control_a_drifted_option_is_rewritten_alone(self):
        run = run_script(SCRIPT, _converged(**{"issuer-url": "https://old"}), _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(
            run.calls,
            [
                {
                    "method": "PVE::API2::Domains->update",
                    "param": {"realm": REALM, "issuer-url": CONFIG["issuer-url"]},
                }
            ],
        )

    def test_a_rotated_secret_is_written_but_never_printed(self):
        run = run_script(SCRIPT, _converged(), _env(secret="rotated-Secret_7"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(
            run.calls[0]["param"], {"realm": REALM, "client-key": "rotated-Secret_7"}
        )
        self.assertIn("client-key", run.stdout)
        self.assertFalse(_leaks(run, "rotated-Secret_7"))
        self.assertFalse(_leaks(run_script(SCRIPT, _state(), _env())))

    def test_negative_control_the_leak_check_catches_a_printed_secret(self):
        mutant = SCRIPT.replace(
            'print "[CHANGED] realm $realm created\\n";',
            "print \"[CHANGED] realm $realm created $desired->{'client-key'}\\n\";",
        )
        self.assertNotEqual(mutant, SCRIPT)
        self.assertTrue(_leaks(run_script(mutant, _state(), _env())))

    def test_an_empty_secret_is_refused(self):
        for env in (_env(secret=""), _env(PROXMOX_REALM_CLIENT_SECRET_B64="!!!!")):
            run = run_script(SCRIPT, _state(), env)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("[FAIL]", run.stderr)
            self.assertEqual(run.calls, [])

    def test_a_different_username_claim_is_refused(self):
        run = run_script(SCRIPT, _converged(**{"username-claim": "sub"}), _env())
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("pveum realm delete keycloak", run.stderr)
        self.assertEqual(run.calls, [])

    def test_a_realm_of_another_type_is_refused(self):
        run = run_script(SCRIPT, _converged(type="pam"), _env())
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("[FAIL]", run.stderr)
        self.assertEqual(run.calls, [])

    def test_a_missing_grant_is_added_to_a_converged_realm(self):
        state = _converged()
        state["user.cfg"].pop("acl_root")
        run = run_script(SCRIPT, state, _env())
        self.assertEqual(
            [call["method"] for call in run.calls], ["PVE::API2::ACL->update_acl"]
        )


@unittest.skipUnless(PERL, "perl is not installed")
class TestLocalRealms(unittest.TestCase):
    def test_a_deploy_makes_every_local_realm_require_the_second_factor(self):
        state = _converged(local=OPEN_LOCAL)
        run = run_script(SCRIPT, state, _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(open_local_realms(state, run), [])
        self.assertEqual(
            run.calls,
            [
                {
                    "method": "PVE::API2::Domains->update",
                    "param": {"realm": local, "tfa": LOCAL_TFA},
                }
                for local in LOCAL_REALMS
            ],
        )
        self.assertNotIn(LOCAL_TFA, run.stdout)

    def test_negative_control_without_the_step_both_realms_keep_password_logins(self):
        mutant = LOCAL_LOOP.sub("", SCRIPT)
        self.assertNotEqual(mutant, SCRIPT)
        state = _converged(local=OPEN_LOCAL)
        run = run_script(mutant, state, _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(open_local_realms(state, run), LOCAL_REALMS)

    def test_a_drifted_local_realm_is_rewritten_alone(self):
        local = {**LOCKED_LOCAL, "pve": {"type": "pve", "tfa": "type=yubico"}}
        state = _converged(local=local)
        run = run_script(SCRIPT, state, _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(
            run.calls,
            [
                {
                    "method": "PVE::API2::Domains->update",
                    "param": {"realm": "pve", "tfa": LOCAL_TFA},
                }
            ],
        )
        self.assertEqual(open_local_realms(state, run), [])

    def test_the_openid_realm_never_gets_the_second_factor(self):
        run = run_script(SCRIPT, _state(), _env())
        self.assertEqual(run.returncode, 0, run.stderr)
        for call in run.calls:
            if call["param"].get("realm") == REALM:
                self.assertNotIn("tfa", call["param"])

    def test_empty_local_realm_values_are_refused(self):
        for name in ("PROXMOX_LOCAL_REALMS", "PROXMOX_LOCAL_REALM_TFA"):
            with self.subTest(name=name):
                run = run_script(SCRIPT, _state(), _env(**{name: ""}))
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(f"[FAIL] {name} arrived empty", run.stderr)
                self.assertEqual(run.calls, [])


def _run_cmd(
    cmd: str, stdin: str
) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "container").symlink_to(FAKE_CONTAINER)
        result = subprocess.run(
            ["sh", "-c", cmd],
            input=stdin,
            text=True,
            capture_output=True,
            check=False,
            env={"PATH": f"{root}:{os.environ['PATH']}", "OUT": str(root)},
        )
        seen = {
            name: (root / name).read_text()  # nocheck: cache-read tempdir fixture
            if (root / name).exists()
            else ""
            for name in ("argv", "env", "stdin")
        }
    return result, seen


class TestSecretTransport(unittest.TestCase):
    CMD = TASK["ansible.builtin.shell"]["cmd"]
    STDIN = TASK["ansible.builtin.shell"]["stdin"]

    EXEC = "{{ (PROXMOX_GUEST_EXEC + ['perl', '-']) | map('quote') | join(' ') }}"

    def _rendered(self, cmd: str | None = None, guest: str = "") -> str:
        text = (cmd or self.CMD).replace(self.EXEC, f"{guest} perl -".strip())
        return re.sub(r"\{\{.*?\}\}", "pve-cid", text)

    def test_the_secret_reaches_the_container_env_but_no_argv(self):
        encoded = base64.b64encode(SECRET.encode()).decode()
        result, seen = _run_cmd(self._rendered(), f"{encoded}\n{SCRIPT}\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = seen["argv"].splitlines()
        self.assertEqual(argv[:2], ["exec", "-i"])
        self.assertEqual(argv[-3:], ["pve-cid", "perl", "-"])
        self.assertIn("PROXMOX_REALM_CLIENT_SECRET_B64", argv)
        self.assertNotIn(encoded, seen["argv"])
        self.assertNotIn(SECRET, seen["argv"])
        self.assertEqual(seen["env"], encoded)
        self.assertEqual(seen["stdin"], f"{SCRIPT}\n")

    def test_the_vm_flavor_runs_the_script_through_the_guest_channel(self):
        encoded = base64.b64encode(SECRET.encode()).decode()
        result, seen = _run_cmd(
            self._rendered(guest="pve-guest"), f"{encoded}\n{SCRIPT}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = seen["argv"].splitlines()
        self.assertEqual(argv[-4:], ["pve-cid", "pve-guest", "perl", "-"])
        self.assertNotIn(encoded, seen["argv"])
        self.assertEqual(seen["env"], encoded)

    def test_negative_control_a_secret_passed_by_value_shows_on_the_argv(self):
        encoded = base64.b64encode(SECRET.encode()).decode()
        mutant = self.CMD.replace(
            "-e PROXMOX_REALM_CLIENT_SECRET_B64",
            '-e PROXMOX_REALM_CLIENT_SECRET_B64="$PROXMOX_REALM_CLIENT_SECRET_B64"',
        )
        self.assertNotEqual(mutant, self.CMD)
        _, seen = _run_cmd(self._rendered(mutant), f"{encoded}\n{SCRIPT}\n")
        self.assertIn(encoded, seen["argv"])

    def test_no_stdin_fails_before_the_container_is_reached(self):
        for stdin in ("", "\n"):
            with self.subTest(stdin=stdin):
                result, seen = _run_cmd(self._rendered(), stdin)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("arrived empty on stdin", result.stderr)
                self.assertEqual(seen["argv"], "")


if __name__ == "__main__":
    unittest.main()
