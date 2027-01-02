# covers: roles/web-app-matrix/**
from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.digests import COMMIT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
ADDON = "addons.synapse-usage-exporter.config."
SOURCE = "matrix_synapse_usage_exporter_container_image_self_build_repo"
CHECKOUT = "matrix_synapse_usage_exporter_container_image_tag"


def render(source: str, **variables: str) -> str:
    """
    Args:
        source: a Jinja string of the role.
        variables: the variables it renders with.
    """
    config = load_yaml(str(ROLE / "meta/addons/synapse-usage-exporter.yml"))["config"]
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.globals["lookup"] = lambda _name, _application, path: config[
        path.removeprefix(ADDON)
    ]
    return environment.from_string(source).render(
        application_id="web-app-matrix", **variables
    )


def handed_over() -> dict[str, str]:
    """
    Returns:
        What the role tells the playbook about the source of the exporter.
    """
    variables = {
        name: render(value)
        for name, value in load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN)).items()
        if isinstance(value, str) and ADDON in value
    }
    lines = [
        line
        for line in read_text(
            str(ROLE / "templates/flavor/ansible/vars.yml.j2")
        ).splitlines()
        if line.startswith((f"{SOURCE}:", f"{CHECKOUT}:"))
    ]
    return load_yaml_str(render("\n".join(lines), **variables)) or {}


class TestUsageExporterPin(unittest.TestCase):
    def test_the_exporter_is_built_from_a_commit_and_not_from_a_branch(self) -> None:
        ref = handed_over().get(CHECKOUT, "a branch")
        self.assertTrue(COMMIT.fullmatch(ref), ref)

    def test_the_commit_belongs_to_the_repository_the_playbook_clones(self) -> None:
        config = load_yaml(str(ROLE / "meta/addons/synapse-usage-exporter.yml"))[
            "config"
        ]
        self.assertEqual(
            handed_over(),
            {SOURCE: config.get("repository"), CHECKOUT: config.get("ref")},
        )


if __name__ == "__main__":
    unittest.main()
