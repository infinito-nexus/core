from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.filter.dotenv import FilterModule as DotenvFilters
from plugins.filter.legal_native import FilterModule as LegalNativeFilters
from tests.utils.templating import as_lookup, bind_any
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_FORMS

ROLE = PROJECT_ROOT / "roles" / "web-app-mattermost"
FORMS = ROLE / ROLE_FILE_META_FORMS
ENV = ROLE / "templates" / "env.j2"


def _fields() -> dict:
    return load_yaml_any(str(FORMS))["settings"]["fields"]


def _sample() -> dict[str, str]:
    sample = dict.fromkeys(_fields(), "true")
    sample["mm_teamsettings_sitename"] = '"Infinito" Nexus # chat "'
    sample["mm_emailsettings_smtpusername"] = '"quoted"'
    sample["mm_servicesettings_siteurl"] = "https://chat.infinito.test"
    return sample


def _lookup(dual: bool):
    def lookup(name: str, *terms, **options):
        if name == "bind_any":
            return as_lookup(bind_any(dual)(*terms, **options))
        return SimpleNamespace(enabled=False) if name == "email" else False

    return lookup


def _environment(dual: bool = False) -> Environment:
    env = Environment(
        loader=DictLoader(
            {
                "env.j2": read_text(str(ENV)),
                "roles/sys-svc-container/templates/env.j2": "",
            }
        ),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(DotenvFilters().filters())
    env.filters.update(LegalNativeFilters().filters())
    env.filters["items2dict"] = CoreFilters().filters()["items2dict"]
    env.filters["bool"] = bool
    env.globals["lookup"] = _lookup(dual)
    env.filters["to_json"] = json.dumps
    return env


def _render(settings: dict, dual: bool = False) -> str:
    return (
        _environment(dual)
        .get_template("env.j2")
        .render(
            MATTERMOST_SETTINGS=settings,
            MATTERMOST_AUDIT_TARGETS={},
            MATTERMOST_SIGNIN_LOG_FIELD_LIMIT=128,
            container_port=8065,
            MATTERMOST_DATABASE_DSN="postgres://unused",
            MATTERMOST_OIDC_ENABLED=False,
            MATTERMOST_MCP_ENABLED=False,
            MATTERMOST_LOGIN_REGISTRATION=False,
            MATTERMOST_DB_MAX_OPEN=300,
            MATTERMOST_DB_MAX_IDLE=20,
            application_id="web-app-mattermost",
            DEPLOYMENT_MODE="compose",
            service_provider={"legal": {}},
        )
    )


def _held(content: str, fields) -> dict:
    template = _environment().from_string(
        "{{ content | dotenv_fields(fields) | tojson }}"
    )
    return json.loads(
        template.render(content=content, fields=list(fields), DEPLOYMENT_MODE="compose")
    )


class TestTheEnvFileCarriesTheSettingsForm(unittest.TestCase):
    def test_the_drift_read_takes_back_exactly_what_the_env_writes(self) -> None:
        settings = _sample()
        for dual in (True, False):
            with self.subTest(dual=dual):
                self.assertEqual(settings, _held(_render(settings, dual), settings))


class TestTheCallsPluginFollowsTheRoleNetwork(unittest.TestCase):
    def test_only_a_dual_stack_network_enables_ipv6_calls(self) -> None:
        for dual in (True, False):
            with self.subTest(dual=dual):
                lines = _render(_sample(), dual).splitlines()
                self.assertEqual(dual, "MM_CALLS_ENABLE_I_PV6=true" in lines)


if __name__ == "__main__":
    unittest.main()
