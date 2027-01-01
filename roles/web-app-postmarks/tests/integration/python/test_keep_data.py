# covers: roles/web-app-postmarks/**
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml

ROLE = "web-app-postmarks"
DOCKERFILE = PROJECT_ROOT / "roles" / ROLE / "files/Dockerfile"
STAND_IN = Path(__file__).with_name("fixtures") / "container.sh"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
SERVICE = "postmarks_postmarks"
FOLDER = "/app/.data"
COPIES = [
    f"n1: {SERVICE}.1.aaa (Running 3 days ago)",
    f"n2: {SERVICE}.2.bbb (Shutdown 2 days ago)",
]
WITHOUT_A_SERVER = f": {SERVICE}.3.ccc (Pending 5 minutes ago)"
LISTED = f"container service ps --no-trunc --format '{{{{.Node}}}}: {{{{.Name}}}}.{{{{.ID}}}} ({{{{.CurrentState}}}})' {SERVICE}"
STAGE = [
    {
        "ansible.builtin.include_role": {
            "name": ROLE,
            "tasks_from": "utils/stack/stage.yml",
        }
    }
]


class _Host:
    """A server with the containers and services an earlier deploy left.

    Args:
        root: an empty folder.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.old = root / ROLE / ".data"
        self.volume = root / "volume"
        self.mark = root / "node" / ROLE / "half-a-copy"
        (root / "bin").mkdir()
        (root / "bin/container").symlink_to(STAND_IN)
        (root / "service").mkdir()
        self.answer(ls=[], inspect=[], ps=[])
        (root / "mounts").write_text("")
        self.state("running")
        (root / "calls").write_text("")

    def answer(self, **lines: list[str]) -> None:
        """
        Args:
            lines: what each subcommand of ``container service`` prints.
        """
        for name, printed in lines.items():
            (self.root / "service" / name).write_text(
                "".join(f"{line}\n" for line in printed)
            )

    def bookmark(self, folder: Path, text: str) -> None:
        """
        Args:
            folder: the data of the old container, or the volume.
            text: the bookmark.
        """
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "bookmarks.db").write_text(text)

    def state(self, name: str) -> None:
        """
        Args:
            name: the state of the old container, as the engine names it.
        """
        (self.root / "state").write_text(f"{name}\n")

    def ended_by_a_reboot(self, *, is_half: bool, is_cleaned: bool = False) -> None:
        """
        Args:
            is_half: whether the guard was copying, or only looking.
            is_cleaned: whether the daily cleanup ran since then.
        """
        self.volume.mkdir(exist_ok=True)
        if is_half:
            self.mark.parent.mkdir(parents=True)
            self.mark.touch()
        if not is_cleaned:
            folder = self.root / f"{ROLE}-looking"
            folder.mkdir()
            (folder / ".data").symlink_to(self.volume)

    def owner_on_the_volume(self, number: int) -> None:
        """
        Args:
            number: the user and the group of every file on the volume.
        """
        (self.root / "owner").write_text(f"{number}\n")

    def fail(self, *subcommands: str) -> None:
        """
        Args:
            subcommands: those of ``container`` that fail from now on.
        """
        (self.root / "broken").write_text("".join(f"{name}\n" for name in subcommands))

    def calls(self) -> list[str]:
        return read_text(str(self.root / "calls")).splitlines()

    def deploy(self, mode: str, *, is_beside: bool = False) -> tuple[int, str]:
        """
        Args:
            mode: ``compose``, ``swarm`` or ``kubernetes``.
            is_beside: whether another server deploys the stack.

        Returns:
            The exit status of the stage and its output on one line.
        """
        dump_yaml(
            self.root / "play.yml",
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "tasks": STAGE,
                }
            ],
        )
        dump_yaml(
            self.root / "extra.yml",
            {
                "ansible_python_interpreter": sys.executable,
                "IS_COMPOSE_MODE": mode == "compose",
                "IS_SWARM_MODE": mode == "swarm",
                "IS_STACK_HOST": not is_beside,
                "STACK_HOST": "n1",
                "POSTMARKS_CONTAINER": ROLE,
                "POSTMARKS_SERVICE": SERVICE,
                "POSTMARKS_DATA_VOLUME": "postmarks_data",
                "POSTMARKS_DATA_DIR": FOLDER,
                "POSTMARKS_DATA_MARK": str(self.mark),
            },
        )
        played = [str(PLAYBOOK), "-i", "localhost,", str(self.root / "play.yml")]
        done = subprocess.run(
            [*played, "-e", f"@{self.root / 'extra.yml'}"],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_ROOT": str(self.root),
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(self.root / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(self.root / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.root / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, " ".join((done.stdout + done.stderr).split())


class _OnAHost(unittest.TestCase):
    def setUp(self) -> None:
        self.host = self.another_host()

    def another_host(self) -> _Host:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        return _Host(Path(scratch.name))


class TestCompose(_OnAHost):
    def assert_the_app_runs_on(self) -> None:
        self.assertTrue(self.host.old.parent.is_dir(), "the old container is gone")
        self.assertEqual("running\n", read_text(str(self.host.root / "state")))

    def assert_the_container_is_removed(self) -> None:
        self.assertFalse(self.host.old.parent.exists(), "it could save a bookmark")

    def assert_the_volume_holds(self, text: str) -> None:
        found = read_text(str(self.host.volume / "bookmarks.db"))
        self.assertEqual(text, found)

    def test_the_volume_holds_the_bookmarks_before_the_stack_starts(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        status, output = self.host.deploy("compose")
        self.assertEqual(0, status, output)
        self.assert_the_volume_holds("a bookmark")
        calls = self.host.calls()
        self.assertLess(
            calls.index(f"pause {ROLE}"),
            calls.index(f"cp {ROLE}:{FOLDER} -"),
            "a bookmark could arrive after the copy",
        )
        self.assertNotIn(f"unpause {ROLE}", calls, "it could take more bookmarks")
        self.assert_the_container_is_removed()
        self.assertFalse(self.host.mark.exists(), "it calls a whole copy half")

    def test_a_container_the_engine_does_not_remove_runs_on(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.fail("rm")
        status, _ = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assert_the_app_runs_on()
        self.assert_the_volume_holds("a bookmark")

    def test_a_deploy_that_broke_off_after_the_copy_goes_on(self) -> None:
        for state in ("paused", "exited"):
            with self.subTest(state):
                self.host = self.another_host()
                self.host.bookmark(self.host.old, "a bookmark")
                self.host.bookmark(self.host.volume, "a bookmark")
                self.host.state(state)
                status, output = self.host.deploy("compose")
                self.assertEqual(0, status, output)
                self.assert_the_container_is_removed()
                self.assert_the_volume_holds("a bookmark")

    def test_the_same_deploy_twice_goes_on(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        for _ in range(2):
            status, output = self.host.deploy("compose")
            self.assertEqual(0, status, output)
        self.assert_the_container_is_removed()
        self.assert_the_volume_holds("a bookmark")

    def test_an_app_that_restarts_all_the_time_loses_no_bookmark(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.state("restarting")
        self.host.fail("pause")
        status, output = self.host.deploy("compose")
        self.assertEqual(0, status, output)
        self.assert_the_volume_holds("a bookmark")
        self.assert_the_container_is_removed()

    def test_a_deploy_that_is_interrupted_leaves_the_app_running(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        (self.host.root / "interrupted").touch()
        status, _ = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assert_the_app_runs_on()

    def test_a_copy_that_arrives_empty_does_not_cost_the_container(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        (self.host.root / "empty").touch()
        status, _ = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assert_the_app_runs_on()
        self.assertFalse(self.host.volume.exists(), "half a copy is left")

    def test_a_copy_that_arrives_with_another_owner_does_not_cost_the_container(
        self,
    ) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.owner_on_the_volume(4242)
        status, _ = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assert_the_app_runs_on()
        self.assertFalse(self.host.volume.exists(), "the app can not read this copy")

    def test_the_same_files_with_another_owner_or_mode_stop_the_deploy(self) -> None:
        for name in ("mode", "owner"):
            with self.subTest(name):
                self.host = self.another_host()
                self.host.bookmark(self.host.old, "a bookmark")
                self.host.bookmark(self.host.volume, "a bookmark")
                kept = self.host.volume / "bookmarks.db"
                if name == "mode":
                    kept.chmod(kept.stat().st_mode ^ 0o040)
                else:
                    self.host.owner_on_the_volume(4242)
                status, output = self.host.deploy("compose")
                self.assertNotEqual(0, status)
                self.assertIn("The files are the same, but not their owner", output)
                self.assertIn("container volume rm postmarks_data", output)
                self.assert_the_app_runs_on()
                self.assert_the_volume_holds("a bookmark")

    def test_a_container_without_the_folder_is_named_and_runs_on(self) -> None:
        self.host.old.parent.mkdir()
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("holds no bookmarks", output)
        self.assertIn(f"container rm --force {ROLE}", output)
        self.assert_the_app_runs_on()
        self.assertFalse(self.host.volume.exists(), "it leaves a volume")

    def test_a_copy_the_engine_refuses_does_not_read_as_no_bookmarks(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.fail("cp")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("the engine does not answer", output)
        self.assertNotIn("holds no bookmarks", output)
        self.assert_the_app_runs_on()

    def test_half_a_copy_without_its_container_stops_the_deploy(self) -> None:
        for is_cleaned in (False, True):
            with self.subTest(is_cleaned=is_cleaned):
                self.host = self.another_host()
                self.host.ended_by_a_reboot(is_half=True, is_cleaned=is_cleaned)
                self.host.bookmark(self.host.volume, "half a book")
                for _ in range(2):
                    status, output = self.host.deploy("compose")
                    self.assertNotEqual(0, status)
                self.assertIn(f"rm {self.host.mark}", output)
                self.assertIn("container volume rm --force postmarks_data", output)
                self.assertFalse(
                    (self.host.root / f"{ROLE}-looking").exists(),
                    "it holds the volume, so the named command fails",
                )
                self.assert_the_volume_holds("half a book")

    def test_half_a_copy_that_stays_keeps_its_mark(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.ended_by_a_reboot(is_half=True, is_cleaned=True)
        self.host.bookmark(self.host.volume, "half a book")
        self.host.fail("volume")
        status, _ = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertTrue(self.host.mark.exists())
        self.assert_the_app_runs_on()

    def test_an_app_that_stays_down_is_named(self) -> None:
        self.host.bookmark(self.host.old, "of the container")
        self.host.bookmark(self.host.volume, "of the volume")
        self.host.fail("unpause")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn(f"Bring it back: container unpause {ROLE}", output)

    def test_two_sets_of_bookmarks_stop_the_deploy_and_the_app_runs_on(self) -> None:
        self.host.bookmark(self.host.old, "of the container")
        self.host.bookmark(self.host.volume, "of the volume")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("container volume rm postmarks_data", output)
        self.assertIn(f"container rm --force {ROLE}", output)
        for place in ("in the container", "on the volume"):
            self.assertRegex(
                output, rf"Last change {place}: [\d-]+ [\d:]+ bookmarks\.db"
            )
        self.assert_the_app_runs_on()
        kept = read_text(str(self.host.volume / "bookmarks.db"))
        self.assertEqual("of the volume", kept)

    def test_a_copy_that_breaks_off_leaves_no_volume_and_the_app_runs_on(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        (self.host.root / "full").touch()
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("no space left on device", output)
        self.assert_the_app_runs_on()
        self.assertFalse(self.host.volume.exists(), "half a copy is left")

    def test_a_copy_that_a_reboot_ended_is_made_again(self) -> None:
        for is_cleaned in (False, True):
            with self.subTest(is_cleaned=is_cleaned):
                self.host = self.another_host()
                self.host.bookmark(self.host.old, "a bookmark")
                self.host.ended_by_a_reboot(is_half=True, is_cleaned=is_cleaned)
                self.host.bookmark(self.host.volume, "half a book")
                status, output = self.host.deploy("compose")
                self.assertEqual(0, status, output)
                self.assert_the_volume_holds("a bookmark")
                self.assertFalse(self.host.mark.exists())

    def test_a_look_that_a_reboot_ended_costs_no_bookmark(self) -> None:
        self.host.bookmark(self.host.old, "of the container")
        self.host.ended_by_a_reboot(is_half=False)
        self.host.bookmark(self.host.volume, "of the volume")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("container volume rm postmarks_data", output)
        kept = read_text(str(self.host.volume / "bookmarks.db"))
        self.assertEqual("of the volume", kept)

    def test_an_engine_that_does_not_answer_stops_the_deploy(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.fail("ps")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("the engine does not answer", output)

    def test_a_helper_that_stays_hides_no_choice_and_the_app_runs_on(self) -> None:
        self.host.bookmark(self.host.old, "of the container")
        self.host.bookmark(self.host.volume, "of the volume")
        self.host.fail("rm")
        status, output = self.host.deploy("compose")
        self.assertNotEqual(0, status)
        self.assertIn("container volume rm postmarks_data", output)
        self.assert_the_app_runs_on()

    def test_a_container_with_the_volume_is_left_alone(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        (self.host.root / "mounts").write_text(f"/etc/ssl\n{FOLDER}\n")
        status, output = self.host.deploy("compose")
        self.assertEqual(0, status, output)
        self.assertNotIn(f"pause {ROLE}", self.host.calls())
        self.assert_the_app_runs_on()

    def test_an_old_mark_costs_no_volume_the_app_runs_on(self) -> None:
        self.host.bookmark(self.host.old, "a bookmark")
        self.host.ended_by_a_reboot(is_half=True, is_cleaned=True)
        self.host.bookmark(self.host.volume, "of the volume")
        (self.host.root / "mounts").write_text(f"{FOLDER}\n")
        status, output = self.host.deploy("compose")
        self.assertEqual(0, status, output)
        self.assertFalse(self.host.mark.exists(), "a later deploy drops the volume")
        self.assert_the_volume_holds("of the volume")

    def test_a_first_deploy_goes_on(self) -> None:
        status, output = self.host.deploy("compose")
        self.assertEqual(0, status, output)
        self.assertEqual({"ps"}, {call.split()[0] for call in self.host.calls()})
        self.assertFalse(self.host.volume.exists())


class TestSwarm(_OnAHost):
    def test_the_deploy_stops_and_names_each_container_and_the_rescue(self) -> None:
        listed = [*COPIES, WITHOUT_A_SERVER]
        self.host.answer(ls=[SERVICE], inspect=["/etc/ssl"], ps=listed)
        status, output = self.host.deploy("swarm")
        self.assertNotEqual(0, status)
        self.assertNotIn(WITHOUT_A_SERVER, output, "it has no container")
        for said in (
            *COPIES,
            "container pause CONTAINER",
            "container unpause CONTAINER",
            LISTED,
            f"container cp CONTAINER:{FOLDER} - > /root/postmarks-data.tar",
            "tar --list --file /root/postmarks-data.tar",
            f"container service rm {SERVICE}",
            "container cp - CONTAINER:/app < /root/postmarks-data.tar",
            f"container service update --force {SERVICE}",
        ):
            with self.subTest(said):
                self.assertIn(said, output)
        self.assertIn("did not change this app", output)
        changed = {"rm", "update", "scale"}
        self.assertFalse(
            changed & {call.split()[1] for call in self.host.calls()},
            "it says that it did not change this app",
        )

    def test_a_service_whose_app_never_stays_up_stops_the_deploy_too(self) -> None:
        self.host.answer(ls=[SERVICE], inspect=["/etc/ssl"], ps=[WITHOUT_A_SERVER])
        status, output = self.host.deploy("swarm")
        self.assertNotEqual(0, status)
        self.assertIn("Swarm knows no container of it", output)

    def test_a_service_with_the_volume_goes_on(self) -> None:
        self.host.answer(ls=[SERVICE], inspect=["/etc/ssl", FOLDER], ps=COPIES)
        status, output = self.host.deploy("swarm")
        self.assertEqual(0, status, output)

    def test_a_first_deploy_goes_on(self) -> None:
        self.host.answer(ls=[f"{SERVICE}_other"])
        status, output = self.host.deploy("swarm")
        self.assertEqual(0, status, output)

    def test_only_the_server_that_deploys_asks(self) -> None:
        self.host.answer(ls=[SERVICE], ps=COPIES)
        status, output = self.host.deploy("swarm", is_beside=True)
        self.assertEqual((0, []), (status, self.host.calls()), output)


class TestKubernetes(_OnAHost):
    def test_the_cluster_has_no_container_to_ask(self) -> None:
        status, output = self.host.deploy("kubernetes")
        self.assertEqual((0, []), (status, self.host.calls()), output)


class TestDockerfile(unittest.TestCase):
    def test_a_source_without_the_folder_of_the_data_still_gets_it(self) -> None:
        text = read_text(str(DOCKERFILE)).replace("\\\n", "")
        step = next(
            line.removeprefix("RUN ")
            for line in text.splitlines()
            if line.startswith("RUN groupadd")
        )
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "app").mkdir()
            (root / "bin").mkdir()
            for name in ("groupadd", "useradd"):
                (root / "bin" / name).symlink_to("/bin/true")
            done = subprocess.run(
                ["sh", "-c", step.replace("/app", str(root / "app"))],
                env={
                    "PATH": f"{root / 'bin'}:/usr/bin:/bin",
                    "POSTMARKS_USER": "appuser",
                    "POSTMARKS_UID": str(os.getuid()),
                    "POSTMARKS_GID": str(os.getgid()),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertTrue((root / "app/.data").is_dir())


if __name__ == "__main__":
    unittest.main()
