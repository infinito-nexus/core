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

from utils import PROJECT_ROOT
from utils.tests.swarm.derive_includes import applications_for_round, derive_includes

ATTRIBUTES = r"""(?=[\s/>])((?:[^>"']|"[^"]*"|'[^']*')*)"""
HEAD_START = re.compile(
    rf"\s*<!DOCTYPE html>\s*<html{ATTRIBUTES}>\s*<head{ATTRIBUTES}>", re.IGNORECASE
)
HEAD_ELEMENT = re.compile(
    rf"\s*(?:<!--.*?-->|<(?:base|link|meta){ATTRIBUTES}>"
    rf"|<(title|style|script|noscript|template){ATTRIBUTES}>(.*?)</\2\s*>)",
    re.IGNORECASE | re.DOTALL,
)
SITE_ID = re.compile(r"\s+data-matomo-site-id=\"([1-9][0-9]*)\"")
META_POLICY = re.compile(
    r"<meta\s(?:[^>\"']|\"[^\"]*\"|'[^']*')*"
    r"http-equiv\s*=\s*[\"']?Content-Security-Policy",
    re.IGNORECASE,
)


def matomo_site(page: str) -> str | None:
    """
    Args:
        page: the HTML the proxy answered.

    Returns:
        The site id of the Matomo script a browser runs inside the head
        element, None when the head ends before one or the page holds a
        content security policy in a meta element.
    """
    if META_POLICY.search(page):
        return None
    found = HEAD_START.match(page)
    while found:
        found = HEAD_ELEMENT.match(page, found.end())
        site = found and SITE_ID.fullmatch(found[3] or "")
        if site and found[2].lower() == "script" and "matomo.js" in found[4]:
            return site[1]
    return None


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
