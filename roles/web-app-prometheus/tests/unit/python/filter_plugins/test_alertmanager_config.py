# covers: roles/web-app-prometheus/filter_plugins/alertmanager_config.py roles/web-app-prometheus/meta/services.yml utils/roles/applications/wazuh/messages.py roles/web-app-wazuh/locale/**
from __future__ import annotations

import importlib.util
import re
import unittest
from typing import Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.messages import Texts
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "web-app-prometheus"
SPEC = importlib.util.spec_from_file_location(
    "alertmanager_config", ROLE / "filter_plugins/alertmanager_config.py"
)
FILTER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FILTER)
DECLARED = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["alertmanager"]
MESSAGES = DECLARED["messages"]
EMAIL = {
    "enabled": "true",
    "host": "mail.test",
    "port": 465,
    "from": "alerts@mail.test",
    "domain": "mail.test",
    "external": True,
    "tls": True,
    "auth": False,
}
ADDRESS, API = "203.0.113.7", "https://telegram.test"
SAID = re.compile(r"\{\{ \.(\w+)\.(\w+) \}\}")
MATCHER = re.compile(r'(\w+) = "(.*)"')


def settings(**changes: Any) -> dict[str, Any]:
    return {
        "email": EMAIL,
        "administrator": {"email": "administrator@mail.test"},
        "channels": [],
        "telegram": {"api_url": API, "chat_id": 0},
        "telegram_token": "",
        "mattermost": "",
        "messages": MESSAGES,
        "alerts": DECLARED["alerts"],
        **changes,
    }


def with_telegram(**changes: Any) -> dict[str, Any]:
    telegram = {"api_url": API, "chat_id": "-100123"}
    return settings(telegram=telegram, telegram_token="t", **changes)


def meets(matchers: list[str], labels: dict[str, str]) -> bool:
    read = (MATCHER.fullmatch(one).groups() for one in matchers)
    return all(labels.get(name) == value for name, value in read)


def receiver_of(config: dict[str, Any], **labels: str) -> dict[str, Any]:
    """
    Returns:
        The receiver the Alertmanager picks for an alert with these labels.
    """
    route = config["route"]
    name = next(
        (
            one.get("receiver", route["receiver"])
            for one in route["routes"]
            if meets(one["matchers"], labels)
        ),
        route["receiver"],
    )
    return next(one for one in config["receivers"] if one["name"] == name)


def silenced(config: dict[str, Any], running: dict[str, str], **labels: str) -> bool:
    return any(
        meets(rule["source_matchers"], running)
        and meets(rule["target_matchers"], labels)
        and all(running.get(one) == labels.get(one) for one in rule.get("equal", ()))
        for rule in config["inhibit_rules"]
    )


def rendered(template: str, annotations: dict[str, str]) -> str:
    labels = {"app": "web-app-chat"}
    known = {"CommonLabels": labels, "CommonAnnotations": annotations}
    return SAID.sub(lambda found: known[found[1]][found[2]], template)


class TestTheReceiversOfAFinding(unittest.TestCase):
    def config(self, given: dict[str, Any]) -> dict[str, Any]:
        return FILTER.alertmanager_config(given)

    def notes(self, *languages: str) -> dict[str, str]:
        about = {
            f"{name}_{language}": f"{name} {language}"
            for language in languages
            for name in ("severity", "what", "next")
        }
        return {
            "host": "server-1 server-2",
            "since": "2026-12-29 08:26 UTC",
            "count": "50",
            "source": ADDRESS,
            "link": "https://wazuh.test/x",
            **about,
        }

    def test_mail_and_telegram_are_told_and_only_the_mail_names_the_source(
        self,
    ) -> None:
        found = receiver_of(self.config(with_telegram()), alertname="WazuhFinding")
        (mail,), (telegram,) = found["email_configs"], found["telegram_configs"]
        notes = self.notes("en")
        letter = rendered(mail["text"], notes)
        message = rendered(telegram["message"], notes)
        for text in (letter, message):
            for part in ("web-app-chat", "server-1", "what en", "next en", "https://"):
                self.assertIn(part, text)
        self.assertIn(ADDRESS, letter)
        self.assertNotIn(ADDRESS, message)
        self.assertIn("50×", rendered(mail["headers"]["Subject"], notes))
        self.assertEqual((API, -100123), (telegram["api_url"], telegram["chat_id"]))

    def test_a_mailbox_outside_the_instance_never_reads_the_source(self) -> None:
        person = {"email": "administrator@mail.test"}
        outside = {**person, "secondary_email": "private@elsewhere.test"}
        elsewhere = {**EMAIL, "external": False}
        for given in (
            settings(administrator=outside),
            settings(email=elsewhere),
        ):
            found = receiver_of(self.config(given), alertname="WazuhFinding")
            (mail,) = found["email_configs"]
            text = rendered(mail["text"], self.notes("en"))
            self.assertNotIn(ADDRESS, text)
            self.assertIn("server-1", text)

    def test_each_receiver_reads_its_own_language(self) -> None:
        languages = {"mail": "de", "telegram": "en"}
        given = with_telegram(messages={**MESSAGES, "languages": languages})
        found = receiver_of(self.config(given), alertname="WazuhFinding")
        notes = self.notes("en", "de")
        (mail,), (telegram,) = found["email_configs"], found["telegram_configs"]
        subject = rendered(mail["headers"]["Subject"], notes)
        for part in ("severity de", "what de"):
            self.assertIn(part, subject)
        self.assertIn("next de", rendered(mail["text"], notes))
        self.assertIn("next en", rendered(telegram["message"], notes))
        german = Texts(ROLES).words("de")
        self.assertIn(german["next"], mail["text"])
        self.assertNotIn(german["next"], telegram["message"])

    def test_only_equal_findings_wait_for_each_other(self) -> None:
        (route,) = (
            one
            for one in self.config(settings())["route"]["routes"]
            if meets(one["matchers"], {"alertname": "WazuhFinding"})
        )
        names = ("app", "finding", "rule", "host")
        first = {"alertname": "WazuhFinding", **dict.fromkeys(names, "one")}

        def group(**changed: str) -> list[str | None]:
            return [{**first, **changed}.get(name) for name in route["group_by"]]

        self.assertEqual(group(), group(severity="critical"))
        for name in names:
            with self.subTest(name=name):
                self.assertNotEqual(group(), group(**{name: "another"}))
        self.assertEqual(MESSAGES["wait"], route["group_wait"])

    def test_without_a_way_nobody_is_told_and_the_deploy_stays_green(self) -> None:
        config = self.config(settings(email={"enabled": "false"}))
        for receiver in config["receivers"]:
            self.assertEqual({"name"}, set(receiver))

    def test_a_server_that_asks_for_a_password_gets_it(self) -> None:
        signs_in = {**EMAIL, "auth": True, "username": "a", "password": "b"}
        for email, given in ((EMAIL, False), (signs_in, True)):
            made = self.config(settings(email=email))["global"]
            self.assertEqual(given, "smtp_auth_password" in made)


RUNNING = {"alertname": "DeployRunning"}


class TestADeploy(unittest.TestCase):
    def setUp(self) -> None:
        self.config = FILTER.alertmanager_config(with_telegram())

    def test_what_it_causes_is_kept_back_and_an_attack_is_not(self) -> None:
        finding = {"alertname": "WazuhFinding", "severity": "high"}
        self.assertTrue(silenced(self.config, RUNNING, **finding, deploy="expected"))
        self.assertFalse(silenced(self.config, RUNNING, **finding))

    def test_it_sends_no_message_itself(self) -> None:
        self.assertEqual({"name"}, set(receiver_of(self.config, **RUNNING)))


if __name__ == "__main__":
    unittest.main()
