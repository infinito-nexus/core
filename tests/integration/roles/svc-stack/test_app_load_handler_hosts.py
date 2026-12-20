from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_HANDLERS_MAIN, ROLE_FILE_TASKS_MAIN

from .test_app_load_domain import APP_LOAD, STUB_CARRIER
from .test_stack_entry import _write

SHARED = "probe-shared"
SERVICES = {"probe-svc-a": "host-a", "probe-svc-b": "host-b"}

BLOCK_GATED_LOAD = """---
- name: Load the role on its hosts
  when: groups[load_app_id] is not defined or inventory_hostname in groups[load_app_id]
  block:
    - name: Load the role
      ansible.builtin.include_role:
        name: "{{ load_app_id }}"
      vars:
        application_id: "{{ load_app_id }}"
"""

STUB_DOMAINS_LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{}]
"""

SERVICE_TASKS = f"""---
- name: Include the shared role once per host
  ansible.builtin.include_role:
    name: {SHARED}
  when: run_once_probe_shared is not defined
"""

SHARED_TASKS = """---
- name: Mark the shared role as run
  ansible.builtin.set_fact:
    run_once_probe_shared: true
"""

SHARED_HANDLERS = """---
- name: Record the restart
  ansible.builtin.copy:
    dest: "{{ report_dir }}/{{ inventory_hostname }}"
    content: restarted
    mode: "0644"
  listen: probe-restart
"""

PLAYBOOK = f"""---
- name: Load each service on its own host, then notify the shared handler everywhere
  hosts: all
  gather_facts: false
  connection: local
  vars:
    DEBUG: false
    STACK_ENTRY_PENDING: false
  tasks:
    - name: Load every service the way sys-service-loader does
      ansible.builtin.include_tasks: "{APP_LOAD}"
      loop: {sorted(SERVICES)}
      loop_control:
        loop_var: load_app_id

    - name: Change the configuration the shared handler restarts
      ansible.builtin.command: "true"
      changed_when: true
      notify: probe-restart
"""


def _inventory() -> str:
    lines = ["all:", "  children:"]
    for service, host in sorted(SERVICES.items()):
        lines += [f"    {service}:", "      hosts:", f"        {host}:"]
    return "\n".join(lines) + "\n"


def restarted_hosts(app_load: str) -> set[str]:
    """Args:
        app_load: the text of tasks/utils/load/app.yml under test.

    Returns:
        the hosts whose notified handler ran.

    Raises:
        RuntimeError: when ansible-playbook exits non-zero.
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        _write(workdir / APP_LOAD, app_load)
        for service in SERVICES:
            _write(workdir / "roles" / service / ROLE_FILE_TASKS_MAIN, SERVICE_TASKS)
        _write(workdir / "roles" / SHARED / ROLE_FILE_TASKS_MAIN, SHARED_TASKS)
        _write(workdir / "roles" / SHARED / ROLE_FILE_HANDLERS_MAIN, SHARED_HANDLERS)
        _write(workdir / "lookup/domains.py", STUB_DOMAINS_LOOKUP)
        _write(workdir / "action/applications_carrier.py", STUB_CARRIER)
        _write(workdir / "inventory.yml", _inventory())
        _write(workdir / "play.yml", PLAYBOOK)
        report = workdir / "report"
        report.mkdir()
        env = {
            **os.environ,
            "ANSIBLE_ROLES_PATH": str(workdir / "roles"),
            "ANSIBLE_LOOKUP_PLUGINS": f"{workdir / 'lookup'}:{PROJECT_ROOT / 'plugins/lookup'}",
            "ANSIBLE_ACTION_PLUGINS": str(workdir / "action"),
        }
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(workdir / "inventory.yml"),
                str(workdir / "play.yml"),
                "-e",
                f"report_dir={report}",
                "-e",
                f"ansible_python_interpreter={sys.executable}",
            ],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            )
        return {path.name for path in report.iterdir()}


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestAppLoadHandlerHosts(unittest.TestCase):
    observed: ClassVar[dict[str, set[str]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.observed = {
            "block": restarted_hosts(BLOCK_GATED_LOAD),
            "real": restarted_hosts(read_text(str(PROJECT_ROOT / APP_LOAD))),
        }

    def test_a_block_gate_silences_the_handler_on_the_earlier_host(self) -> None:
        self.assertEqual(
            self.observed["block"],
            {SERVICES["probe-svc-b"]},
            "the block-gated loader must reproduce the skipped restart, or the "
            "real loader's case proves nothing",
        )

    def test_the_loader_runs_the_handler_on_every_notified_host(self) -> None:
        self.assertEqual(self.observed["real"], set(SERVICES.values()))


if __name__ == "__main__":
    unittest.main()
