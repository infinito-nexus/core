"""The Checkmk site listens on every family of its role network."""

from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-checkmk"
ADDRESS = "CHECKMK_WEB_ADDRESS"
IPV4 = as_lookup(bind_any(False)(ROLE.name))
EVERY_FAMILY = "[::]"


def _change(current: str, dual: bool) -> str | None:
    """What the role feeds ``omd config change``.

    Args:
        current: the address the site is configured with.
        dual: whether the role network is dual-stack.

    Returns:
        The command's stdin, or None when the role leaves the site running.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
    )
    env.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        {"bind_any": bind_any(dual)}[name](*terms, **options)
    )
    values = {
        "application_id": ROLE.name,
        "checkmk_web_address": {"stdout": current},
    }
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[ADDRESS]
    values[ADDRESS] = env.from_string(declared).render(values)
    task = next(
        task
        for task in load_yaml_any(str(ROLE / "tasks/01_manager_ops.yml"))
        if ADDRESS in task.get("when", "")
    )
    if not env.compile_expression(task["when"])(**values):
        return None
    return env.from_string(task["ansible.builtin.command"]["stdin"]).render(values)


class TestTheSiteFollowsTheRoleNetwork(unittest.TestCase):
    def test_an_ipv4_network_keeps_the_address_of_the_image(self) -> None:
        self.assertIsNone(_change(IPV4, dual=False))

    def test_a_dual_stack_network_opens_the_site_on_every_family(self) -> None:
        self.assertEqual(f"APACHE_TCP_ADDR={EVERY_FAMILY}", _change(IPV4, dual=True))

    def test_a_converged_site_is_not_restarted(self) -> None:
        self.assertIsNone(_change(EVERY_FAMILY, dual=True))

    def test_a_site_returns_to_ipv4_with_its_network(self) -> None:
        self.assertEqual(f"APACHE_TCP_ADDR={IPV4}", _change(EVERY_FAMILY, dual=False))


if __name__ == "__main__":
    unittest.main()
