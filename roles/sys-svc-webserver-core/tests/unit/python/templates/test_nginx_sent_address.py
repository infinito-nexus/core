# covers: roles/sys-svc-webserver-core/** roles/sys-svc-webserver-core/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/headers/buffers.conf.j2 roles/svc-prx-openresty/meta/services.yml
"""The front proxy believes no visitor address that a pod sends along.

In a cluster the apps trust the range of all pods as their proxy. Compose and
Swarm trust narrower ranges and keep the header a hop in front of them sent.
OpenResty refuses to start when ``http{}`` holds the block that does it twice,
and it reads the base configuration and the access line fields as one.
"""

from __future__ import annotations

import re
import unittest

from .test_access_log_fields import render as render_fields
from .test_nginx_stream_resolver import render as render_base

BLOCK = re.compile(
    r"^[ ]*server_rewrite_by_lua_block \{(.*?)(?:\n| )\}$", re.DOTALL | re.MULTILINE
)
MODES = (
    (False, False, []),
    (True, False, []),
    (False, True, ["X-Forwarded-For"]),
)


def _blocks(swarm: bool, kubernetes: bool) -> list[str]:
    return [
        block
        for rendered in (
            render_base(swarm, kubernetes=kubernetes),
            render_fields(kubernetes),
        )
        for block in BLOCK.findall(rendered)
    ]


class TestSentAddress(unittest.TestCase):
    def test_only_a_cluster_drops_the_address_a_caller_sent(self):
        for swarm, kubernetes, expected in MODES:
            with self.subTest(swarm=swarm, kubernetes=kubernetes):
                self.assertEqual(
                    expected,
                    re.findall(
                        r'clear_header\("([^"]+)"\)',
                        "".join(_blocks(swarm, kubernetes)),
                    ),
                )

    def test_every_mode_holds_the_block_once(self):
        for swarm, kubernetes, _expected in MODES:
            with self.subTest(swarm=swarm, kubernetes=kubernetes):
                self.assertEqual(1, len(_blocks(swarm, kubernetes)))


if __name__ == "__main__":
    unittest.main()
