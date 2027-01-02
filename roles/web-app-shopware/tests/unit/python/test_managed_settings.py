# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import json
import os
import re
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.applications.config import get
from utils.roles.applications.converge import values
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles/web-app-shopware"
PLUGIN = "KskHeptacomAdminOpenAuth"
DRIFT = "{{ lookup('path_absolute', 'tasks/utils/forms/drift.yml') }}"
ORIGIN = "http://keycloak:8080"
OIDC = {
    "URL": "https://auth.example.test",
    "CLIENT": {
        "REALM": "main",
        "ID": "shopware",
        "SECRET": "oidc-client-secret",
        "AUTHORIZE_URL": "https://auth.example.test/realms/main/protocol/openid-connect/auth",
    },
}
OLD_CLIENT = {
    "name": "Keycloak",
    "active": True,
    "login": True,
    "connect": True,
    "storeUserToken": True,
    "keepUserUpdated": True,
    "discoveryDocumentUrl": "",
    "authorization_endpoint": "https://auth.example.test/realms/main/protocol/openid-connect/auth",
    "token_endpoint": f"{ORIGIN}/realms/main/protocol/openid-connect/token",
    "userinfo_endpoint": f"{ORIGIN}/realms/main/protocol/openid-connect/userinfo",
    "clientId": "shopware",
}
LOCK = "App\\InfinitoRbac\\StaticSystemConfigLock"
SIGNIN_LOG = "App\\InfinitoRbac\\SignInLog"
GO_PATTERN_REPEATS = 1000


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _templated(node, variables: dict, stubs: dict):
    real_get = lookup_loader.get

    def get(lookup_name, *args, **kwargs):
        if lookup_name in stubs:
            return _Stub(stubs[lookup_name])
        return real_get(lookup_name, *args, **kwargs)

    templar = Templar(loader=DataLoader(), variables=variables)
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        return templar.template(node)


def _forms() -> dict:
    return load_yaml_any(str(ROLE / ROLE_FILE_META_FORMS), default_if_missing={})


def _vars() -> dict:
    return DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_VARS_MAIN), trusted_as_template=True
    )


def _shopware() -> dict:
    declared = DataLoader().load_from_file(
        str(ROLE / ROLE_FILE_META_SERVICES), trusted_as_template=True
    )["shopware"]
    stubs = {
        "container_service": lambda _role, _service: "keycloak",
        "config": lambda role, _path: 8080 if role == "web-app-keycloak" else ORIGIN,
    }
    return {
        "admin_auto_redirect": declared["admin_auto_redirect"],
        "oidc_client": _templated(declared["oidc_client"], {"OIDC": OIDC}, stubs),
    }


def _sink(name: str, sso: bool = True, native: bool = False, sso_login: bool = True):
    shopware = _shopware()
    shopware["login"] = {
        "method": {"sso": {"enabled": sso_login}, "native": {"enabled": native}}
    }
    application = {"services": {"sso": {"enabled": sso}, "shopware": shopware}}
    variables = {**_vars(), "application_id": "web-app-shopware"}
    stubs = {"form_values": lambda _app, form: values(form, _forms(), application, {})}
    return dict(_templated(variables[name], variables, stubs))


def _signin_log_cap(services: dict) -> int:
    applications = {"web-app-shopware": {"services": services}}
    return _templated(
        _vars()["SHOPWARE_SIGNIN_LOG_FIELD_MAX_BYTES"],
        {"application_id": "web-app-shopware", "entity_name": "shopware"},
        {"config": lambda role, path: get(applications, role, path)},
    )


def _rendered(template: str, settings: dict, services: dict | None = None) -> dict:
    text = read_text(str(ROLE / "templates" / template))
    services = services or load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    variables = {
        "SHOPWARE_SIGNIN_LOG_FIELD_MAX_BYTES": _signin_log_cap(services),
        "SHOPWARE_OIDC_INTERNAL_BASE": ORIGIN,
        "SHOPWARE_OIDC_PLUGIN": _vars()["SHOPWARE_OIDC_PLUGIN"],
        "SHOPWARE_OIDC_PLUGIN_SETTINGS": settings,
    }
    return load_yaml_str(_templated(_trust_as_template(text), variables, {}))


def _static(settings: dict) -> dict:
    return _rendered("static_system_config.yaml.j2", settings)


def _packages(settings: dict, services: dict | None = None) -> dict:
    return _rendered("adminopenauth.yaml.j2", settings, services)


def _tasks() -> list[dict]:
    return load_yaml_any(str(ROLE / "tasks/setup/oidc.yml"), default_if_missing=[])


def _task(fragment: str) -> dict:
    return next(task for task in _tasks() if fragment in task["name"])


class TestPluginConfig(unittest.TestCase):
    def test_the_password_form_is_hidden_while_native_sign_in_is_off(self):
        self.assertEqual(
            {"denyPasswordLogin": True, "enableAutoRedirect": False},
            _sink("SHOPWARE_OIDC_PLUGIN_SETTINGS"),
        )

    def test_the_password_form_stays_while_native_sign_in_is_on(self):
        self.assertEqual(
            {"denyPasswordLogin": False, "enableAutoRedirect": False},
            _sink("SHOPWARE_OIDC_PLUGIN_SETTINGS", native=True),
        )

    def test_nothing_is_managed_while_sso_is_off(self):
        self.assertEqual({}, _sink("SHOPWARE_OIDC_PLUGIN_SETTINGS", sso=False))
        self.assertEqual({}, _sink("SHOPWARE_OIDC_CLIENT_SETTINGS", sso=False))

    def test_the_sink_becomes_static_system_config(self):
        self.assertEqual(
            {
                f"{PLUGIN}.config.denyPasswordLogin": True,
                f"{PLUGIN}.config.enableAutoRedirect": False,
            },
            _static(_sink("SHOPWARE_OIDC_PLUGIN_SETTINGS"))["shopware"][
                "system_config"
            ]["default"],
        )

    def test_an_empty_sink_renders_no_static_system_config(self):
        self.assertEqual({}, _static({}))
        self.assertIn(LOCK, _packages({})["services"])

    def test_negative_control_the_always_loaded_package_config_holds_no_static_keys(
        self,
    ):
        rendered = _packages(_sink("SHOPWARE_OIDC_PLUGIN_SETTINGS"))
        self.assertNotIn("shopware", rendered)
        self.assertIn(LOCK, rendered["services"])

    def test_no_task_writes_the_plugin_config_beside_the_static_file(self):
        tasks = f"{ROLE / 'tasks'}{os.sep}"
        for path in sorted(iter_project_files(extensions=(".yml",))):
            if not path.startswith(tasks):
                continue
            with self.subTest(path=Path(path).name):
                self.assertNotIn("system:config:set", read_text(path))


class TestStaticConfigLock(unittest.TestCase):
    def test_the_lock_listens_to_every_response_with_the_static_config(self):
        service = _packages({})["services"][LOCK]
        self.assertEqual(["%shopware.system_config%"], service["arguments"])
        self.assertEqual(
            [
                {
                    "name": "kernel.event_listener",
                    "event": "kernel.response",
                    "method": "__invoke",
                }
            ],
            service["tags"],
        )


def _excluded(script: str, name: str) -> bool:
    return bool(
        re.search(
            r"^use Symfony\\Component\\DependencyInjection\\Attribute\\Exclude;$",
            script,
            re.MULTILINE,
        )
        and re.search(rf"^#\[Exclude\]\nfinal class {name}\b", script, re.MULTILINE)
    )


def _app_services() -> list[str]:
    return [
        service for service in _packages({})["services"] if service.startswith("App\\")
    ]


def _php_classes() -> dict[str, str]:
    """
    Returns:
        the text of every PHP file that declares a class below App, by that class
    """
    classes = {}
    for folder in ("oidc", "signin"):
        for path in (ROLE / "files/php" / folder).glob("*.php"):
            script = read_text(str(path))
            declared = re.search(
                r"(?ms)^namespace (App\\\w+);.*^final class (\w+)", script
            )
            if declared:
                classes["\\".join(declared.groups())] = script
    return classes


def _parameters(script: str, method: str) -> dict[str, str]:
    """
    Args:
        script: the text of a PHP file.
        method: the name of a method it declares.

    Returns:
        the type of every parameter of the method, by name
    """
    declared = re.search(rf"(?s)function {method}\((.*?)\)", script).group(1)
    return {name: kind for kind, name in re.findall(r"(\w+) \$(\w+)", declared)}


def _copied_php() -> dict[str, str]:
    """
    Returns:
        the path below files/ of every PHP file the role copies, by its path on the host
    """
    copied = {}
    for task in load_yaml_any(str(ROLE / "tasks/02_manager_ops.yml")):
        for item in task.get("loop", [None]) if "copy" in task else []:
            variables = {**_vars(), "application_id": "web-app-shopware", "item": item}
            if item is not None:
                variables["item"] = {
                    key: _trust_as_template(value) for key, value in item.items()
                }
            source, dest = (
                _templated(
                    _trust_as_template(task["copy"][key]),
                    variables,
                    {"container": lambda _role, path: f"/host/{path}"},
                )
                for key in ("src", "dest")
            )
            if source.startswith("php/"):
                copied[dest] = source
    return copied


class TestSignInLog(unittest.TestCase):
    def test_the_log_is_called_with_the_event_its_method_takes(self):
        (tag,) = _packages({})["services"][SIGNIN_LOG]["tags"]
        takes = _parameters(_php_classes()[SIGNIN_LOG], tag["method"])
        event = tag["event"].removeprefix("kernel.").capitalize()
        self.assertEqual([f"{event}Event"], list(takes.values()))

    def test_the_cap_of_the_inventory_reaches_the_parameter_of_the_log(self):
        names = list(_parameters(_php_classes()[SIGNIN_LOG], "__construct"))
        for cap in (24, 48):
            services = {"shopware": {"signin_log": {"field_max_bytes": cap}}}
            with self.subTest(cap=cap):
                service = _packages({}, services)["services"][SIGNIN_LOG]
                arguments = dict(zip(names, service["arguments"], strict=True))
                self.assertEqual(cap, arguments["fieldMaxBytes"])

    def test_the_shipped_cap_is_a_count_the_patterns_of_the_web_server_accept(self):
        shipped = _signin_log_cap(load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES)))
        self.assertIn(shipped, range(1, GO_PATTERN_REPEATS + 1))

    def test_every_decorator_is_a_kind_of_the_route_it_wraps_and_gets_the_log(self):
        services = _packages({})["services"]
        routes = {
            name: imported.groups()
            for name, script in _php_classes().items()
            if (imported := re.search(r"(?m)^use (.+)\\Abstract(\w+Route);$", script))
        }
        self.assertTrue(routes)
        for name, (namespace, route) in routes.items():
            script = _php_classes()[name]
            wanted = {
                f"Abstract{route}": "@.inner",
                SIGNIN_LOG.rsplit("\\", 1)[1]: f"@{SIGNIN_LOG}",
                "EntityRepository": "@document.repository",
            }
            with self.subTest(name=name):
                self.assertEqual(f"{namespace}\\{route}", services[name]["decorates"])
                self.assertEqual(
                    [
                        wanted[kind]
                        for kind in _parameters(script, "__construct").values()
                    ],
                    services[name]["arguments"],
                )

    def test_every_registered_class_is_mounted_from_the_file_that_declares_it(self):
        volumes = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))
        copied = _copied_php()
        readers = {
            mount["service"] for mount in volumes["adminopenauth_yaml"]["mounts"]
        }
        for service in _app_services():
            name = service.rsplit("\\", 1)[1]
            target = f"/var/www/html/src/InfinitoRbac/{name}.php"
            with self.subTest(service=service):
                volume = next(
                    volume
                    for volume in volumes.values()
                    if target in {mount["target"] for mount in volume.get("mounts", [])}
                )
                self.assertEqual(
                    readers, {mount["service"] for mount in volume["mounts"]}
                )
                source = _templated(
                    _trust_as_template(volume["source"]),
                    {},
                    {"container": lambda _role, path: f"/host/{path}"},
                )
                self.assertRegex(
                    read_text(str(ROLE / "files" / copied[source])),
                    rf"(?m)^final class {name}\b",
                )


class TestAppResourceExclusion(unittest.TestCase):
    def test_every_app_service_of_the_package_config_is_excluded_from_the_app_resource(
        self,
    ):
        classes = _php_classes()
        self.assertEqual(set(classes), set(_app_services()))
        for service, script in classes.items():
            with self.subTest(service=service):
                self.assertTrue(_excluded(script, service.rsplit("\\", 1)[1]))

    def test_negative_control_a_class_without_the_attribute_is_not_excluded(self):
        gate = read_text(str(ROLE / "files/php/oidc/role_gate.php"))
        self.assertTrue(_excluded(gate, "AdminOpenAuthRoleGate"))
        self.assertFalse(
            _excluded(gate.replace("#[Exclude]\n", ""), "AdminOpenAuthRoleGate")
        )
        self.assertFalse(
            _excluded(
                gate.replace(
                    "use Symfony\\Component\\DependencyInjection\\Attribute\\Exclude;\n",
                    "",
                ),
                "AdminOpenAuthRoleGate",
            )
        )


class TestClient(unittest.TestCase):
    def test_the_client_sink_equals_the_old_payload(self):
        self.assertEqual(OLD_CLIENT, _sink("SHOPWARE_OIDC_CLIENT_SETTINGS"))

    def test_the_internal_origin_keeps_the_container_hop(self):
        self.assertEqual(ORIGIN, _shopware()["oidc_client"]["internal_origin"])

    def test_the_login_flag_follows_the_sso_login_method(self):
        self.assertIs(
            False, _sink("SHOPWARE_OIDC_CLIENT_SETTINGS", sso_login=False)["login"]
        )

    def test_the_client_secret_stays_out_of_the_form_and_the_sink(self):
        self.assertNotIn("clientSecret", _forms()["client"]["fields"])
        self.assertNotIn(
            OIDC["CLIENT"]["SECRET"], json.dumps(_sink("SHOPWARE_OIDC_CLIENT_SETTINGS"))
        )


class TestClientConverge(unittest.TestCase):
    def test_the_drift_report_names_the_form(self):
        task = _task("Report the managed")
        self.assertEqual(DRIFT, task["include_tasks"])
        node = task["vars"]["forms_drift_current"]["client"]
        report = json.dumps({"settings": {"login": False}})
        stored = {"shopware_oidc_client_stored": {"stdout_lines": ["Notice", report]}}
        self.assertEqual(
            {"login": False}, _templated(_trust_as_template(node), stored, {})
        )


if __name__ == "__main__":
    unittest.main()
