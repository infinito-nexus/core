# covers: roles/svc-db-postgres/vars/main.yml roles/web-app-stalwart/vars/main.yml
from __future__ import annotations

import subprocess
import unittest
import unittest.mock as mock

from utils.failover.swarm import SwarmLab, diagnostics, shell

UNIT = "hlth-msmtp.service"


class TestSystemdLines(unittest.TestCase):
    def test_keeps_systemd_and_own_wrapper_lines_only(self):
        journal = "\n".join(
            [
                f"Starting {UNIT} - Mail health...",
                "an arbitrary line the service printed",
                f"{UNIT}: Main process exited, code=exited, status=76/PROTOCOL",
                f"Failed to start {UNIT} - Mail health.",
                "baudolo-ha-gate: the backup command exited 1",
            ]
        )
        self.assertEqual(
            diagnostics.systemd_lines(journal, UNIT, ("baudolo-ha-gate: ",)),
            [
                f"{UNIT}: Main process exited, code=exited, status=76/PROTOCOL",
                f"Failed to start {UNIT} - Mail health.",
                "baudolo-ha-gate: the backup command exited 1",
            ],
        )

    def test_keeps_only_the_newest_lines(self):
        journal = "\n".join(f"{UNIT}: line {i}" for i in range(50))
        kept = diagnostics.systemd_lines(journal, UNIT)
        self.assertEqual(len(kept), diagnostics.KEPT_LINES)
        self.assertEqual(kept[-1], f"{UNIT}: line 49")


class TestSecurityEvents(unittest.TestCase):
    def test_keeps_structured_security_tls_and_auth_events(self):
        log = (
            "t INFO IP address blocked (security.ip-blocked) remoteIp = 10.0.0.2\n"
            "t WARN TLS handshake error (tls.handshake-error) remoteIp = 10.0.0.2\n"
            "t INFO Authentication failed (auth.failed) accountName = x\n"
            "t INFO Message queued (queue.queued) from = y\n"
            "a free-form line from another program"
        )
        events = diagnostics.security_events(log)
        self.assertEqual(len(events), 3)
        self.assertTrue(all("(queue." not in e for e in events))


class TestDeployDiagnostics(unittest.TestCase):
    def _lab(self) -> SwarmLab:
        return SwarmLab(
            engine="postgres",
            managers=["m1", "m2"],
            spare="w1",
            network="lab",
            node_ips={},
            inventory=mock.Mock(load=mock.Mock(return_value={})),
        )

    def test_reports_failed_units_task_states_and_security_events(self):
        failed = f"{UNIT} loaded failed failed Mail health\n"

        def run(argv, **_):
            if "list-units" in argv:
                return failed if argv[2] == "m1" else ""
            if "show" in argv:
                return "Result=exit-code\nExecMainStatus=76\n"
            if "journalctl" in argv:
                return f"{UNIT}: Failed with result 'exit-code'.\nsome output\n"
            if argv[5:7] == ["stack", "ps"]:
                return "stalwart_stalwart.1 m1 Running Running 8 minutes ago \n"
            if argv[5:7] == ["service", "ls"]:
                return "stalwart_stalwart\n"
            return ""

        event = "t IP address blocked (security.ip-blocked) remoteIp = 10.0.0.2\n"
        log = subprocess.CompletedProcess([], 0, stdout="", stderr=event)
        with (
            mock.patch.object(shell, "run", side_effect=run),
            mock.patch.object(shell, "execute", return_value=log),
            mock.patch.object(
                diagnostics, "engine_consumers", return_value=["web-app-stalwart"]
            ),
        ):
            notes = self._lab().deploy_diagnostics()
        self.assertIn(f"m1 {UNIT}: Result=exit-code", notes)
        self.assertIn(f"m1 {UNIT}: {UNIT}: Failed with result 'exit-code'.", notes)
        self.assertFalse(any("some output" in n for n in notes))
        self.assertFalse(any(n.startswith("m2 ") for n in notes))
        self.assertIn(
            "stalwart task: stalwart_stalwart.1 m1 Running Running 8 minutes ago ",
            notes,
        )
        self.assertTrue(any("(security.ip-blocked)" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
