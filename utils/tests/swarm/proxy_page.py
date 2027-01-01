"""Answers for the proxy page step of the swarm drill.

Args:
    round: print the variant ``APP_ID`` was deployed with last, and ``True``
        when Matomo ran beside it and tracks it, else ``False``. Needs no
        token: after a deploy only root may open the token store of the host,
        so ``FILE_TOKENS`` names an empty file.
    site: read a page from stdin and print the site id of the Matomo script
        inside its head element.

Returns:
    Exit code 1 when ``site`` finds no such script, or a content security
    policy in a meta element.
"""

from __future__ import annotations

import os
import re
import sys
from html.parser import HTMLParser

from utils import PROJECT_ROOT
from utils.tests.swarm.derive_includes import applications_for_round, derive_includes

OPENING = ("doctype html", "html", "head")
TEXT_ELEMENTS = frozenset({"title", "style", "script", "noscript"})
HEAD_ELEMENTS = TEXT_ELEMENTS | {"base", "link", "meta", "template"}
WHITESPACE = " \t\n\f\r"
SITE_ID = re.compile(r"[1-9][0-9]*")


class _Head(HTMLParser):
    """The head element of a page, as a browser that runs scripts reads it.

    Attributes:
        site: the site id of the first Matomo script the browser runs there.
        policy: whether a meta element outside of every template sets a content
            security policy.
    """

    def __init__(self) -> None:
        super().__init__()
        self.site: str | None = None
        self.policy = False
        self._opening = list(OPENING)
        self._open = True
        self._templates = 0
        self._text_of = ""
        self._script: tuple[str, list[str]] | None = None

    def _is_opening(self, part: str) -> bool:
        if self._opening[:1] != [part]:
            return False
        del self._opening[0]
        return True

    def handle_decl(self, decl: str) -> None:
        self._is_opening(decl.lower())

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._text_of or self._is_opening(tag):
            return
        if tag in TEXT_ELEMENTS:
            self._text_of = tag
        if not self._templates:
            self._open &= not self._opening and tag in HEAD_ELEMENTS
            self._read(tag, attrs)
        if tag == "template":
            self._templates += 1

    def _read(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        header = dict(reversed(attrs)).get("http-equiv") or ""
        if tag == "meta" and header.lower() == "content-security-policy":
            self.policy = True
        names, values = [name for name, _ in attrs], [value for _, value in attrs]
        if tag == "script" and self._open and names == ["data-matomo-site-id"]:
            self._script = (values[0] or "", [])

    def handle_data(self, data: str) -> None:
        if self._script:
            self._script[1].append(data)
        elif not self._text_of and not self._templates and data.strip(WHITESPACE):
            self._open = False

    def handle_endtag(self, tag: str) -> None:
        if self._text_of:
            if tag == self._text_of:
                self._text_of = ""
                self._close_script()
        elif self._templates:
            if tag == "template":
                self._templates -= 1
        else:
            self._open = False

    def _close_script(self) -> None:
        site, code = self._script or ("", [])
        self._script = None
        if SITE_ID.fullmatch(site) and "matomo.js" in "".join(code):
            self.site = self.site or site


def matomo_site(page: str) -> str | None:
    """
    Args:
        page: the HTML the proxy answered.

    Returns:
        The site id of the Matomo script a browser runs inside the head
        element, None when the head ends before one or the page holds a
        content security policy in a meta element.
    """
    head = _Head()
    head.feed(page)
    head.close()
    return None if head.policy else head.site


def tracked_round(app_id: str) -> tuple[int, bool]:
    """
    Args:
        app_id: the app the drill deployed.

    Returns:
        The variant of the round deployed last, and whether Matomo was
        deployed with it and tracks the app.
    """
    from cli.administration.deploy.development.inventory import (
        filter_plan_to_variants,
        plan_dev_inventory_matrix,
    )
    from cli.administration.deploy.development.variant_select import env_variant

    plan = plan_dev_inventory_matrix(
        roles_dir=str(PROJECT_ROOT / "roles"),
        primary_apps=[app_id],
        base_inventory_dir=str(PROJECT_ROOT),
    )
    variant, _, variants, _, _ = filter_plan_to_variants(plan, env_variant() or None)[
        -1
    ]
    enabled = applications_for_round(variants)[app_id]["services"]["matomo"]["enabled"]
    deployed = "web-app-matomo" in derive_includes(app_id, variants=variants)
    return variant, {True: deployed, False: False}[enabled]


def main(question: str) -> int:
    if question == "round":
        print(*tracked_round(os.environ["APP_ID"]))
        return 0
    site = matomo_site(sys.stdin.read())
    if site is None:
        return 1
    print(site)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
