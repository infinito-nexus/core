# covers: roles/sys-ctl-mtn-cert-renew/** roles/svc-prx-openresty/** utils/kubernetes/**
"""Renew the certificate of the proxy in the k3s lab of CI, while visitors ask.

Each drill prints, by server, how many requests got a page and how many failed.
A server that is switched off is left out; on every other one no request fails.

Env:
    INFINITO_DEPLOY_MODE: ``kubernetes``, which starts the lab with k3s.
    SWARM_LAB_MANAGERS: the servers of the lab, the first one renews.
    SWARM_NAME: the name of the lab.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from ._lab import PROXY, Lab
from ._visitors import Visitor, until, visitors

if TYPE_CHECKING:
    from collections.abc import Iterator

IS_LAB = os.environ.get("INFINITO_DEPLOY_MODE") == "kubernetes" and bool(
    os.environ.get("SWARM_LAB_MANAGERS")
)
START_SECONDS = 600
ROLLOUT_SECONDS = 480
REFUSED_SECONDS = 120
SETTLE_SECONDS = 60
SERVED = "The proxy serves the new certificates.\n"
SAME = "Nothing is new.\n"


@unittest.skipUnless(
    IS_LAB, "needs the k3s lab, which scripts/tests/deploy/swarm/routine starts"
)
class TestThreeServers(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.lab = Lab(os.environ, Path(scratch.name))
        self.addCleanup(self.lab.clean)
        first = self.lab.certify(fits=True)
        self.lab.deploy()
        with visitors(self.lab.addresses, self.lab.port, self.lab.known) as asked:
            self.wait_for(asked, first, START_SECONDS)

    @contextlib.contextmanager
    def asking(self, drill: str, *off: str) -> Iterator[dict[str, Visitor]]:
        """
        Args:
            drill: what happens meanwhile, in words.
            off: the servers nobody can ask.

        Yields:
            One visitor for each other server. After the block, a failed request
            of any of them fails the test.
        """
        there = {
            server: address
            for server, address in self.lab.addresses.items()
            if server not in off
        }
        with visitors(there, self.lab.port, self.lab.known) as asked:
            yield asked
        for server, visitor in asked.items():
            print(
                f"{drill}: {server}: {visitor.answered} pages, "
                f"{len(visitor.failures)} failed requests"
            )
        failures = {
            server: visitor.failures
            for server, visitor in asked.items()
            if visitor.failures or not visitor.answered
        }
        self.assertEqual({}, failures)

    def wait_for(
        self, asked: dict[str, Visitor], certificate: str, seconds: int
    ) -> None:
        until(
            f"every one of {', '.join(asked)} serves the certificate",
            lambda: {item.certificate for item in asked.values()} == {certificate},
            seconds,
        )

    def wait_for_the_end_of_the_old_pods(self) -> None:
        until(
            "one pod is left on each server",
            lambda: len(self.lab.pods()) == len(self.lab.addresses),
            SETTLE_SECONDS,
        )

    def test_no_visitor_notices_a_renewal(self) -> None:
        self.renew()
        self.lose_a_server_and_get_it_back("kill")
        self.lose_a_server_and_get_it_back("stop")
        self.refuse_a_certificate_that_does_not_start()
        self.kill_a_run_halfway()

    def renew(self) -> None:
        new = self.lab.certify(fits=True)
        with self.asking("a new certificate") as asked:
            self.assertEqual((0, SERVED, ""), self.lab.renew(ROLLOUT_SECONDS))
            self.wait_for(asked, new, SETTLE_SECONDS)
            self.wait_for_the_end_of_the_old_pods()
        pods = self.lab.pods()
        with self.asking("the same certificate"):
            self.assertEqual((0, SAME, ""), self.lab.renew(ROLLOUT_SECONDS))
        self.assertEqual(pods, self.lab.pods())

    def lose_a_server_and_get_it_back(self, way: str) -> None:
        lost = self.lab.other
        new = self.lab.certify(fits=True)
        with self.asking(f"one server off by docker {way}", lost) as asked:
            self.lab.switch_off(lost, way)
            self.addCleanup(self.lab.switch_on, lost)
            until(
                f"the cluster misses {lost}",
                lambda: self.lab.misses(lost),
                START_SECONDS,
            )
            code, output, errors = self.lab.renew(ROLLOUT_SECONDS)
            self.assertEqual((0, SERVED), (code, output))
            self.assertRegex(errors, rf"^<4>No answer from {lost}\. ")
            self.wait_for(asked, new, SETTLE_SECONDS)
        with self.asking("that server returns", lost):
            self.lab.switch_on(lost)
            back = {lost: self.lab.addresses[lost]}
            with visitors(back, self.lab.port, self.lab.known) as asked:
                self.wait_for(asked, new, START_SECONDS)
                self.wait_for_the_end_of_the_old_pods()
        with self.asking("every server is back"):
            self.assertEqual((0, SAME, ""), self.lab.renew(ROLLOUT_SECONDS))

    def refuse_a_certificate_that_does_not_start(self) -> None:
        before = self.lab.certify(fits=True)
        with self.asking("the certificate before") as asked:
            self.assertEqual((0, SERVED, ""), self.lab.renew(ROLLOUT_SECONDS))
            self.wait_for(asked, before, SETTLE_SECONDS)
            self.wait_for_the_end_of_the_old_pods()
        self.lab.certify(fits=False)
        with self.asking("a new pod that does not start") as asked:
            code, output, errors = self.lab.renew(REFUSED_SECONDS)
            self.assertEqual((1, ""), (code, output))
            self.assertIn("the new pod does not start: ", errors)
            self.assertIn("the proxy returns to the certificates from before", errors)
            self.wait_for(asked, before, SETTLE_SECONDS)
        for server, visitor in asked.items():
            self.assertEqual({before}, visitor.seen, server)

    def kill_a_run_halfway(self) -> None:
        new = self.lab.certify(fits=True)
        with self.asking("a run that is killed halfway") as asked:
            with self.lab.start_renewal(ROLLOUT_SECONDS) as run:
                until(
                    f"a first pod of {PROXY} serves the certificate",
                    lambda: any(item.certificate == new for item in asked.values()),
                    ROLLOUT_SECONDS,
                )
                self.lab.kill_renewal()
            self.assertNotEqual(0, run.returncode)
            self.assertNotEqual({new}, {item.certificate for item in asked.values()})
            code, _output, errors = self.lab.renew(ROLLOUT_SECONDS)
            self.assertEqual((0, ""), (code, errors))
            self.wait_for(asked, new, SETTLE_SECONDS)


if __name__ == "__main__":
    unittest.main()
