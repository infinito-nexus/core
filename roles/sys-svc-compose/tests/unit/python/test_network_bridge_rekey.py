from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

BRIDGE = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/network/create/bridge.yml"
FACT = "sys_svc_compose_bridge_stale_key"
PROVIDER = "web-app-stalwart"


def _stale(application_id: str, label: str) -> bool:
    """Args:
        application_id: the role whose deploy runs the tasks.
        label: the compose key the provider's existing network carries.

    Returns:
        Whether that deploy creates the network anew.
    """
    expression = next(
        task["ansible.builtin.set_fact"][FACT]
        for task in load_yaml_any(str(BRIDGE), default_if_missing=[])
        if FACT in task.get("ansible.builtin.set_fact", {})
    )
    answers = {"network_label": label, "shared_network_key": "stalwart"}
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = env.from_string(expression).render(
        application_id=application_id,
        network_role_id=PROVIDER,
        sys_svc_compose_bridge_probe={"stdout": ""},
        lookup=lambda name, *_args: answers[name],
    )
    return {"True": True, "False": False}[rendered]


class TestBridgeRekey(unittest.TestCase):
    def test_the_owner_renews_a_network_with_another_key(self) -> None:
        self.assertTrue(_stale(PROVIDER, "default"))

    def test_a_consumer_leaves_the_network_of_the_owner_alone(self) -> None:
        self.assertFalse(_stale("web-app-discourse", "default"))

    def test_the_owner_keeps_a_network_with_its_key(self) -> None:
        self.assertFalse(_stale(PROVIDER, "stalwart"))

    def test_the_owner_keeps_a_network_without_a_key(self) -> None:
        self.assertFalse(_stale(PROVIDER, ""))


if __name__ == "__main__":
    unittest.main()
