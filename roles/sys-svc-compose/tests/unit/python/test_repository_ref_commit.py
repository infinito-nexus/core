from __future__ import annotations

import unittest

from .test_repository_build_bases import (
    ASSERT,
    CLONE,
    SLURP,
    TASKS,
    _environment,
    _evaluate,
    _index,
)

HEAD = "compose_repository_head"
DECLARED = "COMPOSE_REPOSITORY_REF_COMMIT"
BOUND = "b" * 40
MOVED = "c" * 40
BINDING = next(
    index
    for index, task in enumerate(TASKS)
    if any(step.get("register") == HEAD for step in task.get("block", []))
)
STEPS = TASKS[BINDING]["block"]
READ = next(index for index, step in enumerate(STEPS) if step.get("register") == HEAD)
CHECK = next(
    index
    for index, step in enumerate(STEPS)
    if ASSERT in step and HEAD in str(step[ASSERT]["that"])
)


def _passes(checked_out: str, declared: str) -> bool:
    return bool(
        _evaluate(
            STEPS[CHECK][ASSERT]["that"],
            **{HEAD: {"stdout": f"{checked_out}\n"}, DECLARED: declared},
        )
    )


class TestRepositoryRefCommit(unittest.TestCase):
    def test_the_commit_is_checked_after_the_pull_before_the_build_reads_it(self):
        self.assertLess(_index("git"), BINDING)
        self.assertLess(READ, CHECK)
        self.assertLess(BINDING, _index(SLURP))
        read = STEPS[READ]["ansible.builtin.command"]
        self.assertEqual(_evaluate(read["chdir"], compose_repository_path=CLONE), CLONE)

    def test_only_a_declared_binding_is_checked(self):
        when = TASKS[BINDING]["when"]
        self.assertFalse(_evaluate(when, **{DECLARED: ""}))
        self.assertTrue(_evaluate(when, **{DECLARED: BOUND}))

    def test_the_check_passes_only_on_the_declared_commit(self):
        self.assertTrue(_passes(BOUND, BOUND))
        self.assertFalse(_passes(MOVED, BOUND))

    def test_the_failure_names_role_ref_and_both_commits(self):
        message = _environment().from_string(STEPS[CHECK][ASSERT]["fail_msg"])
        rendered = message.render(
            application_id="web-app-worldmonitor",
            compose_repository_ref="v2.11.11",
            COMPOSE_REPOSITORY_REF_KIND="tag",
            **{HEAD: {"stdout": f"{MOVED}\n"}, DECLARED: BOUND},
        )
        for part in ("web-app-worldmonitor", "v2.11.11", BOUND, MOVED, "ref_commit"):
            with self.subTest(part=part):
                self.assertIn(part, rendered)


if __name__ == "__main__":
    unittest.main()
