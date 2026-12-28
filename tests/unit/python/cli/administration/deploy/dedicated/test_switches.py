# covers: group_vars/all/00_general.yml group_vars/all/05_paths.yml roles/**
from __future__ import annotations

import subprocess
import unittest
import unittest.mock

from cli.administration.deploy.dedicated import runner
from cli.administration.deploy.dedicated.switches import switched_off
from cli.meta.roles.services.called import required_role_ids
from utils.cache import ROLES_DIR
from utils.tests.swarm.deploy import untested


def _as_extra_vars(names: tuple[str, ...]) -> list[str]:
    return [part for name in names for part in ("-e", name)]


class TestSwitchedOff(unittest.TestCase):
    def test_only_a_name_whose_last_value_is_false_is_off(self) -> None:
        for args, off in (
            ([], set()),
            (["-e", "A=false"], {"A"}),
            (["--extra-vars", "A=False"], {"A"}),
            (["-e", "A=true"], set()),
            (["-e", "A=false", "-e", "A=true"], set()),
            (["-e", "A=true", "-vvv", "-e", "A=false"], {"A"}),
            (["-l", "A=false"], set()),
            (["-e", "@extras.yml", "-e", '{"A": false}'], set()),
        ):
            with self.subTest(args=args):
                self.assertEqual(switched_off(args), off)


class TestFirstDeployOfASplitRow(unittest.TestCase):
    def _required(self, ansible_args: list[str]) -> set[str]:
        return required_role_ids(
            roles_dir=ROLES_DIR,
            deployed_role_ids=["web-app-bluesky", "svc-swarm-node"],
            runtime="github",
            switched_off=switched_off(ansible_args),
        )

    def test_the_deploy_without_tests_does_not_demand_the_cli_tests(self) -> None:
        every = self._required([])
        self.assertIn("test-e2e-cli", every)
        self.assertEqual(
            self._required(_as_extra_vars(untested(["web-app-bluesky"]))),
            every - {"test-e2e-cli"},
        )

    def test_another_switch_waives_nothing(self) -> None:
        self.assertEqual(
            self._required(["-e", "DEPLOY_RUNS_BROWSER_TESTS=false"]),
            self._required([]),
        )


class TestRunnerHandsTheSwitchesToTheCheck(unittest.TestCase):
    def _switched_off(self, ansible_args: list[str] | None) -> set[str]:
        check = unittest.mock.Mock(return_value=(True, []))
        with (
            unittest.mock.patch.multiple(
                runner,
                deploy_ansible_playbook=unittest.mock.Mock(return_value="/ansible"),
                assert_services_disabled_inventory_consistency_from_env=(
                    unittest.mock.Mock()
                ),
                open_private_log=unittest.mock.Mock(return_value=0),
                verify_required_system_services=check,
            ),
            unittest.mock.patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, "", ""),
            ),
        ):
            runner.run_ansible_playbook(
                repo_root="/repo",
                playbook_path="/repo/playbook.yml",
                inventory_validator_path="/repo/validate/__main__.py",
                inventory="/etc/inventories/github-ci/devices.yml",
                modes={"VALIDATE": False},
                allowed_applications=["web-app-bluesky"],
                skip_build=True,
                ansible_args=ansible_args,
            )
        return check.call_args.kwargs["switched_off"]

    def test_the_check_learns_what_this_deploy_switched_off(self) -> None:
        self.assertEqual(
            self._switched_off(_as_extra_vars(untested(["web-app-bluesky"]))),
            {
                "DEPLOY_RUNS_CLI_TESTS",
                "DEPLOY_RUNS_DETACHED_SERVICES",
                "DEPLOY_RUNS_BROWSER_TESTS",
            },
        )
        self.assertEqual(self._switched_off(None), set())


if __name__ == "__main__":
    unittest.main()
