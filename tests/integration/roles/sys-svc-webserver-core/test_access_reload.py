from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

TASKS = Path("roles/sys-svc-webserver-core/tasks/utils/access")
ACCESS_CONF = TASKS / "conf.yml"
COPIED = (
    Path("group_vars/all/09_access.yml"),
    ACCESS_CONF,
    TASKS / "live_subnets.yml",
)
HOSTS = {"edge-1": "svc-prx-openresty", "edge-2": "svc-prx-openresty", "app-1": "apps"}
DELEGATED = """---
- name: Render access.conf for an app host, as the late front batch does
  hosts: app-1
  gather_facts: false
  tasks:
    - name: Render on the edge host
      ansible.builtin.include_tasks:
        file: "{{ lookup('path_absolute', 'roles/sys-svc-webserver-core/tasks/utils/access/conf.yml') }}"
        apply:
          delegate_to: "{{ ACCESS_EDGE_HOST }}"
          run_once: true
"""
DIRECT = """---
- name: Render access.conf on every OpenResty host, as manager_setup.yml does
  hosts: svc-prx-openresty
  gather_facts: false
  tasks:
    - name: Render on the play host
      ansible.builtin.include_tasks: "{{ lookup('path_absolute', 'roles/sys-svc-webserver-core/tasks/utils/access/conf.yml') }}"
"""
STUB_RENDER = """from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        return {"changed": True}
"""
STUB_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{RESULT}]
"""
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def interpreter(workdir: Path, host: str) -> Path:
    """
    Args:
        workdir: the playbook directory.
        host: the inventory host.

    Returns:
        A Python wrapper that marks every command the host's connection runs.
    """
    wrapper = workdir / "bin" / f"python-{host}"
    wrapper.symlink_to(FIXTURES / "python.sh")
    return wrapper


def reloads(
    playbook: str,
    *,
    reload_stderr: str = "",
    swarm: bool = False,
    reload_task_edit=None,
) -> tuple[subprocess.CompletedProcess, set[str]]:
    """
    Args:
        playbook: the play that includes access/conf.yml.
        reload_stderr: what a failing ``container exec`` into OpenResty prints;
            empty for a reload that succeeds.
        swarm: whether the deploy runs in swarm.
        reload_task_edit: a function rewriting access/conf.yml.

    Returns:
        The finished run and the hosts whose connection ran ``openresty -s reload``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        for relative in COPIED:
            (workdir / relative).parent.mkdir(parents=True, exist_ok=True)
            text = read_text(str(PROJECT_ROOT / relative))
            if reload_task_edit and relative == ACCESS_CONF:
                text = reload_task_edit(text)
            (workdir / relative).write_text(text, encoding="utf-8")
        for folder in ("bin", "action", "lookup"):
            (workdir / folder).mkdir()
        (workdir / "action/stack_host_template.py").write_text(
            STUB_RENDER, encoding="utf-8"
        )
        (workdir / "lookup/nginx.py").write_text(
            STUB_LOOKUP.replace("{RESULT}", "'/etc/nginx/maps'"), encoding="utf-8"
        )
        (workdir / "lookup/container_address.py").write_text(
            STUB_LOOKUP.replace("{RESULT}", "'openresty'"), encoding="utf-8"
        )
        (workdir / "bin/container").symlink_to(FIXTURES / "container.sh")
        groups: dict[str, list[str]] = {}
        for host, group in HOSTS.items():
            groups.setdefault(group, []).append(
                f"{host} ansible_connection=local "
                f"ansible_python_interpreter={interpreter(workdir, host)}"
            )
        (workdir / "inventory.ini").write_text(
            "".join(
                f"[{group}]\n" + "\n".join(lines) + "\n"
                for group, lines in groups.items()
            ),
            encoding="utf-8",
        )
        (workdir / "play.yml").write_text(playbook, encoding="utf-8")
        (workdir / "extra.json").write_text(
            json.dumps(
                {"IS_SWARM_MODE": swarm, "IS_STACK_HOST": True, "STACK_HOST": "edge-1"}
            ),
            encoding="utf-8",
        )
        log = workdir / "container.log"
        env = {
            **os.environ,
            "ANSIBLE_ACTION_PLUGINS": str(workdir / "action"),
            "ANSIBLE_LOOKUP_PLUGINS": f"{workdir / 'lookup'}:{PROJECT_ROOT / 'plugins/lookup'}",
            "ANSIBLE_FILTER_PLUGINS": str(PROJECT_ROOT / "plugins/filter"),
            "PYTHONPATH": str(PROJECT_ROOT),
            "PATH": f"{workdir / 'bin'}:{os.environ['PATH']}",
            "STUB_PYTHON": sys.executable,
            "STUB_CONTAINER_LOG": str(log),
            "STUB_RELOAD_STDERR": reload_stderr,
        }
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(workdir / "inventory.ini"),
                str(workdir / "play.yml"),
                "-e",
                f"@{workdir / 'extra.json'}",
            ],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        lines = read_text(str(log)).splitlines() if log.exists() else []
        return result, {
            line.split(" ", 1)[0] for line in lines if "openresty -s reload" in line
        }


def ignoring_the_delegation(text: str) -> str:
    """
    Args:
        text: the task file.

    Returns:
        access/conf.yml with its reload pinned to the play host.
    """
    edited = text.replace(
        "  register: access_conf_reload\n",
        '  register: access_conf_reload\n  delegate_to: "{{ inventory_hostname }}"\n',
    )
    if edited == text:
        raise AssertionError("the reload task of access/conf.yml was not found")
    return edited


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestAccessReload(unittest.TestCase):
    def test_an_app_host_play_reloads_the_edge_that_got_the_file(self) -> None:
        result, reloaded = reloads(DELEGATED)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(reloaded, {"edge-1"})

    def test_the_reload_check_catches_a_reload_on_the_play_host(self) -> None:
        result, reloaded = reloads(DELEGATED, reload_task_edit=ignoring_the_delegation)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(reloaded, {"app-1"})

    def test_every_edge_reloads_the_file_it_got(self) -> None:
        result, reloaded = reloads(DIRECT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(reloaded, {"edge-1", "edge-2"})

    def test_a_missing_openresty_beside_a_new_file_fails_the_deploy(self) -> None:
        for stderr in (
            "Error response from daemon: No such container: openresty",
            "service openresty has no task bound to a container on this node",
        ):
            for swarm in (False, True):
                with self.subTest(stderr=stderr, swarm=swarm):
                    result, _ = reloads(DELEGATED, reload_stderr=stderr, swarm=swarm)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("did not reload", result.stdout)

    def test_a_stopped_openresty_reads_the_file_when_it_starts(self) -> None:
        result, _ = reloads(
            DELEGATED, reload_stderr="Error: container openresty is not running"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
