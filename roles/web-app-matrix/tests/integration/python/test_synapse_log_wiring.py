# covers: roles/web-app-matrix/meta/volumes.yml roles/web-app-matrix/tasks/flavor/** roles/web-app-matrix/templates/flavor/** roles/web-app-matrix/vars/main.yml
from __future__ import annotations

import posixpath
import re
import unittest

from jinja2 import (
    ChainableUndefined,
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    select_autoescape,
)

from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
MODULE = "synapse_log_format.py"
CONFIG = "synapse.log.config.j2"
DIRECTORIES = {
    "directories.config": "/srv/matrix/config/",
    "directories.instance": "/srv/matrix/",
}
MOUNT = re.compile(r"src=(?P<source>[^,]+),dst=(?P<target>[^,]+)")


def lookup(name, *terms, **_options):
    """
    Args:
        name: the lookup plugin a template of the role asks for.
        terms: its arguments.

    Returns:
        The role's own volumes and directories, an empty text for the rest.
    """
    if name == "volume":
        volume = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))[terms[1]]
        return {
            "name": terms[1],
            "source": render(volume.get("source", "")),
            "target": render(volume["mounts"][0]["target"]),
        }
    if name == "container":
        return DIRECTORIES[terms[1]]
    if name == "domains":
        return {"synapse": "matrix.example"}
    return ""


def environment() -> Environment:
    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"roles/sys-svc-container/templates/deploy.yml.j2": ""}),
                FileSystemLoader(str(ROLE)),
            ]
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
        trim_blocks=True,
    )
    env.filters["path_join"] = lambda parts: posixpath.join(*map(str, parts))
    env.filters["dirname"] = posixpath.dirname
    env.filters["basename"] = posixpath.basename
    env.filters["bool"] = lambda value: str(value).lower() == "true"
    env.filters["to_json"] = lambda _value: '""'
    env.filters["network_of"] = lambda _value: "clearnet"
    env.filters["combine"] = lambda *_values: {}
    env.globals["lookup"] = lookup
    return env


def render(source: str, **variables) -> str:
    return environment().from_string(source).render(**variables)


def role_vars() -> dict[str, str | list[str]]:
    """
    Returns:
        The path variables of Synapse, rendered in the order the role declares them.
    """
    values: dict[str, str | list[str]] = {"application_id": "web-app-matrix"}
    for name, declared in load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN)).items():
        if re.match(r"MATRIX_(MDAD_DIR|SYNAPSE_DOMAIN|(MDAD_)?SYNAPSE_LOG_)", name):
            values[name] = (
                [render(entry, **values) for entry in declared]
                if isinstance(declared, list)
                else render(str(declared), **values)
            )
    return values


def written_to(tasks: str, source: str) -> str:
    """
    Args:
        tasks: a task file of the role.
        source: the file or template it transfers.

    Returns:
        The path on the host the task file writes it to.
    """
    for task in load_yaml_any(str(ROLE / "tasks" / "flavor" / tasks)):
        for step in [*task.values(), *task.get("loop", [])]:
            if isinstance(step, dict) and step.get("src", "").endswith(source):
                return render(step["dest"], **role_vars())
    raise AssertionError(f"{tasks} transfers no {source}")


def template(name: str) -> dict:
    """
    Args:
        name: a YAML template of a flavor.
    """
    rendered = (
        environment()
        .get_template(f"templates/flavor/{name}")
        .render(MATRIX_BRIDGES=[], MATRIX_MDAD_SERVICE_KEY="matrix", **role_vars())
    )
    return load_yaml_str(rendered.replace("!unsafe", ""))


class TestComposeFlavor(unittest.TestCase):
    def test_synapse_can_import_the_log_format(self) -> None:
        volume = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))["synapse_log_format"]
        (mount,) = volume["mounts"]
        service = template("compose/services.yml.j2")[mount["service"]]
        environ = dict(entry.split("=", 1) for entry in service["environment"])
        self.assertEqual(
            render(volume["source"]), written_to("compose/01_docker.yml", MODULE)
        )
        self.assertEqual(mount["target"], posixpath.join(environ["PYTHONPATH"], MODULE))


class TestAnsibleFlavor(unittest.TestCase):
    def setUp(self) -> None:
        self.synapse = template("ansible/vars.yml.j2")
        self.arguments = self.synapse["matrix_synapse_container_extra_arguments"]
        self.runner = template("ansible/services.yml.j2")["matrix"]

    def seen_by_synapse(self, path: str) -> str:
        """
        Args:
            path: a path on the host.

        Returns:
            The path of the same file inside the container of Synapse.
        """
        host, runner = self.runner["volumes"][0].split(":")
        (mount,) = filter(None, map(MOUNT.search, self.arguments))
        inside = path.replace(host, runner, 1)
        self.assertTrue(inside.startswith(f"{mount['source']}/"), inside)
        return inside.replace(mount["source"], mount["target"], 1)

    def test_synapse_loads_the_log_config_of_the_role(self) -> None:
        extension = load_yaml_str(
            self.synapse["matrix_synapse_configuration_extension_yaml"]
        )
        self.assertEqual(
            extension["log_config"],
            self.seen_by_synapse(written_to("ansible/03_render_inventory.yml", CONFIG)),
        )

    def test_synapse_can_import_the_log_format(self) -> None:
        (python_path,) = [
            argument.partition("PYTHONPATH=")[2]
            for argument in self.arguments
            if "PYTHONPATH=" in argument
        ]
        self.assertEqual(
            posixpath.join(python_path, MODULE),
            self.seen_by_synapse(written_to("ansible/03_render_inventory.yml", MODULE)),
        )

    def test_a_changed_log_file_reaches_the_running_synapse(self) -> None:
        tasks = load_yaml_any(
            str(ROLE / "tasks" / "flavor" / "ansible" / "03_render_inventory.yml")
        )
        (condition,) = [
            task["when"] for task in tasks if "ansible.builtin.script" in task
        ]
        env = environment()
        env.tests["changed"] = bool
        restarts = env.compile_expression(condition)
        for source in (CONFIG, MODULE):
            with self.subTest(source=source):
                (result,) = [
                    task["register"]
                    for task in tasks
                    for step in task.values()
                    if isinstance(step, dict) and step.get("src", "").endswith(source)
                ]
                self.assertTrue(restarts(**{result: True}))
        self.assertFalse(restarts())


if __name__ == "__main__":
    unittest.main()
