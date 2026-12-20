from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

KNOT_CONF = read_text(
    str(PROJECT_ROOT / "roles" / "svc-dns-knot" / "templates" / "knot.conf.j2")
)
LISTEN = re.compile(r"^\s*listen:\s*\[([^\]]*)\]", re.MULTILINE)


def listens_on_ipv6(conf):
    """Args:
        conf: the text of ``templates/knot.conf.j2`` of ``svc-dns-knot``.

    Returns:
        Whether an address the server listens on is an IPv6 address.
    """
    (listen,) = LISTEN.findall(conf)
    return any(":" in entry.strip().split("@")[0] for entry in listen.split(","))


class TestKnotListensOnIpv4Only(unittest.TestCase):
    def test_knot_listens_on_ipv4_only(self):
        self.assertFalse(listens_on_ipv6(KNOT_CONF))
        planted = KNOT_CONF.replace("0.0.0.0@53", "0.0.0.0@53, ::@53")
        self.assertNotEqual(planted, KNOT_CONF)
        self.assertTrue(listens_on_ipv6(planted))


if __name__ == "__main__":
    unittest.main()
