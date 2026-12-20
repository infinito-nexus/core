# covers: ** reason: it opens SQLite, whose file reads observe cannot record
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import functools
import io
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main, mock

from .test_script import (
    CENTOS_TARGET,
    GRYPE_HOST,
    GRYPE_PHP_RUNTIME,
    OSV_HOST,
    SCRIPT,
    STRICT,
    TRIVY_HOST,
    FakeEngines,
    _age,
    _config,
    _rule,
    _suppressions,
)

OSV_SOURCE = f"{SCRIPT.WORK}/{CENTOS_TARGET.key}.osv.cdx.json"
OSV_REPORT = {
    "results": [
        {**result, "source": {**result["source"], "path": OSV_SOURCE}}
        for result in OSV_HOST["results"]
    ]
}
REPORTS = {
    "trivy.json": TRIVY_HOST,
    "grype.json": GRYPE_HOST,
    "runtime.grype.json": GRYPE_PHP_RUNTIME,
    "json": OSV_REPORT,
}
CASES = {
    "trivy": (["syft", "trivy"], "trivy", "--image-src"),
    "grype": (["syft", "grype"], "grype", f"{SCRIPT.WORK}/abc.grype.json"),
    "runtime.grype": (
        ["syft", "trivy"],
        "grype",
        f"{SCRIPT.WORK}/abc.runtime.grype.json",
    ),
    "osv": (["syft", "osv"], "osv", f"{SCRIPT.WORK}/osv.json"),
}
VERDICT = SCRIPT.verdict_inputs(_config(), _suppressions())
DURATION = re.compile(r"^⏱️ (?P<label>.+): \d+\.\d+s$")
GRYPE_CASES = ("grype", "runtime.grype")


def grype_database(path: Path, built: dt.datetime) -> None:
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE db_metadata (build_timestamp TEXT)")
        db.execute("INSERT INTO db_metadata VALUES (?)", (str(built),))
        db.commit()


class MissingEcosystemEngines(FakeEngines):
    def __call__(self, argv):
        if "--offline-vulnerabilities" in argv and SCRIPT.OSV_DOWNLOAD not in argv:
            with self.lock:
                self.calls.append(list(argv))
            return SimpleNamespace(
                returncode=128,
                stdout="",
                stderr="could not load db for PyPI ecosystem: no offline",
            )
        return super().__call__(argv)


class TestReportReuse(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for name in ("db", "sbom", "work"):
            (root / name).mkdir()
        self.layout = SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=root / "db",
            sbom=root / "sbom",
            work=root / "work",
            excludes=("/proc",),
            exclude_names=(),
        )
        self.images = {engine: f"{engine}:1" for engine in SCRIPT.ENGINES}
        self.image_ids = {
            image: f"sha256:{engine}-1" for engine, image in self.images.items()
        }
        for engine in SCRIPT.SCANNERS:
            for marker in SCRIPT.DB_MARKERS[engine]:
                path = self.layout.databases / engine / marker
                if marker == SCRIPT.OSV_DB_LAYOUT:
                    path = path / "npm.zip"
                path.parent.mkdir(parents=True, exist_ok=True)
                if engine == "grype":
                    grype_database(path, dt.datetime.now(tz=dt.UTC))
                else:
                    path.write_text("db", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _scan(self, engines, target, verdict, *, db_update=False):
        for stale in self.layout.work.iterdir():
            stale.unlink()
        runner = FakeEngines(self.layout, REPORTS, image_ids=self.image_ids)
        with (
            mock.patch.object(SCRIPT, "pause"),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            findings, errors = SCRIPT.scan(
                [target],
                _config(targets=["container"], engines=engines, db_update=db_update),
                SCRIPT.Engines(self.images, runner),
                self.layout,
                verdict,
            )
        self.assertEqual(errors, [])
        return findings, runner, out.getvalue()

    def _runs(self, runner, marker):
        return len([call for call in runner.calls if marker in call])

    def _refresh(self, engine):
        marker = SCRIPT.DB_MARKERS[engine][0]
        path = self.layout.databases / engine / marker
        if path.is_dir():
            path = path / "npm.zip"
        if engine == "grype":
            path.unlink()
            grype_database(path, dt.datetime.now(tz=dt.UTC))
        else:
            path.write_text("refreshed db", encoding="utf-8")

    def _forget(self):
        for stale in self.layout.sbom.iterdir():
            stale.unlink()

    def _rescanned(self, name, change, target, verdict):
        engines, _engine, marker = CASES[name]
        self._forget()
        self._scan(engines, CENTOS_TARGET, VERDICT)
        change()
        _findings, runner, _out = self._scan(engines, target, verdict)
        return self._runs(runner, marker)

    def test_unchanged_inputs_reuse_every_engine_report(self):
        for name, (engines, _engine, marker) in CASES.items():
            with self.subTest(name):
                self._forget()
                first, first_runner, _out = self._scan(engines, CENTOS_TARGET, VERDICT)
                second, second_runner, out = self._scan(engines, CENTOS_TARGET, VERDICT)
                self.assertEqual(
                    (
                        self._runs(first_runner, marker),
                        self._runs(second_runner, marker),
                    ),
                    (1, 0),
                )
                self.assertTrue(first)
                self.assertEqual(sorted(map(repr, second)), sorted(map(repr, first)))
                self.assertIn(f"ℹ️ {name}: 1 report(s) of unchanged inputs reused", out)

    def test_a_refreshed_database_scans_again(self):
        for name, (_engines, engine, _marker) in CASES.items():
            with self.subTest(name):
                self.assertEqual(
                    self._rescanned(
                        name,
                        functools.partial(self._refresh, engine),
                        CENTOS_TARGET,
                        VERDICT,
                    ),
                    1,
                )

    def test_a_new_image_digest_scans_again(self):
        moved = dataclasses.replace(CENTOS_TARGET, ref="sha256:moved")
        for name in CASES:
            with self.subTest(name):
                self.assertEqual(self._rescanned(name, lambda: None, moved, VERDICT), 1)

    def test_a_new_engine_image_scans_again(self):
        for name, (_engines, engine, _marker) in CASES.items():
            with self.subTest(name):
                image = self.images[engine]
                self.assertEqual(
                    self._rescanned(
                        name,
                        functools.partial(
                            self.image_ids.update, {image: "sha256:moved"}
                        ),
                        CENTOS_TARGET,
                        VERDICT,
                    ),
                    1,
                )
                self.image_ids[image] = f"sha256:{engine}-1"

    def test_a_changed_threshold_scans_again(self):
        strict = SCRIPT.verdict_inputs(_config(severity=STRICT), _suppressions())
        for name in CASES:
            with self.subTest(name):
                self.assertEqual(
                    self._rescanned(name, lambda: None, CENTOS_TARGET, strict), 1
                )

    def test_a_changed_suppression_scans_again(self):
        suppressed = SCRIPT.verdict_inputs(
            _config(), _suppressions(host={"grype": (_rule(),)})
        )
        for name in CASES:
            with self.subTest(name):
                self.assertEqual(
                    self._rescanned(name, lambda: None, CENTOS_TARGET, suppressed), 1
                )

    def test_a_grype_database_past_its_allowed_age_scans_again(self):
        for name in GRYPE_CASES:
            with self.subTest(name):
                engines, _engine, marker = CASES[name]
                self._forget()
                self._scan(engines, CENTOS_TARGET, VERDICT)
                with mock.patch.object(SCRIPT, "GRYPE_MAX_BUILT_AGE", dt.timedelta(0)):
                    _findings, runner, _out = self._scan(
                        engines, CENTOS_TARGET, VERDICT
                    )
                self.assertEqual(self._runs(runner, marker), 1)

    def test_an_unreadable_grype_build_time_reuses_nothing(self):
        (self.layout.databases / "grype" / SCRIPT.DB_MARKERS["grype"][0]).write_text(
            "db", encoding="utf-8"
        )
        for name in GRYPE_CASES:
            with self.subTest(name):
                engines, _engine, marker = CASES[name]
                self._forget()
                self._scan(engines, CENTOS_TARGET, VERDICT)
                _findings, runner, _out = self._scan(engines, CENTOS_TARGET, VERDICT)
                self.assertEqual(self._runs(runner, marker), 1)

    def _age_osv_database(self, hours):
        stamp = time.time() - hours * 3600
        database = self.layout.databases / "osv" / SCRIPT.OSV_DB_LAYOUT / "npm.zip"
        os.utime(database, (stamp, stamp))

    def test_a_fresh_osv_database_is_kept_and_its_report_reused(self):
        engines, _engine, marker = CASES["osv"]
        self._age_osv_database(1)
        config = _config(targets=["container"], engines=engines, db_update=True)
        self.assertEqual(
            SCRIPT.database_stamp(self.layout.databases, "osv", config),
            SCRIPT.database_version(self.layout.databases, "osv"),
        )
        _findings, first, _out = self._scan(
            engines, CENTOS_TARGET, VERDICT, db_update=True
        )
        _findings, second, _out = self._scan(
            engines, CENTOS_TARGET, VERDICT, db_update=True
        )
        self.assertEqual(
            (self._runs(first, marker), self._runs(second, marker)), (1, 0)
        )
        self.assertEqual(self._runs(first, "--download-offline-databases"), 0)

    def test_a_fresh_osv_database_without_an_ecosystem_downloads_on_a_rerun(self):
        engines, _engine, marker = CASES["osv"]
        self._age_osv_database(1)
        runner = MissingEcosystemEngines(self.layout, REPORTS, image_ids=self.image_ids)
        with (
            mock.patch.object(SCRIPT, "pause"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            _findings, errors = SCRIPT.scan(
                [CENTOS_TARGET],
                _config(targets=["container"], engines=engines, db_update=True),
                SCRIPT.Engines(self.images, runner),
                self.layout,
                VERDICT,
            )
        self.assertEqual(
            (
                [
                    SCRIPT.OSV_DOWNLOAD in call
                    for call in runner.calls
                    if marker in call
                ],
                errors,
            ),
            ([False, True], []),
        )
        self.assertFalse(
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "osv").exists()
        )

    def test_a_stale_osv_database_is_refreshed_inside_the_scan(self):
        engines, _engine, _marker = CASES["osv"]
        self._age_osv_database(7)
        config = _config(targets=["container"], engines=engines, db_update=True)
        self.assertIsNone(SCRIPT.database_stamp(self.layout.databases, "osv", config))
        _findings, runner, _out = self._scan(
            engines, CENTOS_TARGET, VERDICT, db_update=True
        )
        self.assertEqual(self._runs(runner, "--download-offline-databases"), 1)

    def test_osv_refreshing_its_database_inside_the_scan_reuses_nothing(self):
        engines, _engine, marker = CASES["osv"]
        self._age_osv_database(7)
        self._scan(engines, CENTOS_TARGET, VERDICT, db_update=True)
        _findings, runner, _out = self._scan(
            engines, CENTOS_TARGET, VERDICT, db_update=True
        )
        self.assertEqual(self._runs(runner, marker), 1)
        self.assertFalse(
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "osv").exists()
        )

    def test_the_host_root_is_never_reused_by_trivy(self):
        host = SCRIPT.host_target("node")
        for _ in range(2):
            _findings, runner, _out = self._scan(["syft", "trivy"], host, VERDICT)
            self.assertEqual(self._runs(runner, "rootfs"), 1)

    def test_every_reused_report_survives_the_prune_until_it_ages_out(self):
        for name, (engines, _engine, _marker) in CASES.items():
            with self.subTest(name):
                self._forget()
                self._scan(engines, CENTOS_TARGET, VERDICT)
                path = SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, name)
                _age(path)
                self._scan(engines, CENTOS_TARGET, VERDICT)
                SCRIPT.prune_sboms(self.layout)
                self.assertTrue(path.is_file())
                _age(path)
                SCRIPT.prune_sboms(self.layout)
                self.assertFalse(path.exists())

    def test_the_host_reports_stay_out_of_the_shared_directory(self):
        host = SCRIPT.host_target("node")
        for _ in range(2):
            _findings, runner, _out = self._scan(["syft", "grype"], host, VERDICT)
        self.assertEqual(self._runs(runner, f"{SCRIPT.WORK}/host.grype.json"), 0)
        self.assertEqual(
            [
                path.name
                for path in self.layout.sbom.iterdir()
                if path.name != SCRIPT.CACHE_LOCK
            ],
            [],
        )


class TestStepDuration(TestCase):
    def _step(self, label):
        return SCRIPT.Step(label, ("engine", label), SCRIPT.SUCCESS, "tmp", False)

    def test_every_engine_step_logs_one_duration_line(self):
        steps = [self._step("trivy container a:1"), self._step("grype container a:1")]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            errors = SCRIPT._run_steps(
                steps, lambda _argv: SimpleNamespace(returncode=0, stdout="", stderr="")
            )
        lines = out.getvalue().splitlines()
        self.assertEqual(errors, [])
        self.assertEqual(
            [DURATION.match(line)["label"] for line in lines],
            ["trivy container a:1", "grype container a:1"],
        )

    def test_a_failing_step_still_logs_its_duration(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            errors = SCRIPT._run_steps(
                [self._step("osv sbom")],
                lambda _argv: SimpleNamespace(returncode=2, stdout="", stderr="boom"),
            )
        self.assertTrue(errors)
        self.assertEqual(DURATION.match(out.getvalue().strip())["label"], "osv sbom")


if __name__ == "__main__":
    main()
