"""verify/backup.sh owes no dump for a provider nobody on the host consumes.

A database provider deployed without a consumer holds only the databases its
engine creates for itself. No databases.csv row names it, so baudolo copies the
volume live and records it undumped, and the drill failed on data nobody wrote.
Every other undumped database volume, above all one whose consumer forgot to
seed its row, stays a failure.
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.recovery.layout import FILES_DIR, MANIFEST_FILE, MANIFEST_SCHEMA, SQL_DIR

from . import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "roles"
    / "svc-bkp-volume-2-local"
    / "files"
    / "test"
    / "verify"
    / "backup.sh"
)
GENERATION = "20260922135655"


def _verify(
    volume: str, engine: str, consumerless: str
) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as repo:
        generation = Path(repo) / GENERATION
        files = generation / volume / FILES_DIR
        files.mkdir(parents=True)
        (files / "PG_VERSION").write_text("17", encoding="utf-8")
        (generation / MANIFEST_FILE).write_text(
            json.dumps(
                {
                    "schema": MANIFEST_SCHEMA,
                    "layout": {"files_dir": FILES_DIR, "sql_dir": SQL_DIR},
                    "volumes": {
                        volume: {"database": True, "dumped": False, "engine": engine}
                    },
                }
            ),
            encoding="utf-8",
        )
        return _run(repo, consumerless)


def _verify_dump(name: str, body: bytes) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as repo:
        generation = Path(repo) / GENERATION
        sql = generation / "postgres_data" / SQL_DIR
        sql.mkdir(parents=True)
        (sql / name).write_bytes(body)
        (generation / MANIFEST_FILE).write_text(
            json.dumps(
                {
                    "schema": MANIFEST_SCHEMA,
                    "volumes": {
                        "postgres_data": {
                            "database": True,
                            "dumped": True,
                            "engine": "postgres",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        return _run(repo, "")


def _verify_checkout(
    repo_root: str, with_manifest: bool
) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as repo:
        generation = Path(repo) / GENERATION
        files = generation / "app_data" / FILES_DIR
        files.mkdir(parents=True)
        (files / "payload").write_text("data", encoding="utf-8")
        if with_manifest:
            (generation / MANIFEST_FILE).write_text(
                json.dumps(
                    {
                        "schema": MANIFEST_SCHEMA,
                        "volumes": {"app_data": {"database": False}},
                    }
                ),
                encoding="utf-8",
            )
        return _run_from(repo, "", repo_root)


def _run(repo: str, consumerless: str) -> subprocess.CompletedProcess[str]:
    return _run_from(repo, consumerless, str(PROJECT_ROOT))


def _run_from(
    repo: str, consumerless: str, repo_root: str
) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as bin_dir:
        python = Path(bin_dir) / "python3"
        python.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" -S "$@"\n', encoding="utf-8"
        )
        python.chmod(0o755)
        env = {
            **{key: value for key, value in os.environ.items() if key != "PYTHONPATH"},
            "REPO_DIR": repo,
            "NEWEST_GENERATION": GENERATION,
            "BKP_TEST_REPO_ROOT": repo_root,
            "BKP_TEST_PYTHON": str(python),
            "BKP_TEST_CONSUMERLESS_DB_VOLUMES": consumerless,
        }
        return subprocess.run(
            ["bash", str(SCRIPT)],
            capture_output=True,
            text=True,
            env=env,
            cwd=repo,
            check=False,
        )


class TestVerifyBackup(unittest.TestCase):
    def assert_passes(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("nothing owes a dump", result.stdout)

    def assert_fails(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("but no sql dump", result.stdout)

    def test_an_unconsumed_provider_owes_no_dump(self) -> None:
        self.assert_passes(_verify("postgres_data", "postgres", "postgres_data"))

    def test_a_consumed_provider_owes_a_dump(self) -> None:
        self.assert_fails(_verify("postgres_data", "postgres", ""))

    def test_only_the_named_volume_is_released(self) -> None:
        self.assert_fails(_verify("mariadb_data", "mariadb", "postgres_data"))

    def test_a_name_is_matched_whole_not_as_a_prefix(self) -> None:
        self.assert_fails(_verify("postgres_data", "postgres", "postgres"))

    def test_every_entry_of_a_multi_volume_list_is_released(self) -> None:
        self.assert_passes(
            _verify("mariadb_data", "mariadb", "postgres_data,mariadb_data"),
        )


class TestDumpPayload(unittest.TestCase):
    def assert_payload(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: backup payload present", result.stdout)

    def assert_empty(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("every backed-up volume", result.stdout)

    def test_a_compressed_dump_counts(self) -> None:
        self.assert_payload(
            _verify_dump("zammad.backup.sql.gz", gzip.compress(b"SELECT 1;\n"))
        )

    def test_negative_control_a_compressed_empty_dump_is_empty(self) -> None:
        empty = gzip.compress(b"")
        self.assertGreater(len(empty), 0)
        self.assert_empty(_verify_dump("zammad.backup.sql.gz", empty))

    def test_a_plain_dump_from_before_baudolo_8_counts(self) -> None:
        self.assert_payload(_verify_dump("zammad.backup.sql", b"SELECT 1;\n"))

    def test_negative_control_a_plain_empty_dump_is_empty(self) -> None:
        self.assert_empty(_verify_dump("zammad.backup.sql", b""))

    def test_negative_control_a_file_that_is_no_dump_does_not_count(self) -> None:
        self.assert_empty(_verify_dump("zammad.sql.tmp", b"SELECT 1;\n"))


class TestManifestReader(unittest.TestCase):
    def test_a_manifest_is_read_from_the_checkout(self) -> None:
        result = _verify_checkout(str(PROJECT_ROOT), with_manifest=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("carries a manifest", result.stdout)

    def test_a_generation_without_manifest_is_judged_by_footprint(self) -> None:
        result = _verify_checkout(str(PROJECT_ROOT), with_manifest=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("predates the manifest", result.stdout)

    def test_a_host_without_checkout_fails_instead_of_skipping_the_manifest(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as bare_host:
            result = _verify_checkout(bare_host, with_manifest=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("must be a repository checkout on this host", result.stdout)
        self.assertNotIn("predates the manifest", result.stdout)


if __name__ == "__main__":
    unittest.main()
