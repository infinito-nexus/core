import shlex
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.ownership import PROJECT_LABEL, ownership_errors
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "svc-runner"
WRAPPER = PROJECT_ROOT / "roles" / "sys-svc-compose" / "files" / "python" / "compose.py"


def _load_wrapper():
    spec = spec_from_file_location("svc_runner_compose_wrapper", str(WRAPPER))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class TestRunnerComposeProject(unittest.TestCase):
    def setUp(self):
        self.application_id = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "application_id"
        ]
        self.entity = entity_name(self.application_id)
        configured = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["runner"][
            "install_dir"
        ]
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.install_dir = Path(scratch.name) / Path(configured).name
        self.install_dir.mkdir()
        self.local = load_yaml_any(str(ROLE / ROLE_FILE_META_NETWORKS))["local"]

    def tasks(self):
        return load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))

    def render(self, template):
        environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        environment.filters["entity_name"] = entity_name
        return environment.from_string(template).render(
            application_id=self.application_id,
            RUNNER_INSTALL_DIR=str(self.install_dir),
            RUNNER_LEGACY_PROJECT=self.local["legacy_project"],
            BIN_COMPOSE="compose",
        )

    def deploy_argv(self):
        shells = [
            str(task["ansible.builtin.shell"])
            for task in self.tasks()
            if " up " in str(task.get("ansible.builtin.shell", ""))
        ]
        self.assertEqual(len(shells), 1, shells)
        rendered = self.render(shells[0])
        lines = [
            line
            for line in rendered.splitlines()
            if line.strip().startswith("compose ")
        ]
        self.assertEqual(len(lines), 1, rendered)
        return shlex.split(lines[0])

    def down_task(self):
        downs = [
            task
            for task in self.tasks()
            if isinstance(task.get("ansible.builtin.command"), dict)
            and "down" in task["ansible.builtin.command"].get("argv", [])
        ]
        self.assertEqual(len(downs), 1, downs)
        return downs[0]

    def wrapper_project(self, argv):
        wrapper = _load_wrapper()
        captured = {}

        def build_cmd(project, project_dir, passthrough, extra_files=None):
            captured["project"] = project

        with (
            patch.object(wrapper, "build_cmd", build_cmd),
            patch.object(wrapper.sys, "argv", argv),
        ):
            self.assertEqual(wrapper.main(), 0)
        return captured["project"]

    def deployed_project(self):
        return self.wrapper_project(self.deploy_argv())

    def test_stack_runs_as_the_entity_project(self):
        self.assertEqual(self.deployed_project(), self.entity)

    def project_without_flag(self):
        return self.wrapper_project(
            ["compose", "--chdir", str(self.install_dir), "up", "-d"]
        )

    def test_down_stops_the_project_a_start_without_project_created(self):
        command = self.down_task()["ansible.builtin.command"]
        argv = [self.render(part) for part in command["argv"]]
        self.assertEqual(self.wrapper_project(argv), self.project_without_flag())
        self.assertNotEqual(self.project_without_flag(), self.deployed_project())

    def preflight_errors(self, project):
        subnet = self.local["subnet"]
        network = {
            "Name": self.entity,
            "Labels": {PROJECT_LABEL: project},
            "IPAM": {"Config": [{"Subnet": subnet}]},
        }
        return ownership_errors(
            [network],
            {self.entity: [(self.application_id, subnet)]},
            {self.application_id: self.local["legacy_project"]},
        )

    def test_network_of_the_stack_passes_the_preflight(self):
        self.assertEqual(self.preflight_errors(self.deployed_project()), [])

    def test_network_of_the_legacy_stack_passes_the_preflight(self):
        self.assertEqual(self.preflight_errors(self.project_without_flag()), [])


if __name__ == "__main__":
    unittest.main()
