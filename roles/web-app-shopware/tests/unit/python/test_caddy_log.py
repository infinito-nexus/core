from __future__ import annotations

import re
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = PROJECT_ROOT / "roles/web-app-shopware"
TEMPLATE = ROLE / "templates/caddy/log.caddyfile.j2"
CAP = 64
CODE = "madeupdeeplinkcode"
ID = "0190f4c5a6a07a1f8d0c3b1e2f3a4b5c"


def _filters() -> dict[str, list[tuple[str, str]] | None]:
    """
    Returns:
        the filters of the log format by field: None deletes the field, a list holds its
        (pattern, replacement) pairs in the order Caddy runs them
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = environment.from_string(read_text(str(TEMPLATE))).render(
        SHOPWARE_SIGNIN_LOG_FIELD_MAX_BYTES=CAP
    )
    filters: dict[str, list[tuple[str, str]] | None] = {}
    field = ""
    for line in rendered.split("format filter {")[1].splitlines():
        named = re.match(r"\s*(\S+) (delete|regexp|multi_regexp)\b", line)
        if named and named.group(1) != "regexp":
            field = named.group(1)
            filters[field] = None if named.group(2) == "delete" else []
        pair = re.search(r'regexp "([^"]*)" "([^"]*)"$', line)
        if pair:
            filters[field].append(
                (pair.group(1), re.sub(r"\$\{(\d)\}", r"\\g<\1>", pair.group(2)))
            )
    return filters


def _logged(field: str, value: str) -> str:
    for pattern, replacement in _filters()[field]:
        value = re.sub(pattern, replacement, value, count=0)
    return value


class TestCaddyLog(unittest.TestCase):
    def test_no_header_of_a_request_or_an_answer_reaches_the_log(self):
        entry = {
            "request>host": "shop.example.test",
            "request>headers": {"Sw-Secret-Access-Key": ["made-up"]},
            "resp_headers": {"Sw-Context-Token": ["made-up"]},
        }
        filters = _filters()
        written = {
            field: value
            for field, value in entry.items()
            if filters.get(field, []) is not None
        }
        self.assertEqual({"request>host": "shop.example.test"}, written)

    def test_a_path_is_logged_without_its_query_string_and_codes(self):
        for uri, logged in (
            ("/api/oauth/token", "/api/oauth/token"),
            ("/admin?state=made-up", "/admin"),
            ("/account/recover/password?hash=made-up", "/account/recover/password"),
            (f"/account/order/{CODE}?a=b", "/account/order/REDACTED"),
            (f"/account/order/document/{ID}/{CODE}/pdf", "/account/order/REDACTED"),
            (
                f"/store-api/product-export/{CODE}/feed.xml?a=b",
                "/store-api/product-export/REDACTED",
            ),
            (
                f"/store-api/document/download/{ID}/{CODE}",
                f"/store-api/document/download/{ID}/REDACTED"[:CAP],
            ),
            (
                f"/api/_action/document/{ID}/{CODE}?download=1",
                f"/api/_action/document/{ID}/REDACTED",
            ),
            (
                f"/api/_action/order/1/{CODE}/document/invoice/preview",
                "/api/_action/order/1/REDACTED/document/invoice/preview",
            ),
            (
                f"/api/_action/order/{ID}/recalculate",
                f"/api/_action/order/{ID}/recalculate",
            ),
            (f"/api/user/{ID}", f"/api/user/{ID}"),
        ):
            with self.subTest(uri=uri):
                self.assertEqual(logged, _logged("request>uri", uri))

    def test_a_long_value_is_cut_at_the_cap_also_behind_a_line_break(self):
        for field in ("request>method", "request>host", "request>uri"):
            with self.subTest(field=field):
                self.assertEqual("x" * CAP, _logged(field, "x" * 9000))
                self.assertEqual(
                    "\n" + "x" * (CAP - 1), _logged(field, "\n" + "x" * 9000)
                )


if __name__ == "__main__":
    unittest.main()
