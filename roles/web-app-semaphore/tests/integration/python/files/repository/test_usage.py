from __future__ import annotations

import json
import unittest

from .._script_shims import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    HOST,
)
from .._semaphore_fake import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    WORKSPACE_ID,
)
from ._recorded_task import host_task

COUNT = {"host": HOST, "realm": "customers", "active_users": 3}
PLAY = f"""operation="${{!#}}"
directory="$(jq -r .usage_result_dir "${{operation#@}}")"
printf '%s' "${{HOST_RESULT}}" >"${{directory}}/{HOST}"
"""


class UsageScriptTests(unittest.TestCase):
    def setUp(self):
        self.task = host_task(self)
        self.task.stand_in("preflight.py", PLAY)

    def usage(self, result):
        """Args:
        result: what the host leaves as its count.

        Returns:
            The completed ``usage.sh``.
        """
        return self.task.run(
            "usage.sh",
            {
                "WORKSPACE": WORKSPACE_ID,
                "WORKSPACE_DNS_ZONE": "ws.example.org",
                "WORKSPACE_TARGETS": f"{HOST}:22",
                "WORKSPACE_INVENTORY_FILE": "devices.yml",
                "HOST_RESULT": json.dumps(result),
            },
        )

    def test_a_host_result_that_holds_no_count_fails_the_task(self):
        valid = self.usage(COUNT)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        cases = {
            "negative": {**COUNT, "active_users": -1},
            "a truth value": {**COUNT, "active_users": True},
            "a text": {**COUNT, "active_users": "3"},
            "a further key": {**COUNT, "error": "timeout"},
            "no realm": {"host": HOST, "active_users": 3},
            "a list": [COUNT],
        }
        for case, result in cases.items():
            with self.subTest(case):
                done = self.usage(result)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(f"usage.sh: {HOST} holds no count", done.stderr)


if __name__ == "__main__":
    unittest.main()
