# covers: roles/web-app-jenkins/** roles/web-app-jenkins/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-proxy/templates/headers/forwarded.conf.j2
from __future__ import annotations

import re
import unittest

from ansible.module_utils.parsing.convert_bool import boolean
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.on_off import on_off
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVER

from . import PROJECT_ROOT

ROLE = "web-app-jenkins"
VISITOR = "203.0.113.7"
CLAIMED = "192.0.2.66"


def _lookup(kind: str, *_args: object, **_kwargs: object) -> object:
    return kind != "network_handover"


def proxy_headers(visitor: str, sent: dict[str, str]) -> dict[str, str]:
    """
    Args:
        visitor: the address the proxy accepted the connection from.
        sent: the headers the visitor sent.

    Returns:
        The headers Jenkins receives through the vhost of the role.
    """
    vhost = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVER))[
        "vhosts"
    ]["default"]
    environment = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = lambda value: boolean(value, strict=False)
    environment.filters["on_off"] = on_off
    rendered = environment.get_template(
        "roles/sys-svc-proxy/templates/headers/forwarded.conf.j2"
    ).render(
        application_id=ROLE,
        domain="jenkins.example.test",
        lookup=_lookup,
        **vhost.get("vars", {}),
    )
    chain = [sent["X-Forwarded-For"]] if "X-Forwarded-For" in sent else []
    known = {
        "$remote_addr": visitor,
        "$proxy_add_x_forwarded_for": ", ".join([*chain, visitor]),
    }
    received = dict(sent)
    for name, value in re.findall(
        r"^proxy_set_header (\S+) (.+);$", rendered, re.MULTILINE
    ):
        received[name] = re.sub(
            r"\$\w+", lambda found: known.get(found[0], ""), value.strip('"')
        )
    return received


def jetty_client_address(headers: dict[str, str]) -> str:
    """
    Args:
        headers: the headers of one request.

    Returns:
        The address Jetty's ForwardedRequestCustomizer hands to Jenkins: the first
        ``for`` of ``Forwarded``, else the first entry of ``X-Forwarded-For``.
    """
    if "Forwarded" in headers:
        return re.search(r"for=([^;,\s]+)", headers["Forwarded"])[1]
    return headers["X-Forwarded-For"].split(",")[0].strip()


class TestSignInAddress(unittest.TestCase):
    def test_the_sign_in_line_gets_the_address_of_the_visitor(self) -> None:
        self.assertEqual(VISITOR, jetty_client_address(proxy_headers(VISITOR, {})))

    def test_a_visitor_cannot_choose_the_address_of_the_sign_in_line(self) -> None:
        for claim in (
            {"X-Forwarded-For": CLAIMED},
            {"Forwarded": f"for={CLAIMED}"},
            {"X-Forwarded-For": CLAIMED, "Forwarded": f"for={CLAIMED}"},
        ):
            with self.subTest(claim=claim):
                self.assertEqual(
                    VISITOR, jetty_client_address(proxy_headers(VISITOR, claim))
                )


if __name__ == "__main__":
    unittest.main()
