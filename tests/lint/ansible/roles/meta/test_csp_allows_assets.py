"""Lint: a role that serves ``lookup('asset', ...)`` allows its host in its CSP."""

from __future__ import annotations

import unittest

from jinja2 import Environment, nodes

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_CSP

from . import PROJECT_ROOT

JINJA = Environment(autoescape=True)
LOOKUPS = {"lookup", "query", "q"}
SCRIPT = "script-src-elem"
STYLE = "style-src-elem"
DIRECTIVES = {"js": (SCRIPT,), "mjs": (SCRIPT,), "css": (STYLE,)}
SOURCES = ("templates", "vars", "tasks")


def lookup_terms(source: str, plugin: str) -> list[list[nodes.Expr]]:
    """Args:
        source: the text of a Jinja template.
        plugin: the name of a lookup plugin.

    Returns:
        the terms of every call of *plugin* in *source*, without its name.
    """
    if plugin not in source:
        return []
    return [
        call.args[1:]
        for call in JINJA.parse(source).find_all(nodes.Call)
        if isinstance(call.node, nodes.Name)
        and call.node.name in LOOKUPS
        and call.args
        and isinstance(call.args[0], nodes.Const)
        and call.args[0].value == plugin
    ]


def asset_paths(source: str) -> list[str]:
    """Args:
        source: the text of a file of the role.

    Returns:
        the path of every asset *source* looks up, empty when it is computed.
    """
    return [
        str(terms[2].value)
        if len(terms) > 2 and isinstance(terms[2], nodes.Const)
        else ""
        for terms in lookup_terms(source, "asset")
    ]


def is_asset_host(token: str) -> bool:
    """Args:
        token: an entry of a CSP whitelist.

    Returns:
        whether *token* is nothing but the call of the asset_host lookup.
    """
    parts = [
        type(part)
        for block in JINJA.parse(token).body
        for part in (block.nodes if isinstance(block, nodes.Output) else [block])
    ]
    return parts == [nodes.Call] and bool(lookup_terms(token, "asset_host"))


def missing_directives(source: str, csp: dict) -> set[str]:
    """Args:
        source: the text of a file of the role.
        csp: the parsed ``meta/csp.yml`` of the role.

    Returns:
        the directives that load an asset of *source* without its host.
    """
    whitelist = csp.get("whitelist") or {}
    needed = {
        directive
        for path in asset_paths(source)
        for directive in DIRECTIVES.get(path.rpartition(".")[2], (SCRIPT, STYLE))
    }
    return {
        directive
        for directive in needed
        if not any(
            is_asset_host(str(token)) for token in whitelist.get(directive) or ()
        )
    }


class TestCspAllowsAssets(unittest.TestCase):
    def test_every_role_allows_the_host_of_its_assets(self) -> None:
        offenders = [
            f"{path.relative_to(PROJECT_ROOT).as_posix()}: {directive}"
            for folder in SOURCES
            for path in sorted(PROJECT_ROOT.glob(f"roles/*/{folder}/**/*"))
            if path.suffix in {".j2", ".yml", ".html"} and path.is_file()
            for directive in sorted(
                missing_directives(
                    read_text(str(path)),
                    load_yaml_any(
                        PROJECT_ROOT
                        / "roles"
                        / path.relative_to(PROJECT_ROOT / "roles").parts[0]
                        / ROLE_FILE_META_CSP,
                        default_if_missing={},
                    )
                    or {},
                )
            )
        ]
        self.assertEqual(
            offenders,
            [],
            "add \"{{ lookup('asset_host') }}\" to this directive of the role's "
            "meta/csp.yml; without it the page is blocked with CDN flavor external",
        )

    def test_a_missing_host_is_found_per_kind_of_file(self) -> None:
        host = ["{{ lookup('asset_host') }}"]
        style = "{{ lookup('asset', application_id, 'x', 'dist/x.css') }}"
        folder = "{{ lookup('asset', application_id, 'x', '') }}"
        built = "{{ query('asset', application_id, 'x', 'dist/' ~ name) }}"
        cases = (
            (built, {"whitelist": {STYLE: host}}, {SCRIPT}),
            (style, {}, {STYLE}),
            (style, {"whitelist": {SCRIPT: host}}, {STYLE}),
            (style, {"whitelist": {STYLE: host}}, set()),
            (folder, {"whitelist": {STYLE: host}}, {SCRIPT}),
            (folder, {"whitelist": {STYLE: host, SCRIPT: host}}, set()),
            ("no asset", {}, set()),
            ("{# lookup('asset', application_id, 'x', 'dist/x.css') #}", {}, set()),
            (style, {"whitelist": {STYLE: ["https://cdn.example.test"]}}, {STYLE}),
            (style, {"whitelist": {STYLE: ["x.{{ lookup('asset_host') }}"]}}, {STYLE}),
            (style, {"whitelist": {STYLE: ["{% if x %}y{% endif %}"]}}, {STYLE}),
        )
        for source, csp, expected in cases:
            with self.subTest(source=source, csp=csp):
                self.assertEqual(missing_directives(source, csp), expected)


if __name__ == "__main__":
    unittest.main()
