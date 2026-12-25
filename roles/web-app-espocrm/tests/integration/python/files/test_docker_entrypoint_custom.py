import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-espocrm/files/shell/docker-entrypoint-custom.sh"
STUBS = Path(__file__).parent / "fixtures" / "entrypoint"
VERSION = "9.2.4"
SERVE = "serve <apache2> <--flag with space>"
INIT = "image init, lock held, cache gone"
WAIT = "wait"


@unittest.skipUnless(
    shutil.which("php"), "the entrypoint runs php, as the EspoCRM image does"
)
class TestDockerEntrypointCustom(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / "html"
        self.data = self.app / "data"
        self.data.mkdir(parents=True)
        self.marker = self.data / ".infinito-espocrm-boot.ready"
        self.lock = self.data / ".infinito-espocrm-boot.lock.d"
        self.image = self.root / "image-entrypoint.sh"
        self.image.symlink_to(STUBS / "image.sh")
        self.log = self.root / "calls.log"
        self.log.touch()
        self.errors = self.root / "stderr.log"
        self.currencies = self.root / "currencies"
        self.currencies.write_text('["USD","EUR"]')
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, stub in {
            "php": "php.sh",
            "sleep": "sleep.sh",
            "chown": "record.sh",
            "serve": "record.sh",
        }.items():
            (bin_dir / name).symlink_to(STUBS / stub)
        (self.app / "bin").mkdir()
        (self.app / "bin" / "command").symlink_to(STUBS / "command.sh")
        script = read_text(str(SCRIPT))
        for path, scratch in {
            'APP_DIR="/var/www/html"': f'APP_DIR="{self.app}"',
            '"/tmp/espocrm-init-trace.log"': f'"{self.root}/trace.log"',
        }.items():
            self.assertIn(path, script)
            script = script.replace(path, scratch)
        self.script = self.root / "entrypoint.sh"
        self.script.write_text(script, encoding="utf-8")
        self.env = self.environment(bin_dir)

    def environment(self, bin_dir):
        return {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "ESPOCRM_ENTRYPOINT_SCRIPT_ORIGINAL": str(self.image),
            "ESPOCRM_WEB_UID": "33",
            "ESPOCRM_WEB_GID": "33",
            "ESPOCRM_VERSION": VERSION,
            "ESPOCRM_CONFIG_LOGGER__PATH": "data/logs/espo.log",
            "ESPOCRM_SCRIPT_SEED": "/usr/local/bin/seed_config.php",
            "ESPOCRM_WAIT_READY_TIMEOUT_S": "20",
            "STUB_APP": str(self.app),
            "STUB_CURRENCIES": str(self.currencies),
            "STUB_LOG": str(self.log),
            "STUB_READY": str(self.marker),
            "STUB_REAL_PATH": os.environ["PATH"],
            "STUB_DATA_VERSION": VERSION,
            "STUB_INIT_RC": "0",
            "STUB_SEED_RC": "0",
            "STUB_WAITS": "0",
        }

    def boot(self, *args, **env):
        with self.errors.open("w", encoding="utf-8") as errors:
            process = subprocess.Popen(
                [
                    "sh",
                    str(self.script),
                    *args,
                    "serve",
                    "apache2",
                    "--flag with space",
                ],
                env={**self.env, **env},
                stdout=subprocess.DEVNULL,
                stderr=errors,
                start_new_session=True,
            )
        self.addCleanup(self.kill_group, process)
        return process.wait(timeout=60)

    def kill_group(self, process):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)

    def read(self, path):
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def steps(self):
        return [
            line
            for line in self.read(self.log).splitlines()
            if not line.startswith("chown")
        ]

    def installed(self, version):
        (self.app / "bootstrap.php").touch()
        (self.data / "config.php").touch()
        self.marker.write_text(f"{version}\n", encoding="utf-8")

    def assert_down(self):
        self.assertNotIn(SERVE, self.steps())
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.lock.exists())

    def test_a_fresh_volume_is_installed_under_the_lock_before_the_server_starts(self):
        self.assertEqual(self.boot(), 0, self.read(self.errors))
        self.assertEqual(
            self.steps(),
            [
                INIT,
                "php seed_config.php",
                "php clear_cache.php",
                SERVE,
            ],
        )
        self.assertEqual(self.read(self.marker), f"{VERSION}\n")
        self.assertFalse(self.lock.exists())

    def test_a_restart_on_the_same_version_only_starts_the_server(self):
        self.installed(VERSION)
        self.assertEqual(self.boot(), 0, self.read(self.errors))
        self.assertEqual(self.steps(), [SERVE])

    def test_a_newer_image_upgrades_with_an_emptied_cache(self):
        self.installed("9.1.0")
        (self.data / "cache").mkdir()
        self.assertEqual(self.boot(STUB_DATA_VERSION="9.1.0"), 0)
        self.assertEqual(self.steps()[0], INIT)
        self.assertEqual(self.read(self.marker), f"{VERSION}\n")

    def test_data_of_a_newer_release_is_never_handed_to_an_older_image(self):
        self.installed("9.10.0")
        self.marker.unlink()
        self.assertNotEqual(self.boot(STUB_DATA_VERSION="9.10.0"), 0)
        self.assertEqual(self.steps(), [])
        self.assertIn("refusing the downgrade", self.read(self.errors))
        self.assert_down()

    def test_a_missing_default_currency_is_added_before_the_upgrade(self):
        self.installed("9.1.0")
        self.currencies.write_text('["USD"]')
        self.assertEqual(self.boot(STUB_DATA_VERSION="9.1.0"), 0)
        self.assertEqual(
            self.steps()[:3],
            [
                'command config:set currencyList ["USD","EUR"] --type=json',
                INIT,
                "php seed_config.php",
            ],
        )

    def test_a_failed_install_passes_its_exit_code_on_and_stays_down(self):
        self.assertEqual(self.boot(STUB_INIT_RC="7"), 7)
        self.assertEqual(self.steps(), [INIT])
        self.assert_down()

    def test_an_installed_site_is_not_served_by_an_image_without_its_entrypoint(self):
        self.installed("9.1.0")
        self.marker.unlink()
        self.image.unlink()
        self.assertNotEqual(self.boot(STUB_DATA_VERSION="9.1.0"), 0)
        self.assertEqual(self.steps(), [])
        self.assert_down()

    def test_failed_runtime_flags_are_applied_again_on_the_next_start(self):
        self.assertNotEqual(self.boot(STUB_SEED_RC="1"), 0)
        self.assert_down()
        self.assertEqual(self.boot(), 0, self.read(self.errors))
        self.assertEqual(self.steps().count("php seed_config.php"), 2)
        self.assertEqual(self.steps()[-1], SERVE)

    def test_a_replica_leaves_the_install_to_the_one_that_holds_the_lock(self):
        self.lock.mkdir()
        (self.app / "bootstrap.php").touch()
        self.assertEqual(self.boot(STUB_WAITS="2"), 0, self.read(self.errors))
        self.assertEqual(self.steps(), [WAIT, WAIT, SERVE])
        self.assertTrue(self.lock.is_dir())

    def test_a_lock_a_dead_replica_left_half_an_hour_ago_is_taken_over(self):
        self.lock.mkdir()
        long_ago = time.time() - 1801
        os.utime(self.lock, (long_ago, long_ago))
        self.assertEqual(self.boot(), 0, self.read(self.errors))
        self.assertEqual(self.steps()[0], INIT)

    def test_a_sidecar_waits_for_the_marker_of_its_own_version(self):
        self.installed("9.1.0")
        self.assertEqual(self.boot("--wait-ready", STUB_WAITS="3"), 0)
        self.assertEqual(self.steps(), [WAIT, WAIT, WAIT, SERVE])

    def test_a_sidecar_gives_up_after_its_timeout(self):
        self.assertNotEqual(self.boot("--wait-ready"), 0)
        self.assertEqual(self.steps(), [WAIT] * 4)


if __name__ == "__main__":
    unittest.main()
