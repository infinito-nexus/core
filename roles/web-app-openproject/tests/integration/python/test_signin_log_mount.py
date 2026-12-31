# covers: roles/web-app-openproject/meta/volumes.yml roles/web-app-openproject/tasks/01_manager_ops.yml roles/web-app-openproject/vars/main.yml
from __future__ import annotations

import fnmatch
import posixpath
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-openproject"
APP = "web-app-openproject"
LOADED_BY_RAILS = "/app/config/initializers/*.rb"
OWN_LOG_SETTINGS = "/app/config/initializers/lograge.rb"


def lookup(name: str, app: str, key: str) -> str | dict[str, str]:
    """
    Args:
        name: the lookup plugin a path of the role asks for.
        app: the application id.
        key: the volume or the directory.

    Returns:
        The volume with its rendered source, or a directory on the host.
    """
    if name == "volume":
        volumes = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))
        return {"source": rendered(volumes[key]["source"])}
    return f"/srv/{app}/{key}"


def rendered(expression: str, **variables: str) -> str:
    """
    Args:
        expression: a path of the role.
        variables: the variables it names.

    Returns:
        The path on the host.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["path_join"] = lambda parts: posixpath.join(*parts)
    env.globals["lookup"] = lookup
    return env.from_string(expression).render(application_id=APP, **variables)


class TestSigninLogMount(unittest.TestCase):
    def setUp(self) -> None:
        self.volume = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))["signin_log"]

    def test_the_container_gets_the_transferred_file(self) -> None:
        written = [
            task["stack_host_copy"]["dest"]
            for task in load_yaml_any(str(ROLE / "tasks" / "01_manager_ops.yml"))
            if task.get("stack_host_copy", {}).get("src") == "ruby/signin_log.rb"
        ]
        path = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "OPENPROJECT_SIGNIN_LOG_ABS"
        ]
        self.assertEqual(
            [rendered(self.volume["source"])],
            [
                rendered(target, OPENPROJECT_SIGNIN_LOG_ABS=rendered(path))
                for target in written
            ],
        )

    def test_rails_loads_it_after_its_own_log_settings(self) -> None:
        (target,) = [
            mount["target"]
            for mount in self.volume["mounts"]
            if mount["service"] == "web"
        ]
        self.assertTrue(fnmatch.fnmatchcase(target, LOADED_BY_RAILS), target)
        self.assertGreater(target, OWN_LOG_SETTINGS)


if __name__ == "__main__":
    unittest.main()
