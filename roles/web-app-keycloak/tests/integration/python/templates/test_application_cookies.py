# covers: roles/web-app-keycloak/templates/sso_proxy/application_cookies.conf.j2
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.install.interpreters import LUA_INTERPRETER

TEMPLATE = (
    PROJECT_ROOT
    / "roles/web-app-keycloak/templates/sso_proxy/application_cookies.conf.j2"
)
BLOCK = re.compile(
    r"set_by_lua_block \$(?P<name>\w+) \{\n(?P<body>.*)\n\}\n"
    r"proxy_set_header Cookie \$(?P=name);",
    re.DOTALL,
)
HARNESS = """
ngx = { var = { http_cookie = arg[2] } }
io.write(dofile(arg[1]))
"""


def forwarded(*cookie: str) -> str:
    """
    Args:
        cookie: the Cookie header of the request, left out when it sent none.

    Returns:
        The Cookie header the application behind the gate receives.
    """
    interpreter = shutil.which(LUA_INTERPRETER)
    if interpreter is None:
        raise AssertionError(f"{LUA_INTERPRETER} runs the filter")
    block = BLOCK.search(read_text(str(TEMPLATE)))
    if block is None:
        raise AssertionError("the location hands no filtered cookies on")
    with tempfile.TemporaryDirectory() as work:
        harness, body = Path(work, "harness.lua"), Path(work, "body.lua")
        harness.write_text(HARNESS)
        body.write_text(block["body"])
        result = subprocess.run(
            [interpreter, str(harness), str(body), *cookie],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise AssertionError(f"the filter failed: {result.stderr}")
    return result.stdout


class TestApplicationCookies(unittest.TestCase):
    def test_the_session_of_the_gate_stays_at_the_gate(self) -> None:
        for cookie in (
            "_oauth2_proxy=s",
            "_oauth2_proxy_0=a; _oauth2_proxy_1=b",
            "_oauth2_proxy_3f_csrf=c",
            "  _oauth2_proxy=s ;",
        ):
            with self.subTest(cookie=cookie):
                self.assertEqual("", forwarded(cookie))

    def test_the_cookies_of_the_application_arrive_unchanged(self) -> None:
        self.assertEqual(
            "n8n-auth=a.b=; lang=de; x_oauth2_proxy=1",
            forwarded("n8n-auth=a.b=; _oauth2_proxy=s; lang=de;x_oauth2_proxy=1"),
        )

    def test_a_request_without_cookies_sends_none(self) -> None:
        self.assertEqual("", forwarded())


if __name__ == "__main__":
    unittest.main()
