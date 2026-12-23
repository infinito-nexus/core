# covers: ansible.cfg meta/categories.yml meta/distros.yml meta/lifecycle.yml
from __future__ import annotations

import os
import unittest
import unittest.mock as mock

from cli.meta.ci import stages
from tests.utils.ci.staged_roles import DEPLOYED, OUTSIDE, stage_roles


class TestManualRun(unittest.TestCase):
    def _manual(self, **environment: str) -> bool:
        with mock.patch.dict(os.environ, environment, clear=True):
            return stages.manual_run()

    def test_a_dispatched_run_is_manual(self) -> None:
        self.assertTrue(self._manual(GITHUB_EVENT_NAME="workflow_dispatch"))

    def test_a_pull_request_is_not_manual(self) -> None:
        self.assertFalse(self._manual(GITHUB_EVENT_NAME="pull_request"))

    def test_a_run_outside_github_is_not_manual(self) -> None:
        self.assertFalse(self._manual())


class TestDropped(unittest.TestCase):
    def setUp(self) -> None:
        stage_roles(self, {"web-app-kept": "beta", **OUTSIDE})

    def test_a_role_in_a_deployed_stage_is_kept(self) -> None:
        self.assertEqual(stages.dropped("web-app-kept", DEPLOYED), {})

    def test_every_role_outside_the_stages_is_named_with_its_stage(self) -> None:
        self.assertEqual(
            stages.dropped("web-app-kept web-app-mirofish dsk-mcp-remote", DEPLOYED),
            OUTSIDE,
        )

    def test_pinned_axes_do_not_hide_a_role(self) -> None:
        self.assertEqual(
            stages.dropped("web-app-mirofish#0,2@swarm+tor", DEPLOYED),
            {"web-app-mirofish": "pre-alpha"},
        )

    def test_an_added_stage_keeps_the_role(self) -> None:
        self.assertEqual(
            stages.dropped("web-app-mirofish", f"{DEPLOYED},pre-alpha"), {}
        )

    def test_no_lifecycles_means_those_of_the_run(self) -> None:
        with mock.patch.dict(os.environ, {"INFINITO_LIFECYCLES": "stable"}):
            self.assertEqual(
                stages.dropped("web-app-kept", ""), {"web-app-kept": "beta"}
            )

    def test_a_name_without_a_role_folder_is_not_a_dropped_role(self) -> None:
        self.assertEqual(stages.dropped("web-app-gone __ALL__", DEPLOYED), {})


class TestWithout(unittest.TestCase):
    def test_only_the_tokens_of_the_given_roles_go(self) -> None:
        self.assertEqual(
            stages.without(
                "web-app-mirofish#1 web-app-kept#0@swarm+tor dsk-mcp-remote", OUTSIDE
            ),
            "web-app-kept#0@swarm+tor",
        )


class TestRefuse(unittest.TestCase):
    def setUp(self) -> None:
        stage_roles(self, {"web-app-kept": "beta", "web-app-old": "eol", **OUTSIDE})

    def _refusal(self, tokens: str) -> str:
        with self.assertRaises(SystemExit) as refused:
            stages.refuse(tokens, DEPLOYED)
        return str(refused.exception)

    def test_a_kept_role_passes(self) -> None:
        self.assertIsNone(stages.refuse("web-app-kept", DEPLOYED))

    def test_a_dropped_role_is_named_with_its_stage(self) -> None:
        self.assertIn(
            "not deployed: web-app-mirofish (pre-alpha);",
            self._refusal("web-app-kept web-app-mirofish"),
        )

    def test_each_stage_to_add_is_named_once(self) -> None:
        self.assertIn(
            "add eol pre-alpha to the input lifecycles",
            self._refusal("web-app-mirofish dsk-mcp-remote web-app-old"),
        )

    def test_the_value_it_gives_for_the_input_keeps_every_role(self) -> None:
        tokens = "web-app-kept web-app-mirofish web-app-old"
        _message, value = self._refusal(tokens).split("input lifecycles: ")
        self.assertEqual(stages.dropped(tokens, value), {})


if __name__ == "__main__":
    unittest.main()
