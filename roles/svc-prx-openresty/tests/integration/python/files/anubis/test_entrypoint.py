# covers: roles/svc-prx-openresty/templates/env/anubis.j2 roles/sys-svc-container/templates/env.j2
"""The check page listens where the proxy looks for it, also after it was killed.

A killed container leaves its socket files in the volume it shares with the
proxy. Nobody can listen on such a file again, so without the start script the
next container would end at once and every visitor would pass the check.
"""

from __future__ import annotations

import posixpath
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT

ROLE = "roles/svc-prx-openresty"
ENTRYPOINT = PROJECT_ROOT / ROLE / "files/shell/anubis/entrypoint.sh"
SERVER = Path(__file__).parent / "_listen.py"


def environment_of_the_check_page(listens_on: Path) -> dict[str, str]:
    """
    Args:
        listens_on: the socket file the proxy asks.

    Returns:
        What the container gets to read from its environment file.
    """
    templates = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    templates.filters.update(
        dirname=posixpath.dirname, path_join=lambda parts: posixpath.join(*parts)
    )
    rendered = templates.get_template(f"{ROLE}/templates/env/anubis.j2").render(
        ANUBIS_SOCKET=str(listens_on),
        ANUBIS_POLICY_FILE="/policy.yml",
        HOST_TIMEZONE="UTC",
        lookup=lambda _name: {"check_domains": ["app.example"]},
    )
    lines = [line.partition("=") for line in rendered.splitlines() if line]
    return {name: value for name, _, value in lines}


class TestEntrypoint(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.socket = Path(folder.name, "anubis.sock")

    def listen(self, *start: str) -> int:
        return subprocess.run(
            [*start, sys.executable, str(SERVER)],
            env=environment_of_the_check_page(self.socket) | {"PATH": "/usr/bin:/bin"},
            capture_output=True,
            check=False,
        ).returncode

    def test_the_check_page_listens_on_the_file_the_proxy_asks(self) -> None:
        self.assertEqual(self.listen("sh", str(ENTRYPOINT)), 0)
        self.assertTrue(self.socket.is_socket())

    def test_a_socket_left_behind_does_not_stop_the_next_start(self) -> None:
        with socket.socket(socket.AF_UNIX) as left_behind:
            left_behind.bind(str(self.socket))
        self.assertNotEqual(self.listen(), 0)
        self.assertEqual(self.listen("sh", str(ENTRYPOINT)), 0)


if __name__ == "__main__":
    unittest.main()
