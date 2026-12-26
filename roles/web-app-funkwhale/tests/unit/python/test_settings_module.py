# covers: roles/web-app-funkwhale/templates/settings.py.j2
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

from . import PROJECT_ROOT

TEMPLATE = PROJECT_ROOT / "roles/web-app-funkwhale/templates/settings.py.j2"
LOCAL = ("auth_backends.ModelBackend", "auth_backends.AllAuthBackend")
DIRECTORY = "django_auth_ldap.backend.LDAPBackend"


def backends(ldap_enabled: bool, upstream: tuple[str, ...]) -> list[str]:
    """
    Args:
        ldap_enabled: whether the role signs in against the directory.
        upstream: the backends Funkwhale's own settings hold.

    Returns:
        The backends Django asks, in their order.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters.update(to_json=json.dumps, bool=bool)
    source = environment.from_string(read_text(str(TEMPLATE))).render(
        FUNKWHALE_LDAP_ENABLED=ldap_enabled, FUNKWHALE_LDAP_FLAGS_BY_GROUP={}
    )
    production = types.ModuleType("config.settings.production")
    production.AUTHENTICATION_BACKENDS = upstream
    modules = {
        "config": types.ModuleType("config"),
        "config.settings": types.ModuleType("config.settings"),
        "config.settings.production": production,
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
    return list(settings.AUTHENTICATION_BACKENDS)


class TestSettingsModule(TestCase):
    def test_the_directory_is_asked_before_the_slow_local_password_checks(self) -> None:
        self.assertEqual(backends(True, (*LOCAL, DIRECTORY)), [DIRECTORY, *LOCAL])

    def test_without_a_directory_the_order_stays_as_it_is(self) -> None:
        self.assertEqual(backends(False, LOCAL), list(LOCAL))


if __name__ == "__main__":
    main()
