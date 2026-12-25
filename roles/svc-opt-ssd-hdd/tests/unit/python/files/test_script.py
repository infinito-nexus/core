# covers: roles/svc-opt-ssd-hdd/files/python/script.py
import contextlib
import ctypes
import io
import runpy
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from . import PROJECT_ROOT
from ._fake_host import FakeHost, broken_disk, planted_mounts, read_tree

SCRIPT = PROJECT_ROOT / "roles" / "svc-opt-ssd-hdd" / "files" / "python" / "script.py"
SHOP = {
    "web": {"project": "shop", "image": "shop:1", "volumes": ["shop_files"]},
    "db": {"project": "shop", "image": "postgres:18", "volumes": ["shop_database"]},
}
BLOG_AND_WIKI = {
    "blog": {"project": "blog", "image": "blog:1", "volumes": ["blog_files"]},
    "wiki": {"project": "", "image": "wiki:1", "volumes": ["wiki_files"]},
}


class StorageOptimizerCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        self.addCleanup(
            signal.pthread_sigmask,
            signal.SIG_SETMASK,
            signal.pthread_sigmask(signal.SIG_BLOCK, []),
        )

    def run_script(self, host):
        """
        Args:
            host: the `FakeHost` the script works on.

        Returns:
            The error that ended the script, None when it ran through.
        """
        self.output = io.StringIO()
        with (
            patch.object(subprocess, "check_output", side_effect=host.answer),
            patch("sys.argv", host.arguments()),
            patch("time.sleep", host.wait),
            contextlib.redirect_stdout(self.output),
        ):
            try:
                runpy.run_path(str(SCRIPT), run_name="__main__")
            except (Exception, SystemExit) as error:
                return error
        return None

    def assert_on_the_old_copy(self, host):
        for volume, files in host.volumes.items():
            with self.subTest(volume=volume):
                self.assertFalse(host.data(volume).is_symlink())
                self.assertEqual(read_tree(host.data(volume)), files)

    def assert_no_leftovers(self, host, stays=()):
        """
        Args:
            host: the `FakeHost` after a move that failed.
            stays: the volumes whose new folder has to be there still.
        """
        self.assertEqual(
            [path.name for path in host.docker.glob("*/*") if path.name != "_data"], []
        )
        copies = [host.moved(disk, "*") for disk in (host.rapid, host.mass)]
        self.assertEqual(
            [path.name for copy in copies for path in copy.parent.glob("*")], [*stays]
        )


class TestOneStopPerApplication(StorageOptimizerCase):
    def test_two_volumes_are_moved_within_one_stop(self):
        host = FakeHost(self.root, SHOP)
        self.assertIsNone(self.run_script(host))
        self.assertEqual(
            host.events,
            [
                "stop web db",
                "copy shop_database",
                "compare shop_database",
                "copy shop_files",
                "compare shop_files",
                "recheck shop_database",
                "recheck shop_files",
                "start db web",
            ],
        )
        self.assertEqual(host.seen_at_start, [host.volumes])

    def test_each_volume_ends_on_its_disk_without_an_old_copy(self):
        host = FakeHost(self.root, SHOP)
        self.run_script(host)
        for volume, storage in (
            ("shop_database", host.rapid),
            ("shop_files", host.mass),
        ):
            with self.subTest(volume=volume):
                target = storage / "data" / "docker" / "volumes" / volume
                self.assertEqual(host.data(volume).readlink(), target)
                self.assertEqual(read_tree(target), host.volumes[volume])
                self.assertEqual(
                    list(host.data(volume).parent.iterdir()), [host.data(volume)]
                )

    def test_a_second_run_stops_nothing(self):
        host = FakeHost(self.root, SHOP)
        self.run_script(host)
        host.events.clear()
        self.assertIsNone(self.run_script(host))
        self.assertEqual(host.events, [])

    def test_applications_are_stopped_one_after_the_other(self):
        host = FakeHost(self.root, BLOG_AND_WIKI)
        self.assertIsNone(self.run_script(host))
        self.assertEqual(
            [event for event in host.events if event.startswith("st")],
            ["stop blog", "start blog", "stop wiki", "start wiki"],
        )

    def test_an_application_that_was_stopped_meanwhile_stays_stopped(self):
        host = FakeHost(self.root, BLOG_AND_WIKI)
        host.on_copy = lambda *_: host.running.clear()
        self.assertIsNone(self.run_script(host))
        self.assertEqual(host.running, ["blog"])
        self.assertFalse(host.data("wiki_files").is_symlink())

    def test_a_container_that_was_stopped_during_the_wait_stays_stopped(self):
        host = FakeHost(
            self.root, {**SHOP, "db": {**SHOP["db"], "health": ["starting", "healthy"]}}
        )
        host.on_wait = lambda: host.running.remove("web")
        self.assertIsNone(self.run_script(host))
        self.assertEqual(host.running, ["db"])
        self.assertTrue(host.data("shop_database").is_symlink())
        self.assertFalse(host.data("shop_files").is_symlink())

    def test_applications_that_share_a_volume_are_stopped_together(self):
        host = FakeHost(
            self.root,
            {
                "blog": {
                    "project": "blog",
                    "image": "blog:1",
                    "volumes": ["a", "shared"],
                },
                "wiki": {
                    "project": "wiki",
                    "image": "wiki:1",
                    "volumes": ["b", "shared"],
                },
            },
        )
        self.assertIsNone(self.run_script(host))
        self.assertEqual(
            [event for event in host.events if event.startswith("st")],
            ["stop blog wiki", "start wiki blog"],
        )

    def test_a_line_break_in_a_project_label_adds_no_container(self):
        label = "blog\n;planted; blog"
        host = FakeHost(
            self.root, {"blog": {**BLOG_AND_WIKI["blog"], "project": label}}
        )
        self.assertIsNone(self.run_script(host))
        self.assertEqual(
            [event for event in host.events if event.startswith("st")],
            ["stop blog", "start blog"],
        )


class TestFailedMove(StorageOptimizerCase):
    def test_a_copy_that_breaks_half_way_leaves_the_old_copy_running(self):
        host = FakeHost(self.root, SHOP)
        host.on_copy = broken_disk("shop_files", after=1)
        self.assertIsInstance(self.run_script(host), subprocess.CalledProcessError)
        self.assertEqual(
            host.events,
            [
                "stop web db",
                "copy shop_database",
                "compare shop_database",
                "copy shop_files",
                "start db web",
            ],
        )
        self.assertEqual(host.seen_at_start, [host.volumes])
        self.assert_on_the_old_copy(host)
        self.assert_no_leftovers(host)

    def test_a_write_error_that_only_a_flush_reports_stops_the_move(self):
        host = FakeHost(self.root, SHOP)
        libc = MagicMock(wraps=ctypes.CDLL(None, use_errno=True))
        libc.syncfs = lambda _disk: -1
        with patch.object(ctypes, "CDLL", return_value=libc):
            self.assertIn("syncfs", str(self.run_script(host)))
        self.assert_on_the_old_copy(host)
        self.assert_no_leftovers(host)

    def test_the_copy_of_a_volume_that_was_deleted_meanwhile_is_kept(self):
        host = FakeHost(self.root, SHOP)

        def delete(volume, number, _target):
            if (volume, number) == ("shop_files", 1):
                shutil.rmtree(host.data("shop_files"))

        host.on_copy = delete
        self.assertIsInstance(self.run_script(host), OSError)
        only_copy = host.moved(host.mass, "shop_files")
        self.assertEqual(read_tree(only_copy), {"shop_files-a": "first"})

        host.data("shop_files").mkdir()
        host.on_copy = None
        self.assertIn(str(only_copy), str(self.run_script(host)))
        self.assertEqual(read_tree(only_copy), {"shop_files-a": "first"})

    def test_the_copy_of_a_volume_that_is_deleted_during_the_start_is_kept(self):
        host = FakeHost(self.root, SHOP)
        host.on_copy = broken_disk("shop_files", after=1)
        host.on_start = lambda: shutil.rmtree(host.data("shop_files"))
        self.assertIsInstance(self.run_script(host), subprocess.CalledProcessError)
        self.assertEqual(
            read_tree(host.moved(host.mass, ".shop_files.partial")),
            {"shop_files-a": "first"},
        )

    def test_a_copy_that_differs_is_not_used(self):
        host = FakeHost(self.root, SHOP)

        def damage(volume, number, target):
            if (volume, number) == ("shop_files", 1):
                (target / "shop_files-a").write_text("damaged")

        host.on_copy = damage
        self.assertIn("differs", str(self.run_script(host)))
        self.assertEqual(host.seen_at_start, [host.volumes])
        self.assert_on_the_old_copy(host)
        self.assert_no_leftovers(host)

    def test_a_container_that_comes_back_during_the_copy_stops_the_move(self):
        host = FakeHost(self.root, SHOP)
        host.on_copy = lambda *_: host.running.append("db")
        self.assertIn("db", str(self.run_script(host)))
        self.assert_on_the_old_copy(host)

    def test_a_container_that_starts_just_before_the_switch_keeps_its_folder(self):
        host = FakeHost(self.root, SHOP)
        real = Path.symlink_to

        def start_first(path, target, *arguments):
            if path.parent.name == "shop_files":
                host.running.append("web")
                (host.data("shop_files") / "late").write_text("order 7")
            real(path, target, *arguments)

        with patch.object(Path, "symlink_to", start_first):
            self.assertIn("differs", str(self.run_script(host)))
        host.volumes["shop_files"]["late"] = "order 7"
        self.assertEqual(host.running, ["web", "db"])
        self.assert_on_the_old_copy(host)
        self.assert_no_leftovers(host, stays=["shop_database", "shop_files"])

    def test_a_new_folder_that_a_container_wrote_to_is_kept(self):
        host = FakeHost(self.root, SHOP)

        def write(volume):
            if volume == "shop_database":
                (host.data("shop_files") / "late").write_text("order 7")

        host.on_recheck = write
        self.assertIn("differs", str(self.run_script(host)))
        new = host.moved(host.mass, "shop_files")
        self.assertEqual(
            read_tree(new), {**host.volumes["shop_files"], "late": "order 7"}
        )
        self.assertIn(str(new), self.output.getvalue())
        self.assert_on_the_old_copy(host)

    def test_a_write_that_keeps_the_size_is_noticed(self):
        host = FakeHost(self.root, SHOP)
        name, text = next(iter(host.volumes["shop_files"].items()))

        def write(volume):
            if volume == "shop_files":
                (host.data("shop_files") / name).write_text(text.swapcase())

        host.on_recheck = write
        self.assertIn("differs", str(self.run_script(host)))
        self.assert_on_the_old_copy(host)

    def test_a_volume_that_a_foreign_process_mounts_is_not_copied(self):
        host = FakeHost(self.root, SHOP)
        with planted_mounts("/volumes/shop_files/_data", "/seen"):
            self.assertIn("shop_files", str(self.run_script(host)))
        self.assertEqual(host.events, ["stop web db", "start db web"])
        self.assert_on_the_old_copy(host)

    def test_an_old_copy_that_is_still_mounted_is_not_deleted(self):
        for folder in ("_data.previous", "_data.previous/deep"):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as root:
                host = FakeHost(root, SHOP)
                mounts = planted_mounts(f"/volumes/shop_files/{folder}", "/data")
                host.on_start = mounts.start
                self.assertIn("still uses", str(self.run_script(host)))
                mounts.stop()
                previous = host.data("shop_files").with_name("_data.previous")
                self.assertEqual(read_tree(previous), host.volumes["shop_files"])
                self.assertEqual(host.running, ["web", "db"])

    def test_a_switch_that_fails_returns_the_volumes_before_it(self):
        host = FakeHost(self.root, SHOP)
        real = Path.symlink_to

        def fail(path, target, *arguments):
            if path.parent.name == "shop_files":
                raise PermissionError(path)
            real(path, target, *arguments)

        with patch.object(Path, "symlink_to", fail):
            self.assertIsInstance(self.run_script(host), PermissionError)
        self.assertEqual(host.seen_at_start, [host.volumes])
        self.assert_on_the_old_copy(host)
        self.assert_no_leftovers(host, stays=["shop_database"])

    def test_a_start_that_fails_keeps_the_old_copy(self):
        host = FakeHost(self.root, SHOP)

        def refuse():
            raise subprocess.CalledProcessError(1, "container start")

        host.on_start = refuse
        self.assertIsInstance(self.run_script(host), subprocess.CalledProcessError)
        for volume, files in host.volumes.items():
            with self.subTest(volume=volume):
                previous = host.data(volume).with_name("_data.previous")
                self.assertEqual(read_tree(previous), files)
                self.assertEqual(read_tree(host.data(volume)), files)


class TestTermination(StorageOptimizerCase):
    def test_a_termination_during_the_copy_leaves_the_old_copy_running(self):
        for number in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=number), tempfile.TemporaryDirectory() as root:
                host = FakeHost(root, SHOP)
                host.on_copy = lambda *_, number=number: signal.raise_signal(number)
                self.assertIsInstance(self.run_script(host), SystemExit)
                self.assertEqual(host.running, ["web", "db"])
                self.assert_on_the_old_copy(host)
                self.assert_no_leftovers(host)

    def test_a_termination_during_the_start_waits_for_the_start(self):
        host = FakeHost(self.root, SHOP)
        host.on_start = lambda: signal.raise_signal(signal.SIGTERM)
        self.assertIsInstance(self.run_script(host), SystemExit)
        self.assertEqual(host.running, ["web", "db"])
        self.assertEqual(host.seen_at_start, [host.volumes])

    def test_a_stop_that_the_termination_cuts_off_ends_before_the_start(self):
        host = FakeHost(self.root, SHOP)

        def cut_off():
            host.on_stop = None
            raise subprocess.CalledProcessError(143, "container stop")

        host.on_stop = cut_off
        self.assertIsInstance(self.run_script(host), subprocess.CalledProcessError)
        self.assertEqual(host.events, ["stop web db", "stop web db", "start db web"])

    def test_a_second_termination_does_not_cut_off_the_start(self):
        host = FakeHost(self.root, SHOP)
        real = Path.symlink_to

        def terminate(path, target, *arguments):
            signal.raise_signal(signal.SIGINT)
            real(path, target, *arguments)

        host.on_start = lambda: signal.raise_signal(signal.SIGTERM)
        with patch.object(Path, "symlink_to", terminate):
            self.assertIsInstance(self.run_script(host), SystemExit)
        self.assertEqual(host.running, ["web", "db"])
        self.assert_on_the_old_copy(host)

    def test_a_start_is_repeated_until_docker_answers_again(self):
        host = FakeHost(self.root, SHOP)
        failures = iter([143, 1, 1])

        def refuse():
            for number in failures:
                raise subprocess.CalledProcessError(number, "container start")

        host.on_start = refuse
        self.assertIsNone(self.run_script(host))
        self.assertEqual(host.running, ["web", "db"])


class TestRefusedBeforeTheStop(StorageOptimizerCase):
    def test_a_folder_that_is_already_there_is_kept(self):
        host = FakeHost(self.root, SHOP)
        foreign = host.mass / "data" / "docker" / "volumes" / "shop_files"
        foreign.mkdir(parents=True)
        (foreign / "foreign").write_text("keep")
        self.assertIn(str(foreign), str(self.run_script(host)))
        self.assertEqual(host.events, [])
        self.assertEqual(read_tree(foreign), {"foreign": "keep"})

    def test_a_disk_mounted_inside_a_volume_is_left_alone(self):
        host = FakeHost(self.root, SHOP)
        inside = f"{host.data('shop_files')}/media"
        with planted_mounts("/", inside):
            self.assertIn(inside, str(self.run_script(host)))
        self.assertEqual(host.events, [])

    def test_a_disk_mounted_inside_a_linked_volume_folder_is_left_alone(self):
        host = FakeHost(self.root, SHOP)
        elsewhere = host.docker.rename(self.root / "elsewhere")
        host.docker.symlink_to(elsewhere)
        inside = f"{elsewhere}/shop_files/_data/media"
        with planted_mounts("/", inside):
            self.assertIn(inside, str(self.run_script(host)))
        self.assertEqual(host.events, [])

    def test_a_volume_on_a_disk_of_its_own_is_skipped(self):
        host = FakeHost(self.root, SHOP)
        with planted_mounts("/", str(host.data("shop_files"))):
            self.assertIsNone(self.run_script(host))
        self.assertFalse(host.data("shop_files").is_symlink())
        self.assertTrue(host.data("shop_database").is_symlink())

    def test_a_container_that_a_stop_deletes_is_not_stopped(self):
        job = {"project": "shop", "image": "shop:1", "volumes": [], "auto_remove": True}
        host = FakeHost(self.root, {"job": job, **SHOP})
        self.assertIn("job", str(self.run_script(host)))
        self.assertEqual(host.events, [])

    def test_a_refused_application_does_not_hold_up_the_next(self):
        host = FakeHost(self.root, BLOG_AND_WIKI)
        (host.mass / "data" / "docker" / "volumes" / "blog_files").mkdir(parents=True)
        self.assertIsInstance(self.run_script(host), SystemExit)
        self.assertTrue(host.data("wiki_files").is_symlink())


class TestAfterAKill(StorageOptimizerCase):
    def test_the_next_run_replaces_a_half_copy(self):
        host = FakeHost(self.root, SHOP)
        half = host.mass / "data" / "docker" / "volumes" / ".shop_files.partial"
        half.mkdir(parents=True)
        (half / "stale").write_text("half")
        self.assertIsNone(self.run_script(host))
        self.assertEqual(read_tree(host.data("shop_files")), host.volumes["shop_files"])

    def test_an_old_copy_that_was_not_deleted_is_kept_and_named(self):
        host = FakeHost(self.root, SHOP)
        self.run_script(host)
        previous = host.data("shop_files").with_name("_data.previous")
        previous.mkdir()
        self.assertIsNone(self.run_script(host))
        self.assertTrue(previous.is_dir())
        self.assertIn(str(previous), self.output.getvalue())

    def test_a_link_that_was_not_switched_does_not_stop_the_next_run(self):
        host = FakeHost(self.root, SHOP)
        target = host.mass / "data" / "docker" / "volumes" / "shop_files"
        host.data("shop_files").with_name("_data.previous").symlink_to(target)
        self.assertIsNone(self.run_script(host))
        self.assertEqual(host.data("shop_files").readlink(), target)
        self.assertEqual(read_tree(host.data("shop_files")), host.volumes["shop_files"])


if __name__ == "__main__":
    unittest.main()
