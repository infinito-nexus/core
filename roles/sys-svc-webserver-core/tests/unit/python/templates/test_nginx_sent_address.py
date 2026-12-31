# covers: roles/sys-svc-webserver-core/** roles/sys-svc-webserver-core/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/headers/buffers.conf.j2
"""The front proxy believes no visitor address that a pod sends along.

In a cluster the apps trust the range of all pods as their proxy. Compose and
Swarm trust narrower ranges and keep the header a hop in front of them sent.
"""

from __future__ import annotations

import re
import unittest

from .test_nginx_stream_resolver import render


def _dropped(rendered: str) -> list[str]:
    before_any_vhost = rendered[
        rendered.index("http\n{") : rendered.index("include mime.types")
    ]
    blocks = re.findall(r"server_rewrite_by_lua_block \{(.*)\}", before_any_vhost)
    return re.findall(r'clear_header\("([^"]+)"\)', "".join(blocks))


class TestSentAddress(unittest.TestCase):
    def test_only_a_cluster_drops_the_address_a_caller_sent(self):
        for swarm, kubernetes, expected in (
            (False, False, []),
            (True, False, []),
            (False, True, ["X-Forwarded-For"]),
        ):
            with self.subTest(swarm=swarm, kubernetes=kubernetes):
                self.assertEqual(
                    expected, _dropped(render(swarm, kubernetes=kubernetes))
                )


if __name__ == "__main__":
    unittest.main()
