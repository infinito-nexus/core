"""Unit tests for the build machinery split out of ``library.py``.

``Builder`` is a mixin with no life of its own, so every case here drives it
through :class:`Library`, on the fixture its sibling module owns.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.utils.unprivileged import unprivileged
from utils.cache.files import read_text

from .test_library import LibraryFixture, _commit, builder, library

CHATTY = """
import time
for step in range(15):
    print(step, flush=True)
    time.sleep(0.2)
"""


class TestBuilder(LibraryFixture, unittest.TestCase):
    def test_a_run_that_emits_nothing_is_killed_at_the_deadline(self) -> None:
        state: dict = {"log": [], "progress": 0}
        command = [sys.executable, "-c", "import time; time.sleep(60)"]

        with (
            patch.object(builder, "RUN_SILENCE_SECONDS", 0.2),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.library._run(
                "latest", state, command, dict(os.environ), str(self.data)
            )

    def test_a_run_that_keeps_emitting_outlives_the_deadline(self) -> None:
        state: dict = {"log": [], "progress": 0}
        command = [sys.executable, "-c", CHATTY]

        with patch.object(builder, "RUN_SILENCE_SECONDS", 1.0):
            self.library._run(
                "latest", state, command, dict(os.environ), str(self.data)
            )

        self.assertEqual(state["log"][-1], "14")

    def test_a_run_ended_by_a_stop_signal_raises_build_stopped(self) -> None:
        state: dict = {"log": [], "progress": 0}
        command = [
            sys.executable,
            "-c",
            "import os, signal; os.kill(os.getpid(), signal.SIGTERM)",
        ]

        with self.assertRaises(builder.BuildStopped):
            self.library._run(
                "latest", state, command, dict(os.environ), str(self.data)
            )

    def test_latest_is_built_from_the_last_commit(self) -> None:
        self.library.build("latest")

        self.assertEqual(self._site("latest", "version.txt"), "three")
        self.assertEqual(self._site("latest", "environment.txt"), "1 latest")
        self.assertEqual(self.library.built_ref("latest"), self.library.refs()[0])
        entry = self._state(self.library, "latest")
        self.assertEqual((entry["state"], entry["progress"]), ("ready", 100))
        self.assertEqual(self._state(self.library, "v1.0.0")["state"], "missing")
        self.assertIsNone(self.library.next_queued())
        self.assertFalse(list(self.library.scratch.iterdir()))

    def test_deployed_is_built_from_the_snapshot_and_stays_unlisted(self) -> None:
        snapshot = self.data / "snapshot"
        snapshot.mkdir(parents=True)
        (snapshot / "VERSION").write_text("working tree", encoding="utf-8")
        shelf = library.Library(str(self.repo), self.data, 1, self.package, snapshot)

        shelf.request("deployed")
        shelf.build("deployed")

        self.assertEqual(self._site("deployed", "version.txt"), "working tree")
        self.assertEqual(shelf.built_ref("deployed"), shelf.snapshot_ref())
        self.assertIn("deployed", shelf.versions())
        self.assertNotIn("deployed", [entry["name"] for entry in shelf.status()])
        shelf.request("deployed")
        self.assertFalse((shelf.queue / "deployed").exists())

    def _drain(self, limit=20):
        """Run the builder's dispatch until the queue empties.

        Args:
            limit: hard stop so a marker that never clears fails loudly.
        """
        drained = []
        for _ in range(limit):
            marker = self.library.next_queued()
            if marker is None:
                return drained
            drained.append(marker)
            version, separator, code = marker.partition(":")
            if separator:
                self.library.build_language(version, code)
            else:
                self.library.build(version)
        raise AssertionError(f"queue did not empty in {limit} steps, drained {drained}")

    def test_the_builder_drains_every_queued_language(self) -> None:
        (self.repo / "meta").mkdir()
        (self.repo / "meta" / "languages.yml").write_text(
            "en:\n  native: English\nde:\n  native: Deutsch\n"
            "fr:\n  native: Français\nit:\n  native: Italiano\n",
            encoding="utf-8",
        )
        for code in ("de", "fr", "it"):
            catalog = self.repo / "locale" / code / "LC_MESSAGES" / "docs.po"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                f'msgid ""\nmsgstr ""\n"Language: {code}\\n"\n\nmsgid "Hello"\nmsgstr "Hallo {code}"\n',
                encoding="utf-8",
            )
        _commit(self.repo, "three translations")
        self.library.fetch()
        self.library.build("latest")

        self.library.request("latest", "it")
        drained = self._drain()

        self.assertEqual(
            drained[0], "latest:it", "the requested language must run first"
        )
        self.assertEqual(sorted(drained), ["latest:de", "latest:fr", "latest:it"])
        self.assertEqual(self.library.languages("latest")[1], ["de", "fr", "it"])
        self.assertIsNone(self.library.next_queued())

    def test_a_translated_language_builds_its_site_on_request(self) -> None:
        (self.repo / "meta").mkdir()
        (self.repo / "meta" / "languages.yml").write_text(
            "en:\n  native: English\nde:\n  native: Deutsch\nfr:\n  native: Français\n",
            encoding="utf-8",
        )
        for code, translation in (("de", "Hallo"), ("fr", "")):
            catalog = self.repo / "locale" / code / "LC_MESSAGES" / "docs.po"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                f'msgid ""\nmsgstr ""\n"Language: {code}\\n"\n\nmsgid "Hello"\nmsgstr "{translation}"\n',
                encoding="utf-8",
            )
        _commit(self.repo, "translated")
        self.library.fetch()

        self.library.build("latest")

        known, built = self.library.languages("latest")
        self.assertEqual(sorted(known), ["de", "en", "fr"])
        self.assertEqual(built, [], "a version build must not prebuild any language")
        self.assertTrue(self.library.translates("latest", "de"))
        self.assertFalse(self.library.translates("latest", "fr"))
        self.assertTrue(
            (self.library.queue / "background" / "latest:de").exists(),
            "every translated language must stay queued for a background build",
        )
        self.assertFalse((self.library.queue / "background" / "latest:fr").exists())
        self.assertEqual(self.library.next_queued(), "latest:de")

        self.library.request("latest", "fr")
        self.assertFalse(
            (self.library.queue / "latest:fr").exists(),
            "an untranslated language must not enter the queue",
        )
        self.library.request("latest", "de")
        self.assertTrue((self.library.queue / "latest:de").exists())
        self.library.build_language("latest", "de")

        self.assertEqual(self.library.languages("latest")[1], ["de"])
        self.assertFalse((self.library.queue / "latest:de").exists())
        self.assertTrue(self.library.translation_servable("latest", "de"))
        page = self.library.resolve_translation("latest", "de", "docs/")
        self.assertEqual(read_text(str(page)), "docs")
        self.assertIsNone(
            self.library.resolve_translation("latest", "de", "../../etc/passwd")
        )

    def _translated_repo(self, *codes: str) -> None:
        (self.repo / "meta").mkdir()
        native = "en:\n  native: English\n" + "".join(
            f"{code}:\n  native: {code.upper()}\n" for code in codes
        )
        (self.repo / "meta" / "languages.yml").write_text(native, encoding="utf-8")
        for code in codes:
            catalog = self.repo / "locale" / code / "LC_MESSAGES" / "docs.po"
            catalog.parent.mkdir(parents=True)
            catalog.write_text(
                f'msgid ""\nmsgstr ""\n"Language: {code}\\n"\n\nmsgid "Hi"\nmsgstr "Hallo"\n',
                encoding="utf-8",
            )

    def test_a_language_outside_the_preload_set_is_not_prefetched(self) -> None:
        self._translated_repo("de", "az")
        _commit(self.repo, "two languages")
        self.library.fetch()

        self.library.build("latest")

        self.assertTrue(self.library.translates("latest", "az"))
        self.assertTrue((self.library.queue / "background" / "latest:de").exists())
        self.assertFalse((self.library.queue / "background" / "latest:az").exists())

        self.library.request("latest", "az")
        self.assertTrue(
            (self.library.queue / "latest:az").exists(),
            "a visitor asking for an unpreloaded language must still queue it",
        )

    def test_a_new_commit_rebuilds_the_translated_sites_too(self) -> None:
        self._translated_repo("de")
        _commit(self.repo, "first")
        self.library.fetch()
        self._drain()
        site = self.library.translations / "latest" / "de" / "html" / "version.txt"
        built = site.read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(built, "first")

        _commit(self.repo, "second")
        self.library.fetch()
        drained = self._drain()

        self.assertIn(
            "latest:de",
            drained,
            "a version rebuild must not leave its translated sites on the old commit",
        )
        self.assertEqual(self._site("latest", "version.txt"), "second")
        rebuilt = site.read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertEqual(rebuilt, "second")

    def test_a_current_translation_is_not_rebuilt_on_a_repeated_request(
        self,
    ) -> None:
        self._translated_repo("de")
        _commit(self.repo, "first")
        self.library.fetch()
        self._drain()
        self.assertTrue(self.library.translation_servable("latest", "de"))

        self.library.request("latest", "de")
        with patch.object(
            builder.Builder, "_prepare", side_effect=AssertionError("rebuilt")
        ):
            self.library.build_language("latest", "de")

        self.assertFalse((self.library.queue / "latest:de").exists())

    def test_a_failing_language_does_not_mark_the_version_failed(self) -> None:
        self._translated_repo("de")
        _commit(self.repo, "first")
        self.library.fetch()
        self.library.build("latest")
        self.assertEqual(self._state(self.library, "latest")["state"], "ready")

        with patch.object(builder.Builder, "_run", side_effect=OSError("sphinx died")):
            self.library.build_language("latest", "de")

        self.assertEqual(
            self._state(self.library, "latest")["state"],
            "ready",
            "a language that fails must not report its version as failed",
        )
        self.assertTrue(self.library.servable("latest"))
        self.assertFalse(self.library.translation_servable("latest", "de"))

    def _language_build_ending_in(self, error) -> None:
        self._translated_repo("de")
        _commit(self.repo, "first")
        self.library.fetch()
        self.library.build("latest")

        with patch.object(builder.Builder, "_run", side_effect=error):
            self.library.build_language("latest", "de")

    def test_a_stopped_language_build_is_not_remembered_as_failed(self) -> None:
        self._language_build_ending_in(
            builder.BuildStopped(-signal.SIGTERM, ["sphinx-build"])
        )

        self.assertFalse(
            self.library.failed("latest", "de"),
            "a build the container stop killed must be retried on the next request",
        )

    def test_a_language_build_that_dies_on_its_own_is_remembered_as_failed(
        self,
    ) -> None:
        self._language_build_ending_in(
            subprocess.CalledProcessError(2, ["sphinx-build"])
        )

        self.assertTrue(self.library.failed("latest", "de"))

    def test_an_index_write_that_fails_leaves_the_version_unpublished(self) -> None:
        self._translated_repo("de")
        _commit(self.repo, "first")
        self.library.fetch()
        with patch.object(builder, "write_json", side_effect=OSError("full disk")):
            self.library.build("latest")

        self.assertFalse(
            self.library.servable("latest"),
            "publishing before the index write would re-queue the build forever",
        )

    def test_tag_is_built_from_its_own_commit_and_only_once(self) -> None:
        self.library.request("v1.0.0")
        self.library.build("v1.0.0")

        self.assertEqual(self._site("v1.0.0", "version.txt"), "one")
        self.library.request("v1.0.0")
        self.assertFalse((self.library.queue / "v1.0.0").exists())

    def test_failed_build_keeps_the_log_and_publishes_nothing(self) -> None:
        (self.repo / "BROKEN").write_text("x", encoding="utf-8")
        _commit(self.repo, "broken")
        self.library.fetch()

        self.library.build("latest")

        entry = self._state(self.library, "latest")
        self.assertEqual(entry["state"], "failed")
        self.assertIn("Sphinx error: broken source", entry["log"])
        self.assertFalse(self.library.servable("latest"))
        self.library.request("latest")
        self.assertEqual(self._state(self.library, "latest")["state"], "queued")


class TestPrepared(LibraryFixture, unittest.TestCase):
    """How the prepared tree is kept and handed to the next build."""

    def _any_source(self, tree):
        walked = sorted(tree.rglob("*"))  # nocheck: project-walk  the fixture tempdir
        return next(path for path in walked if path.is_file())

    def test_the_reused_tree_shares_inodes_with_the_cache(self) -> None:
        self.library.build("latest")
        cached = next(self.library.prepared.iterdir())
        work = self.library.scratch / "clone"

        self.library._clone_tree(cached, work)

        source = self._any_source(cached)
        self.assertEqual(
            (work / source.relative_to(cached)).stat().st_ino,
            source.stat().st_ino,
            "the reuse copied instead of linking",
        )

    @unprivileged
    def test_the_cache_refuses_a_write_through_a_link(self) -> None:
        self.library.build("latest")
        cached = next(self.library.prepared.iterdir())
        source = self._any_source(cached)

        self.assertEqual(
            0,
            source.stat().st_mode & 0o222,
            "a writable cached file lets one build rewrite every later reuse",
        )
        with self.assertRaises(PermissionError):
            source.write_text("rewritten", encoding="utf-8")

    def test_a_filesystem_without_links_still_prepares(self) -> None:
        self.library.build("latest")
        cached = next(self.library.prepared.iterdir())
        work = self.library.scratch / "copied"

        with patch.object(builder.os, "link", side_effect=OSError("cross-device")):
            self.library._clone_tree(cached, work)

        source = self._any_source(cached)
        copied = work / source.relative_to(cached)
        self.assertTrue(copied.is_file())
        self.assertNotEqual(copied.stat().st_ino, source.stat().st_ino)

    def test_publishing_a_tag_drops_only_that_tags_older_trees(self) -> None:
        stale = self.library.prepared / f"v1.2.3.{'0' * 16}"
        siblings = [
            self.library.prepared / f"{version}.{'1' * 16}"
            for version in ("v1.2.4", "v1.20.0", "latest", "deployed")
        ]
        for tree in (stale, *siblings):
            tree.mkdir(parents=True)
            (tree / "VERSION").write_text(tree.name, encoding="utf-8")
        work = self.library.scratch / "v1.2.3"
        work.mkdir(parents=True)
        (work / "VERSION").write_text("fresh", encoding="utf-8")
        target = self.library._prepared_dir("v1.2.3", "v1.2.3")

        self.library._publish_prepared(work, target)

        self.assertEqual(
            sorted(tree.name for tree in self.library.prepared.iterdir()),
            sorted([target.name, *(tree.name for tree in siblings)]),
            "only the older tree of the published tag may be dropped",
        )


class TestDispatch(LibraryFixture, unittest.TestCase):
    """What a free slot is allowed to claim."""

    def test_a_language_is_not_claimed_while_its_version_is_stale(self) -> None:
        head, _ = self.library.refs()
        self.assertTrue(self.library._buildable("latest", head))
        self.assertFalse(
            self.library._buildable("latest:de", head),
            "a slot would claim the language, bounce it and claim it again "
            "for as long as the version takes to build",
        )

    def test_a_language_is_claimed_once_its_version_is_current(self) -> None:
        self.library.build("latest")
        head, _ = self.library.refs()

        self.assertTrue(self.library._buildable("latest:de", head))

    def test_a_claimed_marker_is_not_handed_out_twice(self) -> None:
        self.library.request("latest")

        self.assertEqual(self.library.next_free(), "latest")
        self.assertIsNone(self.library.next_free())


if __name__ == "__main__":
    unittest.main()
