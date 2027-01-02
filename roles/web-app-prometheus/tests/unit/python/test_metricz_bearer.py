from __future__ import annotations

import hashlib
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from ansible.plugins.filter.core import FilterModule as AnsibleFilters
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.served_domains import FilterModule as ServedDomains
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SECRETS

_SPEC = spec_from_file_location(
    "federate_conf_render", Path(__file__).with_name("test_federate_conf.py")
)
_FEDERATE = module_from_spec(_SPEC)
_SPEC.loader.exec_module(_FEDERATE)
render_locations = _FEDERATE.render_locations

ROLE = PROJECT_ROOT / "roles/web-app-prometheus"
PROMETHEUS_CONFIG = ROLE / "templates/configuration/prometheus.yml.j2"
SECRETS = ROLE / ROLE_FILE_META_SECRETS
SECRET = "ab" * 32


def render_prometheus_config(bearer):
    """Args:
    bearer: the ``metricz_bearer`` credential of web-app-prometheus.

    Returns:
        The parsed scrape configuration ``prometheus.yml.j2`` renders for a
        play that deploys no probed application.
    """
    answers = {
        ("scrape_target",): "scrape-target:9100",
        ("volume",): {"target": "/etc/prometheus/instances"},
        ("tls", "protocols.web"): "https",
        ("tls", "enabled"): True,
        ("config", "secrets.credentials.metricz_bearer"): bearer,
        ("domain",): "prometheus.example.org",
        ("native_metrics_apps",): [],
        ("domains",): {},
        ("roles_with_service",): [],
        ("ca_injected",): True,
    }

    def lookup(name, *terms, **_kwargs):
        for key in ((name, *terms[1:2]), (name,)):
            if key in answers:
                return answers[key]
        raise AssertionError((name, terms))

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters.update(AnsibleFilters().filters())
    env.filters.update(ServedDomains().filters())
    env.globals["lookup"] = lookup
    rendered = env.get_template(
        str(PROMETHEUS_CONFIG.relative_to(PROJECT_ROOT))
    ).render(
        application_id="web-app-prometheus",
        DOMAIN_PRIMARY="example.org",
        ALERT_RULES_CONFIG_DOCKER="/etc/prometheus/alerts.rules.yml",
        CURRENT_PLAY_APPLICATIONS=[],
    )
    return load_yaml_str(rendered)


class MetriczBearerWiringTests(unittest.TestCase):
    def test_the_vhost_sets_the_digest_of_the_credential_before_the_location(self):
        lines = render_locations("web-app-prometheus", bearer=SECRET)
        setter = f'set $metricz_bearer_sha256 "{hashlib.sha256(SECRET.encode()).hexdigest()}";'
        self.assertEqual(
            [line for line in lines if "metricz_bearer_sha256" in line], [setter]
        )
        self.assertLess(
            lines.index(setter), lines.index(f"# include {_FEDERATE.METRICZ_CONF}")
        )
        self.assertEqual(
            [
                line
                for line in render_locations("web-app-nextcloud", bearer=SECRET)
                if "metricz" in line
            ],
            [],
        )

    def test_the_own_scrape_job_presents_the_same_credential(self):
        jobs = {
            job["job_name"]: job
            for job in render_prometheus_config(SECRET)["scrape_configs"]
        }
        self.assertEqual(
            jobs["nginx-metricz"]["authorization"],
            {"type": "Bearer", "credentials": SECRET},
        )
        self.assertEqual(jobs["nginx-metricz"]["metrics_path"], "/metricz")

    def test_the_credential_is_generated_per_instance(self):
        credential = load_yaml_str(read_text(str(SECRETS)))["credentials"][
            "metricz_bearer"
        ]
        self.assertEqual(credential["algorithm"], "alphanumeric")
        self.assertNotIn("default", credential)


if __name__ == "__main__":
    unittest.main()
