# covers: utils/update/mirrors.py cli/contributing/update/mirrors/__main__.py
"""A mirror line moves only when its mirror is stale, slow or not official."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import unittest.mock
from email.utils import formatdate
from pathlib import Path

from cli.contributing.update.mirrors import __main__ as program
from utils.mirrors import LISTS, Mirror
from utils.update import mirrors as module

ARCHIVE = "http://archive.invalid/ubuntu/"
PORTS = "http://ports.invalid/ubuntu-ports/"
NOW = 1_800_000_000
DAY = 24 * 60 * 60


def _entry(url: str, country: str, **changed: object) -> dict:
    return {
        "http_base_url": url,
        "country_link": f"https://registry.invalid/+countries/{country}",
        "enabled": True,
        "status": "Official",
        **changed,
    }


class _Net:
    def __init__(self, entries, speeds, stale=()):
        self.entries, self.stale, self.now = entries, stale, 0.0
        self.speeds = {ARCHIVE: 1, PORTS: 1, **speeds}

    def get(self, url, headers=None):
        if url == module.REGISTRY:
            return json.dumps({"entries": self.entries}).encode()
        mirror = next((m for m in self.speeds if url.startswith(m)), None)
        if mirror is None:
            raise OSError("no answer")
        if headers is None:
            published = formatdate(NOW - 2 * DAY * (mirror in self.stale))
            return f"Origin: Ubuntu\nDate: {published}\n".encode()
        self.now += 1000 / self.speeds[mirror]
        return b"x" * 1000

    def refreshed(self, *lines):
        with (
            unittest.mock.patch.object(module.time, "monotonic", lambda: self.now),
            unittest.mock.patch.object(module, "WORKERS", 1),
        ):
            return module.refreshed(
                [Mirror(ARCHIVE, ""), *lines],
                module.official(self.get),
                self.get,
            )[1:]


KEPT, SLOW, FAST = (f"http://{n}.invalid/ubuntu/" for n in ("kept", "slow", "fast"))
MB = 1_000_000


class TestRefreshed(unittest.TestCase):
    def test_a_healthy_mirror_stays_although_another_is_faster(self):
        net = _Net(
            [_entry(KEPT, "DE"), _entry(FAST, "DE")], {KEPT: 30 * MB, FAST: 90 * MB}
        )
        self.assertEqual([Mirror(KEPT, "DE")], net.refreshed(Mirror(KEPT, "DE")))

    def test_a_crawling_mirror_gives_way_to_the_fastest(self):
        net = _Net(
            [_entry(KEPT, "DE"), _entry(SLOW, "DE"), _entry(FAST, "DE")],
            {KEPT: 13_000, SLOW: 2 * MB, FAST: 90 * MB},
        )
        self.assertEqual([Mirror(FAST, "DE")], net.refreshed(Mirror(KEPT, "DE")))

    def test_a_stale_mirror_gives_way(self):
        net = _Net(
            [_entry(KEPT, "DE"), _entry(FAST, "DE")],
            {KEPT: 9 * MB, FAST: 9 * MB},
            [KEPT],
        )
        self.assertEqual([Mirror(FAST, "DE")], net.refreshed(Mirror(KEPT, "DE")))

    def test_a_mirror_that_is_no_longer_official_gives_way(self):
        net = _Net(
            [
                _entry(KEPT, "DE", status="Unofficial"),
                _entry(SLOW, "DE", enabled=False),
                _entry(FAST, "DE"),
            ],
            {KEPT: 9 * MB, SLOW: 99 * MB, FAST: 9 * MB},
        )
        self.assertEqual([Mirror(FAST, "DE")], net.refreshed(Mirror(KEPT, "DE")))

    def test_the_line_stays_when_no_mirror_of_the_country_is_healthy(self):
        net = _Net([_entry(KEPT, "DE"), _entry(FAST, "US")], {FAST: 90 * MB})
        self.assertEqual([Mirror(KEPT, "DE")], net.refreshed(Mirror(KEPT, "DE")))

    def test_a_ports_mirror_never_takes_an_archive_line(self):
        ports = "http://fast.invalid/ubuntu-ports/"
        net = _Net([_entry(ports, "DE")], {ports: 90 * MB})
        self.assertEqual([Mirror(KEPT, "DE")], net.refreshed(Mirror(KEPT, "DE")))


class TestLists(unittest.TestCase):
    def test_the_update_writes_both_lists_in_their_own_form(self):
        ports = "http://fast.invalid/ubuntu-ports/"
        net = _Net(
            [_entry(FAST, "DE"), _entry(ports, "US")], {FAST: 90 * MB, ports: 90 * MB}
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "meta" / "mirrors").mkdir(parents=True)
            archive, arm = (root / name for name in LISTS.values())
            archive.write_text(f"{ARCHIVE}\n{KEPT} DE\n", encoding="utf-8")
            arm.write_text(f"{PORTS}\n{KEPT} US\n", encoding="utf-8")
            program.update(root, net.get)
            written = [
                path.read_text(encoding="utf-8")  # nocheck: cache-read  a scratch file
                for path in (archive, arm)
            ]
        self.assertEqual([f"{ARCHIVE}\n{FAST} DE\n", f"{PORTS}\n{ports} US\n"], written)

    def test_asking_for_help_updates_nothing(self):
        with (
            unittest.mock.patch.object(program, "update") as update_lists,
            unittest.mock.patch("sys.argv", ["mirrors", "--help"]),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            program.main()
        update_lists.assert_not_called()


if __name__ == "__main__":
    unittest.main()
