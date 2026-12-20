from __future__ import annotations

import json
import unittest

from tests.utils.cloudflare_apply import MODULE, role_tasks


def unjudged(apply, attempt):
    """Args:
        apply: the tasks of ``tasks/apply.yml``.
        attempt: the tasks of ``tasks/attempt.yml``.

    Returns:
        Every register of an apply task whose jobs the attempt never judges.
    """
    judged = json.dumps(attempt)
    registers = sorted(task["register"] for task in apply if MODULE in task)
    return [r for r in registers if f"{r}.results" not in judged]


class TestApplyTypes(unittest.TestCase):
    def test_every_apply_job_is_judged(self):
        self.assertEqual(
            unjudged(role_tasks("apply.yml"), role_tasks("attempt.yml")), []
        )

    def test_negative_control_an_unjudged_ds_job_is_found(self):
        attempt = json.loads(
            json.dumps(role_tasks("attempt.yml")).replace(" + _cf_ds.results", "")
        )
        self.assertEqual(unjudged(role_tasks("apply.yml"), attempt), ["_cf_ds"])


if __name__ == "__main__":
    unittest.main()
