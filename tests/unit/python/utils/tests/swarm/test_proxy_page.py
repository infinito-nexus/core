# covers: utils/tests/swarm/proxy_page.py
from __future__ import annotations

import unittest

from utils.tests.swarm.proxy_page import matomo_site

CODE = "var u='//matomo.test/';g.src=u+'matomo.js';"
SCRIPT = f'<script data-matomo-site-id="3">{CODE}</script>'

POLICY = '<meta content="default-src" http-equiv="Content-Security-Policy">'


def page(head: str, body: str) -> str:
    return (
        f"<!DOCTYPE html><html><head><title>Swarm drill</title>{head}</head>"
        f"<body>{body}</body></html>"
    )


class TestMatomoSite(unittest.TestCase):
    def test_a_script_inside_the_head_names_its_site(self) -> None:
        neighbours = (
            "<meta name=\"a\" content='1 > 0'>\n<!--infinito-inj-->"
            '<link rel="stylesheet" href="/a.css"><style>a > b {}</style>'
            "<noscript><img src='/a.png'></noscript><script>if (1 < 2) {}</script>"
        )
        for head in (SCRIPT, neighbours + SCRIPT):
            with self.subTest(head):
                self.assertEqual(matomo_site(page(head, "")), "3")

    def test_a_policy_a_browser_does_not_apply_hides_no_script(self) -> None:
        cases = {
            "in a comment": f"<!--{POLICY}-->",
            "in a commented block": f"<!-- old: <title>{POLICY}</title> -->",
            "in a template": f"<template>{POLICY}</template>",
            "in the text of a script": f"<script>var old='{POLICY}';</script>",
        }
        for name, inert in cases.items():
            for head in (inert + SCRIPT, SCRIPT + inert):
                with self.subTest(name, head=head):
                    self.assertEqual(matomo_site(page(head, "")), "3")

    def test_only_the_last_closing_tag_ends_nested_templates(self) -> None:
        inner = "<template><p>Text</p></template>"
        for name, head, site in (
            ("inside", f"<template>{inner}{SCRIPT}</template>", None),
            ("inside, never closed", f"<template>{inner}{SCRIPT}", None),
            ("behind", f"<template>{inner}</template>{SCRIPT}", "3"),
        ):
            with self.subTest(name):
                self.assertEqual(matomo_site(page(head, "")), site)

    def test_a_page_whose_head_lacks_the_script_names_none(self) -> None:
        cases = {
            "no script": page("", ""),
            "after the head": page("", "").replace("</head>", f"</head>{SCRIPT}"),
            "in the body": page("", SCRIPT),
            "in a comment": page(f"<!--{SCRIPT}-->", ""),
            "in a template": page(f"<template>{SCRIPT}</template>", ""),
            "on a style": page(SCRIPT.replace("script", "style"), ""),
            "on a template": page(SCRIPT.replace("script", "template"), ""),
            "behind a policy": page(f"{POLICY}{SCRIPT}", ""),
            "ahead of a policy": page(f"{SCRIPT}{POLICY}", ""),
            "ahead of a policy in other letters": page(
                f"{SCRIPT}<META\nHTTP-EQUIV=content-security-policy content=x>", ""
            ),
            "ahead of a policy behind a sign that ends no element": page(
                f"{SCRIPT}{POLICY.replace('default-src', 'a > b')}", ""
            ),
            "ahead of a policy next to a commented one": page(
                f"{SCRIPT}<!--{POLICY}-->{POLICY}", ""
            ),
            "in a noscript": page(f"<noscript>{SCRIPT}</noscript>", ""),
            "after an element that ends the head": page(f"<br>{SCRIPT}", ""),
            "after an element named like a link": page(f"<link-x>{SCRIPT}", ""),
            "after text that ends the head": page(f"Warning{SCRIPT}", ""),
            "after a warning ahead of the page": f"<b>Warning</b>{page(SCRIPT, '')}",
            "in the body of a head left open": page("", SCRIPT).replace("</head>", ""),
            "in a page without a head": (
                f"<!DOCTYPE html><html><body>{SCRIPT}</body></html>"
            ),
            "without a site id": page(SCRIPT.replace('"3"', '""'), ""),
            "with the site id 0": page(SCRIPT.replace('"3"', '"0"'), ""),
            "with an unrendered site id": page(SCRIPT.replace("3", "{{ id }}"), ""),
            "without the tracker": page(SCRIPT.replace("matomo.js", "gone.js"), ""),
            "that a browser does not run": page(
                SCRIPT.replace("<script", '<script type="text/plain"'), ""
            ),
            "of another feature": page(f"<script>{CODE}</script>", ""),
        }
        for name, html in cases.items():
            with self.subTest(name):
                self.assertIsNone(matomo_site(html))


if __name__ == "__main__":
    unittest.main()
