# covers: utils/cache/yaml.py
"""Unit tests for `utils.cache.yaml` (in-process cached YAML loader)."""

from __future__ import annotations

import contextlib
import os
import types
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

from ansible._internal._datatag._tags import TrustedAsTemplate
from ansible.module_utils._internal._datatag import AnsibleTagHelper

from utils.cache import parsed
from utils.cache.yaml import (
    TaggedValue,
    _reset_cache_for_tests,
    _signature,
    dump_yaml,
    invalidate,
    load_yaml,
    load_yaml_any,
    load_yaml_str,
    load_yaml_tagged,
)


class TestLoadYaml(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _write(self, name: str, content: str) -> Path:
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_returns_parsed_mapping(self):
        path = self._write("a.yml", "foo: 1\nbar: [x, y]\n")
        result = load_yaml(path)
        self.assertEqual(result, {"foo": 1, "bar": ["x", "y"]})

    def test_second_call_returns_same_instance(self):
        path = self._write("a.yml", "foo: 1\n")
        first = load_yaml(path)
        second = load_yaml(path)
        self.assertIs(first, second)

    def test_resolved_paths_share_cache_entry(self):
        path = self._write("a.yml", "foo: 1\n")
        first = load_yaml(path)
        sibling = path.parent / ("./" + path.name)
        second = load_yaml(sibling)
        self.assertIs(first, second)

    def test_empty_file_returns_empty_dict(self):
        path = self._write("empty.yml", "")
        result = load_yaml(path)
        self.assertEqual(result, {})

    def test_non_mapping_root_raises_type_error(self):
        path = self._write("list.yml", "- 1\n- 2\n")
        with self.assertRaisesRegex(TypeError, "mapping at top-level"):
            load_yaml(path)

    def test_missing_file_raises_by_default(self):
        with self.assertRaises(FileNotFoundError):
            load_yaml(self.tmp / "missing.yml")

    def test_missing_file_returns_default_when_provided(self):
        result = load_yaml(self.tmp / "missing.yml", default_if_missing={})
        self.assertEqual(result, {})

    def test_missing_file_default_is_not_cached(self):
        path = self.tmp / "appears.yml"
        first = load_yaml(path, default_if_missing={"placeholder": True})
        self.assertEqual(first, {"placeholder": True})
        path.write_text("real: yes\n", encoding="utf-8")
        second = load_yaml(path)
        self.assertEqual(second, {"real": True})


class TestResolvedNames(unittest.TestCase):
    """The resolved name is kept per spelling and inode, never per spelling alone."""

    def setUp(self) -> None:
        _reset_cache_for_tests()
        self.addCleanup(_reset_cache_for_tests)
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.first = self.tmp / "first" / "v.yml"
        self.second = self.tmp / "second" / "v.yml"
        for value, path in enumerate((self.first, self.second), start=1):
            path.parent.mkdir()
            path.write_text(f"v: {value}\n", encoding="utf-8")
            os.utime(path, ns=(1, 1))

    def test_a_repeated_read_resolves_its_path_once(self):
        with unittest.mock.patch(
            "utils.cache.yaml._path_key", side_effect=str
        ) as resolve:
            self.assertIs(load_yaml(self.first), load_yaml(str(self.first)))
            resolve.assert_called_once()
            _reset_cache_for_tests()
            load_yaml(self.first)
            self.assertEqual(2, resolve.call_count)

    def test_a_rewrite_of_the_same_size_loads_anew(self):
        self.assertEqual({"v": 1}, load_yaml(self.first))
        self.first.write_text("v: 5\n", encoding="utf-8")
        os.utime(self.first, ns=(2, 2))
        self.assertEqual({"v": 5}, load_yaml(self.first))

    def test_an_unreadable_directory_is_no_missing_file(self):
        with (
            unittest.mock.patch.object(Path, "stat", side_effect=PermissionError(13)),
            self.assertRaises(PermissionError),
        ):
            load_yaml(self.first, default_if_missing={})

    def test_a_symlink_pointed_elsewhere_loads_its_new_target(self):
        link = self.tmp / "link.yml"
        link.symlink_to(self.first)
        self.assertEqual({"v": 1}, load_yaml(link))
        link.unlink()
        link.symlink_to(self.second)
        self.assertEqual({"v": 2}, load_yaml(link))

    def test_a_file_that_got_the_inode_of_the_first_resolves_anew(self):
        link = self.tmp / "link.yml"
        names, cache = [], {}
        for changed, target in enumerate((self.first, self.second)):
            link.unlink(missing_ok=True)
            link.symlink_to(target)
            stat = types.SimpleNamespace(
                st_dev=1, st_ino=7, st_ctime_ns=changed, st_mtime_ns=1, st_size=5
            )
            names.append(_signature(link, stat, cache)[0])
        self.assertEqual([str(self.first), str(self.second)], names)

    def test_a_relative_path_follows_the_working_directory(self):
        with contextlib.chdir(self.first.parent):
            self.assertEqual({"v": 1}, load_yaml("v.yml"))
        with contextlib.chdir(self.second.parent):
            self.assertEqual({"v": 2}, load_yaml("v.yml"))

    def test_a_replaced_file_with_the_same_stamp_and_size_loads_anew(self):
        link = self.tmp / "link.yml"
        link.symlink_to(self.first)
        self.assertEqual({"v": 1}, load_yaml(link))
        self.assertEqual({"v": 1}, load_yaml(self.first))
        self.first.write_text("v: 3\n", encoding="utf-8")
        os.utime(self.first, ns=(1, 1))
        invalidate(link)
        self.assertEqual({"v": 3}, load_yaml(self.first))
        self.assertEqual({"v": 3}, load_yaml(link))

    def test_invalidate_reaches_the_name_a_moved_file_was_loaded_under(self):
        link = self.tmp / "link.yml"
        link.symlink_to(self.first)
        load_yaml(link)
        moved = self.tmp / "moved.yml"
        self.first.rename(moved)
        link.unlink()
        link.symlink_to(moved)
        moved.write_text("v: 4\n", encoding="utf-8")
        os.utime(moved, ns=(1, 1))
        invalidate(moved)
        self.assertEqual({"v": 4}, load_yaml(link))

    def _rename_the_directory_of_the_first(self) -> Path:
        """
        Returns:
            a spelling that was read as ``self.first`` and names the same file
            in the renamed directory now.
        """
        link = self.tmp / "link"
        link.symlink_to(self.first.parent)
        load_yaml(link / "v.yml")
        moved = self.tmp / "moved"
        self.first.parent.rename(moved)
        link.unlink()
        link.symlink_to(moved)
        self.first.parent.mkdir()
        return link / "v.yml"

    def _write_first(self, content: str, stamp: int) -> None:
        self.first.write_text(content, encoding="utf-8")
        os.utime(self.first, ns=(stamp, stamp))

    def test_an_invalidated_name_no_longer_stands_for_the_file_it_had(self):
        renamed = self._rename_the_directory_of_the_first()
        self._write_first("v: 7\n", stamp=1)
        invalidate(self.first)
        self.assertEqual({"v": 7}, load_yaml(self.first))
        self.assertEqual({"v": 1}, load_yaml(renamed))

    def test_a_reloaded_name_no_longer_stands_for_the_file_it_had(self):
        renamed = self._rename_the_directory_of_the_first()
        self._write_first("v: 10\n", stamp=2)
        self.assertEqual({"v": 10}, load_yaml(self.first))
        self._write_first("v: 7\n", stamp=1)
        self.assertEqual({"v": 1}, load_yaml(renamed))
        self.assertEqual({"v": 7}, load_yaml(self.first))

    def test_each_loader_resolves_a_renamed_directory_for_itself(self):
        renamed = self._rename_the_directory_of_the_first()
        self._write_first("v: 7\n", stamp=1)
        self.assertEqual({"v": 1}, load_yaml_tagged(renamed))
        self.assertEqual({"v": 7}, load_yaml_tagged(self.first))

    def test_a_dangling_symlink_counts_as_missing(self):
        link = self.tmp / "link.yml"
        link.symlink_to(self.tmp / "absent.yml")
        self.assertEqual({"d": 1}, load_yaml(link, default_if_missing={"d": 1}))
        with self.assertRaises(FileNotFoundError):
            load_yaml(link)

    def test_a_path_below_a_file_counts_as_missing(self):
        self.assertEqual({}, load_yaml(self.first / "x.yml", default_if_missing={}))


class TestLoadYamlAny(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _write(self, name: str, content: str) -> Path:
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_list_root_returned_unchanged(self):
        path = self._write("tasks.yml", "- name: a\n  debug:\n    msg: hi\n")
        result = load_yaml_any(path)
        self.assertEqual(result, [{"name": "a", "debug": {"msg": "hi"}}])

    def test_dict_root_returned_unchanged(self):
        path = self._write("config.yml", "foo: 1\n")
        self.assertEqual(load_yaml_any(path), {"foo": 1})

    def test_empty_file_returns_empty_dict(self):
        path = self._write("empty.yml", "")
        self.assertEqual(load_yaml_any(path), {})

    def test_load_yaml_any_and_load_yaml_share_cache(self):
        path = self._write("config.yml", "foo: 1\n")
        first = load_yaml_any(path)
        second = load_yaml(path)
        self.assertIs(first, second)

    def test_load_yaml_strict_rejects_list_root(self):
        path = self._write("tasks.yml", "- a\n- b\n")
        with self.assertRaisesRegex(TypeError, "mapping at top-level"):
            load_yaml(path)


class TestDumpYaml(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_dump_writes_file(self):
        path = self.tmp / "out.yml"
        dump_yaml(path, {"a": 1, "b": [2, 3]})
        self.assertEqual(load_yaml(path), {"a": 1, "b": [2, 3]})

    def test_dump_creates_parent_dirs(self):
        path = self.tmp / "deep" / "nested" / "out.yml"
        dump_yaml(path, {"k": "v"})
        self.assertTrue(path.exists())

    def test_dump_evicts_cached_entry(self):
        path = self.tmp / "x.yml"
        path.write_text("v: 1\n", encoding="utf-8")
        cached = load_yaml(path)
        self.assertEqual(cached["v"], 1)
        dump_yaml(path, {"v": 2})
        refreshed = load_yaml(path)
        self.assertEqual(refreshed["v"], 2)
        self.assertIsNot(cached, refreshed)


class TestInvalidate(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_invalidate_drops_entry(self):
        path = self.tmp / "x.yml"
        path.write_text("v: 1\n", encoding="utf-8")
        first = load_yaml(path)
        path.write_text("v: 2\n", encoding="utf-8")
        invalidate(path)
        second = load_yaml(path)
        self.assertEqual(second["v"], 2)
        self.assertIsNot(first, second)

    def test_invalidate_reaches_what_the_processes_of_a_test_run_share(self):
        shared = self.enterContext(TemporaryDirectory())
        self.enterContext(unittest.mock.patch.dict(os.environ, {parsed.FOLDER: shared}))
        self.enterContext(
            unittest.mock.patch.object(parsed, "ROLES_DIR", self.tmp.resolve())
        )
        for load in (load_yaml, load_yaml_tagged):
            with self.subTest(load=load.__name__):
                path = self.tmp / "x.yml"
                path.write_text("v: 1\n", encoding="utf-8")
                os.utime(path, ns=(7, 7))
                self.assertEqual(1, load(path)["v"])
                path.write_text("v: 2\n", encoding="utf-8")
                os.utime(path, ns=(7, 7))
                invalidate(path)
                self.assertEqual(2, load(path)["v"])

    def test_invalidate_unknown_path_is_noop(self):
        path = self.tmp / "x.yml"
        path.write_text("v: 1\n", encoding="utf-8")
        cached = load_yaml(path)
        invalidate(self.tmp / "never-loaded.yml")
        self.assertIs(cached, load_yaml(path))


class TestLoadYamlTagged(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "inventory.yml"
        self.path.write_text(
            "motd: !unsafe '{{ literal }}'\n"
            "secret: !vault |\n"
            "  $ANSIBLE_VAULT;1.1;AES256\n"
            "  6162\n"
            "hosts: !custom [a, b]\n"
            "plain: value\n",
            encoding="utf-8",
        )

    def test_every_local_tag_loads_as_its_raw_value(self):
        self.assertEqual(
            {
                "motd": TaggedValue("!unsafe", "{{ literal }}"),
                "secret": TaggedValue("!vault", "$ANSIBLE_VAULT;1.1;AES256\n6162\n"),
                "hosts": TaggedValue("!custom", ["a", "b"]),
                "plain": "value",
            },
            load_yaml_tagged(self.path),
        )

    def test_load_yaml_any_still_reads_vault_as_its_ciphertext(self):
        self.path.write_text("secret: !vault abc\n", encoding="utf-8")
        load_yaml_tagged(self.path)
        self.assertEqual({"secret": "abc"}, load_yaml_any(self.path))


class TestLoadYamlStr(unittest.TestCase):
    def test_a_str_subclass_parses_like_its_text(self):
        tagged = AnsibleTagHelper.tag("a: 1\n", [TrustedAsTemplate()])
        self.assertIsNot(str, type(tagged))
        self.assertEqual({"a": 1}, load_yaml_str(tagged))


if __name__ == "__main__":
    unittest.main()
