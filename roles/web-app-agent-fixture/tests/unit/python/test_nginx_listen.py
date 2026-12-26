"""The fixture's nginx listens on every family of its role network."""

from __future__ import annotations

import re
import unittest

from tests.utils.templating import render_binds

LISTEN = re.compile(r"^    listen (\S+);$", re.MULTILINE)


def _render(dual: bool) -> str:
    return render_binds("web-app-agent-fixture", "nginx.conf.j2", dual)


class TestNginxListen(unittest.TestCase):
    def test_the_fixture_listens_on_every_family_of_its_network(self) -> None:
        for dual, targets in ((False, ["80"]), (True, ["80", "[::]:80"])):
            with self.subTest(dual=dual):
                self.assertEqual(LISTEN.findall(_render(dual)), targets)

    def test_the_family_changes_nothing_but_the_listen_lines(self) -> None:
        self.assertEqual(
            _render(dual=True).replace("    listen [::]:80;\n", ""),
            _render(dual=False),
        )

    def test_the_seeded_findings_survive(self) -> None:
        rendered = _render(dual=False)
        self.assertIn("Set-Cookie", rendered)
        self.assertNotIn("X-Content-Type-Options", rendered)


if __name__ == "__main__":
    unittest.main()
