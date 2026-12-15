from __future__ import annotations

import json
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.converge import values
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-listmonk"
FORMS = ROLE / ROLE_FILE_META_FORMS
SERVICES = ROLE / ROLE_FILE_META_SERVICES
VARS = ROLE / ROLE_FILE_VARS_MAIN
TASKS = ROLE / "tasks" / "02_manager_ops.yml"
APPLY = ROLE / "templates" / "sql" / "apply_settings.sql.j2"
DRIFT = "tasks/utils/forms/drift.yml"
OIDC_SINK = "LISTMONK_OIDC_SETTINGS"
CAPTCHA_SINK = "LISTMONK_CAPTCHA_SETTINGS"
PREFIXED = "LISTMONK_PREFIXED_FORMS"
PREFIXES = {
    "general": "app.",
    "upload": "upload.",
    "s3": "upload.s3.",
    "bounce": "bounce.",
}
CAPTCHA_SECRETS = ("key", "secret")
CAPTCHA_CREDENTIAL = (
    "lookup('config', application_id, 'secrets.credentials.hcaptcha.{credential}')"
)
LEGACY_CAPTCHA_KEYS = (
    "security.enable_captcha",
    "security.captcha_key",
    "security.captcha_secret",
)
APPLIED = re.compile(r"\$infinito_settings\$(.*)\$infinito_settings\$", re.DOTALL)


def _vars() -> dict:
    return load_yaml_any(str(VARS))


def _forms() -> dict:
    return load_yaml_any(str(FORMS))


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(TASKS), trusted_as_template=True)


def _render(template: str, variables: dict):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _reads(task: dict) -> bool:
    return "managed_settings.sql" in str(task.get("ansible.builtin.shell", {}))


def _reports(task: dict) -> bool:
    return DRIFT in str(task.get("ansible.builtin.include_tasks", ""))


def _prefixed(sinks: dict) -> dict:
    return {
        form: {"prefix": PREFIXES[form], "fields": fields}
        for form, fields in sinks.items()
    }


def _application(s3: bool) -> dict:
    services = load_yaml_any(str(SERVICES))
    listmonk = services["listmonk"]
    return {
        "forms": _forms(),
        "services": {
            "sso": {"enabled": False},
            "listmonk": {
                "settings": {
                    **listmonk["settings"],
                    "root_url": "https://lists.example",
                    "from_email": "news@example.org",
                    "lang": "de",
                    "site_name": "Lists",
                    "logo_url": "https://cdn.example/logo.svg",
                    "favicon_url": "https://cdn.example/favicon.ico",
                },
                "upload": {
                    "provider": listmonk["upload"]["provider"],
                    "s3": {
                        "enabled": s3,
                        "aws_default_region": "eu-1",
                        "bucket": "listmonk",
                        "bucket_type": listmonk["upload"]["s3"]["bucket_type"],
                        "url": "https://s3.example",
                        "public_url": "https://files.example/listmonk",
                    },
                },
                "bounce": listmonk["bounce"],
            },
        },
    }


class TestTheSinksCarryTheSources(unittest.TestCase):
    def test_the_captcha_form_applies_only_with_hcaptcha(self) -> None:
        for enabled in (True, False):
            application = {
                "forms": _forms(),
                "services": {"hcaptcha": {"enabled": enabled}},
            }
            with self.subTest(enabled=enabled):
                self.assertEqual(
                    {"enabled": True} if enabled else {},
                    values("captcha", _forms(), application, {}),
                )

    def test_the_object_store_switches_the_media_forms(self) -> None:
        for s3 in (True, False):
            application = _application(s3)
            with self.subTest(s3=s3):
                self.assertEqual(
                    {"provider": "s3"} if s3 else {},
                    values("upload", _forms(), application, {}),
                )
                self.assertEqual(
                    {
                        "aws_default_region": "eu-1",
                        "bucket": "listmonk",
                        "bucket_type": "public",
                        "url": "https://s3.example",
                        "public_url": "https://files.example/listmonk",
                    }
                    if s3
                    else {},
                    values("s3", _forms(), application, {}),
                )

    def test_bounce_processing_stays_on_and_the_branding_is_general(self) -> None:
        application = _application(False)
        self.assertEqual({"enabled": True}, values("bounce", _forms(), application, {}))
        general = values("general", _forms(), application, {})
        self.assertEqual("Lists", general["site_name"])
        self.assertEqual("https://cdn.example/logo.svg", general["logo_url"])
        self.assertEqual("https://cdn.example/favicon.ico", general["favicon_url"])


class TestTheWriteReadsTheSinks(unittest.TestCase):
    def test_the_apply_writes_each_field_under_its_setting(self) -> None:
        rendered = _render(
            read_text(str(APPLY)),
            {
                "LISTMONK_SETTINGS": [{"key": "smtp", "value": "[]"}],
                PREFIXED: _prefixed(
                    {
                        "general": {"root_url": "https://lists.example"},
                        "upload": {"provider": "s3"},
                        "s3": {"bucket": "listmonk"},
                        "bounce": {"enabled": True},
                    }
                ),
            },
        )
        self.assertEqual(
            {
                "smtp": [],
                "app.root_url": "https://lists.example",
                "upload.provider": "s3",
                "upload.s3.bucket": "listmonk",
                "bounce.enabled": True,
            },
            json.loads(APPLIED.search(rendered).group(1)),
        )

    def test_the_oidc_setting_is_the_sink_plus_the_client_secret(self) -> None:
        entry = next(
            setting
            for setting in _vars()["LISTMONK_SETTINGS"]
            if setting["key"] == "security.oidc"
        )
        sink = {
            "enabled": True,
            "provider_url": "https://sso.example/realms/main",
            "client_id": "listmonk",
            "auto_create_users": False,
        }
        rendered = _render(
            entry["value"],
            {OIDC_SINK: sink, "OIDC": {"CLIENT": {"SECRET": "probe-secret"}}},
        )
        self.assertEqual(
            {**sink, "client_secret": "probe-secret"}, json.loads(rendered)
        )

    def test_the_captcha_is_written_as_the_one_v6_object(self) -> None:
        settings = {setting["key"]: setting for setting in _vars()["LISTMONK_SETTINGS"]}
        for legacy in LEGACY_CAPTCHA_KEYS:
            with self.subTest(legacy=legacy):
                self.assertNotIn(legacy, settings)
        entry = settings["security.captcha"]
        value = entry["value"]
        for credential in CAPTCHA_SECRETS:
            lookup = CAPTCHA_CREDENTIAL.format(credential=credential)
            self.assertEqual(1, value.count(lookup))
            value = value.replace(lookup, f"probe_{credential}")
        variables = {
            CAPTCHA_SINK: {"enabled": True},
            "probe_key": "probe-key",
            "probe_secret": "probe-secret",
        }
        self.assertEqual(
            {
                "altcha": {"enabled": False, "complexity": 300000},
                "hcaptcha": {
                    "enabled": True,
                    "key": "probe-key",
                    "secret": "probe-secret",
                },
            },
            json.loads(_render(value, variables)),
        )
        for sink, written in (({"enabled": True}, True), ({}, False)):
            with self.subTest(sink=sink):
                self.assertIs(
                    written,
                    _render(entry["condition"], {CAPTCHA_SINK: sink}),
                )


class TestTheDeployReportsBeforeItWrites(unittest.TestCase):
    def test_the_read_asks_for_every_prefixed_form(self) -> None:
        read = next(task for task in _tasks() if _reads(task))
        forms = _prefixed({"general": {"lang": "de"}, "s3": {}})
        command = _render(
            read["ansible.builtin.shell"]["cmd"],
            {"LISTMONK_EXEC_DATABASE": "psql", PREFIXED: forms},
        )
        self.assertIn(f"-v forms='{json.dumps(forms)}'", command)

    def test_the_report_reads_what_the_store_returned(self) -> None:
        report = next(task for task in _tasks() if _reports(task))
        stored = {"general": {"lang": "en"}, "s3": {}, "security": {"enabled": True}}
        self.assertEqual(
            stored,
            _render(
                report["vars"]["forms_drift_current"],
                {"listmonk_settings_stored": {"stdout": json.dumps(stored)}},
            ),
        )


if __name__ == "__main__":
    unittest.main()
