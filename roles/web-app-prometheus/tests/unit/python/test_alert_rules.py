from __future__ import annotations

import operator
import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.lookup.alert_rule_roles import ALERT_RULES_TEMPLATE
from utils.cache import ROLES_DIR
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

TEMPLATE = "roles/web-app-prometheus/templates/configuration/alert_rules.yml.j2"
SELECTOR = re.compile(
    r"(?P<name>[A-Za-z_:][\w:]*)(?:\{(?P<matchers>[^}]*)\}|(?=\s*(?:\[|[=!]=|[<>])))"
)
MATCHER = re.compile(r'(?P<label>\w+)\s*(?P<op>=~|!~|!=|=)\s*"(?P<value>[^"]*)"')
OPERATORS = {
    "=": operator.eq,
    "!=": operator.ne,
    "=~": lambda held, pattern: bool(re.fullmatch(pattern, held)),
    "!~": lambda held, pattern: not re.fullmatch(pattern, held),
}
WORKSPACE = "ws-0a1b2c3d-0000-4000-8000-00000000000a"
TRAFFIC = {"host": "docs.example.org", "app": "web-app-docs", "status": "500"}


def alert_expressions():
    """Returns:
    The expression of every alert rule the platform can deploy, by alert name.
    """

    def lookup(name, *_terms):
        return {
            "active_alertmanager_channels": ["web-app-mattermost"],
            "alert_rule_roles": sorted(
                path.parents[len(ALERT_RULES_TEMPLATE) - 1].name
                for path in ROLES_DIR.glob("/".join(("*", *ALERT_RULES_TEMPLATE)))
            ),
        }[name]

    environment = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    groups = load_yaml_str(environment.get_template(TEMPLATE).render(lookup=lookup))
    return {
        rule["alert"]: rule["expr"]
        for group in groups["groups"]
        for rule in group["rules"]
    }


def selected(expression, labels):
    """Args:
    expression: the expression of an alert rule.
    labels: the labels of a series, its name left out.

    Returns:
        The selectors of ``expression`` that select a series of their name
        with ``labels``.
    """
    return [
        found["name"]
        for found in SELECTOR.finditer(expression)
        if all(
            OPERATORS[op](labels.get(label, ""), value)
            for label, op, value in MATCHER.findall(found["matchers"] or "")
        )
    ]


class TestTheSeriesOfCustomerInstances(unittest.TestCase):
    def test_no_alert_on_the_platforms_apps_reads_them(self) -> None:
        customer = {
            **TRAFFIC,
            "job": f"instance-{WORKSPACE}-target",
            "instance": "target",
            "workspace": WORKSPACE,
        }
        for alert, expression in alert_expressions().items():
            with self.subTest(alert=alert):
                self.assertTrue(SELECTOR.search(expression), expression)
                self.assertEqual(selected(expression, customer), [])

    def test_negative_control_the_platforms_own_series_are_read(self) -> None:
        own = {**TRAFFIC, "job": "nginx-metricz"}
        expressions = alert_expressions()
        for alert, count in (
            ("AppHighLatency", 1),
            ("AppHighErrorRate", 2),
            ("PrometheusTargetMissing", 1),
        ):
            with self.subTest(alert=alert):
                self.assertEqual(len(selected(expressions[alert], own)), count)


if __name__ == "__main__":
    unittest.main()
