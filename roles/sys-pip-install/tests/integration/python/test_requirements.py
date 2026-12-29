from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

TASKS = (PROJECT_ROOT / "roles/sys-pip-install" / ROLE_FILE_TASKS_MAIN).parent
TASK_FILES = (
    Path(ROLE_FILE_TASKS_MAIN).name,
    "00_core.yml",
    "01_requirements.yml",
    "02_package.yml",
)
METADATA = "Metadata-Version: 2.1\nName: {0}\nVersion: 1.0\n"
TRACE = "DEMO_TRACE"
BARE = "bare_interpreter"
UPGRADED = "upgraded_interpreter"
UNHASHED = "packaging"
FIXTURES = Path(__file__).parent / "fixtures"
WHEEL = "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
OWN_BACKEND = 'requires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
FETCHED_BACKEND = 'requires = ["demo_backend"]\nbuild-backend = "demo_backend"\n'


def _published(path: Path, content: io.BytesIO) -> str:
    data = content.getvalue()
    path.write_bytes(data)
    return f"--hash=sha256:{hashlib.sha256(data).hexdigest()}"


def _wheel(directory: Path, name: str, needs: str, code: str) -> str:
    info = f"{name}-1.0.dist-info"
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr(f"{name}.py", code)
        archive.writestr(f"{info}/METADATA", METADATA.format(name) + needs)
        archive.writestr(f"{info}/WHEEL", WHEEL)
        archive.writestr(f"{info}/RECORD", "")
    return _published(directory / f"{name}-1.0-py3-none-any.whl", content)


def _source_archive(directory: Path, name: str, build_system: str) -> str:
    files = {
        "PKG-INFO": METADATA.format(name),
        "pyproject.toml": f"[build-system]\n{build_system}",
        "WHEEL": WHEEL,
        "backend.py": read_text(str(FIXTURES / "_own_backend.py")),
    }
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as archive:
        for file_name, text in files.items():
            member = tarfile.TarInfo(f"{name}-1.0/{file_name}")
            member.size = len(text)
            archive.addfile(member, io.BytesIO(text.encode()))
    return _published(directory / f"{name}-1.0.tar.gz", content)


def _requirement_lines(index: Path) -> dict[str, list[str]]:
    tool = _wheel(index, "demo_tool", "Requires-Dist: demo_lib\n", "")
    lib = _wheel(index, "demo_lib", "", "")
    source = _source_archive(index, "demo_source", OWN_BACKEND)
    tooled = _source_archive(index, "demo_tooled", FETCHED_BACKEND)
    traced = read_text(str(FIXTURES / "_traced_backend.py"))
    _wheel(index, "demo_backend", "", traced)
    _wheel(index, UNHASHED, "", "")
    return {
        "hashed": [f"demo_tool==1.0 {tool}", f"demo_lib==1.0 {lib}"],
        "no_hash": [f"demo_tool==1.0 {tool}", "demo_lib==1.0"],
        "no_hash_at_all": ["demo_tool==1.0", "demo_lib==1.0"],
        "unlisted_dependency": [f"demo_tool==1.0 {tool}"],
        "wrong_hash": [f"demo_tool==1.0 {lib}", f"demo_lib==1.0 {lib}"],
        "source_archive": [f"demo_source==1.0 {source}"],
        "build_tool": ["--no-binary demo_tooled", f"demo_tooled==1.0 {tooled}"],
        "address": [f"demo_tooled @ file://{index}/demo_tooled-1.0.tar.gz {tooled}"],
        "relative_environment": [f"demo_lib==1.0 {lib}"],
        "package_too": [f"demo_lib==1.0 {lib}"],
        BARE: [f"demo_lib==1.0 {lib}"],
        UPGRADED: [f"demo_lib==1.0 {lib}"],
    }


def _role_tasks(file_name: str) -> list[dict]:
    """
    Args:
        file_name: the task file of the role.

    Returns:
        its tasks without the pause between two tries, without the packages of
        the distribution, which the machine running the test brings along, and
        without the flag that lets the preparation run only once.
    """
    return [
        {**task, "delay": 0} if "delay" in task else task
        for task in load_yaml_any(str(TASKS / file_name))
        if not {"package_install", "include_role"} & set(task)
        and task.get("include_tasks") != "utils/once/flag.yml"
    ]


def _play(tasks: Path, workdir: Path) -> dict:
    changed = "{{ sys_pip_install_requirements_result.changed }}"
    install = {"ansible.builtin.include_tasks": str(tasks)}
    return {
        "hosts": "all",
        "gather_facts": False,
        "tasks": [
            {
                "name": "Install the requirements file twice",
                "block": [
                    install,
                    {"ansible.builtin.set_fact": {"first_changed": changed}},
                    install,
                    {"ansible.builtin.set_fact": {"second_changed": changed}},
                ],
                "rescue": [
                    {
                        "ansible.builtin.set_fact": {
                            "failure": "{{ ansible_failed_result.stderr | default(ansible_failed_result.msg) }}",
                            "tries": "{{ ansible_failed_result.attempts | default(1) }}",
                        }
                    }
                ],
            },
            {
                "name": "Report the outcome",
                "ansible.builtin.copy": {
                    "content": (
                        "{{ {'first': first_changed | default(None),"
                        " 'second': second_changed | default(None),"
                        " 'tries': tries | default(None),"
                        " 'failure': failure | default('')} | to_json }}"
                    ),
                    "dest": f"{workdir}/{{{{ inventory_hostname }}}}.json",
                    "mode": "0644",
                },
            },
        ],
    }


def _host(workdir: Path, index: Path, name: str, lines: list[str]) -> dict:
    further = {
        "relative_environment": {"virtualenv_path": f"venv/{name}"},
        "package_too": {"package_name": "demo_tool"},
        BARE: {"ansible_python_interpreter": str(workdir / BARE / "bin/python")},
    }
    requirements = workdir / f"{name}.txt"
    requirements.write_text(
        "\n".join(["--no-index", f"--find-links {index}", *lines]) + "\n"
    )
    return {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
        "global_install": False,
        "requirements_file": str(requirements),
        "virtualenv_path": str(workdir / "venv" / name),
        **further.get(name, {}),
    }


def _run(workdir: Path) -> dict[str, dict]:
    """Install every requirements file into its own environment, twice.

    Args:
        workdir: an empty directory for the packages, the plays and the results.

    Returns:
        per case whether each run changed something, how it failed after how
        many tries, and which demo modules the environment holds afterwards.
        Under ``TRACE`` whether the build tool without a hash ever ran, under
        ``UNHASHED`` whether the bare interpreter got that package.

    Raises:
        RuntimeError: when ansible-playbook exits non-zero.
    """
    index = workdir / "index"
    index.mkdir()
    cases = _requirement_lines(index)
    (workdir / "tasks").mkdir()
    subprocess.run([sys.executable, "-m", "venv", str(workdir / BARE)], check=True)
    old = workdir / "venv" / UPGRADED
    subprocess.run([sys.executable, "-m", "venv", str(old)], check=True)
    next((old / "lib").glob("python*")).rename(old / "lib/python3.0")
    for file_name in TASK_FILES:
        dump_yaml(workdir / "tasks" / file_name, _role_tasks(file_name))
    dump_yaml(workdir / "play.yml", [_play(workdir / ROLE_FILE_TASKS_MAIN, workdir)])
    hosts = {name: _host(workdir, index, name, lines) for name, lines in cases.items()}
    dump_yaml(workdir / "inventory.yml", {"all": {"hosts": hosts}})
    result = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(workdir / "inventory.yml"),
            str(workdir / "play.yml"),
        ],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_LOCAL_TEMP": str(workdir / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(workdir / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
            TRACE: str(index / TRACE),
            "PIP_NO_INDEX": "1",
            "PIP_FIND_LINKS": str(index),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    outcome = {
        name: {
            **json.loads(read_text(str(workdir / f"{name}.json"))),
            "installed": sorted(
                path.stem
                for path in (workdir / "venv" / name).glob(
                    "lib/python*/site-packages/demo_*.py"
                )
            ),
        }
        for name in cases
    }
    unhashed = (workdir / BARE).glob(f"lib/python*/site-packages/{UNHASHED}*")
    return {
        **outcome,
        TRACE: {"ran": (index / TRACE).exists()},
        UNHASHED: {"fetched": any(unhashed)},
    }


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestRequirementsWithHashes(unittest.TestCase):
    outcome: ClassVar[dict[str, dict]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cls.outcome = _run(Path(tmp))

    def test_hashed_packages_are_installed_once(self) -> None:
        self.assertEqual(
            self.outcome["hashed"],
            {
                "first": True,
                "second": False,
                "tries": None,
                "failure": "",
                "installed": ["demo_lib", "demo_tool"],
            },
        )

    def test_a_missing_or_wrong_hash_stops_the_whole_install(self) -> None:
        for case in ("no_hash", "no_hash_at_all", "unlisted_dependency", "wrong_hash"):
            with self.subTest(case=case):
                self.assertRegex(self.outcome[case]["failure"], "(?i)hash")
                self.assertEqual(self.outcome[case]["installed"], [])
                self.assertEqual(int(self.outcome[case]["tries"]), 1)

    def test_a_source_archive_is_not_built(self) -> None:
        self.assertIn("demo_source", self.outcome["source_archive"]["failure"])
        self.assertEqual(self.outcome["source_archive"]["installed"], [])

    def test_no_build_tool_runs_without_a_hash(self) -> None:
        for case in ("build_tool", "address"):
            with self.subTest(case=case):
                self.assertIn("demo_backend", self.outcome[case]["failure"])
                self.assertEqual(self.outcome[case]["installed"], [])
        self.assertEqual(self.outcome[TRACE], {"ran": False})

    def test_an_interpreter_without_packaging_gets_none_without_a_hash(self) -> None:
        self.assertEqual(self.outcome[BARE]["failure"], "")
        self.assertEqual(self.outcome[BARE]["installed"], ["demo_lib"])
        self.assertEqual(self.outcome[UNHASHED], {"fetched": False})

    def test_an_environment_of_an_older_interpreter_is_repaired(self) -> None:
        self.assertEqual(self.outcome[UPGRADED]["failure"], "")
        self.assertEqual(self.outcome[UPGRADED]["installed"], ["demo_lib"])

    def test_only_an_own_environment_and_no_second_package_is_accepted(self) -> None:
        for case in ("relative_environment", "package_too"):
            with self.subTest(case=case):
                self.assertIn("virtualenv_path", self.outcome[case]["failure"])
                self.assertEqual(self.outcome[case]["installed"], [])


if __name__ == "__main__":
    unittest.main()
