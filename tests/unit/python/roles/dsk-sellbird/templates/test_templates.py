from __future__ import annotations

import re
import shlex
import unittest

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/dsk-sellbird"
ROLE_VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
HOME = "/home/ada/.local/share/sellbird"
CONTEXT = {
    "HOST_TIMEZONE": "Europe/Berlin",
    "sellbird_home": HOME,
    "sellbird_bin": f"{HOME}/venv/bin/sellbird",
    "sellbird_python": f"{HOME}/venv/bin/python",
    "sellbird_env_path": f"{HOME}/.env",
    "sellbird_config_path": f"{HOME}/sellbird.yaml",
    "sellbird_local_config_path": f"{HOME}/sellbird.local.yaml",
    "sellbird_local_config_script": f"{HOME}/lib/local_config.py",
    "sellbird_claude_gateway_env": ROLE_VARS["sellbird_claude_gateway_env"],
    "sellbird_dashboard_host": ROLE_VARS["sellbird_dashboard_host"],
    "sellbird_dashboard_port": ROLE_VARS["sellbird_dashboard_port"],
    "sellbird_optout_interval": ROLE_VARS["sellbird_optout_interval"],
    "sellbird_optout_url": "https://n8n.example.test/webhook/sellbird/optout/espocrm",
    "sellbird_events_url": "",
    "sellbird_sending_enabled": False,
    "sellbird_gateway": False,
    "sellbird_smtp_host": "mail.example.test",
    "sellbird_smtp_port": 587,
    "sellbird_imap_port": 993,
    "sellbird_smtp_username": "ada-outreach@example.test",
    "sellbird_smtp_password": "smtp-secret",
    "sellbird_webhook_secret": "w" * 64,
    "sellbird_bridge_bearer": "b" * 64,
}
CRM_KEY_NAMES = (
    "espocrm",
    "suitecrm",
    "x-api-key",
    "api_key",
    "client_secret",
    "clientsecret",
)
FORBIDDEN_SKILL_WORDS = ("approve", "send", "resume", "autopilot")


def render(name: str, **overrides) -> str:
    """
    Args:
        name: template path below the role's templates directory.
        overrides: variables that replace the defaults of CONTEXT.

    Returns:
        The rendered template.
    """
    environment = Environment(
        loader=FileSystemLoader([str(ROLE / "templates"), str(PROJECT_ROOT)]),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        keep_trailing_newline=True,
    )
    environment.filters["bool"] = bool
    environment.filters["quote"] = lambda value: shlex.quote(str(value))
    return environment.get_template(name).render(**{**CONTEXT, **overrides})


class TestEnv(unittest.TestCase):
    def test_the_env_carries_no_crm_credential_name(self) -> None:
        rendered = render("env.j2").lower()
        for name in CRM_KEY_NAMES:
            with self.subTest(name=name):
                self.assertNotIn(name, rendered)

    def test_the_env_carries_the_webhook_secret_bearer_and_mailbox(self) -> None:
        keys = {line.split("=", 1)[0] for line in render("env.j2").splitlines() if line}
        self.assertLessEqual(
            {
                "SELLBIRD_WEBHOOK_SECRET",
                "SELLBIRD_BRIDGE_BEARER",
                "SMTP_HOST",
                "SMTP_PASSWORD",
            },
            keys,
        )


class TestSellbirdYaml(unittest.TestCase):
    def _config(self, **overrides) -> dict:
        return yaml.safe_load(
            render("sellbird.yaml.j2", **overrides)
        )  # nocheck: direct-yaml

    def test_a_fresh_deploy_renders_the_three_safe_defaults(self) -> None:
        config = self._config()
        self.assertIs(config["channels"]["email"]["enabled"], False)
        self.assertIs(config["channels"]["email"]["require_approval"], True)
        self.assertIs(config["compliance"]["precleared"]["enabled"], False)

    def test_only_the_sending_switch_enables_email(self) -> None:
        self.assertIs(
            self._config(sellbird_events_url="https://n8n.example.test/x")["channels"][
                "email"
            ]["enabled"],
            False,
        )
        self.assertIs(
            self._config(sellbird_sending_enabled=True)["channels"]["email"]["enabled"],
            True,
        )

    def test_the_role_never_sets_autopilot_or_the_opt_out_list(self) -> None:
        rendered = render(
            "sellbird.yaml.j2",
            sellbird_sending_enabled=True,
            sellbird_events_url="https://n8n.example.test/x",
        )
        self.assertNotIn("autopilot", rendered)
        self.assertNotIn("do_not_contact", rendered)

    def test_webhooks_point_at_the_bridge_and_name_only_the_secret_variable(
        self,
    ) -> None:
        url = "https://n8n.example.test/webhook/sellbird/events/espocrm"
        self.assertNotIn("webhooks", self._config())
        rendered = render("sellbird.yaml.j2", sellbird_events_url=url)
        self.assertNotIn(CONTEXT["sellbird_webhook_secret"], rendered)
        hooks = self._config(sellbird_events_url=url)["webhooks"]
        self.assertEqual(
            [(hook["url"], hook["secret_env"]) for hook in hooks],
            [(url, "SELLBIRD_WEBHOOK_SECRET")],
        )


class TestUnits(unittest.TestCase):
    def test_the_dashboard_binds_only_to_loopback_5555(self) -> None:
        unit = render("systemd/sellbird/dashboard.service.j2")
        self.assertEqual(
            set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", unit)), {"127.0.0.1"}
        )
        self.assertNotIn("--host", unit)
        self.assertRegex(unit, r"ExecStart=\S+ dashboard --port 5555\n")

    def test_the_gateway_environment_is_loaded_only_with_a_key(self) -> None:
        gateway = f"EnvironmentFile={CONTEXT['sellbird_claude_gateway_env']}"
        self.assertIn(
            gateway,
            render("systemd/sellbird/dashboard.service.j2", sellbird_gateway=True),
        )
        self.assertNotIn(
            gateway,
            render("systemd/sellbird/dashboard.service.j2", sellbird_gateway=False),
        )

    def test_the_timer_runs_every_15_minutes(self) -> None:
        self.assertIn("OnCalendar=*:0/15", render("systemd/sellbird/optout.timer.j2"))

    def test_the_optout_unit_reads_the_bearer_from_the_env_file_only(self) -> None:
        unit = render("systemd/sellbird/optout.service.j2")
        self.assertIn(f"EnvironmentFile={CONTEXT['sellbird_env_path']}", unit)
        self.assertNotIn(CONTEXT["sellbird_bridge_bearer"], unit)
        self.assertIn(" optout ", unit)


class TestPiSkill(unittest.TestCase):
    def test_the_skill_names_none_of_the_forbidden_words(self) -> None:
        skill = render("pi/SKILL.md.j2").lower()
        for word in FORBIDDEN_SKILL_WORDS:
            with self.subTest(word=word):
                self.assertNotIn(word, skill)

    def test_the_skill_has_pi_frontmatter(self) -> None:
        skill = render("pi/SKILL.md.j2")
        front = yaml.safe_load(skill.split("---")[1])  # nocheck: direct-yaml
        self.assertEqual(front["name"], "sellbird")
        self.assertTrue(front["description"])


if __name__ == "__main__":
    unittest.main()
