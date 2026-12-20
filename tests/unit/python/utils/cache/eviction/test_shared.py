# covers: tests/unit/python/utils/cache/eviction/_helpers.py utils/cache/evict.py utils/cache/eviction/owners.py utils/cache/eviction/status.py utils/cache/eviction/units.py
from __future__ import annotations

import errno
import io
import os
import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import patch

from utils.cache import evict
from utils.cache.evict import OutsideCacheError, measure, plan, remove
from utils.cache.eviction.owners import identical_binds, remove_as_owners
from utils.cache.eviction.status import status
from utils.cache.eviction.units import Unit, shared_units

from ._helpers import (
    AMPLE,
    DAY,
    FREE,
    IDLE_DAYS,
    NOW,
    _context,
    _file,
    _measured,
    _npm_bucket,
    _run,
    _settings,
    _size,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


class TestSharedFolders(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.shared = self.root / "shared"
        self.shared.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_age_eviction_runs_before_size_eviction(self) -> None:
        stale = _file(self.shared / "pip" / "wheels" / "stale.whl", 40)
        older = _file(self.shared / "pip" / "wheels" / "older.whl", 5)
        newer = _file(self.shared / "pip" / "wheels" / "newer.whl", 1)
        cap = measure(self.shared).used - _size(stale, older)
        code, _ = _run(_settings(self.root, cap, AMPLE, 0), FREE, False, None)
        self.assertEqual(code, 0)
        self.assertEqual(
            [stale.exists(), older.exists(), newer.exists()], [False, False, True]
        )
        self.assertLessEqual(measure(self.shared).used, cap)

    def test_an_idle_entry_goes_even_below_the_cap(self) -> None:
        stale = _file(self.shared / "pip" / "wheels" / "stale.whl", 31)
        fresh = _file(self.shared / "pip" / "wheels" / "fresh.whl", 29)
        _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual([stale.exists(), fresh.exists()], [False, True])

    def test_one_cap_covers_every_shared_folder_together(self) -> None:
        pip_old = _file(self.shared / "pip" / "wheels" / "a.whl", 9)
        pacman_old = _file(self.shared / "pacman" / "a.pkg.tar.zst", 8)
        pip_new = _file(self.shared / "pip" / "wheels" / "b.whl", 2)
        pacman_new = _file(self.shared / "pacman" / "b.pkg.tar.zst", 1)
        cap = measure(self.shared).used - _size(pip_old, pacman_old)
        _run(_settings(self.root, cap, AMPLE, 0), FREE, False, None)
        self.assertEqual(
            [
                pip_old.exists(),
                pacman_old.exists(),
                pip_new.exists(),
                pacman_new.exists(),
            ],
            [False, False, True, True],
        )
        self.assertLessEqual(measure(self.shared).used, cap)

    def test_a_sidecar_goes_with_its_entry(self) -> None:
        package = _file(self.shared / "pacman" / "a.pkg.tar.zst", 1)
        signature = _file(self.shared / "pacman" / "a.pkg.tar.zst.sig", 40)
        body = _file(self.shared / "pip" / "http-v2" / "a" / "b" / "c.body", 40)
        meta = _file(self.shared / "pip" / "http-v2" / "a" / "b" / "c", 40)
        _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(
            [package.exists(), signature.exists(), body.exists(), meta.exists()],
            [True, True, False, False],
        )

    def test_npm_content_goes_only_with_its_index_entry(self) -> None:
        cacache = self.shared / "npm" / "_cacache"
        stale_bucket, stale_content = _npm_bucket(cacache, "stale", None, 40)
        shared_bucket, shared_content = _npm_bucket(cacache, "old-alias", None, 40)
        fresh_bucket, _ = _npm_bucket(cacache, "fresh-alias", shared_content, 1)
        orphan = _file(cacache / "content-v2" / "sha512" / "ff" / "ee" / "orphan", 40)
        _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(
            [
                stale_bucket.exists(),
                stale_content.exists(),
                shared_bucket.exists(),
                shared_content.exists(),
                fresh_bucket.exists(),
                orphan.exists(),
            ],
            [False, False, True, True, True, False],
        )

    def test_reading_an_index_keeps_its_access_time(self) -> None:
        bucket, _ = _npm_bucket(self.shared / "npm" / "_cacache", "kept", None, 20)
        before = os.lstat(bucket).st_atime_ns
        shared_units(self.shared, False)
        self.assertEqual(os.lstat(bucket).st_atime_ns, before)

    def test_a_playwright_browser_is_one_unit_and_its_links_stay(self) -> None:
        browser = self.shared / "ms-playwright" / "chromium-1000"
        _file(browser / "chrome-linux" / "chrome", 40)
        _file(browser / "INSTALLATION_COMPLETE", 1)
        stale_browser = self.shared / "ms-playwright" / "firefox-900"
        _file(stale_browser / "firefox" / "firefox", 40)
        link = _file(self.shared / "ms-playwright" / ".links" / "abc", 40)
        _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(
            [
                (browser / "chrome-linux" / "chrome").exists(),
                stale_browser.exists(),
                link.exists(),
            ],
            [True, False, True],
        )

    def test_the_first_eviction_migrates_without_recreating_the_cache(self) -> None:
        inode = os.lstat(self.shared).st_ino
        files = [
            _file(self.shared / "pip" / "wheels" / f"{age}.whl", age)
            for age in (6, 5, 4, 3, 2, 1)
        ]
        link = _file(self.shared / "ms-playwright" / ".links" / "abc", 2)
        cap = measure(self.shared).used - _size(*files[:3])
        _run(_settings(self.root, cap, AMPLE, 0), FREE, False, None)
        self.assertLessEqual(measure(self.shared).used, cap)
        self.assertEqual(
            [path.exists() for path in files], [False, False, False, True, True, True]
        )
        self.assertEqual(os.lstat(self.shared).st_ino, inode)
        self.assertTrue((self.shared / "pip" / "wheels").is_dir())
        self.assertTrue(link.exists())

    def test_noatime_falls_back_to_the_modification_time(self) -> None:
        path = _file(self.shared / "pip" / "wheels" / "a.whl", 40)
        os.utime(path, (NOW, NOW - 40 * DAY))
        self.assertEqual(
            plan(shared_units(self.shared, False), 0, AMPLE, NOW, IDLE_DAYS * DAY), []
        )
        self.assertEqual(
            [
                unit.paths
                for unit in plan(
                    shared_units(self.shared, True), 0, AMPLE, NOW, IDLE_DAYS * DAY
                )
            ],
            [(path,)],
        )

    def test_status_names_the_noatime_fallback(self) -> None:
        settings = _settings(self.root, AMPLE, AMPLE, 0)
        with patch(
            "utils.cache.evict.os.statvfs",
            return_value=SimpleNamespace(f_flag=os.ST_NOATIME),
        ):
            rows = {row["name"]: row for row in status(settings, _measured(settings))}
        self.assertTrue(rows["shared"]["atime_fallback"])
        with patch(
            "utils.cache.evict.os.statvfs", return_value=SimpleNamespace(f_flag=0)
        ):
            rows = {row["name"]: row for row in status(settings, _measured(settings))}
        self.assertFalse(rows["shared"]["atime_fallback"])

    def test_nothing_outside_the_cache_is_removed(self) -> None:
        outside = _file(self.root / "elsewhere" / "keep.bin", 40)
        link = self.shared / "pip" / "link.bin"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        os.utime(link, (NOW - 40 * DAY, NOW - 40 * DAY), follow_symlinks=False)
        _run(_settings(self.root, 0, 0, 0), FREE, False, None)
        self.assertTrue(outside.exists())
        self.assertFalse(link.is_symlink())
        with self.assertRaises(OutsideCacheError):
            remove(Unit(paths=(outside,), size=1, used_at=0), self.shared)
        with self.assertRaises(OutsideCacheError):
            remove(Unit(paths=(self.shared,), size=1, used_at=0), self.shared)
        for p in ("pip/..", ".."):  # nocheck: project-root-import  deliberate traversal
            parent = self.shared / p
            with self.subTest(path=parent), self.assertRaises(OutsideCacheError):
                remove(Unit(paths=(parent,), size=1, used_at=0), self.shared)
        self.assertTrue(outside.exists())
        self.assertTrue(self.shared.is_dir())
        self.assertTrue((self.shared / "pip").is_dir())

    def test_another_os_error_still_fails_the_sweep(self) -> None:
        stale = _file(self.shared / "pip" / "wheels" / "stale.whl", 40)
        failure = OSError(errno.EIO, "I/O error")
        with patch.object(evict, "remove", side_effect=failure):
            code, report = _run(
                _settings(self.root, AMPLE, AMPLE, 0), FREE, False, None
            )
        self.assertEqual(code, 1)
        self.assertIn(str(stale), report)

    def test_a_denied_unit_goes_to_the_owner_of_its_directory(self) -> None:
        paths = (
            _file(self.shared / "pip" / "http-v2" / "c", 40),
            _file(self.shared / "pip" / "http-v2" / "c.body", 40),
        )
        calls: list[tuple[int, int, list[Path]]] = []

        def remove_as(uid: int, gid: int, given: Sequence[Path]) -> None:
            calls.append((uid, gid, list(given)))

        unit = Unit(paths=paths, size=1, used_at=0)
        info = os.lstat(paths[0].parent)
        left = remove_as_owners([unit], remove_as, frozenset({info.st_uid}))
        self.assertEqual(calls, [(info.st_uid, info.st_gid, list(paths))])
        self.assertEqual(left, [unit])

    def test_a_unit_whose_directory_no_writer_owns_is_never_handed_on(self) -> None:
        path = _file(self.shared / "pip" / "http-v2" / "c", 40)
        calls: list[int] = []

        def remove_as(uid: int, gid: int, given: Sequence[Path]) -> None:
            calls.append(uid)

        unit = Unit(paths=(path,), size=1, used_at=0)
        foreign = os.lstat(path.parent).st_uid + 1
        left = remove_as_owners([unit], remove_as, frozenset({foreign}))
        self.assertEqual(calls, [])
        self.assertEqual(left, [unit])

    def test_only_a_writable_bind_at_its_host_path_takes_host_paths(self) -> None:
        same = str(self.shared)
        mounts = [
            {"Type": "bind", "RW": True, "Source": same, "Destination": same},
            {"Type": "bind", "RW": False, "Source": "/ro", "Destination": "/ro"},
            {"Type": "bind", "RW": True, "Source": "/host", "Destination": "/inner"},
            {"Type": "volume", "RW": True, "Source": "/v", "Destination": "/v"},
        ]
        self.assertEqual(identical_binds(mounts), [self.shared])


@unittest.skipIf(os.geteuid() == 0, "root removes entries of a read-only directory")
class TestDeniedPermission(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.shared = self.root / "shared"
        self.locked = self.shared / "pip" / "http-v2"
        self.denied = [_file(self.locked / f"{index}.whl", 40) for index in range(3)]
        self.allowed = _file(self.shared / "npm" / "stale.tgz", 40)
        self.locked.chmod(0o555)

    def tearDown(self) -> None:
        self.locked.chmod(0o755)
        self._tmp.cleanup()

    def _shared_lines(self, report: str) -> list[str]:
        return [line for line in report.splitlines() if str(self.shared) in line]

    def test_denied_units_are_one_skip_line_and_the_sweep_goes_on(self) -> None:
        code, report = _run(_settings(self.root, AMPLE, AMPLE, 0), FREE, False, None)
        self.assertEqual(code, 0)
        self.assertTrue(all(path.exists() for path in self.denied))
        self.assertFalse(self.allowed.exists())
        lines = self._shared_lines(report)
        self.assertEqual(len(lines), 1)
        self.assertIn(f" {len(self.denied)} ", lines[0])

    def test_the_owner_removes_what_the_caller_may_not(self) -> None:
        owner = os.lstat(self.locked)
        calls: list[tuple[int, int]] = []

        def remove_as(uid: int, gid: int, paths: Sequence[Path]) -> None:
            calls.append((uid, gid))
            self.locked.chmod(0o755)
            for path in paths:
                path.unlink()

        out = io.StringIO()
        owners = partial(
            remove_as_owners, remove_as=remove_as, writers=frozenset({owner.st_uid})
        )
        settings = _settings(self.root, AMPLE, AMPLE, 0)
        context = _context(False, None, frozenset(), owners, out)
        code = evict.evict(settings, _measured(settings), FREE, context)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(owner.st_uid, owner.st_gid)])
        self.assertFalse(any(path.exists() for path in [*self.denied, self.allowed]))
        self.assertEqual(self._shared_lines(out.getvalue()), [])


if __name__ == "__main__":
    unittest.main()
