# covers: roles/svc-ai-litellm/tasks/utils/validate/** roles/svc-ai-litellm/tasks/utils/prove_keys.yml
"""What the deploy says and does when a provider limits the requests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles/svc-ai-litellm/tasks/utils"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
MODEL = "openrouter/free"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRateLimit(unittest.TestCase):
    def play(self, tasks: list[dict], variables: dict[str, Any]) -> dict[str, Any]:
        """
        Args:
            tasks: the tasks to run.
            variables: what they read.

        Returns:
            The finished play, see play_with_fake_container.
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "roles").symlink_to(PROJECT_ROOT / "roles")
            return play_with_fake_container(Path(tmp), CONTAINER, tasks, variables)

    def report(self, step: str, check: dict[str, Any], *, ok: bool) -> dict[str, Any]:
        """
        Args:
            step: providers or consumers.
            check: the one check the validator reported.
            ok: its verdict over the whole run.

        Returns:
            The play of the tasks that judge the report.
        """
        judging = [
            task
            for task in load_yaml_any(TASKS / f"validate/{step}.yml")
            if "ansible.builtin.assert" in task or "ansible.builtin.debug" in task
        ]
        return self.play(
            judging,
            {
                f"litellm_{step.removesuffix('s')}_validation": {
                    "rc": 0 if ok else 1,
                    "stdout": json.dumps({"ok": ok, "checks": [check]}),
                }
            },
        )

    def test_a_limited_model_is_named_and_the_deploy_goes_on(self) -> None:
        limited = {"ok": False, "warning": True, "alias": MODEL, "model": MODEL}
        limited |= {"attempts": 3, "reason": "rate_limited: check provider quota"}
        for step in ("providers", "consumers"):
            with self.subTest(step=step):
                done = self.report(step, limited, ok=True)
                self.assertEqual(0, done["rc"], done["output"])
                self.assertIn("until the limit of the provider renews", done["output"])

    def test_a_bad_key_still_ends_the_deploy(self) -> None:
        refused = {"ok": False, "alias": MODEL, "model": MODEL, "reason": "invalid_key"}
        for step in ("providers", "consumers"):
            with self.subTest(step=step):
                self.assertEqual(2, self.report(step, refused, ok=False)["rc"])

    def test_only_a_model_of_the_deployment_is_warmed(self) -> None:
        (warm,) = [
            task
            for task in load_yaml_any(TASKS / "prove_keys.yml")
            if task.get("register") == "litellm_warm_result"
        ]
        for remote, calls in (([MODEL], 0), ([], 1)):
            with self.subTest(remote=remote):
                done = self.play(
                    [warm],
                    {
                        "LITELLM_PORT": "4000",
                        "LITELLM_LOCAL_CID": "gateway",
                        "LITELLM_HOST_NODE": "localhost",
                        "LITELLM_CHAT_MODEL": MODEL,
                        "LITELLM_CHAT_MODEL_SERVED": True,
                        "LITELLM_VALIDATION_ENABLED": True,
                        "AI_REMOTE_ALIASES": remote,
                    },
                )
                self.assertEqual(0, done["rc"], done["output"])
                self.assertEqual(calls, len(done["calls"]))


if __name__ == "__main__":
    unittest.main()
