import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml

ROLE = "web-app-drupal"
OWN_DATABASE = "swarm with its own database"
MODES = ("compose", "swarm", OWN_DATABASE)
OLD_IMAGE = "drupal_custom:old"
NEW_IMAGE = "drupal_custom:new"
DUMP = "update/before-update.sql"
PROGRAM = """#!/usr/bin/env bash
set -euo pipefail
echo "$(basename "$0") $*" >>"${UPDATE_CALLS}"
case "$*" in
  *inspect*) [ -n "${UPDATE_RUNNING}" ] || { echo "Error: No such container" >&2; exit 1; }; echo "${UPDATE_RUNNING}" ;;
  *"service ps"*) [ "$(grep --count "service ps" "${UPDATE_CALLS}")" != 1 ] || echo "Starting 5 seconds ago"; echo "Shutdown 1 second ago" ;;
  "start drupal") exit "${UPDATE_START}" ;;
  *"infinito-drupal pending"*) [ "${UPDATE_PENDING}" != refused ] || exit 1; echo "${UPDATE_PENDING}" ;;
  *"infinito-drupal update"*) [ -z "${UPDATE_LEAVES}" ] || touch "${UPDATE_LEAVES}"; echo updated; exit "${UPDATE_EXIT}" ;;
esac
"""
STEPS = {
    "inspect": "inspect",
    "compose build": "build",
    "container stop": "stop",
    "=0": "stop",
    "_database=1": "database",
    "service ps": "wait",
    "infinito-drupal pending": "ask",
    "infinito-drupal update": "update",
    "container start": "start",
    "=3": "start",
    "handler compose-build": "rebuild",
    "handler compose-up": "deploy",
}
ASK = {"compose": ["ask"], "swarm": ["ask"], OWN_DATABASE: ["database", "ask"]}
OFFLINE = {
    "compose": ["stop", "update"],
    "swarm": ["stop", "wait", "wait", "update"],
    OWN_DATABASE: ["stop", "wait", "wait", "database", "update"],
}


@dataclass(frozen=True)
class Site:
    """
    Args:
        image: image the site runs, empty when there is no container and no service of it.
        pending: what the script answers when it is asked for pending updates, refused for an error.
        update_exit: exit status of the database updates.
        dump: before for a dump of an earlier deploy, after for one that this update leaves, or empty.
        start_exit: exit status of the start of the old site.
    """

    image: str
    pending: str
    update_exit: int
    dump: str
    start_exit: int


def _values(mode: str, work: Path) -> dict:
    database = {"mariadb": {"shared": mode != OWN_DATABASE}}
    return {
        "ansible_become": False,
        "ansible_python_interpreter": sys.executable,
        "application_id": ROLE,
        "applications": {ROLE: {"services": database}},
        "DEPLOYMENT_MODE": mode.split(maxsplit=1)[0],
        "DIR_COMPOSITIONS": f"{work}/compose/",
        "DRUPAL_IMAGE": NEW_IMAGE,
        "DRUPAL_IMAGE_TAG": "new",
        "DRUPAL_REPLICAS": 3,
        "DRUPAL_SERVICE": "drupal",
        "DRUPAL_UPDATE_ARGS": "--user www-data",
        "DRUPAL_UPDATE_DIR": str(work / "update"),
        "DRUPAL_UPDATE_MOUNT": "/update",
        "DRUPAL_UPDATE_SECONDS": 60,
        "DRUPAL_UPLOAD_MOUNT": "/php-upload.ini:/uploads.ini:ro",
        "DRUPAL_WEB_UID": os.getuid(),
        "IS_COMPOSE_MODE": mode == "compose",
        "IS_SWARM_MODE": mode != "compose",
    }


def _play(calls: Path) -> dict:
    update = {"name": ROLE, "tasks_from": "01_update.yml"}
    line = {"path": str(calls), "insertafter": "EOF"}
    return {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "tasks": [{"ansible.builtin.include_role": update}],
        "handlers": [
            {
                "name": name,
                "ansible.builtin.lineinfile": line | {"line": f"handler {name}"},
            }
            for name in ("compose-build", "compose-up")
        ],
    }


def _stand_ins(work: Path) -> Path:
    programs = work / "bin"
    programs.mkdir()
    for name in ("compose", "container"):
        program = programs / name
        program.write_text(PROGRAM)
        program.chmod(0o755)
    return programs


def _environment(work: Path, calls: Path, site: Site) -> dict[str, str]:
    return {
        **os.environ,
        "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
        "ANSIBLE_LOCAL_TEMP": str(work / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(work / "ansible-remote"),
        "ANSIBLE_ROLES_PATH": str(PROJECT_ROOT / "roles"),
        "PATH": f"{_stand_ins(work)}{os.pathsep}{os.environ['PATH']}",
        "UPDATE_CALLS": str(calls),
        "UPDATE_EXIT": str(site.update_exit),
        "UPDATE_LEAVES": str(work / DUMP) if site.dump == "after" else "",
        "UPDATE_PENDING": site.pending,
        "UPDATE_RUNNING": site.image,
        "UPDATE_START": str(site.start_exit),
    }


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestUpdate(unittest.TestCase):
    def deploy(self, mode: str, site: Site) -> tuple[int, list[str], str]:
        """
        Args:
            mode: one of MODES.
            site: what the deploy finds.

        Returns:
            Exit status of the play, the steps it took in their order, and its output.
        """
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            (work / "compose" / "drupal").mkdir(parents=True)
            (work / "update").mkdir()
            if site.dump == "before":
                (work / DUMP).touch()
            calls = work / "calls"
            calls.touch()
            playbook = work / "play.yml"
            dump_yaml(playbook, [_play(calls)])
            values = json.dumps(_values(mode, work))
            done = subprocess.run(
                ["ansible-playbook", "-i", "localhost,", str(playbook), "-e", values],
                cwd=PROJECT_ROOT,
                env=_environment(work, calls, site),
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            steps = [
                next(step for mark, step in STEPS.items() if mark in line)
                for line in calls.read_text().splitlines()  # nocheck: cache-read - tempdir log, written by the play under test
            ]
            return done.returncode, steps, done.stdout

    def assert_deploy(self, mode: str, site: Site, *steps: str) -> None:
        """
        Args:
            mode: one of MODES.
            site: what the deploy finds.
            steps: what a green deploy does, in its order.
        """
        code, taken, _ = self.deploy(mode, site)
        self.assertEqual((0, [*steps]), (code, taken))

    def test_a_new_image_with_database_updates_stops_the_site(self):
        for mode in MODES:
            with self.subTest(mode):
                site = Site(OLD_IMAGE, "pending", 0, "", 0)
                before = ("inspect", "build", *ASK[mode], *OFFLINE[mode])
                self.assert_deploy(mode, site, *before, "rebuild", "deploy")

    def test_updates_that_an_earlier_deploy_left_open_are_made_up_for(self):
        for mode in MODES:
            with self.subTest(mode):
                site = Site(NEW_IMAGE, "pending", 0, "", 0)
                before = ("inspect", *ASK[mode], *OFFLINE[mode])
                self.assert_deploy(mode, site, *before, "rebuild", "deploy")

    def test_a_new_image_without_database_updates_is_only_deployed(self):
        site = Site(OLD_IMAGE, "current", 0, "", 0)
        steps = ("inspect", "build", "ask", "rebuild", "deploy")
        self.assert_deploy("compose", site, *steps)

    def test_a_database_without_a_site_is_updated_before_its_first_start(self):
        site = Site("", "pending", 0, "", 0)
        steps = ("inspect", "build", "ask", "update", "rebuild", "deploy")
        self.assert_deploy("compose", site, *steps)

    def test_a_refused_update_leaves_the_old_site_running(self):
        for mode in MODES:
            with self.subTest(mode):
                site = Site(OLD_IMAGE, "refused", 0, "", 0)
                code, steps, _ = self.deploy(mode, site)
                self.assertNotEqual(0, code)
                self.assertEqual(["inspect", "build", *ASK[mode]], steps)

    def test_a_dump_of_an_earlier_deploy_stops_this_one_before_it_starts(self):
        for image in (NEW_IMAGE, ""):
            for mode in MODES:
                with self.subTest(mode, image=image):
                    site = Site(image, "pending", 0, "before", 0)
                    code, steps, output = self.deploy(mode, site)
                    self.assertNotEqual(0, code)
                    self.assertEqual([], steps)
                    self.assertIn(DUMP, output)

    def test_a_failed_update_starts_the_old_site_and_ends_the_deploy(self):
        for mode in MODES:
            with self.subTest(mode):
                site = Site(NEW_IMAGE, "pending", 1, "", 0)
                code, steps, output = self.deploy(mode, site)
                self.assertNotEqual(0, code)
                before = ["inspect", *ASK[mode], *OFFLINE[mode]]
                self.assertEqual([*before, "start"], steps)
                self.assertIn("runs unchanged", output)

    def test_a_failed_update_explains_itself_when_no_old_site_can_start(self):
        code, _, output = self.deploy("compose", Site("", "pending", 1, "", 1))
        self.assertNotEqual(0, code)
        self.assertIn("The database is as it was before", output)
        self.assertNotIn("runs unchanged", output)

    def test_the_site_stays_off_while_the_old_database_is_not_back(self):
        site = Site(NEW_IMAGE, "pending", 1, "after", 0)
        code, steps, _ = self.deploy("compose", site)
        self.assertNotEqual(0, code)
        self.assertEqual(["inspect", "ask", *OFFLINE["compose"]], steps)

    def test_a_current_site_is_only_asked(self):
        site = Site(NEW_IMAGE, "current", 0, "", 0)
        self.assert_deploy("compose", site, "inspect", "ask")

    def test_swarm_has_nothing_to_ask_before_its_service_exists(self):
        self.assert_deploy("swarm", Site("", "", 0, "", 0), "inspect")


if __name__ == "__main__":
    unittest.main()
