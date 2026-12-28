"""Lint: a role that serves ``lookup('asset', ...)`` allows its host in its CSP."""

from __future__ import annotations

import re
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_CSP

from . import PROJECT_ROOT

ASSET = re.compile(
    r"(?:lookup|query|q)\(\s*['\"]asset['\"]\s*,"
    r"(?:[^,)]+,[^,)]+,\s*['\"]([^'\"]*)['\"]\s*\))?"
)
ASSET_HOST = re.compile(r"\{\{\s*lookup\(\s*['\"]asset_host['\"]\s*\)\s*\}\}")
SCRIPT = "script-src-elem"
STYLE = "style-src-elem"
DIRECTIVES = {"js": (SCRIPT,), "mjs": (SCRIPT,), "css": (STYLE,)}
SOURCES = ("templates", "vars", "tasks")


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
        for path in ASSET.findall(source)
        for directive in DIRECTIVES.get(path.rpartition(".")[2], (SCRIPT, STYLE))
    }
    return {
        directive
        for directive in needed
        if not any(
            ASSET_HOST.fullmatch(str(token)) for token in whitelist.get(directive) or ()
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
        )
        for source, csp, expected in cases:
            with self.subTest(source=source, csp=csp):
                self.assertEqual(missing_directives(source, csp), expected)


if __name__ == "__main__":
    unittest.main()
