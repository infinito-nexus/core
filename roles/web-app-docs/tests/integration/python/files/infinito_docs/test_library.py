from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

library = importlib.import_module("infinito_docs.library")
builder = importlib.import_module("infinito_docs.builder")

FAKE_SPHINX = """#!/usr/bin/env python3
import os, pathlib, shutil, sys
src, out = pathlib.Path(sys.argv[3]), pathlib.Path(sys.argv[4])
environment = f"{os.environ.get('PYTHONUNBUFFERED')} {os.environ.get('DOCS_VERSION')}"
print("reading sources... [ 50%] index")
print("writing output... [100%] index")
if (src / "BROKEN").exists():
    print("Sphinx error: broken source")
    sys.exit(2)
(out / "html" / "docs").mkdir(parents=True)
shutil.copy(src / "VERSION", out / "html" / "version.txt")
(out / "html" / "index.html").write_text("root")
(out / "html" / "docs" / "index.html").write_text("docs")
(out / "html" / "environment.txt").write_text(environment)
"""

LOCK_PROBE = """
import fcntl, sys
with open(sys.argv[1], "a+") as handle:
    try:
        fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit(1)
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "tag.gpgSign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(repo: Path, version: str, *tags: str) -> None:
    (repo / "VERSION").write_text(version, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", version)
    for tag in tags:
        _git(repo, "tag", tag)


class LibraryFixture(unittest.TestCase):
    """Mirror, fake sphinx and data dir shared with the builder's own tests."""

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        root = Path(self._tmp.name)
        self.repo = root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        _commit(self.repo, "one", "v1.0.0", "v0.7.0-test")
        _commit(self.repo, "two", "v1.2.0", "latest")
        _commit(self.repo, "three")

        self.package = root / "package" / "infinito_docs"
        self.package.mkdir(parents=True)
        (self.package / "conf.py").write_text("", encoding="utf-8")

        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "sphinx-build").write_text(FAKE_SPHINX, encoding="utf-8")
        (bin_dir / "sphinx-build").chmod(0o755)
        path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        self._env = patch.dict(os.environ, {"PATH": path})
        self._env.start()
        self._commands = patch.object(
            builder, "generate_commands", lambda src: [[sys.executable, "-c", "pass"]]
        )
        self._commands.start()
        self._ttl = patch.object(library, "REFS_TTL_SECONDS", 0)
        self._ttl.start()

        self.data = root / "data"
        self.library = self._replica()
        self.library.fetch()

    def tearDown(self) -> None:
        self._ttl.stop()
        self._commands.stop()
        self._env.stop()
        self._tmp.cleanup()

    def _replica(self, preload=("de", "fr", "it")):
        return library.Library(
            str(self.repo),
            self.data,
            1,
            self.package,
            self.data / "no-snapshot",
            preload,
        )

    def _site(self, version: str, name: str) -> str:
        page = self.library.sites / version / "html" / name
        return page.read_text(encoding="utf-8")  # nocheck: cache-read

    def _state(self, replica, name: str) -> dict:
        (entry,) = [e for e in replica.status() if e["name"] == name]
        return entry


def write_killed_clone(killed: Path, url: str) -> None:
    """Lay out what ``git clone --mirror`` leaves when killed mid-transfer.

    Args:
        killed: the clone's target directory.
        url: the repository the clone was fetching.
    """
    (killed / "refs").mkdir(parents=True)
    (killed / "objects" / "pack").mkdir(parents=True)
    (killed / "objects" / "pack" / "tmp_pack_x").write_bytes(b"partial")
    (killed / "HEAD").write_text("ref: refs/heads/.invalid\n", encoding="utf-8")
    (killed / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"
        f'[remote "origin"]\n\turl = {url}\n'
        "\tfetch = +refs/*:refs/*\n\tmirror = true\n",
        encoding="utf-8",
    )


def timed_out_clone(attempts: list, unresolved_head: bool = False):
    """Return a ``subprocess.run`` whose first ``git clone`` dies at its timeout.

    Args:
        attempts: receives the argv of every clone attempt.
        unresolved_head: also fail every ``rev-parse --verify HEAD``.
    """
    real_run = subprocess.run

    def run(argv, *args, **kwargs):
        if unresolved_head and argv[-3:] == ["rev-parse", "--verify", "HEAD"]:
            raise subprocess.CalledProcessError(128, argv)
        if argv[:2] != ["git", "clone"]:
            return real_run(argv, *args, **kwargs)
        attempts.append(argv)
        if len(attempts) > 1:
            return real_run(argv, *args, **kwargs)
        write_killed_clone(Path(argv[-1]), argv[-2])
        raise subprocess.TimeoutExpired(argv, library.GIT_TIMEOUT_SECONDS)

    return run


class TestLibrary(LibraryFixture):
    def test_fetch_lists_latest_then_release_tags_and_queues_latest(self) -> None:
        self.assertEqual(self.library.versions(), ["latest", "v1.2.0", "v1.0.0"])
        self.assertEqual(self.library.refs()[0], _git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(self.library.next_queued(), "latest")
        self.assertEqual(self._state(self.library, "latest")["state"], "queued")

    def test_a_language_index_from_before_the_split_still_names_its_languages(
        self,
    ) -> None:
        index = self.library.translations / "latest" / "languages.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({"de": "Deutsch", "fr": "Français"}), "utf-8")
        site = self.library.translations / "latest" / "de" / "html"
        site.mkdir(parents=True, exist_ok=True)
        (site / "index.html").write_text("de", encoding="utf-8")

        known, built = self.library.languages("latest")

        self.assertEqual(sorted(known), ["de", "fr"])
        self.assertEqual(built, ["de"])
        self.assertFalse(self.library.translates("latest", "de"))
        self.assertFalse(
            self.library._current("latest", self.library.refs()[0]),
            "an index from before the split must not count as current, or the "
            "version never rebuilds and no language can ever be requested",
        )

    def test_a_served_tag_with_a_stale_index_is_queued_again(self) -> None:
        self.library.request("v1.0.0")
        self.library.build("v1.0.0")
        self.assertTrue(self.library.servable("v1.0.0"))
        index = self.library.translations / "v1.0.0" / "languages.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({"de": "Deutsch"}), encoding="utf-8")

        self.library.fetch()

        self.assertTrue(
            self.library.is_queued("v1.0.0"),
            "a tag is built on demand and then never revisited, so nothing else "
            "would ever notice its index predates the split",
        )

    def test_a_current_tag_is_not_queued_again(self) -> None:
        self.library.request("v1.0.0")
        self.library.build("v1.0.0")

        self.library.fetch()

        self.assertFalse((self.library.queue / "v1.0.0").exists())

    def test_a_requested_language_outruns_an_older_background_one(self) -> None:
        background = self.library.queue / "background"
        background.mkdir(parents=True, exist_ok=True)
        for stale in (*self.library.queue.iterdir(), *background.iterdir()):
            if stale.is_file():
                stale.unlink()
        (background / "latest:ar").touch()
        (self.library.queue / "latest:de").touch()

        self.assertEqual(self.library.next_queued(), "latest:de")

        self.library._dequeue("latest:de")
        self.assertEqual(self.library.next_queued(), "latest:ar")
        self.library._dequeue("latest:ar")
        self.assertIsNone(self.library.next_queued())

    def test_new_commit_requeues_latest_while_the_old_site_stays_served(self) -> None:
        self.library.build("latest")
        _commit(self.repo, "four")

        self.library.fetch()

        entry = self._state(self.library, "latest")
        self.assertEqual((entry["state"], entry["built"]), ("queued", True))
        self.assertEqual(self._site("latest", "version.txt"), "three")
        self.library.build("latest")
        self.assertEqual(self._site("latest", "version.txt"), "four")

    def test_a_failure_of_another_image_does_not_keep_a_site_unbuilt(self) -> None:
        head = self.library.refs()[0]
        self.library._dequeue("latest")
        self.library._save_state("latest", state="failed", ref=head, log=["gone"])

        self.assertFalse(self.library.failed("latest"))
        self.library.request("latest", background=True)
        self.assertTrue(self.library.is_queued("latest"))

    def test_unknown_version_is_dropped_from_the_queue(self) -> None:
        self.library.request("v9.9.9")
        self.library.build("v9.9.9")

        self.assertFalse((self.library.sites / "v9.9.9").exists())
        self.assertFalse((self.library.queue / "v9.9.9").exists())

    def test_queue_is_served_oldest_request_first(self) -> None:
        self.library.request("latest")
        self.library.request("v1.0.0")
        self.library.request("v1.2.0")
        os.utime(self.library.queue / "latest", (3000, 3000))
        os.utime(self.library.queue / "v1.0.0", (2000, 2000))
        os.utime(self.library.queue / "v1.2.0", (1000, 1000))

        self.assertEqual(self.library.next_queued(), "v1.2.0")

    def test_replicas_share_queue_states_and_sites(self) -> None:
        other = self._replica()

        other.request("v1.0.0")
        self.assertEqual(self._state(self.library, "v1.0.0")["state"], "queued")
        self.library.build("v1.0.0")

        self.assertEqual(self._state(other, "v1.0.0")["state"], "ready")
        html = (self.data / "sites" / "v1.0.0" / "html").resolve()
        self.assertEqual(other.resolve("v1.0.0", "docs"), html / "docs" / "index.html")

    def test_only_one_process_holds_the_builder_lock(self) -> None:
        def other_process_gets_lock() -> bool:
            probe = [sys.executable, "-c", LOCK_PROBE, str(self.library.lock_file)]
            return subprocess.run(probe, check=False).returncode == 0

        self.assertTrue(other_process_gets_lock())
        self.assertTrue(self.library.acquire_builder())
        self.assertTrue(self.library.acquire_builder())
        self.assertFalse(other_process_gets_lock())

    def test_resolve_stays_inside_the_site(self) -> None:
        self.library.build("latest")
        html = (self.library.sites / "latest" / "html").resolve()

        self.assertEqual(self.library.resolve("latest", ""), html / "index.html")
        self.assertEqual(
            self.library.resolve("latest", "docs"), html / "docs" / "index.html"
        )
        self.assertIsNone(self.library.resolve("latest", "missing.html"))
        self.assertIsNone(self.library.resolve("latest", "../ref"))
        self.assertIsNone(self.library.resolve("latest", "/etc/passwd"))

    def test_a_ref_read_that_times_out_reads_as_no_mirror(self) -> None:
        timeout = subprocess.TimeoutExpired(["git", "rev-parse", "HEAD"], 1)
        with patch.object(self.library, "_git", side_effect=timeout):
            self.assertEqual(self.library.refs(), ("", []))


class TestClone(LibraryFixture):
    def test_a_clone_killed_at_its_timeout_is_cloned_again(self) -> None:
        shelf = library.Library(
            str(self.repo), self.data / "fresh", 1, self.package, self.data / "none"
        )
        attempts: list = []
        with patch.object(subprocess, "run", timed_out_clone(attempts)):
            with self.assertRaises(subprocess.TimeoutExpired):
                shelf.fetch()
            self.assertEqual(shelf.refs(), ("", []))

            shelf.fetch()

        self.assertEqual(len(attempts), 2, "a HEAD that never resolves must re-clone")
        self.assertEqual(shelf.refs()[0], _git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(shelf.versions(), ["latest", "v1.2.0", "v1.0.0"])

    def test_a_mirror_wedged_by_an_earlier_killed_clone_is_replaced(self) -> None:
        shelf = library.Library(
            str(self.repo), self.data / "fresh", 1, self.package, self.data / "none"
        )
        write_killed_clone(shelf.mirror, str(self.repo))

        shelf.fetch()

        self.assertEqual(shelf.refs()[0], _git(self.repo, "rev-parse", "HEAD"))
        self.assertFalse(shelf.mirror.with_name("repo.git.partial").exists())

    def test_the_mirror_takes_the_default_branch_and_every_tag_alone(self) -> None:
        _git(self.repo, "checkout", "-q", "-b", "hotfix", "v1.0.0")
        _commit(self.repo, "patch", "v1.0.1")
        _git(self.repo, "update-ref", "refs/pull/1/head", "HEAD")
        _git(self.repo, "checkout", "-q", "main")
        fresh, full = (
            library.Library(
                str(self.repo), self.data / name, 1, self.package, self.data / "none"
            )
            for name in ("fresh", "full")
        )
        _git(self.data, "clone", "-q", "--mirror", str(self.repo), str(full.mirror))

        for taken in (fresh, full, self.library):
            taken.fetch()
            with self.subTest(mirror=str(taken.mirror)):
                self.assertEqual(
                    _git(
                        taken.mirror, "for-each-ref", "--format=%(refname)"
                    ).splitlines(),
                    [
                        "refs/heads/main",
                        "refs/tags/latest",
                        "refs/tags/v0.7.0-test",
                        "refs/tags/v1.0.0",
                        "refs/tags/v1.0.1",
                        "refs/tags/v1.2.0",
                    ],
                )

    def test_the_mirror_follows_a_renamed_default_branch(self) -> None:
        _git(self.repo, "branch", "-m", "main", "trunk")
        _commit(self.repo, "four", "v1.3.0")

        self.library.fetch()

        self.assertEqual(self.library.refs()[0], _git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(self.library.versions()[:2], ["latest", "v1.3.0"])
        self.assertEqual(
            _git(
                self.library.mirror, "for-each-ref", "--format=%(refname)", "refs/heads"
            ),
            "refs/heads/trunk",
        )

    def test_an_origin_without_a_default_branch_leaves_the_mirror_alone(self) -> None:
        before = self.library.refs()
        _git(self.repo, "symbolic-ref", "HEAD", "refs/heads/gone")

        with self.assertRaises(subprocess.CalledProcessError):
            self.library.fetch()

        self.assertEqual(self.library.refs(), before)

    def test_a_clone_without_its_tags_is_not_published(self) -> None:
        shelf = library.Library(
            str(self.repo), self.data / "fresh", 1, self.package, self.data / "none"
        )
        real_run = subprocess.run

        def run(argv, *args, **kwargs):
            if "fetch" in argv:
                raise subprocess.TimeoutExpired(argv, library.GIT_TIMEOUT_SECONDS)
            return real_run(argv, *args, **kwargs)

        with (
            patch.object(subprocess, "run", run),
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            shelf.fetch()

        self.assertEqual(shelf.refs(), ("", []))
        shelf.fetch()
        self.assertEqual(shelf.versions(), ["latest", "v1.2.0", "v1.0.0"])

    def test_a_healthy_mirror_survives_a_re_clone_that_times_out(self) -> None:
        shelf = library.Library(
            str(self.repo), self.data / "fresh", 1, self.package, self.data / "none"
        )
        shelf.fetch()
        attempts: list = []
        with (
            patch.object(
                subprocess, "run", timed_out_clone(attempts, unresolved_head=True)
            ),
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            shelf.fetch()

        self.assertEqual(len(attempts), 1)
        self.assertEqual(
            _git(shelf.mirror, "rev-parse", "HEAD"),
            _git(self.repo, "rev-parse", "HEAD"),
        )


if __name__ == "__main__":
    unittest.main()
