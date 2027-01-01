from __future__ import annotations

import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-wordpress.tests.unit.python.test_core_pin"
)
COPY_SCRIPT = _unit.COPY_SCRIPT
_tasks = _unit._tasks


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


class TestTheUpdateLockInTheConfig(unittest.TestCase):
    LOCK = "define( 'WP_AUTO_UPDATE_CORE', false );\n"
    READS_THE_ENVIRONMENT = "if ($configExtra = getenv_docker('WORDPRESS_CONFIG_EXTRA', '')) {\n\teval($configExtra);\n}\n"
    OTHER = "define( 'WP_DEFAULT_THEME', 'twentytwentyfive' );\n"

    def _stripped(self, config: str) -> str:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "wp-config.php"
        path.write_text(config, encoding="utf-8")
        command = Templar(
            loader=DataLoader(),
            variables={
                "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
                "WORDPRESS_DOCKER_CONF_PATH": str(path),
                "WORDPRESS_FILES_USER": "root",
            },
        ).template(trust_as_template(_tasks("01_patch_config.yml")[0]["shell"]))
        stub = 'container() { shift 4; "$@"; }\n'
        subprocess.run(["sh", "-c", stub + command], check=True)
        return _read(path)

    def test_a_config_that_reads_the_environment_loses_the_written_lock(self):
        self.assertEqual(
            self._stripped(self.READS_THE_ENVIRONMENT + self.LOCK + self.OTHER),
            self.READS_THE_ENVIRONMENT + self.OTHER,
        )

    def test_a_config_of_its_own_keeps_the_written_lock(self):
        config = self.LOCK + self.OTHER
        self.assertEqual(self._stripped(config), config)

    def test_stale_multisite_barewords_go(self):
        self.assertEqual(
            self._stripped(
                "define( 'DOMAIN_CURRENT_SITE', blog.test );\n" + self.OTHER
            ),
            self.OTHER,
        )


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
