# covers: roles/test-e2e-playwright/tasks/**

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

RUN_ONE = PROJECT_ROOT / "roles/test-e2e-playwright/tasks/02_run_one.yml"
PASS_FILE = "03_run_pass.yml"
APP = "web-app-probe"
CANONICAL = "probe.example.org"
ONION = f"probe.{'a' * 56}.onion"

LOOKUP = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{answer!r}]
"""

FILTER = """class FilterModule:
    def filters(self):
        return {"network_of": lambda domain: "tor"}
"""

PASS = """---
- name: Render the settings of the pass
  ansible.builtin.copy:
    dest: "{{ playbook_dir }}/seen.txt"
    content: "{{ domain }}"
    mode: "0600"
  vars:
    domain: "{{ _playwright_pass_domain }}"
"""


def _seen_domain(workdir: Path) -> str:
    """Run the runner's own include of a pass after a tested role leaked its domain.

    Args:
        workdir: an empty directory that becomes the playbook directory.

    Returns:
        The ``domain`` a task of the pass renders with.
    """
    include = next(
        task
        for task in load_yaml_any(str(RUN_ONE))
        if task.get("ansible.builtin.include_tasks") == PASS_FILE
    )
    plugins = workdir / "lookup_plugins"
    plugins.mkdir()
    for name, answer in (
        ("domain", CANONICAL),
        ("domains", {APP: [CANONICAL, ONION]}),
        ("network_siblings", [CANONICAL, ONION]),
    ):
        (plugins / f"{name}.py").write_text(LOOKUP.format(answer=answer))
    (workdir / "filter_plugins").mkdir()
    (workdir / "filter_plugins" / "network_of.py").write_text(FILTER)
    (workdir / PASS_FILE).write_text(PASS)
    (workdir / "role_vars.yml").write_text(f"---\ndomain: {CANONICAL}\n")
    play = {
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "application_id": APP,
            "_playwright_reports_dir": "reports",
            "_playwright_network_picks": {APP: ONION},
        },
        "tasks": [{"ansible.builtin.include_vars": "role_vars.yml"}, include],
    }
    dump_yaml(workdir / "play.yml", [play])
    result = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", "play.yml"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return read_text(str(workdir / "seen.txt"))


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestPlaywrightPassDomain(unittest.TestCase):
    def test_a_pass_sees_its_own_vhost_after_a_tested_role_set_domain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_seen_domain(Path(tmp)), ONION)


if __name__ == "__main__":
    unittest.main()
