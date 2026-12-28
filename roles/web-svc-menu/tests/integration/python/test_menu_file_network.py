# covers: roles/web-svc-menu/tasks/** roles/web-svc-menu/vars/** tasks/utils/load/** tasks/utils/setup/**

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

ROLE = "web-svc-menu"
ANCHOR = "web-svc-cdn"
ROLE_ROOT = Path(PROJECT_ROOT) / "roles" / ROLE

ECHO_CONSUMER = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [self._templar.template(variables["application_id"])]
"""

CDN = """from pathlib import Path

from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        folder = Path(variables["playbook_dir"]) / "cdn" / terms[0]
        folder.mkdir(parents=True, exist_ok=True)
        return [{"role": {"release": {"js": str(folder), "css": str(folder)}}}]
"""

EMPTY = """from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [{"menu": []}]
"""

DOCUMENT = """class FilterModule:
    def filters(self):
        return {
            "menu_bar_document": lambda entries, catalogue, logo, home, *_: {
                "entries": entries,
                "home": home,
            }
        }
"""

WRITE = """from pathlib import Path

from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        Path(self._task.args["dest"]).write_text(self._task.args["content"])
        return {"changed": True}
"""

ENTRY = """---
- include_tasks: _menu_file.yml
  vars:
    menu_network: {network: tor}
"""

PLAYBOOK = f"""---
- hosts: web-app-dashboard
  gather_facts: false
  connection: local
  vars:
    portfolio_menu_categories: {{}}
    service_provider: {{contact: {{}}, platform: {{logo: ""}}}}
  tasks:
    - include_role:
        name: {ROLE}
      vars:
        application_id: {ROLE}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _menu_document(workdir: Path) -> dict[str, str]:
    """Load the menu role the way the role loaders do and read the file it writes.

    Args:
        workdir: an empty directory that becomes the playbook directory.

    Returns:
        The document of the Tor menu file; each link names its consumer.
    """
    role = workdir / "roles" / ROLE
    _write(role / ROLE_FILE_TASKS_MAIN, ENTRY)
    _write(role / ROLE_FILE_VARS_MAIN, read_text(str(ROLE_ROOT / ROLE_FILE_VARS_MAIN)))
    for source in (ROLE_ROOT / "tasks").glob("_menu_*.yml"):
        _write(role / "tasks" / source.name, read_text(str(source)))
    for name in ("menu_entries", "landing_url"):
        _write(workdir / "lookup_plugins" / f"{name}.py", ECHO_CONSUMER)
    for name in (
        "docker_cards",
        "docker_cards_grouped",
        "menu_catalogue",
        "network_url",
        "tls",
    ):
        _write(workdir / "lookup_plugins" / f"{name}.py", EMPTY)
    _write(workdir / "lookup_plugins" / "cdn.py", CDN)
    _write(workdir / "filter_plugins" / "menu_bar_document.py", DOCUMENT)
    _write(workdir / "action_plugins" / "stack_host_copy.py", WRITE)
    _write(workdir / "library" / "stack_host_copy.py", "")
    _write(workdir / "inventory.ini", "[web-app-dashboard]\nlocalhost\n")
    _write(workdir / "play.yml", PLAYBOOK)
    result = subprocess.run(
        ["ansible-playbook", "-i", "inventory.ini", "play.yml"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ansible-playbook failed\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    written = read_text(str(workdir / "cdn" / ROLE / "menu-tor.js"))
    return json.loads(written.partition("=")[2].rstrip(";\n"))


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestMenuFileNetwork(unittest.TestCase):
    def test_a_loaded_menu_role_resolves_its_links_as_the_owner_of_the_vhost(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            document = _menu_document(Path(tmp))
        self.assertEqual(document, {"entries": ANCHOR, "home": ANCHOR})


if __name__ == "__main__":
    unittest.main()
