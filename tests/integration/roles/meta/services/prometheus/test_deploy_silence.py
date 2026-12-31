# covers: roles/sys-svc-wazuh-agent/files/python/watch.py roles/web-app-prometheus/filter_plugins/alertmanager_config.py roles/web-app-prometheus/templates/configuration/alert_rules.yml.j2 roles/web-app-prometheus/meta/services.yml roles/web-app-wazuh/meta/services.yml roles/web-app-wazuh/files/wazuh/monitors.yml utils/roles/applications/wazuh/messages.py
from __future__ import annotations

import json
import re
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.applications.wazuh.messages import alert
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import entries_of
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.wazuh.manager import load_program

from . import PROJECT_ROOT

ROLES = PROJECT_ROOT / "roles"
ALERTMANAGER = "web-app-prometheus"
AGE = re.compile(r"time\(\) - (\w+) < (\d+)")
MATCHER = re.compile(r'(\w+) = "(.*)"')
UNITS = {"s": 1, "m": 60, "h": 3600}
SHORT = 60


def services(role: str) -> dict[str, Any]:
    return load_yaml_any(str(ROLES / role / ROLE_FILE_META_SERVICES))


def alert_rules() -> list[dict[str, Any]]:
    """
    Returns:
        The rules Prometheus gets on a host without another scraped role.
    """
    path = ROLES / ALERTMANAGER / "templates/configuration/alert_rules.yml.j2"
    template = Environment(
        autoescape=select_autoescape(default_for_string=False)
    ).from_string(read_text(str(path)))
    made = template.render(
        lookup=lambda _name: [],
        ALERTMANAGER_MESSAGES=services(ALERTMANAGER)["alertmanager"]["messages"],
    )
    groups = load_yaml_str(made)["groups"]
    return [rule for group in groups for rule in group["rules"] or ()]


def written_metric() -> str:
    """
    Returns:
        The name of the metric the agent writes while a deploy runs.
    """
    watch = load_program(ROLES / "sys-svc-wazuh-agent/files/python/watch.py")
    with tempfile.TemporaryDirectory() as folder:
        metric = Path(folder) / "deploy.prom"
        kept = {"state": f"{folder}/state.json", "metric": str(metric)}
        given = {"shells": [], "pause": SHORT, **kept}
        watcher = watch.Watch(given, Path(folder))
        with unittest.mock.patch.object(watch, "deploying", lambda _processes: True):
            watcher.mark_deploy()
        with metric.open(encoding="utf-8") as held:
            return held.read().splitlines()[-1].split()[0]


def meets(matchers: list[str], labels: dict[str, str]) -> bool:
    read = (MATCHER.fullmatch(one).groups() for one in matchers)
    return all(labels.get(name) == value for name, value in read)


class TestADeployKeepsBackWhatItCauses(unittest.TestCase):
    def setUp(self) -> None:
        name = written_metric()
        (self.running,) = [
            rule
            for rule in alert_rules()
            for found in [AGE.fullmatch(rule["expr"])]
            if found and found[1] == name
        ]
        self.seconds = int(AGE.fullmatch(self.running["expr"])[2])
        self.expected = set(services(WATCHER)["manager"]["messages"]["expected"])
        self.entries = [one for one in entries_of(ROLES) if one.name in self.expected]

    def test_the_sign_of_the_agent_silences_what_the_deploy_causes_alone(self) -> None:
        build = load_program(
            ROLES / ALERTMANAGER / "filter_plugins/alertmanager_config.py"
        )
        declared = services(ALERTMANAGER)["alertmanager"]
        config = build.alertmanager_config(
            {
                "email": {"enabled": False},
                "administrator": {},
                "channels": [],
                "telegram": {},
                "telegram_token": "",
                "mattermost": "",
                "messages": declared["messages"],
                "alerts": declared["alerts"],
            }
        )
        sign = {"alertname": self.running["alert"], **self.running["labels"]}
        self.assertEqual(self.expected, {one.name for one in self.entries})
        for entry in self.entries:
            for expected in (True, False):
                with self.subTest(finding=entry.name, expected=expected):
                    made = alert(entry, {}, "", expected=expected)
                    labels = json.loads(made)["labels"]
                    silent = any(
                        meets(rule["source_matchers"], sign)
                        and meets(rule["target_matchers"], labels)
                        for rule in config["inhibit_rules"]
                    )
                    self.assertEqual(expected, silent)

    def test_it_lasts_until_the_last_of_these_alerts_is_over(self) -> None:
        resolved = services(ALERTMANAGER)["alertmanager"]["alerts"]["resolved"]
        rounds = 2 * services(WATCHER)["manager"]["content"]["minutes"]
        for entry in self.entries:
            with self.subTest(finding=entry.name):
                counted = 60 * (entry.body["minutes"] + rounds)
                over = counted + int(resolved[:-1]) * UNITS[resolved[-1]]
                self.assertGreater(self.seconds, over)


if __name__ == "__main__":
    unittest.main()
