from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

BRIDGE = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/network/create/bridge.yml"
FACT = "sys_svc_compose_bridge_stale"
PROVIDER = "web-app-stalwart"


def _stale(application_id: str, label: str, mtu_drift: bool = False) -> bool:
    """Args:
        application_id: the role whose deploy runs the tasks.
        label: the compose key the provider's existing network carries.
        mtu_drift: whether that network runs at another MTU than the daemon.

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
    env.filters["bool"] = bool
    rendered = env.from_string(expression).render(
        application_id=application_id,
        network_role_id=PROVIDER,
        sys_svc_compose_bridge_probe={"stdout": ""},
        sys_svc_compose_bridge_mtu_drift=mtu_drift,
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

    def test_the_owner_renews_a_network_at_another_mtu(self) -> None:
        self.assertTrue(_stale(PROVIDER, "stalwart", mtu_drift=True))

    def test_a_consumer_leaves_a_network_at_another_mtu_alone(self) -> None:
        self.assertFalse(_stale("web-app-discourse", "stalwart", mtu_drift=True))


if __name__ == "__main__":
    unittest.main()
