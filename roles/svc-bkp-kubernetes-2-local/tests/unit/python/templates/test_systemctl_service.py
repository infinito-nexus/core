# covers: roles/svc-bkp-kubernetes-2-local/templates/systemctl.service.j2 roles/svc-bkp-kubernetes-2-local/meta/services.yml
from __future__ import annotations

import configparser
import unittest

import jinja2

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local"
META = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["kubernetes-2-local"]


class TestUnit(unittest.TestCase):
    def setUp(self) -> None:
        environment = jinja2.Environment(
            undefined=jinja2.StrictUndefined,
            autoescape=jinja2.select_autoescape(default_for_string=False),
        )
        text = environment.from_string(
            read_text(str(ROLE / "templates" / "systemctl.service.j2"))
        ).render(
            BIN_LOCK="/bin/lock",
            BKP_KUBERNETES_2_LOCAL=META,
            BKP_KUBERNETES_2_LOCAL_SETTINGS="/scripts/settings.json",
            SYS_SERVICE_BACKUP_KUBERNETES_2_LOCAL="cluster.service",
            SYS_SERVICE_GROUP_MANIPULATION=["cluster.service", "clean.service"],
            SYS_SERVICE_ON_FAILURE_COMPOSE="alarm@%n.service",
            SYS_TIMEOUT_BACKUP_SERVICES="1h",
            system_service_tpl_timeout_start_sec="86400s",
            system_service_script_exec="/bin/python3 /scripts/script.py",
        )
        self.unit = configparser.ConfigParser(interpolation=None)
        self.unit.optionxform = str
        self.unit.read_string(text)

    def test_a_failure_raises_the_alarm(self) -> None:
        self.assertEqual(self.unit["Unit"]["OnFailure"], "alarm@%n.service")

    def test_whatever_ends_a_run_the_apps_start_again(self) -> None:
        service = self.unit["Service"]
        self.assertEqual(service["ExecStopPost"], f"{service['ExecStart']} --resume")

    def test_systemd_waits_until_an_app_had_its_time_to_start(self) -> None:
        self.assertGreater(
            int(self.unit["Service"]["TimeoutStopSec"]), META["start_seconds"]
        )

    def test_a_run_ends_one_day(self) -> None:
        self.assertEqual(self.unit["Service"]["TimeoutStartSec"], "86400s")

    def test_it_waits_for_other_jobs_but_not_for_itself(self) -> None:
        self.assertEqual(
            self.unit["Service"]["ExecStartPre"],
            "/bin/lock cluster.service clean.service --ignore cluster.service "
            '--timeout "1h"',
        )


if __name__ == "__main__":
    unittest.main()
