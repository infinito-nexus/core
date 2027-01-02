from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

PROXY = "roles/web-app-n8n/templates/proxy.conf.j2"
SSL_HEADER = "roles/sys-front-tls/templates/nginx_ssl_header.j2"
INCLUDE = re.compile(r"\{%-?\s*include\s+['\"]([^'\"]+)['\"]")


def include_closure(name: str) -> set[str]:
    """Return a template and every template it includes by a literal name.

    Args:
        name: the repository-relative path of the template.
    """
    seen: set[str] = set()
    pending = [name]
    while pending:
        current = pending.pop()
        if current in seen or not (PROJECT_ROOT / current).is_file():
            continue
        seen.add(current)
        pending.extend(INCLUDE.findall(read_text(str(PROJECT_ROOT / current))))
    return seen


class TestClearnetVhost(unittest.TestCase):
    def test_no_included_location_replaces_the_server_rule(self) -> None:
        included = include_closure(PROXY) - {PROXY, SSL_HEADER}
        self.assertTrue(included)
        self.assertEqual(
            [
                name
                for name in sorted(included)
                if "proxy_cookie_flags" in read_text(str(PROJECT_ROOT / name))
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
