# covers: roles/web-app-prometheus/** plugins/** utils/** group_vars/** tests/integration/infrastructure/kubernetes/_render.py tests/integration/infrastructure/kubernetes/runtime.yml

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import _templar, _text
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-prometheus"
CONFIG = "templates/configuration/prometheus.yml.j2"


def rendered(template: str, mode: str) -> dict:
    """
    Args:
        template: the path of the template inside the role.
        mode: the deployment mode.

    Returns:
        The document of a deploy that brings this role alone.
    """
    templar = _templar(ROLE, 0, mode)
    templar.available_variables = {
        **templar.available_variables,
        "CURRENT_PLAY_APPLICATIONS": [ROLE],
    }
    return load_yaml_str(_text(templar, PROJECT_ROOT / "roles" / ROLE / template))


def exporters(mode: str) -> tuple[set[str], set[str]]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The exporters the role runs there, and those that a scrape job names.
    """
    jobs = {job["job_name"] for job in rendered(CONFIG, mode)["scrape_configs"]}
    return set(rendered(ROLE_FILE_TEMPL_COMPOSE, mode)["services"]), jobs


class TestHostExporters(unittest.TestCase):
    def test_no_scrape_job_waits_for_an_exporter_the_mode_does_not_run(self) -> None:
        running, scraped = exporters(COMPOSE)
        known = running & scraped - {"prometheus"}
        self.assertTrue(known)
        for mode in (SWARM, KUBERNETES):
            with self.subTest(mode):
                running, scraped = exporters(mode)
                self.assertEqual(known & running, known & scraped)


if __name__ == "__main__":
    unittest.main()
