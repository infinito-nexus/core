import grp
import os
import pwd
import signal
import subprocess
import sys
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

FIXTURES = Path(__file__).parent / "fixtures"
PHP_STUB = FIXTURES / "php.sh"
ZIP_STUB = FIXTURES / "zip.sh"
TOUCH_FAILING_ONCE = FIXTURES / "touch-failing-once.sh"
RM_PAUSING_AFTER_THE_TAKEOVER = FIXTURES / "rm-pausing-after-the-takeover.sh"
RMDIR_PAUSING_AFTER_THE_RELEASE = FIXTURES / "rmdir-pausing-after-the-release.sh"
MKDIR_GUARD_BARRIER = FIXTURES / "mkdir-guard-barrier.sh"
CURL_STUB = FIXTURES / "curl.sh"
ARGUMENTS_STUB = FIXTURES / "arguments.sh"
IDP_KEY = (
    "<md:KeyDescriptor{use}><ds:KeyInfo><ds:X509Data>"
    "<ds:X509Certificate>{certificate}</ds:X509Certificate>"
    "</ds:X509Data></ds:KeyInfo></md:KeyDescriptor>"
)

POSIX_MKDIR = f"""#!{sys.executable}
import os
import sys

parents = sys.argv[1:2] == ["-p"]
for path in sys.argv[1 + parents :]:
    try:
        if parents:
            os.makedirs(path, exist_ok=True)
        else:
            os.mkdir(path)
    except OSError as error:
        sys.exit(f"mkdir: cannot create directory '{{path}}': {{error.strerror}}")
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
        (bin_dir / "php").symlink_to(PHP_STUB)
        (bin_dir / "zip").symlink_to(ZIP_STUB)
        mkdir = bin_dir / "mkdir"
        mkdir.write_text(POSIX_MKDIR)
        mkdir.chmod(0o755)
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
            "STUB_POSIX_MKDIR": str(bin_dir / "mkdir"),
            "STUB_INSTALL_RC": "0",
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

    def stubbed(self, **fixtures):
        stub_dir = self.root / "stubs"
        stub_dir.mkdir()
        for name, fixture in fixtures.items():
            (stub_dir / name).symlink_to(fixture)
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

    def spawn(self, marker, new_session=False, **env):
        proc = subprocess.Popen(
            ["sh", str(ENTRYPOINT), "touch", str(marker)],
            cwd=self.code,
            env={**self.env, **env},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=new_session,
        )
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def wait_until(self, ready):
        deadline = time.monotonic() + 20
        while not ready():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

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

    def extension_config(self, content):
        config = self.code / "extensions/site/config/packages/session.yaml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(content)
        return config

    def booted_with_cache(self, content):
        self.install(PINNED)
        (self.code / "cache/prod").mkdir(parents=True)
        config = self.extension_config(content)
        self.start()
        self.php_log.write_text("")
        return config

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
        barrier = self.root / "barrier"
        barrier.mkdir()
        env = {
            **self.stubbed(mkdir=MKDIR_GUARD_BARRIER),
            "STUB_GUARD": str(self.code / BOOT_GUARD),
            "STUB_BARRIER": str(barrier),
            "STUB_CONTENDERS": "3",
        }
        markers = [self.root / f"served-{n}" for n in range(3)]
        procs = [self.spawn(marker, **env) for marker in markers]
        for proc in procs:
            _, err = proc.communicate(timeout=40)
            self.assertEqual(proc.returncode, 0, err)
        self.assertEqual(len(list(barrier.iterdir())), 3)
        self.assertTrue(all(marker.exists() for marker in markers))
        self.assertEqual(len(self.cache_clears()), 1)
        self.assertFalse((self.code / BOOT_GUARD).exists())

    def test_a_takeover_that_finds_the_boot_done_meanwhile_runs_no_second_pass(self):
        self.install(PINNED)
        lock = self.hold_lock(age=300)
        go = self.root / "go"
        contender = self.spawn(
            self.root / "served",
            STUB_LOCK=str(lock),
            STUB_GO=str(go),
            **self.stubbed(rm=RM_PAUSING_AFTER_THE_TAKEOVER),
        )
        self.wait_until((self.root / "stub-once").exists)
        self.start()
        go.touch()
        _, err = contender.communicate(timeout=20)
        self.assertEqual(contender.returncode, 0, err)
        self.assertEqual(len(self.cache_clears()), 1)
        self.assertEqual(self.text(BOOT_DONE), PINNED)
        self.assertFalse(lock.exists())

    def test_a_leader_stopped_mid_boot_removes_only_its_own_lock(self):
        self.install(PINNED)
        lock = self.code / BOOT_LOCK
        go = self.root / "go"
        leader = self.spawn(
            self.root / "served",
            new_session=True,
            STUB_WARMUP_SECONDS="30",
            STUB_LOCK=str(lock),
            STUB_GO=str(go),
            **self.stubbed(rmdir=RMDIR_PAUSING_AFTER_THE_RELEASE),
        )
        self.wait_until(lambda: any("cache:warmup" in c for c in self.php_calls()))
        os.killpg(leader.pid, signal.SIGTERM)
        self.wait_until((self.root / "stub-once").exists)
        lock.mkdir()
        go.touch()
        _, err = leader.communicate(timeout=20)
        self.assertEqual(leader.returncode, 143, err)
        self.assertTrue(lock.is_dir())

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

    def test_a_restart_with_the_same_extension_config_keeps_the_prod_cache(self):
        config = self.booted_with_cache("handler: redis\n")
        os.utime(config, (config.stat().st_mtime + 600,) * 2)
        self.start()
        self.assertEqual(self.cache_clears(), [])

    def test_a_changed_extension_config_refreshes_the_prod_cache(self):
        self.booted_with_cache("handler: redis\n")
        self.extension_config("handler: files\n")
        self.start()
        self.assertEqual(len(self.cache_clears()), 1)

    def test_a_changed_mounted_backend_class_refreshes_the_prod_cache(self):
        self.booted_with_cache("handler: redis\n")
        backend = self.code / "extensions/site/backend/Sync.php"
        backend.parent.mkdir(parents=True)
        backend.write_text("<?php\n")
        self.start()
        self.assertEqual(len(self.cache_clears()), 1)

    def installer_arguments(self):
        lines = self.php_calls()
        return lines[lines.index("suitecrm:app:install") + 1 :]

    def test_both_passwords_reach_the_installer_as_they_are(self):
        self.start(
            SUITECRM_ADMIN_PASSWORD="admin $HOME *",
            SUITECRM_DB_PASSWORD="database 'a' \"b\"",
            **self.stubbed(php=ARGUMENTS_STUB),
        )
        arguments = self.installer_arguments()
        for option, password in (("-p", "admin $HOME *"), ("-P", "database 'a' \"b\"")):
            with self.subTest(option=option):
                self.assertEqual(arguments[arguments.index(option) + 1], password)

    def test_an_installation_that_broke_off_is_repeated_at_the_next_start(self):
        failed = self.run_entrypoint(STUB_INSTALL_RC="1")
        self.assertNotEqual(failed.returncode, 0, failed.stderr)
        self.assertFalse(
            (self.code / "public/installed.flag").exists(),
            "the broken installation counts as finished",
        )
        self.php_log.write_text("")
        self.start()
        self.assertTrue(any("suitecrm:app:install" in c for c in self.php_calls()))
        self.assertTrue((self.code / "public/installed.flag").is_file())

    def start_with_idp(self, descriptor):
        """
        Args:
            descriptor: answer of the identity provider.

        Returns:
            The finished start; its stdout is the certificate the application sees.
        """
        answer = self.root / "descriptor.xml"
        answer.write_text(descriptor)
        return subprocess.run(
            ["sh", str(ENTRYPOINT), "printenv", "SAML_IDP_X509CERT"],
            cwd=self.code,
            env={
                **self.env,
                **self.stubbed(curl=CURL_STUB),
                "SUITECRM_SAML_IDP_DESCRIPTOR_URL": "https://idp.example/descriptor",
                "STUB_DESCRIPTOR": str(answer),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_application_trusts_the_key_the_idp_signs_with(self):
        done = self.start_with_idp(
            IDP_KEY.format(use=' use="encryption"', certificate="ENCRYPTION")
            + IDP_KEY.format(use=' use="signing"', certificate="SIGNING")
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "SIGNING\n")

    def test_a_key_without_a_stated_use_is_trusted(self):
        done = self.start_with_idp(IDP_KEY.format(use="", certificate="ANY"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "ANY\n")

    def test_a_descriptor_without_a_certificate_stops_before_the_installation(self):
        done = self.start_with_idp("<html>Bad Gateway</html>")
        self.assertNotEqual(done.returncode, 0, done.stderr)
        self.assertIn("no X509Certificate", done.stderr)
        self.assertEqual(self.php_calls(), [])


if __name__ == "__main__":
    unittest.main()
