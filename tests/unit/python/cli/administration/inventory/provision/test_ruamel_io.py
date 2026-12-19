# covers: cli/administration/inventory/ruamel_io.py
import os
import stat
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.representer import RepresenterError

from cli.administration.inventory.ruamel_io import (
    _restore_metadata,
    as_commented_map,
    dump_document,
    ensure_map,
    load_document,
)


class TestAsCommentedMap(unittest.TestCase):
    """The migration branch every writer in the package relies on."""

    def test_a_mapping_is_returned_unchanged(self):
        original = CommentedMap()
        original["a"] = 1

        self.assertIs(original, as_commented_map(original))

    def test_none_becomes_an_empty_map(self):
        self.assertEqual(CommentedMap(), as_commented_map(None))

    def test_a_plain_dict_is_migrated(self):
        migrated = as_commented_map({"a": 1, "b": {"c": 2}})

        self.assertIsInstance(migrated, CommentedMap)
        self.assertEqual(1, migrated["a"])
        self.assertEqual({"c": 2}, migrated["b"])

    def test_a_sequence_root_aborts_rather_than_silently_emptying(self):
        with self.assertRaises((TypeError, ValueError)):
            as_commented_map([1, 2, 3])


class TestLoadDocument(unittest.TestCase):
    def test_a_missing_file_yields_an_empty_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(CommentedMap(), load_document(Path(tmp) / "absent.yml"))

    def test_an_empty_file_yields_an_empty_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.yml"
            path.write_text("", encoding="utf-8")

            self.assertEqual(CommentedMap(), load_document(path))

    def test_a_sequence_root_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "list.yml"
            path.write_text("- a\n- b\n", encoding="utf-8")

            with self.assertRaises((TypeError, ValueError)):
                load_document(path)


class TestDumpDocument(unittest.TestCase):
    def test_a_missing_parent_directory_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "deeper" / "host.yml"
            document = CommentedMap()
            document["a"] = 1

            dump_document(path, document)

            self.assertTrue(path.exists())
            self.assertEqual(1, load_document(path)["a"])

    def test_long_scalars_and_flow_sequences_stay_on_one_line(self):
        key = "ssh-rsa " + "A" * 700 + " someone@host"
        destinations = CommentedSeq(f"user{index}@example.org" for index in range(12))
        destinations.fa.set_flow_style()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "host.yml"
            document = CommentedMap()
            document["authorized_keys"] = [key]
            document["destinations"] = destinations

            dump_document(path, document)

            text = path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
            lines = text.splitlines()
            self.assertEqual(3, len(lines))
            self.assertEqual(f"- {key}", lines[1])
            self.assertEqual(key, load_document(path)["authorized_keys"][0])

    def test_a_failed_dump_leaves_the_old_file_and_no_leftover(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "host.yml"
            path.write_text("kept: true\n", encoding="utf-8")
            document = CommentedMap()
            document["first"] = "written"
            document["broken"] = object()

            with self.assertRaises(RepresenterError):
                dump_document(path, document)

            self.assertEqual(
                "kept: true\n",
                path.read_text(encoding="utf-8"),  # nocheck: cache-read tempdir
            )
            self.assertEqual(["host.yml"], sorted(p.name for p in Path(tmp).iterdir()))

    def test_the_file_mode_survives_a_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "host.yml"
            path.write_text("a: 1\n", encoding="utf-8")
            path.chmod(0o600)

            dump_document(path, CommentedMap({"a": 2}))

            self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))

    def test_a_symlinked_file_is_written_through_the_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real.yml"
            real.write_text("a: 1\n", encoding="utf-8")
            link = Path(tmp) / "host.yml"
            link.symlink_to(real)

            dump_document(link, CommentedMap({"a": 2}))

            self.assertTrue(link.is_symlink())
            self.assertEqual(2, load_document(real)["a"])

    def test_the_directory_entry_is_synced_after_the_replace(self):
        synced: list[tuple[int, int]] = []
        real_fsync = os.fsync

        def record(descriptor):
            info = os.fstat(descriptor)
            if stat.S_ISDIR(info.st_mode):
                synced.append((info.st_ino, load_document(real)["a"]))
            real_fsync(descriptor)

        with (
            tempfile.TemporaryDirectory() as tmp,
            tempfile.TemporaryDirectory() as other,
        ):
            real = Path(other) / "real.yml"
            real.write_text("a: 1\n", encoding="utf-8")
            link = Path(tmp) / "host.yml"
            link.symlink_to(real)

            with unittest.mock.patch("os.fsync", side_effect=record):
                dump_document(link, CommentedMap({"a": 2}))

            self.assertEqual(synced, [(Path(other).stat().st_ino, 2)])

    def test_a_file_owned_by_another_account_is_left_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "host.yml"
            path.write_text("kept: true\n", encoding="utf-8")
            path.chmod(0o660)

            with (
                unittest.mock.patch("os.geteuid", return_value=path.stat().st_uid + 1),
                self.assertRaisesRegex(PermissionError, "cannot keep owner"),
            ):
                dump_document(path, CommentedMap({"kept": False}))

            self.assertEqual(
                "kept: true\n",
                path.read_text(encoding="utf-8"),  # nocheck: cache-read tempdir
            )
            self.assertEqual(["host.yml"], sorted(p.name for p in Path(tmp).iterdir()))


class TestRestoreMetadata(unittest.TestCase):
    def _restore(self, euid, uid, gid, fchown):
        existing = os.stat_result((0o100640, 0, 0, 1, uid, gid, 0, 0, 0, 0))
        with tempfile.TemporaryFile() as handle:
            with (
                unittest.mock.patch("os.geteuid", return_value=euid),
                unittest.mock.patch("os.fchown", fchown),
            ):
                _restore_metadata(handle.fileno(), existing, Path("host.yml"))
            return handle.fileno(), stat.S_IMODE(os.fstat(handle.fileno()).st_mode)

    def test_root_keeps_owner_and_group(self):
        fchown = unittest.mock.Mock()

        descriptor, mode = self._restore(0, 1234, 4321, fchown)

        fchown.assert_called_once_with(descriptor, 1234, 4321)
        self.assertEqual(0o640, mode)

    def test_a_non_root_writer_keeps_a_foreign_group(self):
        fchown = unittest.mock.Mock()
        foreign = os.getegid() + 1

        descriptor, mode = self._restore(1000, 1000, foreign, fchown)

        fchown.assert_called_once_with(descriptor, -1, foreign)
        self.assertEqual(0o640, mode)

    def test_the_own_group_needs_no_chown(self):
        fchown = unittest.mock.Mock()

        self._restore(1000, 1000, os.getegid(), fchown)

        fchown.assert_not_called()

    def test_a_group_that_cannot_be_kept_fails_closed(self):
        fchown = unittest.mock.Mock(side_effect=PermissionError("not permitted"))

        with self.assertRaisesRegex(PermissionError, "cannot keep group"):
            self._restore(1000, 1000, os.getegid() + 1, fchown)


class TestEnsureMap(unittest.TestCase):
    def test_a_missing_key_is_created(self):
        node = CommentedMap()

        child = ensure_map(node, "users")

        self.assertIsInstance(child, CommentedMap)
        self.assertIs(child, node["users"])

    def test_an_existing_map_is_reused(self):
        node = CommentedMap()
        existing = CommentedMap()
        existing["keep"] = True
        node["users"] = existing

        self.assertIs(existing, ensure_map(node, "users"))

    def test_a_non_map_value_is_replaced(self):
        node = CommentedMap()
        node["users"] = "not-a-map"

        child = ensure_map(node, "users")

        self.assertIsInstance(child, CommentedMap)
        self.assertEqual(CommentedMap(), child)


if __name__ == "__main__":
    unittest.main()
