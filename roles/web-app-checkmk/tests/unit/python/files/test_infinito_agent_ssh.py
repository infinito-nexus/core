from __future__ import annotations

import io
import json
import tempfile
import unittest
import unittest.mock as mock
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

from utils import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "web-app-checkmk"
    / "files"
    / "python"
    / "infinito_agent_ssh.py"
)
NAME = "ws-0a1b2c3d-0000-4000-8000-00000000000a-target"
BLOB = "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
LABELS = {
    "workspace": "ws-0a1b2c3d-0000-4000-8000-00000000000a",
    "infinito/ssh_user": "deploy",
    "infinito/ssh_port": "22",
    "infinito/ssh_host_key_type": "ssh-ed25519",
    "infinito/ssh_host_key": BLOB,
}
ENV = {"OMD_ROOT": "/omd/sites/cmk"}


def _load():
    spec = spec_from_file_location("infinito_agent_ssh", SCRIPT)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


agent = _load()


WORKSPACE = LABELS["workspace"]
OTHER = "ws-0a1b2c3d-0000-4000-8000-00000000000b"


def run(labels, name=NAME, address="192.0.2.10", stdout=b"", returncode=0):
    """Args:
    labels: the host labels the livestatus query answers with.
    name: the host name the special agent is called with.
    address: the host address the special agent is called with.
    stdout: what the ssh call prints.
    returncode: the exit status of the ssh call.

    Returns:
        The exit code, the livestatus queries, the ssh argument lists and
        what the special agent printed.
    """
    queries, commands, out = [], [], io.BytesIO()

    def query(argv, **kwargs):
        queries.append((argv, kwargs["input"]))
        return SimpleNamespace(stdout=json.dumps([[labels]]))

    def ssh(argv, **_kwargs):
        commands.append(argv)
        return SimpleNamespace(returncode=returncode, stdout=stdout)

    code = agent.main([name, address], ENV, query=query, run=ssh, out=out)
    return code, queries, commands, out.getvalue()


class TestTheAgentPull(unittest.TestCase):
    def test_a_tampered_label_runs_no_ssh(self) -> None:
        for label, value in (
            ("infinito/ssh_user", "-oProxyCommand=id"),
            ("infinito/ssh_port", "99999"),
            ("infinito/ssh_port", "22 -o x"),
            ("infinito/ssh_host_key_type", "ssh-dss"),
            ("infinito/ssh_host_key", f"{BLOB} extra"),
            ("infinito/ssh_host_key", f"{BLOB}\nssh-rsa AAAA"),
        ):
            with self.subTest(label=label, value=value):
                code, _, commands, _ = run({**LABELS, label: value})
                self.assertEqual((code, commands), (2, []))
        code, _, commands, _ = run(
            {key: value for key, value in LABELS.items() if key != "infinito/ssh_user"}
        )
        self.assertEqual((code, commands), (2, []))

    def test_a_foreign_name_or_address_runs_no_query_and_no_ssh(self) -> None:
        for name, address in (
            ("localhost", "192.0.2.10"),
            (NAME, "-oProxyCommand=id"),
            (f"{NAME}\nGET", "192.0.2.10"),
        ):
            with self.subTest(name=name, address=address):
                code, _, commands, _ = run(LABELS, name, address)
                self.assertEqual((code, commands), (2, []))


class TestTheWorkspaceBinding(unittest.TestCase):
    def test_a_failed_ssh_keeps_its_status_and_prints_nothing(self) -> None:
        code, _, _, out = run(LABELS, stdout=b"", returncode=255)
        self.assertEqual((code, out), (255, b""))

    def test_the_workspace_comes_from_the_platform_label_only(self) -> None:
        labels = {key: value for key, value in LABELS.items() if key != "workspace"}
        for broken in (
            labels,
            {**LABELS, "workspace": OTHER},
            {**LABELS, "workspace": f"{WORKSPACE}\n"},
        ):
            with self.subTest(labels=broken.get("workspace")):
                code, _, commands, out = run(broken)
                self.assertEqual((code, commands, out), (2, [], b""))


SECTION = f"<<<infinito_workspace>>>\n{WORKSPACE}\n<<<check_mk>>>\n".encode()
TOO_MUCH = 16 * 1024 * 1024


class TestTheDataOfOtherHosts(unittest.TestCase):
    def test_data_for_another_host_prints_nothing(self) -> None:
        for host in (f"{OTHER}-target", "infinito-infra", NAME):
            for lead in (b"", b"Version: 2.4.0\n", b"a\r", b"a\n \t"):
                with self.subTest(host=host, lead=lead):
                    foreign = lead + f"<<<<{host}>>>>\n<<<df>>>\n".encode()
                    code, _, _, out = run(LABELS, stdout=SECTION + foreign)
                    self.assertEqual((code, out), (2, b""))

    def test_negative_control_the_own_data_passes(self) -> None:
        own = b"Version: 2.4.0\nprompt <<<<x>>>>\n<<<<>>>>\n<<<df>>>\n"
        code, _, _, out = run(LABELS, stdout=SECTION + own)
        self.assertEqual((code, out), (0, b"<<<check_mk>>>\n" + own))


class TestTheAgentCall(unittest.TestCase):
    def called(self, argv):
        """Args:
            argv: the program that stands in for ssh.

        Returns:
            The exit code and what the special agent printed.
        """
        out = io.BytesIO()
        with mock.patch.object(agent, "command", return_value=argv):
            code = agent.main(
                [NAME, "192.0.2.10"],
                ENV,
                query=lambda *_args, **_kwargs: SimpleNamespace(
                    stdout=json.dumps([[LABELS]])
                ),
                out=out,
            )
        return code, out.getvalue()

    def test_a_host_that_prints_too_much_prints_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            printed = Path(tmp) / "printed"
            with printed.open("wb") as handle:
                handle.write(SECTION)
                handle.truncate(TOO_MUCH)
            code, out = self.called(["cat", str(printed)])
        self.assertEqual((code, len(out)), (2, 0))

    def test_a_host_that_never_ends_is_a_refusal(self) -> None:
        with mock.patch.object(agent, "TIMEOUT", 0.2):
            self.assertEqual(self.called(["sleep", "30"]), (2, b""))

    def test_negative_control_a_usual_output_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            printed = Path(tmp) / "printed"
            printed.write_bytes(SECTION + b"Version: 2.4.0\n")
            self.assertEqual(
                self.called(["cat", str(printed)]),
                (0, b"<<<check_mk>>>\nVersion: 2.4.0\n"),
            )


if __name__ == "__main__":
    unittest.main()
