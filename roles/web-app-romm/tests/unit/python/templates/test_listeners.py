# covers: roles/web-app-romm/** plugins/lookup/bind_any.py tests/utils/templating.py
"""RomM's app server answers its own nginx alone on a dual-stack network."""

from __future__ import annotations

import json
import re
import unittest

from plugins.lookup.bind_any import BIND_ANY_IPV4
from tests.utils.templating import render_binds

ROLE = "web-app-romm"
SCRIPT = "/scripts/start.sh"
LOOPBACK = "127.0.0.1"
COMMAND = re.compile(r"^\s*command: (\[.+\])$", re.MULTILINE)
EDIT = re.compile(r"sed -i 's/([^/]+)/([^/]+)/' \S+/romm-gunicorn/run")
BIND = '--bind={}:"${{DEV_PORT:-5000}}" \\'


def _command(dual: bool) -> list[str]:
    """
    Args:
        dual: whether the role network is dual-stack.

    Returns:
        The words of the container's command.
    """
    (command,) = COMMAND.findall(
        render_binds(
            ROLE,
            "compose.yml.j2",
            dual,
            ROMM_START_SCRIPT=SCRIPT,
            NETWORK_LOOPBACK_IPV4=LOOPBACK,
        )
    )
    return json.loads(command)


class TestRommListeners(unittest.TestCase):
    def test_an_ipv4_network_starts_the_script_alone(self) -> None:
        self.assertEqual(["bash", SCRIPT], _command(dual=False))

    def test_every_dual_stack_start_leaves_the_app_server_on_loopback(self) -> None:
        shell, flag, line = _command(dual=True)
        self.assertEqual(("bash", "-c"), (shell, flag))
        edit, _separator, start = line.partition(" && ")
        self.assertEqual(f"exec bash {SCRIPT}", start)
        pattern, replacement = EDIT.fullmatch(edit).groups()
        bind = BIND.format(BIND_ANY_IPV4)
        for attempt in ("first start", "restart"):
            with self.subTest(attempt=attempt):
                bind = re.sub(pattern, replacement, bind)
                self.assertEqual(BIND.format(LOOPBACK), bind)


if __name__ == "__main__":
    unittest.main()
