# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import re
import runpy
import unittest
from types import SimpleNamespace

from jinja2 import DictLoader, Environment, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.config import get
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT
from .files.infinito_rbac.infinito_rbac import APP_PACKAGE
from .files.infinito_rbac.infinito_rbac._app import signin_log
from .files.infinito_rbac.infinito_rbac._fake_frappe import FakeFrappe

ROLE = "roles/web-app-erpnext"
SHARED_ENV = "roles/sys-svc-container/templates/env.j2"
APP_ENV = f"{ROLE}/templates/env.j2"
CAP = "ERPNEXT_SIGNIN_LOG_FIELD_MAX_BYTES"
DOCKER_ENTRY_BYTES = 16384


def _cap(services: dict) -> int:
    """Args:
        services: the content of ``meta/services.yml``.

    Returns:
        The value the role's variable of the cap resolves to.
    """
    variables = load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_VARS_MAIN))

    def lookup(plugin: str, application_id: str, path: str) -> int:
        assert plugin == "config"
        applications = {variables["application_id"]: {"services": services}}
        return get(applications, application_id, path)

    return (
        NativeEnvironment()
        .from_string(variables[CAP])
        .render(lookup=lookup, application_id=variables["application_id"])
    )


def _env(services: dict) -> dict[str, str]:
    environment = Environment(
        loader=DictLoader(
            {SHARED_ENV: "", APP_ENV: read_text(str(PROJECT_ROOT / APP_ENV))}
        ),
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = environment.get_template(APP_ENV).render(**{CAP: _cap(services)})
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


def _line(env: dict[str, str], account: str) -> str:
    frappe = FakeFrappe()
    frappe.form_dict = {"usr": account}
    hook = runpy.run_path(str(APP_PACKAGE / "hooks.py"))["after_request"]
    module, _, function = hook.rpartition(".")
    with signin_log(env) as written:
        getattr(frappe.modules()[module], function)(
            response=SimpleNamespace(status_code=401),
            request=SimpleNamespace(path="/api/method/login"),
        )
        return written()


class TestTheCapReachesTheLine(unittest.TestCase):
    def test_the_inventory_value_caps_the_account_of_a_line(self) -> None:
        for cap in (24, 48):
            with self.subTest(cap=cap):
                env = _env({"erpnext": {"signin_log": {"field_max_bytes": cap}}})
                line = _line(env, "e" * 9000)
                account = re.search(r'account="([^"]*)"', line)
                self.assertEqual("e" * cap, account.group(1))

    def test_the_shipped_cap_keeps_a_line_in_one_log_entry(self) -> None:
        env = _env(load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_META_SERVICES)))
        for name in ("\n" * 20000, "\U0001f600" * 20000, '"' * 20000):
            with self.subTest(name=name[:1]):
                line = _line(env, name)
                self.assertEqual(1, line.count("\n"))
                self.assertLess(len(line.encode()) * 4, DOCKER_ENTRY_BYTES)


if __name__ == "__main__":
    unittest.main()
