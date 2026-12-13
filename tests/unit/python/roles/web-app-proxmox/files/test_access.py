from __future__ import annotations

import base64
import json
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-proxmox"
SCRIPT = read_text(str(ROLE / "files" / "perl" / "access.pl"))
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
TASK = next(
    task
    for task in load_yaml_any(
        str(ROLE / "tasks" / "01_access.yml"), default_if_missing=[]
    )
    if "Converge the OpenID realm" in task.get("name", "")
)

SECRET = "s3cr3t-Value_42"
REALM = "keycloak"
GROUP = "web-app-proxmox-administrator"
ROLE_NAME = "Administrator"
CONFIG = {
    key: f"fake-{key}" if "{{" in str(value) else value
    for key, value in VARS["PROXMOX_REALM_CONFIG"].items()
}
GRANTED = {"acl_root": {"groups": {GROUP: {ROLE_NAME: 1}}}}
LOCAL_REALMS = VARS["PROXMOX_LOCAL_REALMS"]
LOCAL_TFA = VARS["PROXMOX_LOCAL_REALM_TFA"]
OPEN_LOCAL = {realm: {"type": realm} for realm in LOCAL_REALMS}
LOCKED_LOCAL = {realm: {"type": realm, "tfa": LOCAL_TFA} for realm in LOCAL_REALMS}
LOCAL_LOOP = re.compile(
    r"^for my \$local \(@local_realms\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL
)


def _env(secret: str = SECRET, **overrides: str) -> dict[str, str]:
    env = {
        "PROXMOX_REALM": REALM,
        "PROXMOX_REALM_CONFIG": json.dumps(CONFIG),
        "PROXMOX_REALM_CLIENT_SECRET_B64": base64.b64encode(secret.encode()).decode(),
        "PROXMOX_LOCAL_REALMS": ",".join(LOCAL_REALMS),
        "PROXMOX_LOCAL_REALM_TFA": LOCAL_TFA,
        "PROXMOX_GROUP": GROUP,
        "PROXMOX_GROUP_COMMENT": "members",
        "PROXMOX_ROLE": ROLE_NAME,
    }
    env.update(overrides)
    return env


def _state(
    realm: dict | None = None,
    group: dict | None = None,
    acl: dict | None = None,
    local: dict | None = None,
) -> dict:
    ids = dict(OPEN_LOCAL if local is None else local)
    if realm:
        ids[REALM] = realm
    return {
        "domains.cfg": {"ids": ids},
        "user.cfg": {"groups": {GROUP: group} if group else {}, **(acl or {})},
    }


def _converged(local: dict | None = None, **realm_overrides) -> dict:
    return _state(
        {"type": "openid", **CONFIG, "client-key": SECRET, **realm_overrides},
        {"comment": "members"},
        GRANTED,
        LOCKED_LOCAL if local is None else local,
    )


def _leaks(run, secret: str = SECRET) -> bool:
    encoded = base64.b64encode(secret.encode()).decode()
    return any(needle in run.stdout + run.stderr for needle in (secret, encoded))


def open_local_realms(state: dict, run) -> list[str]:
    """Args:
        state: the ``domains.cfg`` and ``user.cfg`` the script read.
        run: the script's run against that state.

    Returns:
        Every local realm whose ``tfa``, after the recorded writes, is not the
        second factor that refuses its password logins.
    """
    ids = state["domains.cfg"]["ids"]
    tfa = {realm: (ids.get(realm) or {}).get("tfa", "") for realm in LOCAL_REALMS}
    for call in run.calls:
        param = call["param"]
        if call["method"] == "PVE::API2::Domains->update" and param["realm"] in tfa:
            tfa[param["realm"]] = param.get("tfa", tfa[param["realm"]])
    return [realm for realm, value in tfa.items() if value != LOCAL_TFA]


class TestLocalRealms(unittest.TestCase):
    def test_the_local_realms_are_pam_and_pve_and_need_a_totp_factor(self):
        self.assertEqual(LOCAL_REALMS, ["pam", "pve"])
        self.assertEqual(LOCAL_TFA, "type=oath")
        self.assertNotIn(REALM, LOCAL_REALMS)

    def test_the_task_hands_both_values_to_the_script(self):
        self.assertEqual(
            TASK["environment"]["PROXMOX_LOCAL_REALMS"],
            "{{ PROXMOX_LOCAL_REALMS | join(',') }}",
        )
        self.assertEqual(
            TASK["environment"]["PROXMOX_LOCAL_REALM_TFA"],
            "{{ PROXMOX_LOCAL_REALM_TFA }}",
        )
        cmd = TASK["ansible.builtin.shell"]["cmd"]
        for name in ("PROXMOX_LOCAL_REALMS", "PROXMOX_LOCAL_REALM_TFA"):
            self.assertIn(f"-e {name}", cmd)


class TestSecretTransport(unittest.TestCase):
    CMD = TASK["ansible.builtin.shell"]["cmd"]
    STDIN = TASK["ansible.builtin.shell"]["stdin"]

    EXEC = "{{ (PROXMOX_GUEST_EXEC + ['perl', '-']) | map('quote') | join(' ') }}"

    def test_the_secret_is_templated_only_into_stdin(self):
        self.assertEqual(
            re.findall(r"\{\{.*?\}\}", self.CMD),
            ["{{ PROXMOX_LOCAL_CID | quote }}", self.EXEC],
        )
        self.assertEqual(
            self.STDIN.splitlines(),
            [
                "{{ PROXMOX_OIDC_CLIENT_SECRET | b64encode }}",
                "{{ lookup('file', 'perl/access.pl') }}",
            ],
        )
        for value in TASK["environment"].values():
            self.assertNotIn("SECRET", value)
        self.assertNotIn("client-key", VARS["PROXMOX_REALM_CONFIG"])
        self.assertEqual(TASK["no_log"], "{{ MASK_CREDENTIALS_IN_LOGS | bool }}")


if __name__ == "__main__":
    unittest.main()
