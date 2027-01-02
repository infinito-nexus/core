# covers: roles/web-app-presenton/** plugins/lookup/bind_any.py tests/utils/templating.py
"""Presenton's web server listens on every family of its role network."""

from __future__ import annotations

import re
import unittest

from tests.utils.templating import render_binds

ROLE = "web-app-presenton"
LISTEN = re.compile(r"^\s*listen (.+);$", re.MULTILINE)
COMMAND = re.compile(r'^\s*command: \["sh", "-c", "(.+)"\]$', re.MULTILINE)
EDIT = re.compile(r"sed -i 's/([^/]+)/([^/]+)/' \S*")
IMAGE_CONF = "http {\n  server {\n    listen 80;\n  }\n}\n"


def _start(dual: bool, sso: bool) -> list[str]:
    """
    Args:
        dual: whether the role network is dual-stack.
        sso: whether the role mounts its own nginx configuration.

    Returns:
        The shell line that replaces the image's start command, if any.
    """
    return COMMAND.findall(
        render_binds(
            ROLE,
            "compose.yml.j2",
            dual,
            PRESENTON_SSO_ENABLED=sso,
            PRESENTON_MOCK_ENABLED=False,
        )
    )


class TestPresentonListeners(unittest.TestCase):
    def test_the_mounted_front_follows_the_role_network(self) -> None:
        for dual, expected in ((False, ["80"]), (True, ["80", "[::]:80"])):
            with self.subTest(dual=dual):
                self.assertEqual(
                    LISTEN.findall(render_binds(ROLE, "nginx/nginx.conf.j2", dual)),
                    expected,
                )

    def test_the_image_starts_unchanged_unless_its_own_front_needs_ipv6(self) -> None:
        for dual, sso in ((False, False), (False, True), (True, True)):
            with self.subTest(dual=dual, sso=sso):
                self.assertEqual(_start(dual, sso), [])

    def test_every_start_leaves_the_image_one_dual_stack_listener(self) -> None:
        (line,) = _start(dual=True, sso=False)
        edit, _separator, start = line.partition(" && ")
        self.assertEqual(start, "exec node /app/start.js")
        pattern, replacement = EDIT.fullmatch(edit).groups()
        conf = IMAGE_CONF
        for attempt in ("first start", "restart"):
            with self.subTest(attempt=attempt):
                conf = conf.replace(pattern, replacement)
                self.assertEqual(LISTEN.findall(conf), ["[::]:80 ipv6only=off"])


if __name__ == "__main__":
    unittest.main()
