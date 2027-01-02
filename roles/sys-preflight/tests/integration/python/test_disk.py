# covers: roles/sys-preflight/tasks/disk.yml roles/sys-preflight/tasks/room.yml roles/sys-svc-compose/files/shell/prune.sh roles/sys-svc-compose/meta/services.yml
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

COMPOSE_SERVICES = PROJECT_ROOT / "roles/sys-svc-compose" / ROLE_FILE_META_SERVICES
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FULL = {"used": 92, "free_mib": 12200}
ROOMY = {"used": 78, "free_mib": 31000}
FAKE_CONTAINER = """\
#!{python}
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
if args[0] == "info":
    print('"/var/lib/docker"' if "json" in args[-1] else "/var/lib/docker")
elif "prune" in args:
    with (base / "prunes").open("a") as prunes:
        prunes.write(" ".join(args[:2]) + "\\n")
"""
FAKE_DF = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
disk = json.loads((base / "disk").read_text())
state = disk["after" if (base / "prunes").read_text() else "before"]
if "-P" in sys.argv:
    if len(disk["settling"]) > 0 and (base / "prunes").read_text():
        state = disk["settling"].pop(0)
        (base / "disk").write_text(json.dumps(disk))
    print("Filesystem 1024-blocks Used Available Capacity Mounted on")
    for _ in sys.argv[sys.argv.index("--") + 1 :]:
        print("/dev/root 1 1", state["free_mib"] * 1024, f"{state['used']}%", "/")
else:
    print("Avail")
    print(f"{state['free_mib']}M")
"""


def _check(
    *,
    before: dict[str, int],
    after: dict[str, int],
    settling: tuple[dict[str, int], ...] = (),
    constrained: bool = True,
    second_deploy: bool = True,
    tasks_from: str = "disk.yml",
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Args:
        before: used percent and free MiB of the disk when the check starts.
        after: the same once a prune ran.
        settling: what the first measurements after the prune still see.
        constrained: STORAGE_CONSTRAINED of the deploy.
        second_deploy: DEPLOY_IS_UPDATE of the deploy.
        tasks_from: task file of sys-preflight that runs.

    Returns:
        The finished playbook run and the prunes the container CLI answered.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "bin").mkdir()
        (base / "roles").symlink_to(PROJECT_ROOT / "roles")
        (base / "prunes").touch()
        (base / "disk").write_text(
            json.dumps({"before": before, "after": after, "settling": settling}),
            encoding="utf-8",
        )
        for name, source in (("container", FAKE_CONTAINER), ("df", FAKE_DF)):
            fake = base / "bin" / name
            fake.write_text(
                source.replace("{python}", sys.executable), encoding="utf-8"
            )
            fake.chmod(0o755)
        dump_yaml(
            base / "play.yml",
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "tasks": [
                        {
                            "ansible.builtin.include_role": {
                                "name": "sys-preflight",
                                "tasks_from": tasks_from,
                            }
                        }
                    ],
                }
            ],
        )
        extra = {
            "STORAGE_CONSTRAINED": constrained,
            "DEPLOY_IS_UPDATE": second_deploy,
            "CONTAINER_PRUNE_KEEP_LABEL": "nexus.infinito.prune=keep",
            "SYS_PREFLIGHT_PRUNE": load_yaml_any(str(COMPOSE_SERVICES))["svc-compose"][
                "prune"
            ],
            "SYS_PREFLIGHT_SETTLE": {"retries": 2, "delay": 0},
            "SIZE_PERCENT_MAXIMUM_DISK_USAGE": 90,
            "SIZE_GB_MINIMUM_DISK_FREE": 20,
            "preflight_container_cli": {"stat": {"exists": True}},
            "preflight_disk_paths": ["/", "/var/lib/docker"],
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        env = {
            **os.environ,
            "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
        }
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                "localhost,",
                str(base / "play.yml"),
                "-e",
                json.dumps(extra),
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return result, read_text(str(base / "prunes")).splitlines()


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestDisk(unittest.TestCase):
    def test_the_second_deploy_passes_once_the_prune_made_room(self) -> None:
        result, prunes = _check(before=FULL, after=ROOMY)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("container prune", prunes)
        self.assertIn("image prune", prunes)

    def test_the_second_deploy_still_fails_when_the_prune_makes_no_room(self) -> None:
        result, prunes = _check(before=FULL, after=FULL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("92 % full", result.stdout)
        self.assertIn("image prune", prunes)

    def test_the_second_deploy_waits_for_room_the_prune_hands_back_late(self) -> None:
        for settling, passes in (((FULL, FULL), True), ((FULL,) * 3, False)):
            with self.subTest(measurements=len(settling)):
                result, _ = _check(before=FULL, after=ROOMY, settling=settling)
                self.assertEqual(result.returncode == 0, passes, result.stdout)
                self.assertEqual("92 % full" in result.stdout, not passes)

    def test_the_log_names_the_room_before_and_after_the_prune_and_at_the_check(
        self,
    ) -> None:
        for after in (ROOMY, FULL):
            with self.subTest(after=after):
                result, _ = _check(before=FULL, after=after)
                figures = [
                    result.stdout.find(figure)
                    for figure in (
                        f"Free before the prune: / {FULL['free_mib']} MiB",
                        f"Free after the prune: / {after['free_mib']} MiB",
                        f"{after['free_mib'] * 1024} {after['used']}% /",
                    )
                ]
                self.assertNotIn(-1, figures, result.stdout)
                self.assertEqual(figures, sorted(figures), result.stdout)

    def test_a_host_with_room_keeps_its_docker_data(self) -> None:
        result, prunes = _check(before=ROOMY, after=ROOMY)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(prunes, [])

    def test_a_deploy_missing_either_switch_fails_and_prunes_nothing(self) -> None:
        for switches in ({"constrained": False}, {"second_deploy": False}):
            with self.subTest(**switches):
                result, prunes = _check(before=FULL, after=ROOMY, **switches)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("92 % full", result.stdout)
                self.assertEqual(prunes, [])

    def test_room_is_made_in_any_deploy_of_a_host_short_of_storage(self) -> None:
        for before, constrained, pruned in (
            (FULL, True, True),
            (ROOMY, True, False),
            (FULL, False, False),
        ):
            with self.subTest(before=before, constrained=constrained):
                result, prunes = _check(
                    before=before,
                    after=ROOMY,
                    constrained=constrained,
                    second_deploy=False,
                    tasks_from="room.yml",
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual("image prune" in prunes, pruned)


if __name__ == "__main__":
    unittest.main()
