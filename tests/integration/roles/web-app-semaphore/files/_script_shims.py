from __future__ import annotations

import importlib
import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

_pure = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files._script_shims"
)

AGENT_GONE_SECONDS = 5
SCRIPTS_DIR = _pure.SCRIPTS_DIR
HELPERS = _pure.HELPERS
SHIM = _pure.SHIM
COMMIT = _pure.COMMIT
HOST = _pure.HOST
HOST_KEY = _pure.HOST_KEY
REFERENCE = _pure.REFERENCE
deploy_env = _pure.deploy_env
host_env = _pure.host_env
host_vars = _pure.host_vars
key_pair = _pure.key_pair
planted_without_guard = _pure.planted_without_guard
planted_without_inventory_guard = _pure.planted_without_inventory_guard
planted_without_kill = _pure.planted_without_kill
planted_without_transport_guard = _pure.planted_without_transport_guard
workspace_login = _pure.workspace_login


def restore_default_sigint():
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def agent_alive(pid):
    """Args:
        pid: the process id of an SSH agent.

    Returns:
        Whether the process still runs; a zombie counts as gone.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(
            encoding="utf-8"
        )  # nocheck: cache-read procfs
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def agent_gone(pid):
    """Args:
        pid: the process id of an SSH agent.

    Returns:
        Whether the process ended within ``AGENT_GONE_SECONDS``.
    """
    deadline = time.monotonic() + AGENT_GONE_SECONDS
    while agent_alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


class ScriptRunner:
    """Args:
    roles: the role names the fake core tree holds.
    """

    def __init__(self, roles=("web-app-wiki",)):
        self.scratch = tempfile.TemporaryDirectory()
        self.tmp = Path(self.scratch.name)
        self.bin = self.tmp / "bin"
        self.src = self.tmp / "src"
        self.home = self.tmp / "home"
        self.checkout = self.tmp / "checkout"
        for directory in (self.bin, self.home, self.checkout):
            directory.mkdir()
        for role in roles:
            (self.src / "roles" / role).mkdir(parents=True)
        for name in HELPERS:
            helper = self.src / name
            helper.parent.mkdir(parents=True, exist_ok=True)
            helper.symlink_to(PROJECT_ROOT / name)
        (self.src / "ansible.cfg").write_text("[defaults]\n", encoding="utf-8")
        for name in (
            "git",
            "infinito",
            "ansible",
            "ansible-playbook",
            "ansible-inventory",
        ):
            shim = self.bin / name
            shim.write_text(SHIM, encoding="utf-8")
            shim.chmod(0o755)
        (self.checkout / "devices.yml").write_text("all: {}\n", encoding="utf-8")
        self.record = self.tmp / "record.jsonl"
        self.git_record = self.tmp / "git.jsonl"

    def cleanup(self):
        self.scratch.cleanup()

    def run(self, script, env, args=(), directory=SCRIPTS_DIR):
        """Args:
        script: the script name under ``directory``.
        env: the task environment beside PATH and HOME.
        args: the command line.
        directory: the folder holding the script, ``files/shell/repository``
            unless a test runs a planted copy.

        Returns:
            The completed process.
        """
        process = self.start(script, env, args, directory)
        stdout, stderr = process.communicate()
        return subprocess.CompletedProcess(
            process.args, process.returncode, stdout, stderr
        )

    def start(self, script, env, args=(), directory=SCRIPTS_DIR):
        """Args:
        script: the script name under ``directory``.
        env: the task environment beside PATH and HOME; ``SHIM_BLOCK``
            names a file the first ansible call with a tree creates before
            it sleeps two seconds.
        args: the command line.
        directory: the folder holding the script.

        Returns:
            The running process, its stdout and stderr piped as text.
        """
        self.record.unlink(missing_ok=True)
        self.git_record.unlink(missing_ok=True)
        full = {
            "SHIM_GIT_RECORD": str(self.git_record),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "INFINITO_SRC_DIR": str(self.src),
            "SHIM_RECORD": str(self.record),
            "SHIM_HEAD": env.get("INVENTORY_COMMIT", COMMIT),
            **env,
        }
        return subprocess.Popen(
            ["bash", str(directory / script), *args],
            cwd=self.checkout,
            env=full,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            preexec_fn=restore_default_sigint,
        )

    def calls(self):
        """Returns:
        Every call of ``infinito`` or ``ansible`` the last run made.
        """
        if not self.record.exists():
            return []
        text = self.record.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return [json.loads(line) for line in text.splitlines()]

    def git_calls(self):
        """Returns:
        The argument lists of every ``git`` call the last run made.
        """
        if not self.git_record.exists():
            return []
        text = self.git_record.read_text(encoding="utf-8")  # nocheck: cache-read
        return [json.loads(line) for line in text.splitlines()]
