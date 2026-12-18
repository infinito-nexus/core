from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-app-wordpress/tasks"
COPY_SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/core/copy.sh"
UPGRADED = (
    "Success: WordPress database upgraded successfully from db version 58975 to 60717."
)
CURRENT = "Success: WordPress database already at latest db version 60717."


def _tasks(name: str) -> list[dict]:
    tasks = load_yaml_any(str(TASKS / name), default_if_missing=[])
    return [inner for task in tasks for inner in task.get("block", [task])]


def _guarded_by(tasks: list[dict], register: str) -> dict:
    return next(task for task in tasks if register in str(task.get("when", "")))


def _holds(expression: str, **variables) -> bool:
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.evaluate_conditional(trust_as_template(expression))


def _sync(image: Path, volume: Path, script_filter=None) -> subprocess.CompletedProcess:
    script = read_text(str(COPY_SCRIPT))
    if script_filter:
        script = script_filter(script)
    return subprocess.run(
        ["sh", "-c", script, "_", str(image), str(volume)],
        capture_output=True,
        check=False,
    )


def _tree(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir


class TestTheVolumeCoreFollowsTheImagePin(unittest.TestCase):
    def setUp(self):
        self.copy = _guarded_by(
            _tasks("utils/core/sync.yml"), "wordpress_core_versions"
        )
        self.lock = _guarded_by(_tasks("02_install.yml"), "wordpress_auto_update_core")

    def _copies(self, image: str, volume: str) -> bool:
        return _holds(
            self.copy["when"],
            wordpress_core_versions={"stdout_lines": [image, volume]},
        )

    def test_a_newer_image_core_is_copied(self):
        self.assertTrue(self._copies("7.2.1", "7.2"))
        self.assertTrue(self._copies("7.10", "7.9.2"))

    def test_an_equal_or_newer_volume_core_stays(self):
        self.assertFalse(self._copies("7.2", "7.2"))
        self.assertFalse(self._copies("7.1.5", "7.2"))

    def test_background_core_updates_are_written_off_until_false(self):
        for stdout, writes in (
            ("false", False),
            ("true", True),
            ("", True),
            ('"minor"', True),
        ):
            with self.subTest(stdout=stdout):
                self.assertEqual(
                    _holds(
                        self.lock["when"],
                        wordpress_auto_update_core={"stdout": stdout},
                    ),
                    writes,
                )

    def _synced(self, script_filter=None) -> tuple[Path, int]:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image, volume = tmp / "image", tmp / "volume"
        _tree(
            image,
            {
                "wp-includes/version.php": "7.2.1",
                "wp-admin/added.php": "added",
                "wp-content/plugins/akismet/akismet.php": "image",
                ".htaccess": "image",
            },
        )
        _tree(
            volume,
            {
                "wp-includes/version.php": "7.2",
                "wp-content/plugins/akismet/akismet.php": "site",
                "wp-content/uploads/upload.txt": "site",
                ".htaccess": "site",
                "wp-config.php": "site",
            },
        )
        return volume, _sync(image, volume, script_filter).returncode

    def test_the_copy_replaces_core_and_keeps_the_site_files(self):
        volume, returncode = self._synced()
        self.assertEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2.1")
        self.assertEqual(_read(volume / "wp-admin/added.php"), "added")
        for kept in (
            "wp-content/plugins/akismet/akismet.php",
            "wp-content/uploads/upload.txt",
            ".htaccess",
            "wp-config.php",
        ):
            with self.subTest(kept=kept):
                self.assertEqual(_read(volume / kept), "site")

    def test_a_failed_copy_keeps_the_old_version_for_the_next_deploy(self):
        volume, returncode = self._synced(
            lambda script: script.replace('tar -C "$2"', 'tar -C "$2/missing"')
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")

    def test_a_failed_archive_keeps_the_old_version_for_the_next_deploy(self):
        volume, returncode = self._synced(
            lambda script: script.replace(
                '-cf "$archive" .', '-cf "$archive" ./missing'
            )
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")

    def test_a_version_copy_cut_short_keeps_the_old_version(self):
        volume, returncode = self._synced(
            lambda script: script.replace(
                'cp "$1/wp-includes/version.php" "$staged"',
                'head -c 1 "$1/wp-includes/version.php" > "$staged"; false',
            )
        )
        self.assertNotEqual(returncode, 0)
        self.assertEqual(_read(volume / "wp-includes/version.php"), "7.2")
        self.assertEqual(
            sorted((volume / "wp-includes").iterdir()),
            [volume / "wp-includes/version.php"],
        )

    def test_a_copy_without_the_wp_content_exclude_is_detected(self):
        volume, _ = self._synced(
            lambda script: script.replace(" --exclude=./wp-content", "")
        )
        self.assertEqual(
            _read(volume / "wp-content/plugins/akismet/akismet.php"), "image"
        )


class TestTheSchemaUpdateReport(unittest.TestCase):
    def setUp(self):
        self.update = next(
            task
            for task in _tasks("07_manager_ops.yml")
            if task.get("register") == "wordpress_update_db"
        )

    def _judged(self, rc: int, stdout: str, stderr: str) -> tuple[bool, bool]:
        result = {"rc": rc, "stdout": stdout, "stderr": stderr}
        return (
            _holds(self.update["changed_when"], wordpress_update_db=result),
            _holds(self.update["failed_when"], wordpress_update_db=result),
        )

    def test_an_upgrade_reports_changed(self):
        self.assertEqual(self._judged(0, UPGRADED, ""), (True, False))

    def test_a_current_schema_reports_unchanged(self):
        self.assertEqual(self._judged(0, CURRENT, ""), (False, False))

    def test_a_network_upgrade_reports_changed(self):
        stdout = (
            UPGRADED.removeprefix("Success: ").rstrip(".")
            + " on example.org/\nSuccess: WordPress database upgraded on 1/1 sites."
        )
        self.assertEqual(self._judged(0, stdout, ""), (True, False))

    def test_a_site_the_network_run_could_not_upgrade_fails(self):
        _, failed = self._judged(
            0,
            "Success: WordPress database upgraded on 0/1 sites.",
            "Warning: Database failed to upgrade on example.org/",
        )
        self.assertTrue(failed)

    def test_a_failing_command_fails(self):
        _, failed = self._judged(
            1, "", "Error: This does not seem to be a WordPress installation."
        )
        self.assertTrue(failed)


class TestTheCoreWait(unittest.TestCase):
    def setUp(self):
        self.task = _tasks("utils/core/wait.yml")[0]
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _waited(self, stub: str, probes: int) -> int:
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in (("container", stub), ("sleep", "exit 0")):
            script = bin_dir / name
            script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            script.chmod(0o755)
        templar = Templar(
            loader=DataLoader(),
            variables={
                "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
                "WORDPRESS_DOCKER_HTML_PATH": str(self.root / "html"),
            },
        )
        command = templar.template(
            trust_as_template(self.task["ansible.builtin.shell"])
        )
        result = subprocess.run(
            ["sh", "-c", command.replace("$(seq 60)", f"$(seq {probes})")],
            env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
            capture_output=True,
            check=False,
        )
        return result.returncode

    def test_core_that_appears_within_the_window_ends_the_wait(self):
        stub = '[ -f "$5" ] || { mkdir -p "$(dirname "$5")"; touch "$5"; exit 1; }'
        self.assertEqual(self._waited(stub, 3), 0)

    def test_core_that_never_appears_leaves_a_nonzero_rc(self):
        self.assertNotEqual(self._waited("exit 1", 3), 0)


if __name__ == "__main__":
    unittest.main()
