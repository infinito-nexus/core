from __future__ import annotations

import unittest

from tests.utils.make_target import run_target

UNKNOWN = "000000000000-abcdef"
ROLE = "role=web-app-dashboard"
ROLE_SYNC = "compose-role-sync"
ROLE_SYNC_SCRIPT = "scripts/tests/deploy/local/sync/role.sh"
PLAYWRIGHT = "compose-playwright"
EXEC = "scripts/tests/deploy/local/exec/container.sh"
RESYNC = f"python -m cli.administration.deploy.pool.attach --sync {UNKNOWN}"


class TestMakeWiring(unittest.TestCase):
    def test_role_sync_and_playwright_resync_the_held_copy_first(self) -> None:
        for target, script in ((ROLE_SYNC, ROLE_SYNC_SCRIPT), (PLAYWRIGHT, EXEC)):
            with self.subTest(target=target):
                done, calls = run_target(
                    target, (ROLE, f"job={UNKNOWN}"), (script,), {}
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(calls, [RESYNC, script])
                self.assertEqual(
                    run_target(target, (ROLE,), (script,), {})[1], [script]
                )

    def test_job_on_the_make_line_reaches_the_env_layer_as_the_pool_job(
        self,
    ) -> None:
        for arguments, job in (((ROLE, f"job={UNKNOWN}"), UNKNOWN), ((ROLE,), "")):
            with self.subTest(job=job):
                _done, calls = run_target(
                    ROLE_SYNC,
                    arguments,
                    (ROLE_SYNC_SCRIPT,),
                    {"STUB_ENV": "INFINITO_POOL_JOB"},
                )
                self.assertEqual(
                    calls[-1], f"{ROLE_SYNC_SCRIPT} INFINITO_POOL_JOB={job}"
                )

    def test_dotenv_refuses_a_job_whose_attached_stack_it_would_persist(
        self,
    ) -> None:
        for arguments, env in (
            ((f"job={UNKNOWN}",), {}),
            ((), {"INFINITO_POOL_JOB": UNKNOWN}),
        ):
            with self.subTest(arguments=arguments, env=env):
                done, calls = run_target("dotenv", arguments, (), env)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("takes no job= or INFINITO_POOL_JOB", done.stderr)
                self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
