from __future__ import annotations

import unittest

from utils.cache.files import read_text

from .test_jeff_store import BUILD, MODEL_FETCHERS, _programs

FLAVOR = "laya"
LAYA_EXIT = "\texit 0\n"
LAYA_DOWNLOAD = '\thf download "convaiinnovations/laya"\n'


class TestLayaBuild(unittest.TestCase):
    def test_the_laya_build_fetches_no_model(self) -> None:
        build = read_text(str(BUILD))
        fetchers = set(_programs(build, FLAVOR)) & set(MODEL_FETCHERS)
        self.assertEqual(fetchers, set())

    def test_negative_control_a_laya_build_time_download_is_caught(self) -> None:
        build = read_text(str(BUILD))
        downloading = build.replace(LAYA_EXIT, LAYA_DOWNLOAD + LAYA_EXIT, 1)
        self.assertNotEqual(downloading, build)
        self.assertIn("hf", _programs(downloading, FLAVOR))


if __name__ == "__main__":
    unittest.main()
