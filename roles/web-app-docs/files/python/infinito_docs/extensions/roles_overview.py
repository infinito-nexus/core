from __future__ import annotations

import json
from pathlib import Path

from docutils import nodes
from docutils.parsers.rst import Directive
from sphinx.util import logging

from infinito_docs.commands import OFFICIAL_FILE

logger = logging.getLogger(__name__)

OVERVIEW_FILE = Path("generated") / "roles_overview.json"
OFFICIAL_OVERVIEW_FILE = Path("generated") / OFFICIAL_FILE
OFFICIAL_TITLE = "Official Roles"
OFFICIAL_FACTS = (
    ("Tier", "tier"),
    ("Status", "status"),
    ("Version", "version"),
    ("Core", "core"),
    ("Licence", "license"),
)


def official_section(roles):
    """
    Args:
        roles: the official roles ``cli.build.docs.readme.official`` wrote.

    Returns:
        A section listing *roles*, each title linked to its repository,
        or ``None`` when the registry lists no role.
    """
    if not roles:
        return None
    section = nodes.section(ids=[nodes.make_id(OFFICIAL_TITLE)])
    section += nodes.title(text=OFFICIAL_TITLE)
    for role in sorted(roles, key=lambda role: role["name"].lower()):
        role_section = nodes.section(ids=[nodes.make_id(f"official-{role['name']}")])
        role_title = nodes.title()
        role_title += nodes.reference(text=role["name"], refuri=role["repository"])
        role_section += role_title
        facts = " · ".join(
            f"{label}: {role[key]}" for label, key in OFFICIAL_FACTS if role[key]
        )
        role_section += nodes.paragraph(text=facts)
        if role["description"]:
            role_section += nodes.paragraph(text=role["description"])
        section += role_section
    return section


class RolesOverviewDirective(Directive):
    has_content = False

    def run(self):
        srcdir = Path(self.state.document.settings.env.srcdir)
        overview = srcdir / OVERVIEW_FILE
        if not overview.is_file():
            logger.warning("Roles overview not generated: %s", overview)
            return [
                self.state.document.reporter.error(
                    "Roles overview not generated.", line=self.lineno
                )
            ]

        container = nodes.container()
        categories = json.loads(overview.read_text(encoding="utf-8"))
        for tag, roles in sorted(categories.items(), key=lambda item: item[0].lower()):
            category_section = nodes.section(ids=[nodes.make_id(tag)])
            category_section += nodes.title(text=tag)
            for role in sorted(roles, key=lambda role: role["name"].lower()):
                role_section = nodes.section(ids=[nodes.make_id(role["title"])])
                role_title = nodes.title()
                role_title += nodes.reference(text=role["title"], refuri=role["link"])
                role_section += role_title
                if role["description"]:
                    role_section += nodes.paragraph(text=role["description"])
                category_section += role_section
            container += category_section
        official = srcdir / OFFICIAL_OVERVIEW_FILE
        if official.is_file():
            section = official_section(json.loads(official.read_text(encoding="utf-8")))
            if section is not None:
                container += section
        return [container]


def setup(app):
    app.add_directive("roles-overview", RolesOverviewDirective)
    return {"version": "0.1", "parallel_read_safe": True}
