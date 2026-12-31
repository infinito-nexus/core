# covers: roles/web-app-wordpress/meta/volumes.yml roles/web-app-wordpress/tasks/00_core.yml roles/web-app-wordpress/vars/main.yml
from __future__ import annotations

import fnmatch
import posixpath
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-wordpress"
APP = "web-app-wordpress"
LOADED_BY_APACHE = "/etc/apache2/conf-enabled/*.conf"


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


class TestApacheLoggingMount(unittest.TestCase):
    def setUp(self) -> None:
        volumes = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))
        self.volume = volumes["apache_logging"]

    def test_the_container_gets_the_transferred_file(self) -> None:
        written = [
            task["stack_host_copy"]["dest"]
            for task in load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
            if task.get("stack_host_copy", {}).get("src") == "apache/logging.conf"
        ]
        path = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "WORDPRESS_APACHE_LOGGING_ABS"
        ]
        self.assertEqual(
            [rendered(self.volume["source"])],
            [
                rendered(target, WORDPRESS_APACHE_LOGGING_ABS=rendered(path))
                for target in written
            ],
        )

    def test_apache_loads_it(self) -> None:
        (target,) = [
            mount["target"]
            for mount in self.volume["mounts"]
            if mount["service"] == "wordpress"
        ]
        self.assertTrue(fnmatch.fnmatchcase(target, LOADED_BY_APACHE), target)


if __name__ == "__main__":
    unittest.main()
