# covers: cli/meta/ci/ipv6/relay/__main__.py
from __future__ import annotations

import io
import json
import subprocess
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from ipaddress import IPv4Address, IPv6Address, ip_address

from cli.meta.ci.ipv6 import relay
from cli.meta.ci.ipv6.relay import DIALOGUE, Reply, Session, probe, publishers
from cli.meta.ci.ipv6.relay.__main__ import main

INFINITO = "infinito"
CLIENT = "python:musl"
OUTER = "infinito_default"
VIA = "fd00:a::10"
RECIPIENT = "relay-probe@example.org"
ANY4 = str(IPv4Address(0))
ANY6 = str(IPv6Address(0))
SMTP_ON_BOTH = {
    "25/tcp": [
        {"HostIp": ANY4, "HostPort": "25"},
        {"HostIp": ANY6, "HostPort": "25"},
    ],
    "8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}],
}
SMTP_ON_IPV4 = {"25/tcp": [{"HostIp": ANY4, "HostPort": "25"}]}
REFUSED = (
    "220 mail.example ESMTP\n"
    "250 mail.example\n"
    "250 2.1.0 Ok\n"
    "554 5.7.1 <relay-probe@example.org>: Relay access denied\n"
)


class FakeDocker:
    def __init__(self) -> None:
        self.names = "stalwart\nmatomo"
        self.ports = {"stalwart": SMTP_ON_BOTH, "matomo": SMTP_ON_IPV4}
        self.session = REFUSED
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        if argv[:3] == ["docker", "exec", INFINITO]:
            rest = argv[3:]
            if rest[:2] == ["docker", "ps"]:
                out = self.names
            elif rest[:2] == ["docker", "inspect"]:
                out = json.dumps(
                    [
                        {
                            "Name": f"/{name}",
                            "NetworkSettings": {"Ports": self.ports[name]},
                        }
                        for name in rest[2:]
                    ]
                )
            else:
                raise AssertionError(argv)
        elif argv[:2] == ["docker", "inspect"]:
            out = json.dumps(
                [{"NetworkSettings": {"Networks": {OUTER: {"GlobalIPv6Address": VIA}}}}]
            )
        elif argv[:2] == ["docker", "run"]:
            out = self.session
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, out + "\n", "")


def _docker(**overrides: object) -> FakeDocker:
    docker = FakeDocker()
    vars(docker).update(overrides)
    return docker


def _session(*lines: str) -> Session:
    return probe(
        _docker(session="\n".join(lines)), INFINITO, ["stalwart"], CLIENT, RECIPIENT
    )[0]


class TestPublishers(unittest.TestCase):
    def test_a_port_25_publish_on_ipv6_is_found(self):
        self.assertEqual(["stalwart"], publishers(FakeDocker(), INFINITO))

    def test_a_publish_on_an_empty_host_address_counts_as_ipv6(self):
        ports = {"stalwart": {"25/tcp": [{"HostIp": "", "HostPort": "25"}]}}
        self.assertEqual(
            ["stalwart"], publishers(_docker(names="stalwart", ports=ports), INFINITO)
        )

    def test_another_host_port_or_protocol_is_left_out(self):
        for key, host_port in (("25/tcp", "2525"), ("25/udp", "25")):
            with self.subTest(key=key, host_port=host_port):
                ports = {"stalwart": {key: [{"HostIp": "::", "HostPort": host_port}]}}
                docker = _docker(names="stalwart", ports=ports)
                self.assertEqual([], publishers(docker, INFINITO))

    def test_no_running_container_inspects_nothing(self):
        docker = _docker(names="")
        self.assertEqual([], publishers(docker, INFINITO))
        self.assertEqual(1, len(docker.calls))


class TestProbe(unittest.TestCase):
    def test_the_client_dials_the_uplink_address_from_the_outer_network(self):
        docker = FakeDocker()
        probe(docker, INFINITO, ["stalwart"], CLIENT, RECIPIENT)
        self.assertEqual(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                OUTER,
                CLIENT,
                "python",
                "-c",
                DIALOGUE,
                VIA,
                "25",
                RECIPIENT,
            ],
            docker.calls[-1],
        )

    def test_a_permanent_refusal_after_an_accepted_sender_passes(self):
        session = probe(FakeDocker(), INFINITO, ["stalwart"], CLIENT, RECIPIENT)[0]
        self.assertEqual(ip_address(VIA), session.address)
        self.assertEqual(
            Reply(554, "5.7.1 <relay-probe@example.org>: Relay access denied"),
            session.replies[-1],
        )
        self.assertEqual("", session.failure)

    def test_an_accepted_recipient_fails(self):
        session = _session("220 mx", "250 mx", "250 2.1.0 Ok", "250 2.1.5 Ok")
        self.assertEqual("relayed: the recipient was accepted", session.failure)

    def test_a_temporary_refusal_proves_nothing(self):
        session = _session(
            "220 mx", "250 mx", "250 2.1.0 Ok", "450 4.1.2 Domain not found"
        )
        self.assertIn("not refused permanently (450 4.1.2", session.failure)

    def test_a_session_that_never_reached_the_recipient_proves_nothing(self):
        cases = {
            "greeting": ("0 ConnectionRefusedError",),
            "ehlo": ("220 mx", "0 SMTPServerDisconnected"),
            "mail": ("220 mx", "250 mx", "553 5.7.1 sender rejected"),
        }
        for stage, lines in cases.items():
            with self.subTest(stage=stage):
                failure = _session(*lines).failure
                self.assertTrue(failure.startswith(f"the {stage} got "), failure)
                self.assertIn("never asked to relay", failure)

    def test_a_missing_recipient_reply_proves_nothing(self):
        session = _session("220 mx", "250 mx", "250 2.1.0 Ok")
        self.assertEqual("the rcpt got no reply", session.failure)

    def test_no_publish_starts_no_container(self):
        docker = FakeDocker()
        self.assertEqual([], probe(docker, INFINITO, [], CLIENT, RECIPIENT))
        self.assertEqual([], docker.calls)


class TestMain(unittest.TestCase):
    def _main(self, docker: FakeDocker) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch.object(relay.__main__, "run", docker), redirect_stdout(out):
            code = main(
                ["--container", INFINITO, "--client", CLIENT, "--recipient", RECIPIENT]
            )
        return code, out.getvalue()

    def test_the_recipient_is_required(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--container", INFINITO, "--client", CLIENT])

    def test_a_refused_relay_passes(self):
        code, out = self._main(FakeDocker())
        self.assertEqual(0, code)
        self.assertIn(
            f"[relay] stalwart [{VIA}]:25 greeting 220 mail.example ESMTP, "
            "ehlo 250 mail.example, mail 250 2.1.0 Ok, "
            "rcpt 554 5.7.1 <relay-probe@example.org>: Relay access denied: refused",
            out,
        )
        self.assertIn("1 SMTP publishes on IPv6, 0 failed", out)

    def test_an_open_relay_fails(self):
        code, out = self._main(
            _docker(session="220 mx\n250 mx\n250 2.1.0 Ok\n250 2.1.5 Ok")
        )
        self.assertEqual(1, code)
        self.assertIn("FAILED relayed: the recipient was accepted", out)

    def test_no_smtp_publish_on_ipv6_passes_with_zero_sessions(self):
        code, out = self._main(_docker(names="matomo"))
        self.assertEqual(0, code)
        self.assertIn("0 SMTP publishes on IPv6, 0 failed", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
