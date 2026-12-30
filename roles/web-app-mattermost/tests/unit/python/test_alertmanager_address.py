# covers: roles/web-app-mattermost/** plugins/lookup/scrape_target.py
"""The address of the Alertmanager the plugin task names is one a service calls."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup.scrape_target import LookupModule
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "web-app-mattermost"
ADDON = "mattermost-plugin-alertmanager.yml"
APPLICATIONS = {
    "web-app-prometheus": {
        "services": {
            "alertmanager": {
                "name": "prometheus-alertmanager",
                "ports": {"internal": {"http": 9093}},
            }
        }
    }
}


def _message(mode: str) -> str:
    """
    Args:
        mode: the deployment mode.

    Returns:
        What the plugin task tells the operator.
    """

    def lookup(name: str, *terms: str) -> str:
        if name != "scrape_target":
            raise KeyError(name)
        module = LookupModule()
        module._loader = module._templar = None
        with patch("plugins.lookup.scrape_target.lookup_loader") as loader:
            loader.get.return_value = MagicMock(run=lambda *_a, **_k: [APPLICATIONS])
            return module.run(list(terms), variables={"DEPLOYMENT_MODE": mode})[0]

    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.globals["lookup"] = lookup
    config = {
        key: env.from_string(str(value)).render()
        for key, value in load_yaml(str(ROLE / "meta/addons" / ADDON))["config"].items()
    }
    (task,) = load_yaml_any(str(ROLE / "tasks/addons" / ADDON))
    return env.from_string(task["ansible.builtin.debug"]["msg"]).render(
        application_id=ROLE.name, mattermost_addon={"value": {"config": config}}
    )


class TestAlertmanagerAddress(unittest.TestCase):
    def test_every_mode_names_an_address_on_the_network(self) -> None:
        for mode, address in (
            ("compose", "http://prometheus-alertmanager:9093"),
            ("swarm", "http://tasks.prometheus_alertmanager:9093"),
            ("kubernetes", "http://alertmanager.web-app-prometheus.svc:9093"),
        ):
            with self.subTest(mode):
                self.assertIn(f" {address} ", _message(mode))


if __name__ == "__main__":
    unittest.main()
