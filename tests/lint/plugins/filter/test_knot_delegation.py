from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

KNOT_CONF = read_text(
    str(PROJECT_ROOT / "roles" / "svc-dns-knot" / "templates" / "knot.conf.j2")
)
LISTEN = re.compile(r"^\s*listen:.*$", re.MULTILINE)
WILDCARDS = "query('bind_any', application_id, families=True)"
LITERAL = re.compile(r"0\.0\.0\.0|::")


def listen_findings(conf):
    """Args:
        conf: the text of ``templates/knot.conf.j2`` of ``svc-dns-knot``.

    Returns:
        One message per way the server could listen on other families than
        those the glue and the zone file name: a listen line that does not ask
        ``bind_any`` for one wildcard per family, and a literal wildcard.
    """
    (listen,) = LISTEN.findall(conf)
    findings = []
    if WILDCARDS not in listen:
        findings.append("listen does not take its wildcards from bind_any")
    if LITERAL.search(listen):
        findings.append("listen names a literal wildcard")
    return findings


class TestKnotListensOnTheFamiliesOfItsNetwork(unittest.TestCase):
    def test_the_listen_line_takes_its_wildcards_from_bind_any(self):
        self.assertEqual(listen_findings(KNOT_CONF), [])

    def test_negative_control_a_literal_wildcard_is_found(self):
        for listen in ("  listen: [ 0.0.0.0@53 ]", "  listen: [ 0.0.0.0@53, ::@53 ]"):
            with self.subTest(listen=listen):
                self.assertEqual(len(listen_findings(LISTEN.sub(listen, KNOT_CONF))), 2)


if __name__ == "__main__":
    unittest.main()
