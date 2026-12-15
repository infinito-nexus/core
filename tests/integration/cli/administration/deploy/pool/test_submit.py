from __future__ import annotations

import unittest

from tests.utils.make_target import run_target

TARGET = "compose-deploy"
ARGS = ["apps=web-app-dashboard", "mode=reinstall"]
FLAG = "INFINITO_DEPLOY_VIA_POOL"
ROUTER = "scripts/tests/deploy/local/deploy/main.sh"
SUBMIT = f"python -m cli.administration.deploy.pool {TARGET}"


class TestMakeWiring(unittest.TestCase):
    def test_the_pool_branch_is_gated_on_the_flag_and_runs_the_submitter(
        self,
    ) -> None:
        done, calls = run_target(
            TARGET,
            (f"{FLAG}=true", "hold=true", "timeout=5m", ARGS[0]),
            (ROUTER,),
            {},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, [f"{SUBMIT} --hold true --timeout 5m {ARGS[0]}"])

    def test_the_job_never_carries_the_flag_or_its_own_options(self) -> None:
        done, calls = run_target(TARGET, (ARGS[0],), (ROUTER,), {FLAG: "true"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, [f"{SUBMIT} --hold false --timeout '' {ARGS[0]}"])

    def test_without_the_flag_the_local_router_still_runs(self) -> None:
        for env in ({}, {FLAG: ""}, {FLAG: "false"}):
            with self.subTest(env=env):
                done, calls = run_target(TARGET, (ARGS[0],), (ROUTER,), env)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(calls, [ROUTER])

    def test_any_other_flag_value_aborts_naming_the_key(self) -> None:
        done, calls = run_target(TARGET, (ARGS[0],), (ROUTER,), {FLAG: "yes"})
        self.assertEqual(done.returncode, 2)
        self.assertIn(f"{FLAG}=yes", done.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
