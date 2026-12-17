from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import ROLES_DIR
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._gates import gated_tasks

ROLE = ROLES_DIR / "web-app-semaphore"
ROOT = ROLE / "tasks" / "utils" / "project" / "fixture" / "root.yml"
INPUTS = ROLE / "tasks" / "utils" / "project" / "inputs.yml"
TEST_RUNTIMES = ("dev", "act", "github")


def _tasks(node):
    if isinstance(node, list):
        for item in node:
            yield from _tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in ("block", "rescue", "always"):
            yield from _tasks(node.get(key))


def _bool(value):
    return (
        value
        if isinstance(value, bool)
        else str(value).strip().lower() in ("true", "1", "yes")
    )


def render(expression, runtime, **context):
    """Args:
    expression: a role var as ``vars/main.yml`` declares it.
    runtime: the ``RUNTIME`` of the render.
    context: further names the expression reads.

    Returns:
        The rendered text, every ``lookup`` answering true.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    environment.filters["bool"] = _bool
    return environment.from_string(str(expression)).render(
        RUNTIME=runtime,
        application_id="web-app-semaphore",
        SEMAPHORE_DEPLOY_ENABLED=True,
        lookup=lambda *args, **kwargs: True,
        **context,
    )


def render_findings(variables, runtime):
    """Args:
    variables: the role vars.
    runtime: the ``RUNTIME`` of the render.

    Returns:
        One message per fixture key a render of that runtime carries where a
        production render must carry none.
    """
    enabled = _bool(render(variables["SEMAPHORE_DEPLOY_FIXTURE_ENABLED"], runtime))
    chosen = render(
        variables["SEMAPHORE_WORKSPACES_PRIVATE_KEY"],
        runtime,
        SEMAPHORE_DEPLOY_FIXTURE_ENABLED=enabled,
        SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY="FIXTURE",
        SEMAPHORE_DEPLOY_PRIVATE_KEY="DEPLOY",
    )
    findings = []
    if enabled:
        findings.append(f"RUNTIME {runtime} turns the fixture on")
    if chosen != "DEPLOY":
        findings.append(
            f"RUNTIME {runtime} hands the Workspaces project the fixture key"
        )
    return findings


class TestFixtureRoot(unittest.TestCase):
    def setUp(self):
        self.vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.root = list(gated_tasks(load_yaml_any(str(ROOT))))

    def test_only_test_runtimes_turn_the_fixture_key_on(self):
        self.assertEqual(render_findings(self.vars, "production"), [])
        for runtime in TEST_RUNTIMES:
            with self.subTest(runtime=runtime):
                self.assertEqual(
                    render_findings(self.vars, runtime),
                    [
                        f"RUNTIME {runtime} turns the fixture on",
                        f"RUNTIME {runtime} hands the Workspaces project the fixture key",
                    ],
                )

    def test_negative_control_a_key_planted_under_a_production_render_fails(self):
        for name, planted in (
            ("SEMAPHORE_DEPLOY_FIXTURE_ENABLED", "{{ true }}"),
            (
                "SEMAPHORE_WORKSPACES_PRIVATE_KEY",
                "{{ SEMAPHORE_DEPLOY_FIXTURE_ROOT_PRIVATE_KEY }}",
            ),
        ):
            with self.subTest(planted=name):
                self.assertNotEqual(
                    render_findings({**self.vars, name: planted}, "production"), []
                )

    def test_the_root_tasks_run_on_every_deploy_of_the_project(self):
        includes = [
            t
            for t in _tasks(load_yaml_any(str(INPUTS)))
            if str(t.get("ansible.builtin.include_tasks", "")).endswith(
                "fixture/root.yml"
            )
        ]
        self.assertEqual(len(includes), 1)
        self.assertNotIn("when", includes[0])

    def test_the_drop_in_admits_root_with_the_fixture_key_file_alone(self):
        keys = "/etc/ssh/fixture_root_keys"
        rendered = (
            Environment(
                undefined=StrictUndefined,
                autoescape=select_autoescape(default_for_string=False),
            )
            .from_string(
                read_text(str(ROLE / "templates" / "sshd" / "fixture_root.conf.j2"))
            )
            .render(SEMAPHORE_DEPLOY_FIXTURE_ROOT_KEYS_FILE=keys)
        )
        self.assertEqual(
            [tuple(line.split(None, 1)) for line in rendered.splitlines()],
            [
                ("Match", "User root"),
                ("PermitRootLogin", "prohibit-password"),
                ("AuthorizedKeysFile", keys),
            ],
        )

    def test_the_runtime_assert_compares_the_key_with_app_control_deploy_and_target(
        self,
    ):
        asserts = [
            str(t.get("vars")) for t in self.root if "ansible.builtin.assert" in t
        ]
        self.assertEqual(len(asserts), 1)
        for name in (
            "'app-control'",
            "'deploy'",
            "'target'",
            "semaphore_deploy_fixture_holder_key",
        ):
            self.assertIn(name, asserts[0])


if __name__ == "__main__":
    unittest.main()
