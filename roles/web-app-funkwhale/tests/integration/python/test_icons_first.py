# covers: roles/web-app-funkwhale/tasks/main.yml roles/web-app-funkwhale/vars/main.yml roles/web-app-funkwhale/files/iconify/** plugins/action/stack_host_copy.py
from __future__ import annotations

import shutil
import tempfile
import unittest
from itertools import takewhile
from pathlib import Path

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import play_with_fake_container
from utils.cache.files import iter_project_files
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-funkwhale"
ICONS = ROLE / "files" / "iconify"
ACTIVATE = {"name": "svc-stack", "tasks_from": "consumer.yml"}


def _icons() -> set[str]:
    """Returns:
    The files of the role below its icon folder, as paths relative to it.
    """
    below = ICONS.relative_to(PROJECT_ROOT).as_posix()
    return {
        str(Path(path).relative_to(ICONS))
        for path in iter_project_files(globs=(f"{below}/**",))
    }


def _icons_when_the_script_goes_live() -> set[str]:
    """Returns:
    The icons the CDN holds at the moment the stack serves the vhost, whose
    script names them.
    """
    tasks = load_yaml_any(ROLE / ROLE_FILE_TASKS_MAIN)
    steps = list(takewhile(lambda task: task.get("include_role") != ACTIVATE, tasks))
    steps.append(next(task for task in tasks if task.get("include_role") == ACTIVATE))
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        cdn, live = base / "cdn" / "iconify", base / "live"
        (base / "files").mkdir()
        (base / "files" / "iconify").symlink_to(ICONS)
        consumer = base / "roles" / "svc-stack" / "tasks" / "consumer.yml"
        consumer.parent.mkdir(parents=True)
        keep = ["cp", "-a", "{{ cdn_folder }}", str(live)]
        dump_yaml(consumer, [{"ansible.builtin.command": {"argv": keep}}])
        cdn.parent.mkdir()
        run = play_with_fake_container(
            base,
            Path("/bin/true"),
            steps,
            {
                "application_id": "web-app-funkwhale",
                "cdn_folder": str(cdn.parent),
                "FUNKWHALE_ICONS_DIR": str(cdn),
                "IS_STACK_HOST": True,
            },
        )
        if run["rc"] != 0:
            raise RuntimeError(run["output"])
        return {icon for icon in _icons() if (live / "iconify" / icon).is_file()}


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestIconsFirst(unittest.TestCase):
    def test_the_cdn_holds_every_icon_before_the_script_that_names_them_is_live(
        self,
    ) -> None:
        self.assertIn("mdi.json", _icons())
        self.assertEqual(_icons(), _icons_when_the_script_goes_live())


if __name__ == "__main__":
    unittest.main()
