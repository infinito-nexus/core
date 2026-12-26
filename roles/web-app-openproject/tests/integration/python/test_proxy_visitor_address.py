# covers: roles/web-app-openproject/templates/proxy.conf.j2 roles/sys-svc-proxy/templates/headers/forwarded.conf.j2
from __future__ import annotations

import re
import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from utils import PROJECT_ROOT
from utils.cache.files import read_text

VHOST = "roles/web-app-openproject/templates/proxy.conf.j2"
LOCATIONS = "roles/sys-svc-proxy/templates/location/sso_acl.conf.j2"
FORWARDED = "roles/sys-svc-proxy/templates/headers/forwarded.conf.j2"
INCLUDE = re.compile(r"include '([^']+)'")
CLEARED = re.compile(r"more_clear_input_headers([^;]+);")
SET = re.compile(r"proxy_set_header (\S+) (\S+);")
VISITOR = "203.0.113.7"
FORGED = "192.0.2.66"


def vhost() -> str:
    """
    Returns:
        The rendered server block, whose locations hold only the shared forwarded headers.
    """
    shared = dict.fromkeys(INCLUDE.findall(read_text(str(PROJECT_ROOT / VHOST))), "")
    shared[LOCATIONS] = read_text(str(PROJECT_ROOT / FORWARDED))
    env = Environment(
        loader=ChoiceLoader([DictLoader(shared), FileSystemLoader(str(PROJECT_ROOT))]),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    env.filters["bool"] = bool
    env.filters["on_off"] = lambda _value: "off"
    return env.get_template(VHOST).render(lookup=lambda *_terms, **_options: "")


def passed_on(sent: dict[str, str]) -> dict[str, str]:
    """
    Args:
        sent: the headers of the visitor.

    Returns:
        Those headers as OpenProject gets them, with the forwarded address nginx sets.
    """
    server = vhost()
    cleared = " ".join(CLEARED.findall(server))
    kept = {name: value for name, value in sent.items() if f'"{name}"' not in cleared}
    chain = [*filter(None, [kept.get("X-Forwarded-For")]), VISITOR]
    forwarded = dict(SET.findall(server))["X-Forwarded-For"]
    return kept | {
        "X-Forwarded-For": forwarded.replace(
            "$proxy_add_x_forwarded_for", ", ".join(chain)
        )
    }


class TestProxyVisitorAddress(unittest.TestCase):
    def test_openproject_sees_only_the_address_that_connected(self) -> None:
        for header in ("X-Forwarded-For", "Client-IP", "Forwarded"):
            with self.subTest(header=header):
                self.assertEqual(
                    passed_on({header: FORGED}), {"X-Forwarded-For": VISITOR}
                )


if __name__ == "__main__":
    unittest.main()
