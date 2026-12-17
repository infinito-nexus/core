# covers: ** reason: it opens a path observe cannot resolve
from __future__ import annotations

import contextlib
import os
import shutil
import unittest
from pathlib import Path

from ._fake_provision import harness_directory, load

privileged = load("provision.privileged")
DEEP_NAME = "d" * 200
DEEP_LEVELS = 30


class TestDeepPurge(unittest.TestCase):
    def setUp(self):
        self.base = harness_directory()
        self.addCleanup(shutil.rmtree, self.base)

    def deep_findings(self, remove):
        """Args:
            remove: :func:`privileged.remove_owned`, possibly planted.

        Returns:
            A finding when an entry of a tree deeper than ``PATH_MAX`` is
            left, as a sandbox can build one so a path walk fails on it.
        """
        top = self.base / "deep"
        top.mkdir()
        current = os.open(top, os.O_RDONLY | os.O_DIRECTORY)
        for _level in range(DEEP_LEVELS):
            os.mkdir(DEEP_NAME, dir_fd=current)
            inner = os.open(DEEP_NAME, os.O_RDONLY | os.O_DIRECTORY, dir_fd=current)
            os.close(current)
            current = inner
        os.close(current)
        with contextlib.suppress(OSError):
            remove(str(top))
        return [f"{top} keeps entries"] if os.listdir(top) else []

    def test_the_purge_walks_a_tree_beyond_path_max(self):
        self.assertEqual(self.deep_findings(privileged.remove_owned), [])

    def test_negative_control_a_walk_by_path_leaves_the_deep_tree(self):
        def by_path(*tops):
            for top in tops:
                walk = os.walk(top, topdown=False)  # nocheck: project-walk
                for directory, names, files in walk:
                    for name in [*files, *names]:
                        path = Path(directory) / name
                        if path.is_dir():
                            path.rmdir()
                        else:
                            path.unlink()

        self.assertEqual(
            self.deep_findings(by_path), [f"{self.base / 'deep'} keeps entries"]
        )


if __name__ == "__main__":
    unittest.main()
