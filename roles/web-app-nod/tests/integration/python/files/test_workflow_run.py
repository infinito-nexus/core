# covers: roles/web-app-nod/tests/e2e/cli/workflow/** roles/web-app-nod/templates/test.env.j2 roles/web-app-nod/tests/integration/python/**
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles/web-app-nod"
SCRIPT = ROLE / "tests/e2e/cli/workflow/run.sh"
STANDIN = Path(__file__).parent / "fixtures" / "container.sh"
PASSWORD = "p a$$word"
CONFIG = {
    "services.n8n.name": "n8n",
    "services.n8n.ports.internal.http": 5678,
    "services.openresty.name": "openresty",
    "secrets.credentials.owner_password": PASSWORD,
}
NOTHING = "a call nobody makes"
FLOW = "node /tmp/"
CHECK = "node - check"
REMOVE = "node - remove"
FILES_GONE = "exec -i nod rm -rf /tmp/"


def lookup(plugin: str, *terms: str):
    """Answer the lookups of the template.

    Args:
        plugin: name of the lookup.
        terms: its arguments, the last one naming the value.
    """
    if plugin == "users":
        return SimpleNamespace(email=f"{terms[0]}@example.test")
    return CONFIG[terms[-1]] if plugin == "config" else terms[-1]


def rendered(connected: bool, gateway: bool) -> dict[str, str]:
    """Return the variables of ``test.env`` as the shell reads them.

    Args:
        connected: whether the deploy connected n8n to Nod.
        gateway: whether Nod uses the model gateway.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
    )
    env.filters.update({"bool": to_bool, "quote": shlex.quote})
    env.globals["lookup"] = lookup
    text = env.from_string(read_text(str(ROLE / "templates/test.env.j2"))).render(
        application_id="web-app-nod",
        CLI_LOCAL_CID="nod",
        LITELLM_OPENAI_BASE_LOCAL_URL="http://litellm:4000/v1",
        NOD_ACCESS_TOKEN="token",
        NOD_BROWSER_CONTAINER="nod-browser",
        NOD_BROWSER_NETWORK_CONTAINER="nod-browser-network",
        NOD_HOST_ADDRESSES=["203.0.113.7"],
        NOD_LITELLM_ENABLED=gateway,
        NOD_N8N_CONNECTED_BY_DEPLOY=connected,
        NOD_OWNER="administrator",
        NOD_RUNTIME_CONTAINER="nod-runtime",
        NOD_WORKSPACE_CONTAINER="nod-workspace",
        NOD_WORKSPACE_NETWORK_CONTAINER="nod-workspace-network",
    )
    return dict(word.split("=", 1) for word in shlex.split(text))


class TestWorkflowRun(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "container").symlink_to(STANDIN)

    def run_script(
        self, refused: str, *, connected: bool, gateway: bool
    ) -> tuple[int, list[str]]:
        """Return the exit status and the calls of ``container``.

        Args:
            refused: part of the call that fails.
            connected: see ``rendered``.
            gateway: see ``rendered``.
        """
        calls = self.root / "calls"
        calls.touch()
        result = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                **rendered(connected, gateway),
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "CALLS_FILE": str(calls),
                "REFUSED": refused,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return result.returncode, read_text(str(calls)).splitlines()

    def test_n8n_is_asked_after_nod_and_signed_in_to_once(self) -> None:
        status, calls = self.run_script(NOTHING, connected=True, gateway=True)
        steps = [
            step for call in calls for step in (FLOW, CHECK, REMOVE) if step in call
        ]
        self.assertEqual((status, steps), (0, [FLOW, CHECK]))

    def test_every_failure_turns_the_test_red_and_leaves_nothing_behind(self) -> None:
        for refused in ("mkdir", "tee", FLOW, CHECK):
            with self.subTest(refused=refused):
                status, calls = self.run_script(refused, connected=True, gateway=True)
                self.assertNotEqual(status, 0)
                self.assertIn(REMOVE, calls[-1])
                self.assertIn(FILES_GONE, calls[-2])

    def test_a_clean_up_that_fails_turns_the_test_red(self) -> None:
        status, _ = self.run_script("rm -rf", connected=True, gateway=True)
        self.assertNotEqual(status, 0)

    def test_no_command_line_names_the_password(self) -> None:
        _, calls = self.run_script(FLOW, connected=True, gateway=True)
        self.assertNotIn(PASSWORD, "\n".join(calls))

    def test_a_round_without_n8n_or_a_model_of_nod_touches_nothing(self) -> None:
        for connected, gateway in ((False, True), (True, False), (False, False)):
            with self.subTest(connected=connected, gateway=gateway):
                answer = self.run_script("exec", connected=connected, gateway=gateway)
                self.assertEqual(answer, (0, []))

    def test_a_round_without_the_connection_hands_over_no_n8n_account(self) -> None:
        names = {name for name in rendered(False, True) if name.startswith("N8N_")}
        self.assertEqual(names, {"N8N_CONNECTED"})


if __name__ == "__main__":
    unittest.main()
