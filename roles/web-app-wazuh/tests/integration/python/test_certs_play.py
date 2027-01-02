# covers: roles/web-app-wazuh/** roles/sys-svc-compose/handlers/** roles/sys-service/** group_vars/** plugins/** utils/** tests/utils/**
from __future__ import annotations

import shutil
import unittest

from tests.utils.wazuh.certs import (
    CERTIFICATES,
    ENTRYPOINT,
    FIXTURES,
    INDEXER,
    STACK,
    CertsPlay,
)
from tests.utils.wazuh.files import now


class TestARenewedCertificateRestartsWazuh(CertsPlay, unittest.TestCase):
    def test_compose_starts_it_again_and_only_after_a_renewal(self) -> None:
        self.assertEqual(["compose-up"], self.handlers_after("issue"))
        self.restarted()
        self.assertEqual([], self.handlers_after("issue"))
        self.want({**CERTIFICATES, INDEXER: f"indexer|{INDEXER}|DNS:other"})
        self.assertEqual(["compose-up"], self.handlers_after("issue"))

    def test_a_running_stack_is_recreated_and_only_after_a_renewal(self) -> None:
        self.swarm()
        self.assertEqual(["compose-up"], self.handlers_after("issue"))
        self.restarted()
        self.running({STACK: ["service-1"]})
        self.assertEqual([], self.handlers_after("issue"))
        self.want({**CERTIFICATES, INDEXER: f"indexer|{INDEXER}|DNS:other"})
        self.assertEqual(["container-recreate"], self.handlers_after("issue"))

    def test_a_restart_that_never_happened_is_asked_for_again(self) -> None:
        self.assertEqual(["compose-up"], self.handlers_after("issue"))
        self.assertEqual(["compose-up"], self.handlers_after("issue"))


class TestWazuhNeverStartsWithoutItsCertificates(CertsPlay, unittest.TestCase):
    def _refuses_for(self, *names: str) -> None:
        for swarm in (False, True):
            if swarm:
                self.swarm()
            outcome = self.play("issue")
            with self.subTest(swarm=swarm):
                self.assertFalse(outcome.green, outcome.output)
                self.assertEqual([], outcome.handlers)
            for name in names:
                with self.subTest(swarm=swarm, name=name):
                    self.assertIn(f"/certs/{name}", outcome.output)

    def test_a_certificate_nobody_issued_stops_the_deploy(self) -> None:
        listed = {name: line for name, line in CERTIFICATES.items() if name != INDEXER}
        self.want(listed)
        self._refuses_for(f"{INDEXER}.pem")

    def test_certificates_without_content_stop_the_deploy(self) -> None:
        shutil.copy(FIXTURES / "empty_certs.sh", self.instance / ENTRYPOINT.name)
        self._refuses_for(
            "root-ca.pem",
            *(f"{name}{end}.pem" for name in CERTIFICATES for end in ("", "-key")),
        )


class TestTheDailyReportIsLoaded(CertsPlay, unittest.TestCase):
    def test_its_unit_is_read_again_only_after_it_changed(self) -> None:
        self.assertEqual(["unit-read"], self.handlers_after("report", days=30))
        self.assertEqual([], self.handlers_after("report", days=30))
        self.assertEqual(["unit-read"], self.handlers_after("report", days=31))

    def test_only_a_host_with_an_agent_looks_for_the_finding(self) -> None:
        for family, looks in (("Debian", True), ("Archlinux", False)):
            with self.subTest(family=family):
                self.family = family
                self.handlers_after("report", days=30)
                (unit,) = (self.work / "units").glob("*.service")
                self.assertEqual(looks, "--finding" in now(unit))


if __name__ == "__main__":
    unittest.main()
