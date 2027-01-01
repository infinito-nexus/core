from __future__ import annotations

import hashlib
import json
import re
import shlex
import unittest
from ipaddress import ip_address, ip_network
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.bind_any import LookupModule as BindAny
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

LEGACY = {"NETWORK_IP_FAMILIES": ["ipv4"], "NETWORK_ULA_PREFIX": ""}
ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
PROBE_VALUE = "probe-1730000000-4242"
HUMAN_POLICIES = ("administrator", "operator", "reader")
AUDIT_STANZA = re.compile(
    r'^audit "(?P<type>[^"]+)" "(?P<path>[^"]+)" \{\n(?P<body>.*?)^\}',
    re.MULTILINE | re.DOTALL,
)
LISTENER = re.compile(r'^listener "tcp" \{\n(?P<body>.*?)^\}', re.MULTILINE | re.DOTALL)
FORWARDED_SETTING = re.compile(r"^\s*x_forwarded_for_(\w+)\s*=\s*(.+)$", re.MULTILINE)
VISITOR = "203.0.113.9"
FORGED = "198.51.100.66"
LOOPBACK = "127.0.0.1"
COMPOSE_PROXY = "192.168.202.1"
OVERLAY_PEER = "192.168.107.23"
HOPS = {
    True: ["192.168.222.1", COMPOSE_PROXY],
    False: ["192.168.107.0/24"],
}
POLICY_PATH = re.compile(
    r'path "(?P<path>[^"]+)" \{\s*capabilities = \[(?P<caps>[^\]]*)\]'
)


def _bind_any(name: str, *terms: Any) -> str:
    if name != "bind_any":
        raise AssertionError(f"unexpected lookup({name!r}, {terms!r})")
    return ",".join(BindAny().run(list(terms), variables=LEGACY))


def role_vars() -> dict[str, Any]:
    return load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))


def jinja_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(ROLE_DIR / "templates")),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["from_json"] = json.loads
    env.filters["quote"] = shlex.quote
    env.filters["to_json"] = json.dumps
    return env


def server_config(trusted_proxies: list[str]) -> str:
    """
    Args:
        trusted_proxies: the value of ``OPENBAO_TRUSTED_PROXIES``.
    """
    values = role_vars()
    return (
        jinja_env()
        .get_template("openbao.hcl.j2")
        .render(
            application_id="web-app-openbao",
            lookup=_bind_any,
            OPENBAO_LOG_LEVEL="info",
            OPENBAO_DATA_DOCKER="/openbao/file",
            OPENBAO_NAME="openbao",
            container_port="8200",
            OPENBAO_SEAL_KEY_ID="0123456789abcdef",
            OPENBAO_SEAL_ROTATING=False,
            OPENBAO_AUDIT_PATH=values["OPENBAO_AUDIT_PATH"],
            OPENBAO_BASE_URL="https://bao.example.com",
            OPENBAO_TRUSTED_PROXIES=trusted_proxies,
        )
    )


def audit_stanzas() -> list[re.Match[str]]:
    return list(AUDIT_STANZA.finditer(server_config(["192.0.2.1"])))


def trusted_proxies(compose: bool) -> list[str]:
    """
    Args:
        compose: True for a compose deployment, False for a swarm.

    Returns:
        The value of ``OPENBAO_TRUSTED_PROXIES``.
    """
    values = role_vars()

    def lookup(name: str, *terms: str) -> list[str]:
        if (name, terms) != ("proxy_hops", (values["application_id"],)):
            raise AssertionError(f"unexpected lookup {name} {terms}")
        return HOPS[compose]

    environment = NativeEnvironment()
    environment.filters["bool"] = bool
    return environment.from_string(values["OPENBAO_TRUSTED_PROXIES"]).render(
        lookup=lookup,
        application_id=values["application_id"],
        IS_COMPOSE_MODE=compose,
        NETWORK_LOOPBACK_IPV4=LOOPBACK,
    )


def logged_address(compose: bool, peer: str, forwarded_for: str | None) -> str | None:
    """
    Args:
        compose: True for a compose deployment, False for a swarm.
        peer: address of the other end of the connection.
        forwarded_for: the ``X-Forwarded-For`` header, None without one.

    Returns:
        The ``remote_address`` of the audit line, None for a refused request.
    """
    listener = LISTENER.search(server_config(trusted_proxies(compose)))["body"]
    settings = {
        name: json.loads(value) for name, value in FORWARDED_SETTING.findall(listener)
    }
    if forwarded_for is None:
        return None if settings["reject_not_present"] else peer
    if not any(
        ip_address(peer) in ip_network(entry) for entry in settings["authorized_addrs"]
    ):
        return None if settings["reject_not_authorized"] else peer
    return forwarded_for.split(",")[-1].strip()


def grants(policy: str) -> dict[str, set[str]]:
    """Return the capabilities a rendered policy grants per path pattern.

    Args:
        policy: the policy template's name without ``.hcl.j2``.
    """
    values = role_vars()
    rendered = (
        jinja_env()
        .get_template(f"policies/{policy}.hcl.j2")
        .render(
            **{
                key: value
                for key, value in values.items()
                if isinstance(value, str) and "{{" not in value
            }
        )
    )
    parsed = {
        match["path"]: set(re.findall(r'"([^"]+)"', match["caps"]))
        for match in POLICY_PATH.finditer(rendered)
    }
    if len(parsed) != rendered.count('path "'):
        raise AssertionError(f"{policy}: a path stanza escaped the parser")
    return parsed


def covers(pattern: str, path: str) -> bool:
    """Tell whether an OpenBao policy path pattern matches a request path.

    Args:
        pattern: the policy path, with ``+`` for one segment and a trailing ``*``.
        path: the request path.
    """
    regex = re.escape(pattern).replace(r"\+", "[^/]+")
    if regex.endswith(r"\*"):
        regex = regex[:-2] + ".*"
    return re.fullmatch(regex, path) is not None


def check_task(register: str) -> dict[str, Any]:
    tasks = load_yaml_any(str(ROLE_DIR / "tasks/03_policies.yml"))
    return next(task for task in tasks if task.get("register") == register)


def fails(register: str, result: dict[str, Any]) -> bool:
    """Evaluate a check's ``failed_when`` against one result.

    Args:
        register: the registered name of the check.
        result: what the check would have registered.
    """
    expression = jinja_env().compile_expression(check_task(register)["failed_when"])
    return bool(
        expression(
            **{register: result}, OPENBAO_AUDIT_PATH=role_vars()["OPENBAO_AUDIT_PATH"]
        )
    )


def audit_line(value: str, **request: str) -> str:
    """Return one audit response entry for the probe read, as OpenBao writes it.

    Args:
        value: the secret value as the entry carries it.
        request: overrides for the entry's ``request`` object.
    """
    values = role_vars()
    entry = {
        "time": "2026-11-03T10:00:00.123456Z",
        "type": "response",
        "auth": {"display_name": "approle", "policies": ["ansible-admin", "default"]},
        "request": {
            "operation": "read",
            "path": f"{values['OPENBAO_KV_MOUNT']}/data/{values['OPENBAO_AUDIT_PROBE']}",
            **request,
        },
        "response": {"data": {"data": {"value": value}}},
    }
    return json.dumps(entry, separators=(",", ":"))


def hashed(value: str) -> str:
    return "hmac-sha256:" + hashlib.sha256(value.encode()).hexdigest()


class TestTheAuditDeviceIsDeclared(unittest.TestCase):
    def test_the_server_declares_one_file_device_at_stdout(self) -> None:
        self.assertEqual(
            [(match["type"], match["path"]) for match in audit_stanzas()],
            [("file", "stdout")],
        )

    def test_the_device_writes_to_stdout(self) -> None:
        self.assertRegex(audit_stanzas()[0]["body"], r'file_path\s*=\s*"stdout"')

    def test_the_device_keeps_secret_values_hashed(self) -> None:
        self.assertNotRegex(audit_stanzas()[0]["body"], r'log_raw\s*=\s*"?true')


class TestTheAuditLineHoldsNoForgedAddress(unittest.TestCase):
    def test_in_compose_a_request_through_the_proxy_names_the_visitor(self) -> None:
        self.assertEqual(
            logged_address(True, COMPOSE_PROXY, f"{FORGED}, {VISITOR}"), VISITOR
        )

    def test_a_header_from_anyone_but_the_compose_proxy_is_ignored(self) -> None:
        for compose, peer in ((True, VISITOR), (False, VISITOR), (False, OVERLAY_PEER)):
            with self.subTest(compose=compose, peer=peer):
                self.assertEqual(logged_address(compose, peer, FORGED), peer)

    def test_a_request_without_the_header_is_still_served(self) -> None:
        for compose, peer in ((True, COMPOSE_PROXY), (False, OVERLAY_PEER)):
            with self.subTest(compose=compose):
                self.assertEqual(logged_address(compose, peer, None), peer)


class TestOnlyTheAnsiblePolicyReachesSysAudit(unittest.TestCase):
    def test_ansible_admin_may_list_audit_devices(self) -> None:
        self.assertLessEqual({"read", "sudo"}, grants("ansible-admin")["sys/audit"])

    def test_no_human_policy_reaches_sys_audit(self) -> None:
        for policy in HUMAN_POLICIES:
            with self.subTest(policy=policy):
                self.assertEqual(
                    [
                        pattern
                        for pattern in grants(policy)
                        if covers(pattern, "sys/audit")
                        or covers(pattern, "sys/audit/stdout")
                    ],
                    [],
                )


class TestTheDeviceCheck(unittest.TestCase):
    def test_an_active_stdout_file_device_passes(self) -> None:
        devices = {"stdout/": {"type": "file", "path": "stdout/"}}
        self.assertFalse(
            fails("openbao_audit_devices", {"rc": 0, "stdout": json.dumps(devices)})
        )

    def test_a_missing_device_fails_the_deploy(self) -> None:
        self.assertTrue(fails("openbao_audit_devices", {"rc": 0, "stdout": "{}"}))

    def test_a_device_of_another_type_fails_the_deploy(self) -> None:
        devices = {"stdout/": {"type": "socket"}}
        self.assertTrue(
            fails("openbao_audit_devices", {"rc": 0, "stdout": json.dumps(devices)})
        )


if __name__ == "__main__":
    unittest.main()
