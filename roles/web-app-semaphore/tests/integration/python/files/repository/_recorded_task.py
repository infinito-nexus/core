from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPTS_DIR = PROJECT_ROOT / "roles/web-app-semaphore/files/shell/repository"
RECORDER = Path(__file__).parent / "fixtures" / "recorder.sh"
TASK_LOGIN = {"SEMAPHORE_JWT": "task-jwt", "BAO_ADDR": "https://openbao.invalid"}
KNOWN_HOSTS = ("one.example ssh-ed25519 AAAAone", "two.example ssh-ed25519 AAAAtwo")
PRINT_KNOWN_HOSTS = """case "${ANSIBLE_SSH_ARGS}" in
*UserKnownHostsFile=*)
	file="${ANSIBLE_SSH_ARGS##*UserKnownHostsFile=}"
	cat "${file%% *}"
	;;
*) echo "no pinned host keys" ;;
esac
"""


class RecordedTask:
    """Args:
    case: the running test case; the folders of the task go with it.
    programs: the names on ``PATH`` the recorder stands in for.
    """

    def __init__(self, case, programs):
        scratch = tempfile.TemporaryDirectory()
        case.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.bin = root / "bin"
        self.checkout = root / "checkout"
        self.home = root / "home"
        self.src = root / "src"
        self.stand_ins = root / "stand-ins"
        self.temporary = root / "temporary"
        for folder in (
            self.bin,
            self.checkout,
            self.home,
            self.src,
            self.stand_ins,
            self.temporary,
        ):
            folder.mkdir()
        for program in programs:
            (self.bin / program).symlink_to(RECORDER)
        (self.checkout / "devices.yml").write_text("all: {}\n", encoding="utf-8")
        self.link = root / "app-control"
        self.link.symlink_to(SCRIPTS_DIR)
        self.log = root / "calls.jsonl"

    def stand_in(self, name, script):
        """Args:
        name: the helper or program the recorder answers for.
        script: the bash text that runs with its arguments and environment.
        """
        (self.stand_ins / name).write_text(script, encoding="utf-8")

    def run(self, script, env, *args):
        """Args:
        script: a name below ``files/shell/repository``, or a path below
            ``link``, which the runner image has at ``/opt/app-control``.
        env: the task environment beside the folders of the task; None drops
            a variable.
        args: the command line.

        Returns:
            The completed script.
        """
        self.log.unlink(missing_ok=True)
        full = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "TMPDIR": str(self.temporary),
            "INFINITO_SRC_DIR": str(self.src),
            "TASK_LOG": str(self.log),
            "TASK_PYTHON": sys.executable,
            "TASK_STAND_INS": str(self.stand_ins),
            **env,
        }
        return subprocess.run(
            ["bash", str(SCRIPTS_DIR / script), *args],
            cwd=self.checkout,
            env={name: value for name, value in full.items() if value is not None},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self):
        """Returns:
        Every call the recorder took in the last run, in order.
        """
        if not self.log.exists():
            return []
        text = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return [json.loads(line) for line in text.splitlines()]

    def names(self):
        """Returns:
        The name of every recorded call, in order.
        """
        return [call["name"] for call in self.calls()]

    def call(self, name):
        """Args:
        name: a helper or program the last run called.

        Returns:
            Its first call.
        """
        found = [call for call in self.calls() if call["name"] == name]
        if not found:
            raise AssertionError(f"{name} did not run, only {self.names()}")
        return found[0]

    def left_behind(self):
        """Returns:
        The name of every file the task left in its temporary folder.
        """
        walk = self.temporary.rglob("*")  # nocheck: project-walk tempdir
        return sorted(path.name for path in walk)


def host_task(case):
    """Args:
    case: the running test case.

    Returns:
        A task that acts on one workspace host: its agent runs until the
        script stops it, and every guard and every remote call succeeds.
    """
    task = RecordedTask(
        case,
        (
            "ansible",
            "ansible-inventory",
            "ansible-playbook",
            "git",
            "infinito",
            "python3",
            "ssh-add",
            "ssh-agent",
        ),
    )
    (task.src / "ansible.cfg").write_text("[defaults]\n", encoding="utf-8")
    task.stand_in(
        "git", '[ "$1" != rev-parse ] || printf "%s\\n" "${INVENTORY_COMMIT}"\n'
    )
    task.stand_in(
        "ssh-agent",
        "timeout 60 tail -f /dev/null >/dev/null 2>&1 &\n"
        'printf "SSH_AGENT_PID=%s;\\n" "$!"\n',
    )
    task.stand_in("ssh-add", "cat >/dev/null\n")
    return task


def holders(call, secret):
    """Args:
    call: a recorded call.
    secret: a value the call must not carry openly.

    Returns:
        Where the call carries it: the names of the variables, ``argv``.
    """
    found = [name for name, value in call["environment"].items() if secret in value]
    return found + ["argv"] * (secret in " ".join(call["argv"]))
