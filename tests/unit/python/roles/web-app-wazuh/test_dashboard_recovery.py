from __future__ import annotations

import unittest
import uuid

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

ROLE = PROJECT_ROOT / "roles" / "web-app-wazuh"
TEMPLATE = f"roles/web-app-wazuh/{ROLE_FILE_TEMPL_COMPOSE}"
STUBS = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": (
        "{% if service_replicas_forced is defined %}\n"
        "    replicas: {{ service_replicas_forced }}\n"
        "{% endif %}\n"
    ),
}


def render_services(recovery, compose, profile):
    env = Environment(  # noqa: S701 - renders a compose file, never HTML
        loader=ChoiceLoader([DictLoader(STUBS), FileSystemLoader(str(PROJECT_ROOT))]),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["bool"] = bool
    env.globals["lookup"] = lambda *_args, **_kwargs: ""
    rendered = env.get_template(TEMPLATE).render(
        WAZUH_DASHBOARD_RECOVERY=recovery,
        IS_COMPOSE_MODE=compose,
        WAZUH_DASHBOARD_RECOVERY_PROFILE=profile,
    )
    return load_yaml_str(rendered)["services"]


class TestDashboardRecovery(unittest.TestCase):
    def test_recovery_is_off_by_default(self):
        services = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
        self.assertIs(services["console"]["recovery"], False)

    def test_swarm_runs_no_dashboard_replica_during_recovery(self):
        services = render_services(True, False, uuid.uuid4().hex)
        self.assertEqual(services["dashboard"]["replicas"], 0)
        self.assertNotIn("profiles", services["dashboard"])

    def test_compose_moves_the_dashboard_to_a_profile_it_never_starts(self):
        profile = uuid.uuid4().hex
        services = render_services(True, True, profile)
        self.assertEqual(services["dashboard"]["profiles"], [profile])

    def test_only_the_last_service_is_held_down(self):
        for compose in (True, False):
            with self.subTest(compose=compose):
                services = render_services(True, compose, uuid.uuid4().hex)
                held = [
                    name
                    for name, service in services.items()
                    if "replicas" in service or "profiles" in service
                ]
                self.assertEqual(held, [list(services)[-1]])

    def test_without_recovery_the_dashboard_runs(self):
        for compose in (True, False):
            with self.subTest(compose=compose):
                dashboard = render_services(False, compose, uuid.uuid4().hex)[
                    "dashboard"
                ]
                self.assertNotIn("replicas", dashboard)
                self.assertNotIn("profiles", dashboard)


if __name__ == "__main__":
    unittest.main()
