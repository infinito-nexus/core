from __future__ import annotations

import unittest

from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.stack_batch import BRIDGE
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-keycloak"
CORE = load_yaml_any(str(ROLE / "tasks/00_core.yml"), default_if_missing=[])
REFUSAL = "🚫 Refuse the retired admin allowlist"


def refusal_index(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if str(task.get("name", "")).startswith(REFUSAL)
    )


def vhost_index(tasks: list[dict]) -> int:
    return next(
        index
        for index, task in enumerate(tasks)
        if (task.get("include_role") or {}).get("name") == "svc-stack"
    )


def refused(keycloak: dict) -> bool:
    """
    Args:
        keycloak: the resolved ``services.keycloak`` config.

    Returns:
        Whether the refusal fails a deploy with this services.keycloak block.
    """
    task = CORE[refusal_index(CORE)]["ansible.builtin.assert"]
    environment = NativeEnvironment()
    return not all(
        environment.from_string("{{ " + condition + " }}").render(
            application_id="web-app-keycloak", lookup=lambda *_args: keycloak
        )
        for condition in task["that"]
    )


class TestRetiredAdminAllowlist(unittest.TestCase):
    def test_the_retired_key_fails_the_deploy(self) -> None:
        self.assertTrue(refused({"admin": {"allowed_networks": ["10.0.0.0/8"]}}))
        self.assertFalse(refused({"enabled": True}))

    def test_no_vhost_of_the_role_renders_before_the_refusal(self) -> None:
        self.assertFalse((ROLE / BRIDGE).is_file())
        self.assertLess(refusal_index(CORE), vhost_index(CORE))

    def test_the_order_check_catches_a_refusal_after_the_render(self) -> None:
        reordered = [task for task in CORE if task is not CORE[refusal_index(CORE)]]
        reordered.append(CORE[refusal_index(CORE)])
        self.assertGreater(refusal_index(reordered), vhost_index(reordered))


if __name__ == "__main__":
    unittest.main()
