import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase, main, mock

from utils.recovery import layout

from . import PROJECT_ROOT


def load_target_module():
    script_path = (
        PROJECT_ROOT
        / "roles"
        / "svc-bkp-volume-2-local"
        / "files"
        / "python"
        / "baudolo"
        / "ha_gate.py"
    )
    spec = importlib.util.spec_from_file_location("baudolo_ha_gate", script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


GATE = load_target_module()
PG = {
    "engine": "postgres",
    "service": "postgres_postgres-mgr-01",
    "volume": "postgres_data",
    "probe": ["/usr/bin/primary-probe-postgres", "postgres", "postgres-mgr-01"],
}
LDAP = {
    "engine": "openldap",
    "service": "openldap_openldap-mgr-01",
    "volume": "openldap_data",
    "probe": ["/usr/bin/primary-probe-openldap", "openldap", "openldap-mgr-01"],
}


def done(rc=0, stdout=""):
    return subprocess.CompletedProcess([], rc, stdout=stdout, stderr="")


def runner_for(probe_rc=0):
    calls = []

    def runner(argv):
        calls.append(list(argv))
        return done(probe_rc)

    runner.calls = calls
    return runner


class TestProbe(TestCase):
    def test_primary_when_probe_answers(self):
        self.assertEqual(GATE.probe_role(PG, runner_for(probe_rc=0)), GATE.PRIMARY)

    def test_replica_when_probe_refuses(self):
        self.assertEqual(GATE.probe_role(LDAP, runner_for(probe_rc=1)), GATE.REPLICA)

    def test_unknown_when_probe_cannot_ask(self):
        for rc in (2, 64, 125, 126, 127):
            with self.subTest(rc=rc):
                self.assertEqual(
                    GATE.probe_role(LDAP, runner_for(probe_rc=rc)), GATE.UNKNOWN
                )

    def test_absent_when_the_instance_is_not_deployed(self):
        self.assertEqual(GATE.probe_role(PG, runner_for(probe_rc=3)), GATE.ABSENT)

    def test_runs_the_engine_probe_argv(self):
        runner = runner_for()
        GATE.probe_role(PG, runner)
        self.assertEqual(runner.calls, [PG["probe"]])

    def test_missing_probe_argv_raises(self):
        with self.assertRaises(ValueError):
            GATE.probe_role({**PG, "probe": "patroni"}, runner_for())

    def test_unknown_answer_reports_the_probe_exit_code(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(GATE.probe_role(PG, runner_for(probe_rc=2)), GATE.UNKNOWN)
        self.assertIn(f"the probe of {PG['service']} exited 2", err.getvalue())

    def test_probe_that_cannot_run_is_unknown_and_reported(self):
        def missing(argv):
            raise FileNotFoundError(argv[0])

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(GATE.probe_role(PG, missing), GATE.UNKNOWN)
        self.assertIn(
            f"the probe of {PG['service']} could not run: FileNotFoundError",
            err.getvalue(),
        )


class TestPlan(TestCase):
    def test_only_confirmed_primary_dumps(self):
        roles = {PG["service"]: GATE.PRIMARY, LDAP["service"]: GATE.REPLICA}
        self.assertEqual(
            GATE.plan([PG, LDAP], roles), (["postgres_data"], ["openldap_data"])
        )

    def test_file_backed_primary_expects_no_dump(self):
        ldap = {**LDAP, "sql": False}
        roles = {ldap["service"]: GATE.PRIMARY}
        self.assertEqual(GATE.plan([ldap], roles), ([], []))

    def test_unknown_is_skipped(self):
        roles = {PG["service"]: GATE.UNKNOWN}
        self.assertEqual(GATE.plan([PG], roles), ([], ["postgres_data"]))

    def test_absent_is_left_to_the_standalone_backup(self):
        roles = {PG["service"]: GATE.ABSENT}
        self.assertEqual(GATE.plan([PG], roles), ([], []))


class TestWithExcluded(TestCase):
    def test_appends_flag(self):
        self.assertEqual(
            GATE.with_excluded(["baudolo", "--only-sql"], ["a"]),
            ["baudolo", "--only-sql", GATE.EXCLUDE_FLAG, "a"],
        )

    def test_merges_into_existing_flag(self):
        argv = ["baudolo", GATE.EXCLUDE_FLAG, "x", "--only-sql"]
        self.assertEqual(
            GATE.with_excluded(argv, ["a", "x"]),
            ["baudolo", GATE.EXCLUDE_FLAG, "x", "a", "--only-sql"],
        )

    def test_no_volumes_unchanged(self):
        self.assertEqual(GATE.with_excluded(["baudolo"], []), ["baudolo"])


class TestMissingDumps(TestCase):
    def _generation(self, volumes):
        root = Path(tempfile.mkdtemp())
        gen = root / "hash" / "repo" / "20261008"
        gen.mkdir(parents=True)
        (gen / GATE.MANIFEST_FILE).write_text(json.dumps({"volumes": volumes}))
        return root, gen

    def test_dumped_volume_passes(self):
        _, gen = self._generation({"postgres_data": {"database": True, "dumped": True}})
        self.assertEqual(GATE.missing_dumps(gen, ["postgres_data"]), [])

    def test_undumped_volume_fails(self):
        _, gen = self._generation(
            {"postgres_data": {"database": True, "dumped": False}}
        )
        self.assertEqual(GATE.missing_dumps(gen, ["postgres_data"]), ["postgres_data"])

    def test_a_missing_dump_takes_the_stamp_and_a_written_one_keeps_it(self):
        for dumped in (True, False):
            with self.subTest(dumped=dumped):
                _, gen = self._generation(
                    {"postgres_data": {"database": True, "dumped": dumped}}
                )
                stamp = gen / layout.STAMP_FILE
                stamp.touch()
                with contextlib.redirect_stderr(io.StringIO()):
                    written = GATE.every_dump_written(gen, ["postgres_data"])
                self.assertEqual(written, dumped)
                self.assertEqual(stamp.exists(), dumped)

    def test_absent_generation_fails(self):
        self.assertEqual(GATE.missing_dumps(None, ["v"]), ["v"])

    def test_nothing_expected_passes(self):
        self.assertEqual(GATE.missing_dumps(None, []), [])

    def test_newest_generation_and_purge(self):
        root, gen = self._generation({})
        files = gen / "postgres_data" / "files"
        files.mkdir(parents=True)
        self.assertEqual(GATE.newest_generation(root, "hash", "repo"), gen)
        GATE.purge_file_copies(gen, ["postgres_data"])
        self.assertFalse(files.exists())

    def test_a_manifest_path_outside_the_volume_is_not_purged(self):
        root, gen = self._generation({})
        (gen / "postgres_data").mkdir()
        outside = root / "keep"
        outside.mkdir()
        # nocheck: project-root-import  hostile manifest values, not paths
        for files_dir in ("../../../../keep", str(outside), "..", ["files"]):
            with self.subTest(files_dir=files_dir):
                (gen / GATE.MANIFEST_FILE).write_text(
                    json.dumps({"layout": {"files_dir": files_dir}})
                )
                GATE.purge_file_copies(gen, ["postgres_data"])
                self.assertTrue(outside.exists())
                self.assertTrue((gen / GATE.MANIFEST_FILE).exists())


class TestLinksInABackup(TestCase):
    """A link inside the backups never leads a deletion out of them."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.outside = self.root / "outside"
        (self.outside / "files").mkdir(parents=True)
        (self.outside / layout.STAMP_FILE).touch()
        self.repo = self.root / "backups" / "hash" / "repo"
        self.repo.mkdir(parents=True)

    def assert_outside_is_whole(self):
        self.assertTrue((self.outside / "files").is_dir())
        self.assertTrue((self.outside / layout.STAMP_FILE).is_file())

    def test_a_linked_volume_is_not_purged(self):
        generation = self.repo / "20261008"
        generation.mkdir()
        (generation / "postgres_data").symlink_to(self.outside)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            GATE.purge_file_copies(generation, ["postgres_data"])
        self.assert_outside_is_whole()
        self.assertIn(f"from {generation / 'postgres_data'} elsewhere", err.getvalue())

    def test_a_linked_generation_keeps_its_stamp_and_its_files(self):
        generation = self.repo / "20261008"
        generation.symlink_to(self.outside.parent)
        with contextlib.redirect_stderr(io.StringIO()):
            GATE.purge_file_copies(generation, [self.outside.name])
            GATE.withdraw_stamp(generation / self.outside.name)
        self.assert_outside_is_whole()

    def test_a_file_in_place_of_a_folder_is_reported_and_a_missing_one_is_not(self):
        generation = self.repo / "20261008"
        generation.mkdir()
        (generation / "postgres_data").touch()
        for volume, said in (("postgres_data", True), ("gone", False)):
            with self.subTest(volume=volume):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    GATE.purge_file_copies(generation, [volume])
                self.assertEqual(bool(err.getvalue()), said)

    def test_the_same_folders_without_a_link_are_cleaned(self):
        GATE.purge_file_copies(self.root, [self.outside.name])
        GATE.withdraw_stamp(self.outside)
        self.assertEqual(list(self.outside.iterdir()), [])


class TestMachineScope(TestCase):
    def test_a_newer_generation_of_another_machine_is_ignored(self):
        root = Path(tempfile.mkdtemp())
        own = root / "own" / "repo" / "20261008"
        own.mkdir(parents=True)
        pulled = root / "other" / "repo" / "20261009"
        pulled.mkdir(parents=True)
        os.utime(own, (1, 1))
        self.assertEqual(GATE.newest_generation(root, "own", "repo"), own)

    def test_machine_hash_matches_sha256sum_of_the_file(self):
        with tempfile.NamedTemporaryFile("wb", delete=False) as handle:
            handle.write(b"0123456789abcdef0123456789abcdef\n")
        self.assertEqual(
            GATE.machine_hash(Path(handle.name)),
            hashlib.sha256(b"0123456789abcdef0123456789abcdef\n").hexdigest(),
        )


class TestMain(TestCase):
    def setUp(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as handle:
            handle.write("0123456789abcdef0123456789abcdef\n")
        patcher = mock.patch.object(GATE, "MACHINE_ID_FILE", Path(handle.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _config(self, instances):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"instances": instances}, handle)
        return handle.name

    def test_usage_without_separator(self):
        self.assertEqual(GATE.main(["--config", "x"]), GATE.USAGE)

    def test_missing_dump_fails_loudly(self):
        backups = tempfile.mkdtemp()
        argv = [
            "--config",
            self._config([PG]),
            "--backups-dir",
            backups,
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        with mock.patch.object(GATE.subprocess, "run", return_value=done(0)) as run:
            self.assertEqual(GATE.main(argv, runner_for(probe_rc=0)), GATE.MISSING_DUMP)
        self.assertEqual(run.call_args.args[0], ["baudolo"])

    def test_replica_host_excludes_volume_and_succeeds(self):
        backups = tempfile.mkdtemp()
        argv = [
            "--config",
            self._config([PG]),
            "--backups-dir",
            backups,
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        with mock.patch.object(GATE.subprocess, "run", return_value=done(0)) as run:
            self.assertEqual(GATE.main(argv, runner_for(probe_rc=1)), 0)
        self.assertEqual(
            run.call_args.args[0], ["baudolo", GATE.EXCLUDE_FLAG, "postgres_data"]
        )

    def test_migrating_host_backs_up_the_standalone_engine(self):
        argv = [
            "--config",
            self._config([PG]),
            "--backups-dir",
            tempfile.mkdtemp(),
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        with mock.patch.object(GATE.subprocess, "run", return_value=done(0)) as run:
            self.assertEqual(GATE.main(argv, runner_for(probe_rc=3)), 0)
        self.assertEqual(run.call_args.args[0], ["baudolo"])

    def _beside_a_silent_instance(self, *, dumped, backup_rc, writes):
        """Back up a host whose PostgreSQL leads and whose OpenLDAP is silent.

        Args:
            dumped: whether the backup writes the dump of PostgreSQL.
            backup_rc: the exit code of the backup command.
            writes: whether the backup command gets as far as a new generation.

        Returns:
            The exit code of the gate, the backup command, what was reported and
            the names of the generations that still carry their stamp.
        """
        backups = Path(tempfile.mkdtemp())
        machine = GATE.machine_hash(GATE.MACHINE_ID_FILE)
        repo = backups / machine / "repo"
        older = repo / "20270101"
        older.mkdir(parents=True)
        (older / layout.STAMP_FILE).touch()
        os.utime(older, (1, 1))
        generation = repo / "20270102"
        ran = []

        def backup(command, check):
            ran.append(command)
            if not writes:
                return done(backup_rc)
            generation.mkdir()
            volumes = {PG["volume"]: {"database": True, "dumped": dumped}}
            manifest = json.dumps({"volumes": volumes})
            (generation / GATE.MANIFEST_FILE).write_text(manifest)
            (generation / layout.STAMP_FILE).touch()
            return done(backup_rc)

        argv = [
            "--config",
            self._config([PG, LDAP]),
            "--machine-id-file",
            str(GATE.MACHINE_ID_FILE),
            "--backups-dir",
            str(backups),
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        err = io.StringIO()
        with (
            mock.patch.object(GATE.subprocess, "run", side_effect=backup),
            contextlib.redirect_stderr(err),
        ):
            code = GATE.main(argv, lambda probe: done(0 if probe == PG["probe"] else 2))
        stamped = sorted(
            stamp.parent.name for stamp in repo.glob(f"*/{layout.STAMP_FILE}")
        )
        return code, ran, err.getvalue(), stamped

    def test_everything_else_is_backed_up_beside_a_silent_instance(self):
        code, ran, said, _ = self._beside_a_silent_instance(
            dumped=True, backup_rc=0, writes=True
        )
        self.assertEqual(code, GATE.PROBE_FAILED)
        self.assertEqual(ran, [["baudolo", GATE.EXCLUDE_FLAG, LDAP["volume"]]])
        self.assertIn(f"no backup of {LDAP['service']}", said)

    def test_a_backup_that_is_not_whole_loses_its_stamp(self):
        for dumped, backup_rc in ((True, 0), (False, 0), (True, 1)):
            with self.subTest(dumped=dumped, backup_rc=backup_rc):
                *_, stamped = self._beside_a_silent_instance(
                    dumped=dumped, backup_rc=backup_rc, writes=True
                )
                self.assertEqual(stamped, ["20270101"])

    def test_an_older_backup_keeps_its_stamp_when_no_new_one_is_written(self):
        *_, stamped = self._beside_a_silent_instance(
            dumped=False, backup_rc=2, writes=False
        )
        self.assertEqual(stamped, ["20270101"])

    def test_a_silent_instance_hides_no_other_failure(self):
        for dumped, backup_rc, expected in (
            (False, 0, GATE.MISSING_DUMP),
            (True, 5, 5),
        ):
            with self.subTest(dumped=dumped, backup_rc=backup_rc):
                code, *_ = self._beside_a_silent_instance(
                    dumped=dumped, backup_rc=backup_rc, writes=True
                )
                self.assertEqual(code, expected)

    def test_standalone_host_without_config_runs_unchanged(self):
        argv = [
            "--config",
            "/nonexistent.json",
            "--backups-dir",
            tempfile.mkdtemp(),
            "--repo-name",
            "repo",
            "--",
            "baudolo",
            "--only-sql",
        ]
        with mock.patch.object(GATE.subprocess, "run", return_value=done(0)) as run:
            self.assertEqual(GATE.main(argv, runner_for()), 0)
        self.assertEqual(run.call_args.args[0], ["baudolo", "--only-sql"])

    def test_baudolo_failure_propagates(self):
        argv = [
            "--config",
            "/nonexistent.json",
            "--backups-dir",
            tempfile.mkdtemp(),
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        with mock.patch.object(GATE.subprocess, "run", return_value=done(5)):
            self.assertEqual(GATE.main(argv, runner_for()), 5)

    def test_baudolo_failure_is_reported_on_the_gate_line(self):
        argv = [
            "--config",
            "/nonexistent.json",
            "--backups-dir",
            tempfile.mkdtemp(),
            "--repo-name",
            "repo",
            "--",
            "baudolo",
        ]
        err = io.StringIO()
        with (
            mock.patch.object(GATE.subprocess, "run", return_value=done(5)),
            contextlib.redirect_stderr(err),
        ):
            GATE.main(argv, runner_for())
        self.assertIn("baudolo-ha-gate: the backup command exited 5", err.getvalue())


if __name__ == "__main__":
    main()
