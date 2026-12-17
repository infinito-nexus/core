# covers: roles/web-app-keycloak/** tests/unit/*/roles/web-app-keycloak/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import json
import shlex
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.templating.ansible import _trust_as_template

TASKS = PROJECT_ROOT / "roles/web-app-keycloak/tasks/utils/subject.yml"
SERVICES = PROJECT_ROOT / "roles/web-app-keycloak" / ROLE_FILE_META_SERVICES
OIDC_VARS = PROJECT_ROOT / "group_vars/all/11_oidc.yml"
USER = "platformadmin"
USER_ID = "id-of-platformadmin"
KCADM_USERS = [
    {"id": "id-of-the-decoy", "username": USER + "2"},
    {"id": USER_ID, "username": USER},
]
CALLER = {
    "keycloak_subject_username": USER,
    "OIDC": {"CLIENT": {"REALM": "infinito"}},
}

filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))


def _render(expression: str, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(expression))


def _task(module: str) -> dict:
    matches = [
        t for t in load_yaml_any(str(TASKS), default_if_missing=[]) if module in t
    ]
    assert len(matches) == 1, f"{TASKS} must use {module} in exactly one task"
    return matches[0]


def _resolved(name: str, value: str) -> dict:
    prefix = _task("ansible.builtin.include_tasks")["vars"]["resolve_output_prefix"]
    return {f"{prefix}_{name}": value}


def _read_argv() -> list[str]:
    task = _task("ansible.builtin.shell")
    internal_url = load_yaml_any(str(OIDC_VARS))["KEYCLOAK_SERVER_INTERNAL_URL"]
    return shlex.split(
        _render(
            task["ansible.builtin.shell"],
            **CALLER,
            **_resolved("LOCAL_CID", "kc"),
            KEYCLOAK_SERVER_INTERNAL_URL=_render(internal_url),
        )
    )


class TestKeycloakSubject(unittest.TestCase):
    def test_the_user_is_queried_by_its_exact_name_in_the_client_realm(self):
        argv = _read_argv()
        script = argv.index("-c") + 1
        query = shlex.split(argv[script].split("&& exec ", 1)[1])
        self.assertEqual(
            query,
            [
                "/opt/keycloak/bin/kcadm.sh",
                "get",
                "users",
                "-r",
                "$1",
                "-q",
                "username=$2",
                "-q",
                "exact=true",
                "--fields",
                "id,username",
            ],
        )
        self.assertEqual(argv[script + 1 :], ["_", "infinito", USER])

    def test_the_admin_password_reaches_kcadm_through_its_environment_only(self):
        argv = _read_argv()
        login = shlex.split(argv[argv.index("-c") + 1].split("&& exec ", 1)[0])
        kcadm = login.index("/opt/keycloak/bin/kcadm.sh")
        self.assertEqual(
            login[:kcadm], ["KC_CLI_PASSWORD=$KEYCLOAK_PERMANENT_ADMIN_PASSWORD"]
        )
        self.assertNotIn("--password", login[kcadm:])

    def test_kcadm_logs_in_on_the_internal_port_keycloak_declares(self):
        argv = _read_argv()
        login = shlex.split(argv[argv.index("-c") + 1].split("&& exec ", 1)[0])
        server = login[login.index("--server") + 1]
        services = load_yaml_any(str(SERVICES), default_if_missing={})
        port = services["keycloak"]["ports"]["internal"]["http"]
        self.assertEqual(server, f"http://127.0.0.1:{port}")

    def test_keycloak_is_read_in_the_container_on_the_node_that_hosts_it(self):
        argv = _read_argv()
        self.assertEqual(argv[:4], ["container", "exec", "-i", "kc"])
        node = _render(
            _task("ansible.builtin.shell")["delegate_to"],
            **_resolved("HOST_NODE", "node-2"),
        )
        self.assertEqual(node, "node-2")

    def test_the_subject_is_the_id_of_exactly_that_user(self):
        read = _task("ansible.builtin.shell")
        registered = {read["register"]: {"stdout": json.dumps(KCADM_USERS)}}
        subject = _task("ansible.builtin.set_fact")["ansible.builtin.set_fact"]
        self.assertEqual(
            _render(subject["keycloak_subject"], **CALLER, **registered), USER_ID
        )


if __name__ == "__main__":
    unittest.main()
