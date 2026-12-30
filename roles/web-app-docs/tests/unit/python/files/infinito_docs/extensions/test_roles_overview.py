from __future__ import annotations

import importlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from docutils import nodes

from . import PROJECT_ROOT

_TOOLING = str(PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "python")
if _TOOLING not in sys.path:
    sys.path.insert(0, _TOOLING)

roles_overview = importlib.import_module("infinito_docs.extensions.roles_overview")


class _Reporter:
    def error(self, message, *args, **kwargs):
        return ("ERROR", message)


def _directive(srcdir: str):
    return roles_overview.RolesOverviewDirective(
        name="roles-overview",
        arguments=[],
        options={},
        content=[],
        lineno=1,
        content_offset=0,
        block_text=".. roles-overview::",
        state=SimpleNamespace(
            document=SimpleNamespace(
                settings=SimpleNamespace(env=SimpleNamespace(srcdir=srcdir)),
                reporter=_Reporter(),
            )
        ),
        state_machine=SimpleNamespace(reporter=_Reporter()),
    )


def _role(name, title, description):
    return {
        "name": name,
        "title": title,
        "description": description,
        "link": f"roles/{name}/README.md",
        "tags": [],
    }


class TestRolesOverview(unittest.TestCase):
    def test_categories_and_roles_render_sorted_with_links(self) -> None:
        overview = {
            "wiki": [_role("web-app-demo", "Demo Title", "Demo role")],
            "Docs": [
                _role("web-app-zeta", "Zeta", ""),
                _role("web-app-demo", "Demo Title", "Demo role"),
            ],
        }
        with TemporaryDirectory() as td:
            target = Path(td) / roles_overview.OVERVIEW_FILE
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(overview), encoding="utf-8")

            (container,) = _directive(td).run()

        sections = {
            section[0].astext(): [role[0].astext() for role in section[1:]]
            for section in container.children
        }
        self.assertEqual(
            sections, {"Docs": ["Demo Title", "Zeta"], "wiki": ["Demo Title"]}
        )
        self.assertEqual(
            [section[0].astext() for section in container.children], ["Docs", "wiki"]
        )
        reference = next(iter(container.findall(nodes.reference)))
        self.assertEqual(reference["refuri"], "roles/web-app-demo/README.md")
        self.assertEqual(
            [paragraph.astext() for paragraph in container.findall(nodes.paragraph)],
            ["Demo role", "Demo role"],
        )

    def _render(self, official: object | None) -> nodes.container:
        with TemporaryDirectory() as td:
            target = Path(td) / roles_overview.OVERVIEW_FILE
            target.parent.mkdir(parents=True)
            target.write_text(
                json.dumps({"wiki": [_role("web-app-demo", "Demo", "")]}),
                encoding="utf-8",
            )
            if official is not None:
                (Path(td) / roles_overview.OFFICIAL_OVERVIEW_FILE).write_text(
                    json.dumps(official), encoding="utf-8"
                )
            (container,) = _directive(td).run()
        return container

    def test_official_roles_render_after_the_categories(self) -> None:
        role = {
            "name": "web-app-quality-check",
            "tier": "official",
            "status": "verified",
            "version": "v1.2.0",
            "commit": "7dec9a5f944c6afebc088e986a6f3b3d33496c2d",
            "core": "v17.0.0",
            "license": "MIT",
            "repository": "https://github.com/acme/i8-role-quality-check.git",
            "description": "Hosted static quality scan.",
        }
        container = self._render([role])

        official = container.children[-1]
        self.assertEqual(official[0].astext(), roles_overview.OFFICIAL_TITLE)
        reference = next(iter(official.findall(nodes.reference)))
        self.assertEqual(reference["refuri"], role["repository"])
        facts, description = (p.astext() for p in official.findall(nodes.paragraph))
        for label, key in roles_overview.OFFICIAL_FACTS:
            self.assertIn(f"{label}: {role[key]}", facts)
        self.assertEqual(description, role["description"])

    def test_empty_or_missing_official_roles_add_no_section(self) -> None:
        for official in ([], None):
            with self.subTest(official=official):
                container = self._render(official)
                self.assertEqual(
                    [section[0].astext() for section in container.children], ["wiki"]
                )

    def test_missing_overview_reports_an_error(self) -> None:
        with TemporaryDirectory() as td:
            (result,) = _directive(td).run()

        self.assertEqual(result, ("ERROR", "Roles overview not generated."))


if __name__ == "__main__":
    unittest.main()
