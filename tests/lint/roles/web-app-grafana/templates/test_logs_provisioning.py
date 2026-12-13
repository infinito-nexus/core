import importlib
import json
import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-grafana.templates.test_logs_provisioning"
)
ROLE_DIR = _unit.ROLE_DIR
ROLE_VARS = _unit.ROLE_VARS
DASHBOARD = json.loads(read_text(str(ROLE_DIR / "files" / "dashboards" / "logs.json")))
COLLECTOR = read_text(
    str(
        PROJECT_ROOT
        / "roles"
        / "sys-svc-log-collector"
        / "templates"
        / "collector.alloy.j2"
    )
)


def _variable(name: str) -> dict:
    matches = [
        entry for entry in DASHBOARD["templating"]["list"] if entry["name"] == name
    ]
    if len(matches) != 1:
        raise AssertionError(
            f"logs.json declares {len(matches)} variables named {name}"
        )
    return matches[0]


class TestLogsDashboard(unittest.TestCase):
    def test_the_application_variable_lists_every_application_loki_knows(
        self,
    ) -> None:
        variable = _variable("application")
        self.assertEqual(
            ROLE_VARS["GRAFANA_LOKI_DATASOURCE_UID"], variable["datasource"]["uid"]
        )

    def test_one_log_panel_repeats_per_application(self) -> None:
        panels = [panel for panel in DASHBOARD["panels"] if panel["type"] == "logs"]
        panel = panels[0]
        self.assertEqual(
            ROLE_VARS["GRAFANA_LOKI_DATASOURCE_UID"], panel["datasource"]["uid"]
        )

    def test_the_collector_writes_the_label_the_dashboard_reads(self) -> None:
        read = set(re.findall(r"label_values\((\w+)\)", json.dumps(DASHBOARD)))
        written = set(re.findall(r'target_label\s*=\s*"(\w+)"', COLLECTOR))
        self.assertTrue(read)
        self.assertLessEqual(read, written)


if __name__ == "__main__":
    unittest.main()
