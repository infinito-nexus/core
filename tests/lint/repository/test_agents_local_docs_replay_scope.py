from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from tests.utils import PROJECT_ROOT
from tests.utils.ci.matrix import INIT_VARS_HOOK as HOOK
from tests.utils.ci.matrix import include_rows, init_vars
from utils.cache.yaml import load_yaml_any

AGENTS = PROJECT_ROOT / ".github" / "workflows" / "call-test-agents-local.yml"
FILTER = (
    PROJECT_ROOT / "roles" / "test-e2e-cli" / "filter_plugins" / "discover_cli_roles.py"
)
AGENTS_JOB = "agents-local"
SKIP = "TEST_E2E_CLI_SKIP_ROLES"
DOCS = "web-app-docs"


def _discover_cli_roles():
    spec = importlib.util.spec_from_file_location("discover_cli_roles", FILTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.discover_cli_roles


def check(agents: Path = AGENTS) -> list[str]:
    """Args:
        agents: the agents-local workflow file.

    Returns:
        Why the agents bundle would still replay a guide.
    """
    job = load_yaml_any(str(agents))["jobs"][AGENTS_JOB]
    findings = []
    for row in include_rows(job):
        skip = init_vars(job, row).get(SKIP)
        if DOCS in _discover_cli_roles()(
            str(PROJECT_ROOT), only_roles=[DOCS], skip_roles=skip
        ):
            findings.append(
                f"{agents.name}: {HOOK} leaves {DOCS} in the CLI run, {SKIP}={skip!r}"
            )
    return findings


class TestAgentsLocalDocsReplayScope(unittest.TestCase):
    def test_real_tree_passes(self):
        self.assertEqual(check(), [])

    def test_red_fixture_no_cli_skip_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / AGENTS.name
            agents.write_text(
                json.dumps(
                    {
                        "jobs": {
                            AGENTS_JOB: {
                                "env": {HOOK: '"test_e2e_playwright_skip_roles": []'}
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.assertNotEqual(check(agents), [])


if __name__ == "__main__":
    unittest.main()
