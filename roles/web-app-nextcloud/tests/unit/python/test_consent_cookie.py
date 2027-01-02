from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

CONSENT = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/04_webserver.yml"))[
    "LEGAL_CONSENT_COOKIE"
]
CHOICE = f"{CONSENT}=v=1&seen=1"


def _php_cookies(header: str) -> str:
    """
    Args:
        header: the Cookie header the browser sends.

    Returns:
        The Cookie header Nextcloud's PHP receives through the inner nginx.
    """
    template = read_text(
        str(PROJECT_ROOT / "roles/web-app-nextcloud/templates/docker.conf.j2")
    )
    variable = re.search(r"fastcgi_param HTTP_COOKIE \$(\w+);", template)[1]
    rule = re.search(
        rf'map \$http_cookie \${variable} {{\s+"~(.+)" (\S+);\s+default (\S+);\s+}}',
        template,
    )
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    pattern = environment.from_string(rule[1]).render(LEGAL_CONSENT_COOKIE=CONSENT)
    match = re.search(pattern.replace("(?<", "(?P<"), header)
    values = {"http_cookie": header, **(match.groupdict() if match else {})}
    return re.sub(r"\$(\w+)", lambda name: values[name[1]], rule[2 if match else 3])


def _names(header: str) -> list[str]:
    """
    Args:
        header: a Cookie header.

    Returns:
        The cookie names in it, in order.
    """
    return [part.split("=")[0].strip() for part in header.split(";") if part.strip()]


class TestConsentCookieStaysOutsideNextcloud(unittest.TestCase):
    def test_a_browser_with_only_the_choice_arrives_without_any_cookie(self):
        self.assertEqual(_php_cookies(CHOICE), "")

    def test_every_other_cookie_arrives_wherever_the_choice_stands(self):
        for header in (
            f"{CHOICE}; oc_session=a; nc_token=b",
            f"oc_session=a; {CHOICE}; nc_token=b",
            f"oc_session=a; nc_token=b; {CHOICE}",
        ):
            with self.subTest(header=header):
                self.assertEqual(
                    _names(_php_cookies(header)), ["oc_session", "nc_token"]
                )

    def test_a_header_without_the_choice_arrives_unchanged(self):
        for header in ("", "oc_session=a; nc_token=b", f"x{CHOICE}; nc_token=b"):
            with self.subTest(header=header):
                self.assertEqual(_php_cookies(header), header)


if __name__ == "__main__":
    unittest.main()
