import grp
import os
import pwd
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ENTRYPOINT = PROJECT_ROOT / "roles/web-app-suitecrm/files/shell/docker-entrypoint.sh"
BOOT_LOCK = "tmp/.suitecrm-boot.lock.d"
BOOT_GUARD = f"{BOOT_LOCK}.takeover"
BOOT_DONE = ".boot-complete"
PINNED = "8.10.2"
PACKAGE = f"SuiteCRM-{PINNED}"
UPGRADE = f"bin/console suitecrm:app:upgrade -n -t {PACKAGE}"
FINALIZE = f"bin/console suitecrm:app:upgrade-finalize -n -t {PACKAGE} -m keep"

PHP_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_PHP_LOG}"
case "$*" in
  *suitecrm:app:upgrade-finalize*) exit "${STUB_FINALIZE_RC}" ;;
  *"suitecrm:app:upgrade "*)
    compgen -G "tmp/package/upgrade/*.zip" > /dev/null || exit 9
    cp "${SUITECRM_SEED_DIR}/VERSION" VERSION
    rm -f public/installed.flag .tree-seeded
    exit "${STUB_UPGRADE_RC}"
    ;;
  *cache:warmup*) sleep "${STUB_WARMUP_SECONDS}"; exit "${STUB_WARMUP_RC}" ;;
esac
exit 0
"""

ZIP_STUB = """#!/usr/bin/env bash
pwd > "${4}"
"""

TOUCH_FAILING_ONCE = """#!/usr/bin/env bash
if [ ! -e "${STUB_ONCE}" ]; then : > "${STUB_ONCE}"; exit 1; fi
exec /usr/bin/touch "$@"
"""


class TestSuiteCrmEntrypoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.code = self.root / "code"
        self.code.mkdir()
        self.seed = self.root / "seed"
        self.plant(self.seed, PINNED)
        self.php_log = self.root / "php.log"
        self.php_log.touch()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in {"php": PHP_STUB, "zip": ZIP_STUB}.items():
            stub = bin_dir / name
            stub.write_text(body)
            stub.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "SUITECRM_APP_DIR": str(self.code),
            "SUITECRM_SEED_DIR": str(self.seed),
            "SUITECRM_APP_VERSION": PINNED,
            "SUITECRM_WEB_USER": pwd.getpwuid(os.getuid()).pw_name,
            "SUITECRM_WEB_GROUP": grp.getgrgid(os.getgid()).gr_name,
            "SUITECRM_ADMIN_USERNAME": "administrator",
            "SUITECRM_ADMIN_PASSWORD": "stub",
            "SUITECRM_DB_USER": "suitecrm",
            "SUITECRM_DB_PASSWORD": "stub",
            "SUITECRM_DB_HOST": "database",
            "SUITECRM_DB_PORT": "3306",
            "SUITECRM_DB_NAME": "suitecrm",
            "SUITECRM_URL": "https://suitecrm.example",
            "STUB_PHP_LOG": str(self.php_log),
            "STUB_UPGRADE_RC": "0",
            "STUB_FINALIZE_RC": "0",
            "STUB_WARMUP_SECONDS": "0",
            "STUB_WARMUP_RC": "0",
        }

    def plant(self, tree, version):
        for directory in ("public/legacy", "logs", "extensions"):
            (tree / directory).mkdir(parents=True, exist_ok=True)
        (tree / "VERSION").write_text(f"{version}\n")

    def install(self, version):
        self.plant(self.code, version)
        (self.code / "public/installed.flag").write_text("installed\n")

    def finish_boot(self):
        (self.code / BOOT_DONE).write_text(f"{PINNED}\n")

    def stubbed(self, **bodies):
        stub_dir = self.root / "stubs"
        stub_dir.mkdir()
        for name, body in bodies.items():
            stub = stub_dir / name
            stub.write_text(body)
            stub.chmod(0o755)
        return {
            "PATH": f"{stub_dir}{os.pathsep}{self.env['PATH']}",
            "STUB_ONCE": str(self.root / "stub-once"),
        }

    def cache_clears(self):
        return [c for c in self.php_calls() if "cache:clear" in c]

    def run_entrypoint(self, **env):
        return subprocess.run(
            ["sh", str(ENTRYPOINT), "true"],
            cwd=self.code,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def hold_lock(self, age=0, name=BOOT_LOCK):
        lock = self.code / name
        lock.mkdir(parents=True)
        if age:
            stamp = time.time() - age
            os.utime(lock, (stamp, stamp))
        return lock

    def spawn(self, marker, **env):
        proc = subprocess.Popen(
            ["sh", str(ENTRYPOINT), "touch", str(marker)],
            cwd=self.code,
            env={**self.env, **env},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def start(self, **env):
        done = self.run_entrypoint(**env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def text(self, name):
        path = self.code / name
        return path.read_text(encoding="utf-8").strip()  # nocheck: cache-read tempdir

    def php_calls(self):
        log = self.php_log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        return log.splitlines()

    def upgrade_calls(self):
        return [call for call in self.php_calls() if "suitecrm:app:upgrade" in call]

    def test_a_fresh_volume_is_seeded_and_stamped_with_the_seeded_version(self):
        self.start()
        self.assertEqual(self.text("VERSION"), PINNED)
        self.assertEqual(self.text(".tree-seeded"), PINNED)
        self.assertEqual(self.upgrade_calls(), [])

    def test_an_installed_tree_below_the_pin_runs_the_suitecrm_upgrade(self):
        self.install("8.9.1")
        self.start()
        self.assertEqual(self.upgrade_calls(), [UPGRADE, FINALIZE])

    def test_the_upgraded_tree_is_stamped_with_the_version_it_now_has(self):
        self.install("8.9.1")
        self.start()
        self.assertEqual(self.text(".tree-seeded"), PINNED)
        self.assertTrue((self.code / "public/installed.flag").is_file())
        self.assertFalse((self.code / "tmp/package/upgrade").exists())

    def test_a_stamp_claiming_the_pin_does_not_hide_an_older_tree(self):
        self.install("8.9.1")
        (self.code / ".tree-seeded").write_text(f"{PINNED}\n")
        self.start()
        self.assertEqual(self.upgrade_calls(), [UPGRADE, FINALIZE])

    def test_a_tree_on_the_pin_is_left_alone(self):
        self.install(PINNED)
        self.start()
        self.assertEqual(self.upgrade_calls(), [])
        self.assertFalse(any("suitecrm:app:install" in c for c in self.php_calls()))
        self.assertEqual(self.text(".tree-seeded"), PINNED)

    def test_a_tree_newer_than_the_pin_refuses_to_start(self):
        self.install("8.10.10")
        done = self.run_entrypoint()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("8.10.10", done.stderr)
        self.assertEqual(self.text("VERSION"), "8.10.10")
        self.assertEqual(self.upgrade_calls(), [])

    def test_a_restart_after_a_failed_finalize_repeats_the_upgrade(self):
        self.install("8.9.1")
        failed = self.run_entrypoint(STUB_FINALIZE_RC="1")
        self.assertNotEqual(failed.returncode, 0)
        self.start()
        self.assertEqual(self.upgrade_calls(), [UPGRADE, FINALIZE] * 2)
        self.assertEqual(self.text(".tree-seeded"), PINNED)

    def test_an_interrupted_upgrade_resumes_instead_of_reinstalling(self):
        self.install("8.9.1")
        failed = self.run_entrypoint(STUB_UPGRADE_RC="1")
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse((self.code / ".tree-seeded").exists())
        self.start()
        self.assertFalse(any("suitecrm:app:install" in c for c in self.php_calls()))
        self.assertEqual(self.upgrade_calls(), [UPGRADE, UPGRADE, FINALIZE])
        self.assertTrue((self.code / "public/installed.flag").is_file())

    def test_a_waiter_does_not_serve_while_the_leader_still_holds_the_boot_lock(
        self,
    ):
        self.install(PINNED)
        self.finish_boot()
        lock = self.hold_lock()
        marker = self.root / "served"
        proc = self.spawn(marker)
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        self.assertFalse(marker.exists())
        lock.rmdir()
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertTrue(marker.exists())
        self.assertEqual(self.php_calls(), [])
        self.assertFalse(lock.exists())

    def test_a_waiter_behind_a_failed_upgrade_resumes_it(self):
        self.install("8.9.1")
        lock = self.hold_lock()
        marker = self.root / "served"
        proc = self.spawn(marker)
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        lock.rmdir()
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.upgrade_calls(), [UPGRADE, FINALIZE])

    def test_a_lock_left_by_a_killed_leader_is_taken_over_with_the_cache_pass(self):
        self.install(PINNED)
        lock = self.hold_lock(age=300)
        marker = self.root / "served"
        proc = self.spawn(marker)
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertTrue(marker.exists())
        self.assertFalse(lock.exists())
        self.assertIn("bin/console cache:clear --no-warmup", self.php_calls())
        self.assertFalse((self.code / BOOT_GUARD).exists())

    def test_a_live_takeover_guard_blocks_the_stale_lock_takeover(self):
        self.install(PINNED)
        lock = self.hold_lock(age=300)
        guard = self.hold_lock(name=BOOT_GUARD)
        marker = self.root / "served"
        proc = self.spawn(marker)
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=3)
        self.assertFalse(marker.exists())
        self.assertTrue(lock.is_dir())
        guard.rmdir()
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertTrue(marker.exists())
        self.assertFalse(guard.exists())

    def test_a_guard_left_by_a_killed_contender_expires(self):
        self.install(PINNED)
        lock = self.hold_lock(age=300)
        guard = self.hold_lock(age=300, name=BOOT_GUARD)
        marker = self.root / "served"
        proc = self.spawn(marker)
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertTrue(marker.exists())
        self.assertFalse(lock.exists())
        self.assertFalse(guard.exists())
        self.assertNotEqual(self.cache_clears(), [])

    def test_contenders_for_a_stale_lock_elect_one_leader(self):
        self.install(PINNED)
        self.hold_lock(age=300)
        markers = [self.root / f"served-{n}" for n in range(3)]
        procs = [self.spawn(marker) for marker in markers]
        for proc in procs:
            _, err = proc.communicate(timeout=40)
            self.assertEqual(proc.returncode, 0, err)
        self.assertTrue(all(marker.exists() for marker in markers))
        self.assertEqual(len(self.cache_clears()), 1)
        self.assertFalse((self.code / BOOT_GUARD).exists())

    def test_a_failed_warmup_serves_without_the_boot_marker(self):
        self.install(PINNED)
        (self.code / "cache/prod").mkdir(parents=True)
        self.start(STUB_WARMUP_RC="1")
        self.assertFalse((self.code / BOOT_DONE).exists())
        self.start()
        self.assertEqual(len(self.cache_clears()), 2)
        self.assertEqual(self.text(BOOT_DONE), PINNED)

    def test_a_waiter_behind_an_interrupted_leader_runs_the_whole_boot(self):
        self.install(PINNED)
        lock = self.hold_lock()
        marker = self.root / "served"
        proc = self.spawn(marker)
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        lock.rmdir()
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertNotEqual(self.cache_clears(), [])
        self.assertEqual(self.text(BOOT_DONE), PINNED)

    def test_a_cache_left_by_an_interrupted_boot_is_refreshed(self):
        self.install(PINNED)
        (self.code / "cache/prod").mkdir(parents=True)
        self.start()
        self.assertNotEqual(self.cache_clears(), [])

    def test_a_completed_boot_keeps_its_prod_cache(self):
        self.install(PINNED)
        self.finish_boot()
        (self.code / "cache/prod").mkdir(parents=True)
        self.start()
        self.assertEqual(self.cache_clears(), [])

    def test_the_leader_withdraws_the_boot_marker_until_its_boot_is_done(self):
        self.install(PINNED)
        self.finish_boot()
        marker = self.root / "served"
        proc = self.spawn(marker, STUB_WARMUP_SECONDS="3")
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=1.5)
        self.assertFalse((self.code / BOOT_DONE).exists())
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(self.text(BOOT_DONE), PINNED)

    def test_the_leader_keeps_its_boot_lock_fresh_past_a_failed_touch(self):
        self.install(PINNED)
        lock = self.code / BOOT_LOCK
        marker = self.root / "served"
        proc = self.spawn(
            marker, STUB_WARMUP_SECONDS="26", **self.stubbed(touch=TOUCH_FAILING_ONCE)
        )
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=23)
        self.assertTrue((self.root / "stub-once").exists())
        self.assertLess(time.time() - lock.stat().st_mtime, 6)
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 0, err)
        self.assertFalse(lock.exists())


if __name__ == "__main__":
    unittest.main()
