# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import ast
import os
import socket
import threading
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache.files import iter_project_files, read_text

from ._fake_provision import FILES
from ._tofu_case import opentofu, sandbox

PYTHON = FILES / "python"
PLANTED_CHDIR = '        self.run("init", "-chdir=/")\n'
PLANT_ANCHOR = "    def run(self, *arguments, capture=False):\n"
SAMPLE_TASK = Path("/run/provision/63801/task")
TASK_FILE = "backend.tfbackend"
BARE_VAR_FILE = ["apply", "-var-file", "-auto-approve"]
SAMPLE_LOCK_ID = "0f6e5c3a-2b1d-4e8f-9a7b-6c5d4e3f2a1b"
SURVIVOR_REPLY = b'{"error": "a process of the sandbox 63801 survived"}\n'
SURVIVOR_BOUND = 5


def modules():
    """Returns:
    ``{path below files/python: source}`` of every module there.
    """
    prefix = f"{PYTHON}{os.sep}"
    return {
        str(Path(path).relative_to(PYTHON)): read_text(path)
        for path in sorted(iter_project_files(extensions=(".py",)))
        if path.startswith(prefix)
    }


class TestTheOneSpawnPoint(unittest.TestCase):
    def test_a_tofu_call_of_no_task_directory_is_refused(self):
        with self.assertRaisesRegex(sandbox.SandboxError, "task directory of no"):
            opentofu.tofu(Path("/nonexistent"), {}, "version")


def provision_calls(sources):
    """Args:
        sources: :func:`modules`, possibly planted.

    Returns:
        ``[(module, line, arguments)]`` of every ``run`` call of a session
        whose arguments are literals; an f-string stands for its literal head
        and a file inside the task, a name for a lock id.
    """
    calls = []
    for name in ("provision/session.py", "provision/zone.py", "provision.py"):
        for node in ast.walk(ast.parse(sources[name])):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                continue
            arguments = []
            for argument in node.args:
                if isinstance(argument, ast.Constant):
                    arguments.append(argument.value)
                elif isinstance(argument, ast.JoinedStr):
                    arguments.append(f"{argument.values[0].value}{TASK_FILE}")
                else:
                    arguments.append(SAMPLE_LOCK_ID)
            calls.append((name, node.lineno, arguments))
    return calls


def refused_calls(sources):
    """Returns:
    One finding per :func:`provision_calls` entry the spawner's argument
    check refuses, the commands :data:`opentofu.COMMANDS` names being the
    one list both sides use.
    """
    findings = []
    for name, line, arguments in provision_calls(sources):
        try:
            opentofu.admitted_arguments(arguments, SAMPLE_TASK)
        except sandbox.SandboxError as refusal:
            findings.append(f"{name}:{line} {refusal}")
    return findings


class TestTheTofuCommands(unittest.TestCase):
    def test_every_tofu_call_of_provision_is_admitted(self):
        sources = modules()
        self.assertGreaterEqual(len(provision_calls(sources)), len(opentofu.COMMANDS))
        self.assertEqual(refused_calls(sources), [])

    def test_negative_control_a_planted_chdir_is_refused(self):
        sources = modules()
        session = sources["provision/session.py"]
        planted = session.replace(PLANT_ANCHOR, PLANT_ANCHOR + PLANTED_CHDIR)
        self.assertNotEqual(planted, session)
        findings = refused_calls(sources | {"provision/session.py": planted})
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("takes no -chdir", findings[0])

    def test_a_task_file_flag_without_its_file_is_refused(self):
        with self.assertRaisesRegex(sandbox.SandboxError, "takes no -var-file"):
            opentofu.admitted_arguments(BARE_VAR_FILE, SAMPLE_TASK)

    def test_negative_control_a_check_of_bare_flags_admits_it(self):
        with mock.patch.object(opentofu, "TASK_FILE_FLAGS", frozenset()):
            admitted = opentofu.admitted_arguments(BARE_VAR_FILE, SAMPLE_TASK)
        self.assertEqual(admitted, (BARE_VAR_FILE, []))


class TestASurvivorEndsTheCall(unittest.TestCase):
    def setUp(self):
        self.peer, connection = socket.socketpair()
        self.addCleanup(self.peer.close)
        self.addCleanup(connection.close)
        box = sandbox.Sandbox(sandbox.Channel(connection), 63801, SAMPLE_TASK)
        sandbox._OPEN[str(SAMPLE_TASK)] = box
        self.addCleanup(sandbox._OPEN.pop, str(SAMPLE_TASK))
        self.peer.sendall(SURVIVOR_REPLY)

    def outcome(self, capture):
        """Args:
            capture: whether ``tofu`` captures stdout, whose pipe the
                unread request to the spawner keeps open like a survivor.

        Returns:
            The refusal ``tofu`` ended with within :data:`SURVIVOR_BOUND`
            seconds, ``None`` while it still waits.
        """
        outcome = []

        def call():
            try:
                opentofu.tofu(SAMPLE_TASK, {}, "apply", capture=capture)
            except Exception as error:
                outcome.append(str(error))

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        thread.join(SURVIVOR_BOUND)
        return outcome[0] if outcome else None

    def test_the_error_reply_ends_the_call_at_once(self):
        self.assertIn("survived", self.outcome(False) or "still waits")

    def test_the_error_reply_ends_a_capturing_call_at_once(self):
        self.assertIn("survived", self.outcome(True) or "still waits")

    def test_negative_control_a_drain_to_the_end_of_the_pipe_still_waits(self):
        def to_the_end(reader, box):
            chunks = []
            while chunk := os.read(reader, opentofu.READ_BYTES):
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8"), box.ended()

        with mock.patch.object(opentofu, "_drained", to_the_end):
            self.assertIsNone(self.outcome(True))


if __name__ == "__main__":
    unittest.main()
