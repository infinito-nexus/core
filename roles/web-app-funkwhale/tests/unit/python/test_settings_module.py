# covers: roles/web-app-funkwhale/templates/settings.py.j2 roles/web-app-funkwhale/meta/services.yml
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path
from unittest import TestCase, main, mock

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-funkwhale"
TEMPLATE = ROLE / "templates/settings.py.j2"
LOCAL = ("auth_backends.ModelBackend", "auth_backends.AllAuthBackend")
DIRECTORY = "django_auth_ldap.backend.LDAPBackend"
GUNICORN_WORKER_SECONDS = 30


def rendered_settings(
    ldap_enabled: bool, upstream: tuple[str, ...]
) -> types.ModuleType:
    """
    Args:
        ldap_enabled: whether the role signs in against the directory.
        upstream: the backends Funkwhale's own settings hold.

    Returns:
        The settings module Django loads. The LDAP library is absent without a
        directory, as Funkwhale imports it only with one.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters.update(to_json=json.dumps, bool=bool)
    services = load_yaml_any(ROLE / ROLE_FILE_META_SERVICES)
    source = environment.from_string(read_text(str(TEMPLATE))).render(
        FUNKWHALE_LDAP_ENABLED=ldap_enabled,
        FUNKWHALE_LDAP_FLAGS_BY_GROUP={},
        FUNKWHALE_LDAP_TIMEOUT_SECONDS=services["api"]["timeouts"]["ldap_seconds"],
    )
    production = types.ModuleType("config.settings.production")
    production.AUTHENTICATION_BACKENDS = upstream
    library = types.ModuleType("ldap")
    library.OPT_NETWORK_TIMEOUT, library.OPT_TIMEOUT = 0x5005, 0x5002
    modules = {
        "config": types.ModuleType("config"),
        "config.settings": types.ModuleType("config.settings"),
        "config.settings.production": production,
        "ldap": library if ldap_enabled else None,
    }
    with (
        tempfile.TemporaryDirectory() as folder,
        mock.patch.dict(sys.modules, modules),
    ):
        path = Path(folder) / "settings.py"
        path.write_text(source, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("infinito_settings", path)
        settings = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(settings)
    return settings


def backends(ldap_enabled: bool, upstream: tuple[str, ...]) -> list[str]:
    """
    Args:
        ldap_enabled: whether the role signs in against the directory.
        upstream: the backends Funkwhale's own settings hold.

    Returns:
        The backends Django asks, in their order.
    """
    return list(rendered_settings(ldap_enabled, upstream).AUTHENTICATION_BACKENDS)


class TestSettingsModule(TestCase):
    def test_the_directory_is_asked_before_the_slow_local_password_checks(self) -> None:
        self.assertEqual(backends(True, (*LOCAL, DIRECTORY)), [DIRECTORY, *LOCAL])

    def test_without_a_directory_the_order_stays_as_it_is(self) -> None:
        self.assertEqual(backends(False, LOCAL), list(LOCAL))

    def test_a_silent_directory_leaves_the_worker_time_for_the_local_accounts(
        self,
    ) -> None:
        options = rendered_settings(True, (DIRECTORY,)).AUTH_LDAP_CONNECTION_OPTIONS
        for phase, option in (("connect", 0x5005), ("answer", 0x5002)):
            with self.subTest(phase=phase):
                self.assertGreater(options[option], 0)
                self.assertLess(options[option], GUNICORN_WORKER_SECONDS)


if __name__ == "__main__":
    main()
