from __future__ import annotations

import importlib
import re
import subprocess
import unittest

from utils.platform_monitoring import AGENT_SECTION, WORKSPACE_ID, agent_key_line

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-checkmk.files.test_infinito_agent_ssh"
)
BLOB = _unit.BLOB
LABELS = _unit.LABELS
NAME = _unit.NAME
OTHER = _unit.OTHER
WORKSPACE = _unit.WORKSPACE
agent = _unit.agent

AGENT = b"<<<check_mk>>>\nVersion: 2.4.0p42\n<<<df>>>\n/dev/sda1 100 50\n"


def bound_line(workspace):
    return agent_key_line(
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleKeyMaterial0123456789abcdefgh",
        "192.0.2.7",
        workspace.removeprefix("ws-"),
    )


def forced_output(line):
    """Args:
    line: the ``authorized_keys`` line a host's own deploy wrote.

    Returns:
        What sshd's forced command of ``line`` prints, its ``check_mk_agent``
        standing in as ``AGENT``.
    """
    forced = re.match(r'command="([^"]*)"', line).group(1)
    return subprocess.run(
        ["/bin/sh", "-c", forced.replace("exec check_mk_agent", "cat")],
        input=AGENT,
        capture_output=True,
        check=True,
    ).stdout


def run(labels, name=NAME, address="192.0.2.10", stdout=None, returncode=0):
    """Args:
    labels: the host labels the livestatus query answers with.
    name: the host name the special agent is called with.
    address: the host address the special agent is called with.
    stdout: what the ssh call prints, the bound line's forced output if None.
    returncode: the exit status of the ssh call.

    Returns:
        What the unit ``run`` returns for the same call.
    """
    if stdout is None:
        stdout = forced_output(bound_line(WORKSPACE))
    return _unit.run(labels, name, address, stdout, returncode)


class TestTheAgentPull(unittest.TestCase):
    def test_the_host_key_is_pinned_and_no_known_hosts_file_is_used(self) -> None:
        code, queries, (argv,), _ = run(LABELS)
        self.assertEqual(code, 0)
        self.assertEqual(queries[0][0], ["lq"])
        self.assertIn(f"Filter: name = {NAME}\n", queries[0][1])
        options = [argv[i + 1] for i, item in enumerate(argv) if item == "-o"]
        self.assertIn("StrictHostKeyChecking=yes", options)
        self.assertIn("UserKnownHostsFile=/dev/null", options)
        self.assertIn("GlobalKnownHostsFile=/dev/null", options)
        self.assertIn(f"KnownHostsCommand=/bin/echo %H ssh-ed25519 {BLOB}", options)
        self.assertEqual(
            argv[argv.index("-i") + 1], "/omd/sites/cmk/.ssh/infinito_monitoring"
        )
        self.assertEqual(argv[argv.index("-l") + 1], "deploy")
        self.assertEqual(argv[-1], "192.0.2.10")


class TestTheWorkspaceBinding(unittest.TestCase):
    def test_the_own_workspace_passes_the_agent_output_without_its_section(
        self,
    ) -> None:
        code, _, _, out = run(LABELS)
        self.assertEqual((code, out), (0, AGENT))

    def test_negative_control_another_workspaces_host_prints_nothing(self) -> None:
        for stdout in (
            forced_output(bound_line(OTHER)),
            AGENT,
            b"",
            b"<<<infinito_workspace>>>\n",
        ):
            with self.subTest(stdout=stdout[:40]):
                code, _, calls, out = run(LABELS, stdout=stdout)
                self.assertEqual((code, len(calls), out), (2, 1, b""))

    def test_the_section_is_what_the_bound_line_prints_first(self) -> None:
        output = forced_output(bound_line(WORKSPACE))
        self.assertEqual(
            output, f"{agent.SECTION.decode()}\n{WORKSPACE}\n".encode() + AGENT
        )
        self.assertEqual(agent.SECTION.decode(), AGENT_SECTION)
        self.assertEqual(agent.WORKSPACE.pattern, rf"ws-{WORKSPACE_ID}")


if __name__ == "__main__":
    unittest.main()
