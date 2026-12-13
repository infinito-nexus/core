from __future__ import annotations

import unittest

from . import _render as render


class TestLocalFlavorSuite(unittest.TestCase):
    def test_the_rendered_env_selects_the_local_branch(self) -> None:
        env = render.env_values(render.render(render.TEST_ENV, "local"))
        self.assertEqual(env["RUNNER_FLAVOR"], "local")
        self.assertEqual(env["RUNNER_WORKTREE_ROOTS"], ":".join(render.ROOTS))
        self.assertNotIn("RUNNER_GIT_REF", env)


if __name__ == "__main__":
    unittest.main()
