from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
GIT = shutil.which("git")
MODULES = ("ansible.builtin.git", "git")
FAKE = """\
#!{python}
import os
import sys
from pathlib import Path

faults = Path(__file__).resolve().parent.parent / "faults"
seen = faults.read_text().splitlines() if faults.exists() else []
kinds = ("ls-remote", "clone", "fetch", "--dry-run")
call = " ".join(arg for arg in sys.argv[1:] if arg in kinds)
if call and "--get-url" not in sys.argv and (call not in seen or {permanent}):
    faults.write_text("\\n".join([*seen, call]))
    sys.exit("fatal: unable to access 'https://git.example.com/x/y/': {message}")
os.execv({git!r}, ["git", *sys.argv[1:]])
"""
TIMED_OUT = "Connection timed out after 300048 milliseconds"


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
    done = subprocess.run(
        [str(GIT), "-C", str(repo), *identity, *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _clone_tasks(tasks_file: str, repo: Path, dest: Path, ref: str) -> list[dict]:
    """
    Args:
        tasks_file: the repository-relative task file of a role.
        repo: the local repository every clone in it reads from.
        dest: the checkout the clones write.
        ref: the commit the clones pin.

    Returns:
        The git tasks of the file, unchanged but for repo, dest, version and
        a delay of zero, so a retry costs the test no waiting.
    """
    tasks = []
    for task in load_yaml_any(str(PROJECT_ROOT / tasks_file)):
        for module in MODULES:
            if module in task:
                own = {"repo": f"file://{repo}", "dest": str(dest), "version": ref}
                tasks.append(task | {module: task[module] | own, "delay": 0})
    return tasks


@unittest.skipUnless(PLAYBOOK.is_file() and GIT, "ansible-playbook and git needed")
class GitFaultCase:
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "upstream"
        self.repo.mkdir()
        _git(self.repo, "init", "--quiet")
        (self.repo / "file").write_text("pinned", encoding="utf-8")
        _git(self.repo, "add", "file")
        _git(self.repo, "commit", "--quiet", "--message", "pinned")
        self.ref = _git(self.repo, "rev-parse", "HEAD")

    def run_clones(
        self, tasks_file: str, *, permanent: bool, stale: dict
    ) -> tuple[int, str, Path]:
        """
        Args:
            tasks_file: the repository-relative task file of a role.
            permanent: every remote call fails, not only the first of its kind.
            stale: when not empty, the checkout exists with a local change;
                these play vars make the role drop it, and its last clone has
                to report that.

        Returns:
            The exit code, the output and the pinned file of the checkout.
        """
        fake = self.root / "bin" / "git"
        fake.parent.mkdir()
        fake.write_text(
            FAKE.format(
                python=sys.executable, git=GIT, message=TIMED_OUT, permanent=permanent
            ),
            encoding="utf-8",
        )
        fake.chmod(0o755)
        dest = self.root / "checkout"
        tasks = _clone_tasks(tasks_file, self.repo, dest, self.ref)
        self.assertTrue(tasks, f"{tasks_file} clones nothing any more")
        if stale:
            _git(self.root, "clone", "--quiet", f"file://{self.repo}", str(dest))
            (dest / "file").write_text("stale", encoding="utf-8")
            reported = f"{tasks[-1]['register']} is changed"
            tasks.append({"ansible.builtin.assert": {"that": reported}})
        play = {"hosts": "localhost", "gather_facts": False, "tasks": tasks}
        playbook = self.root / "play.yml"
        dump_yaml(playbook, [play | {"vars": stale}])
        env = os.environ | {
            "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(self.root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(self.root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(self.root / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        }
        done = subprocess.run(
            [
                str(PLAYBOOK),
                "--connection",
                "local",
                "-i",
                "localhost,",
                "-e",
                f"ansible_python_interpreter={sys.executable}",
                str(playbook),
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        return done.returncode, done.stdout + done.stderr, dest / "file"
