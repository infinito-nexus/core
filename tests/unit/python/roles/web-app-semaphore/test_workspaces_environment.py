from __future__ import annotations

import json
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SYNC = ROLE / "tasks" / "utils" / "project" / "sync.yml"


def converged_workspaces(**environment):
    """
    Args:
        environment: ``SEMAPHORE_WORKSPACES_VARIABLES`` and
            ``SEMAPHORE_WORKSPACES_SECRETS``.

    Returns:
        The ``workspaces`` entry of the spec the converge pipes into
        ``project.py`` while Workspaces is on.
    """
    task = load_yaml_str(read_text(str(SYNC)))[0]
    native = NativeEnvironment(undefined=StrictUndefined)
    handed = task["vars"]["semaphore_project_workspaces"]
    workspaces = {
        key: native.from_string(handed[key]).render(**environment)
        for key in ("variables", "secrets")
    }
    text = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    text.filters["bool"] = bool
    text.filters["combine"] = lambda left, right: {**left, **right}
    text.filters["to_json"] = json.dumps
    stdin = text.from_string(task["ansible.builtin.command"]["stdin"]).render(
        semaphore_project_spec={},
        semaphore_project_deploy={},
        semaphore_project_pool={},
        semaphore_project_workspaces=workspaces,
        SEMAPHORE_DEPLOY_ENABLED=False,
        SEMAPHORE_WORKSPACES_ENABLED=True,
        SEMAPHORE_POOL_ENABLED=False,
    )
    return json.loads(stdin)["workspaces"]


class TestWorkspacesEnvironment(unittest.TestCase):
    def test_the_converge_hands_the_environment_to_the_workspaces_project(self):
        handed = {
            "variables": {"KC_URL": "https://auth.example"},
            "secrets": {"KC_CLIENT_SECRET": "client-secret"},
        }
        workspaces = converged_workspaces(
            SEMAPHORE_WORKSPACES_VARIABLES=handed["variables"],
            SEMAPHORE_WORKSPACES_SECRETS=handed["secrets"],
        )
        self.assertEqual(
            {key: workspaces[key] for key in ("variables", "secrets")}, handed
        )


if __name__ == "__main__":
    unittest.main()
