# covers: roles/web-app-matrix/** requirements/requirements.git.yml
from __future__ import annotations

import unittest
from typing import Any

from ansible.plugins.filter.core import FilterModule
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
PINS = PROJECT_ROOT / "requirements" / "requirements.git.yml"
REQUIREMENTS = "MATRIX_MDAD_RUNNER_REQUIREMENTS"


def declared() -> list[str]:
    """
    Returns:
        The collections the role lists for the runner.
    """
    services = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
    return services["matrix"]["runner"]["collections"]


def render(source: str, listed: list[str], **variables: Any) -> Any:
    """
    Args:
        source: a Jinja expression of the role.
        listed: the collections the inventory lists for the runner.
        variables: the variables it renders with.
    """
    environment = NativeEnvironment(undefined=StrictUndefined)
    environment.filters.update(FilterModule().filters())
    answers = {
        "config": lambda _application, _path: listed,
        "file": read_text,
        "path_absolute": lambda path: str(PROJECT_ROOT / path),
    }
    environment.globals["lookup"] = lambda name, *terms: answers[name](*terms)
    return environment.from_string(source).render(
        application_id="web-app-matrix", **variables
    )


def staged(listed: list[str]) -> list[dict[str, str]]:
    """
    Args:
        listed: the collections the inventory lists for the runner.

    Returns:
        The collections the role hands to the build of the runner image.
    """
    (copy,) = [
        task["stack_host_copy"]
        for task in load_yaml_any(
            str(ROLE / "tasks" / "flavor" / "ansible" / "05_run_playbook.yml")
        )
        if "collections.yml" in task.get("stack_host_copy", {}).get("dest", "")
    ]
    requirements = {
        key: render(value, listed)
        for key, value in load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))[
            REQUIREMENTS
        ].items()
    }
    return load_yaml_str(
        render(copy["content"], listed, **{REQUIREMENTS: requirements})
    )["collections"]


class TestRunnerCollections(unittest.TestCase):
    def test_the_runner_loads_a_listed_collection_at_its_pin_and_no_other(self) -> None:
        for pin in load_yaml(str(PINS))["collections"]:
            with self.subTest(collection=pin["name"]):
                self.assertEqual(staged([pin["name"]]), [pin])

    def test_no_collection_the_role_lists_is_left_out_for_want_of_a_pin(self) -> None:
        self.assertEqual(
            sorted(entry["name"] for entry in staged(declared())), sorted(declared())
        )


if __name__ == "__main__":
    unittest.main()
