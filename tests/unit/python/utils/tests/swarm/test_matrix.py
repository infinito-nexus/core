# covers: ansible.cfg default.env inventories/development/swarm.yml meta/distros.yml
from __future__ import annotations

import itertools
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from cli.administration.deploy.development.deploy import run as deploy_run
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.tests.swarm import deploy as swarm_deploy
from utils.tests.swarm import matrix as swarm_matrix

DEPLOY_IMAGE_TAG = "cli.administration.deploy.development.deploy.run.deploy_image_tag"
TOPOLOGY = {
    "SWARM_LAB_NETWORK": "web-app-docs-swarm-lab",
    "MGR": "web-app-docs-swarm-mgr-01",
    "WRK1": "web-app-docs-swarm-wrk-01",
    "WRK2": "web-app-docs-swarm-wrk-02",
}
CI_IMAGE = {"INFINITO_IMAGE": "ghcr.io/infinito-nexus/core/arch:ci-0"}


class TestSharedTargetReset(unittest.TestCase):
    @unittest.mock.patch.dict(os.environ, TOPOLOGY)
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_the_lab_and_every_swarm_node_go_to_the_shared_reset(self, run):
        self.assertEqual(swarm_deploy.reset_target(), 0)
        self.assertEqual(
            run.call_args.args[0],
            [
                "python3",
                "-m",
                "cli.administration.deploy.development",
                "target-reset",
                "--lab",
                TOPOLOGY["SWARM_LAB_NETWORK"],
                "--node",
                TOPOLOGY["MGR"],
                "--node",
                TOPOLOGY["WRK1"],
                "--node",
                TOPOLOGY["WRK2"],
            ],
        )


class TestSwarmDeployCommands(unittest.TestCase):
    @unittest.mock.patch.dict(
        os.environ,
        {**TOPOLOGY, "INFINITO_IMAGE": "ghcr.io/infinito-nexus/core/arch:ci-0"},
    )
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_every_pass_of_a_round_starts_on_a_reset_target(self, run, _tag):
        for update_pass in (False, True):
            run.reset_mock()
            swarm_deploy.deploy_round(
                app_id="web-app-semaphore",
                inv_dir="/tmp/inv-0",
                extras_path="/tmp/extras.yml",
                round_index=0,
                total=1,
                update_pass=update_pass,
            )
            first, second = run.call_args_list
            self.assertIn("target-reset", first.args[0])
            self.assertIn("cli.administration.deploy.swarm", second.kwargs["cmd"])

    @unittest.mock.patch.dict(os.environ, TOPOLOGY)
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=3)
    def test_a_failed_reset_deploys_nothing(self, run):
        rc = swarm_deploy.deploy_round(
            app_id="web-app-semaphore",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
        )
        self.assertEqual(rc, 3)
        self.assertEqual(run.call_count, 1)

    @unittest.mock.patch.dict(
        os.environ,
        {**TOPOLOGY, "INFINITO_IMAGE": "ghcr.io/infinito-nexus/core/arch:ci-0"},
    )
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_round_deploy_keeps_the_placed_custom_roles(self, run, _tag):
        swarm_deploy.deploy_round(
            app_id="web-app-cst-demo",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
        )
        cmd = run.call_args.kwargs["cmd"]
        self.assertIn("cli.administration.deploy.swarm", cmd)
        self.assertIn("--skip-pull", cmd)

    def _update_pass(self, env: dict) -> tuple[list[str], str]:
        with (
            unittest.mock.patch.dict(
                os.environ, {**TOPOLOGY, **CI_IMAGE, **env}, clear=True
            ),
            unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0"),
            unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0) as run,
        ):
            swarm_deploy.deploy_round(
                app_id="web-app-cst-demo",
                inv_dir="/tmp/inv-0",
                extras_path="/tmp/extras.yml",
                round_index=0,
                total=1,
                update_pass=True,
            )
        return run.call_args.kwargs["cmd"], run.call_args.kwargs["label"]

    def test_the_update_pass_switches_the_flavor_with_migrate(self):
        cmd, label = self._update_pass(
            {
                "INFINITO_IP_FLAVOR": "standard",
                "INFINITO_IP_FLAVOR_FROM": "standard",
                "INFINITO_IP_FLAVOR_TO": "legacy",
            }
        )
        self.assertEqual(
            cmd[-4:],
            [
                "DEPLOY_IS_UPDATE=true",
                "--migrate",
                "-e",
                '{"NETWORK_IP_FAMILIES": ["ipv4"]}',
            ],
        )
        self.assertIn("--migrate", label)

    def test_the_update_pass_without_a_switch_does_not_migrate(self):
        cmd, label = self._update_pass({"INFINITO_IP_FLAVOR": "standard"})
        self.assertEqual(cmd[-1], "DEPLOY_IS_UPDATE=true")
        self.assertNotIn("--migrate", cmd)
        self.assertEqual(label, "update pass (round 1/1)")

    @unittest.mock.patch.dict(os.environ, {**TOPOLOGY, **CI_IMAGE})
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_the_upgrade_migrates_the_initial_pass_and_prints_its_diff(self, run, _tag):
        swarm_deploy.deploy_round(
            app_id="web-app-cst-demo",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
            upgrade=True,
        )
        self.assertEqual(run.call_args.kwargs["cmd"][-2:], ["--migrate", "--diff"])
        self.assertEqual(
            run.call_args.kwargs["label"], "deploy round 1/1 --migrate --diff"
        )

    @unittest.mock.patch.dict(os.environ, {**TOPOLOGY, **CI_IMAGE})
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_the_initial_pass_without_an_upgrade_keeps_its_arguments(self, run, _tag):
        swarm_deploy.deploy_round(
            app_id="web-app-cst-demo",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
        )
        self.assertNotIn("--migrate", run.call_args.kwargs["cmd"])
        self.assertNotIn("--diff", run.call_args.kwargs["cmd"])
        self.assertEqual(run.call_args.kwargs["label"], "deploy round 1/1")

    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_backup_host_deploy_keeps_the_placed_custom_roles(self, run):
        with tempfile.TemporaryDirectory() as inv_dir:
            swarm_deploy.deploy_backup_host(
                app_id="web-app-cst-demo",
                inv_dir=inv_dir,
                extras_path="/tmp/extras.yml",
            )
        cmd = run.call_args.kwargs["cmd"]
        self.assertIn("cli.administration.deploy.dedicated", cmd)
        self.assertIn("--skip-pull", cmd)


class TestUpgradeOverTheRelease(unittest.TestCase):
    ROUND = (0, "/tmp/inv-0/", {"web-app-matomo": 0}, (), ())

    def _main(self, env: dict, plan: list) -> dict:
        patch = unittest.mock.patch.object
        with (
            unittest.mock.patch.dict(os.environ, env, clear=True),
            unittest.mock.patch(
                "cli.administration.deploy.development.inventory.plan_dev_inventory_matrix",
                return_value=plan,
            ),
            unittest.mock.patch(
                "cli.administration.deploy.development.variant_select.apply_variant_filter",
                side_effect=lambda rounds, _args: rounds,
            ),
            patch(swarm_matrix, "deploy_inventory_overrides", return_value={}),
            patch(swarm_matrix, "over_the_release", return_value=0) as release,
            patch(swarm_matrix, "prepare_round", return_value=0) as prepare,
            patch(swarm_matrix, "_drill_is_coming", return_value=True) as drill_probe,
            patch(swarm_matrix, "_backup_phase", return_value=0) as backup,
            patch(swarm_matrix, "deploy_round", return_value=0) as deploy,
            patch(swarm_matrix, "deploy_proxmox_host", return_value=0),
            patch(swarm_matrix, "_converge_and_verify", return_value=0),
            patch(swarm_matrix, "_reset_credentials", return_value=0),
            patch(swarm_matrix, "_verify_recovered_marker", return_value=0) as marker,
        ):
            rc = swarm_matrix.main(["--id", "web-app-matomo"])
        return {
            "rc": rc,
            "release": release,
            "prepare": prepare,
            "drill_probe": drill_probe,
            "backup": backup,
            "deploy": deploy,
            "marker": marker,
        }

    def test_the_upgrade_deploys_over_the_release_without_the_drill(self):
        calls = self._main({"INFINITO_UPGRADE_FROM": "main"}, [self.ROUND])
        self.assertEqual(calls["rc"], 0)
        calls["release"].assert_called_once_with(
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/inv-0/swarm-nfs-extras.yml",
            upgrade="main",
        )
        calls["prepare"].assert_not_called()
        calls["drill_probe"].assert_not_called()
        calls["backup"].assert_not_called()
        initial, update = calls["deploy"].call_args_list
        self.assertTrue(initial.kwargs["upgrade"])
        self.assertTrue(update.kwargs["update_pass"])
        self.assertNotIn("upgrade", update.kwargs)
        calls["marker"].assert_called_once()

    def test_a_drill_without_an_upgrade_provisions_its_round(self):
        calls = self._main({"INFINITO_UPGRADE_FROM": ""}, [self.ROUND])
        calls["release"].assert_not_called()
        calls["prepare"].assert_called_once()
        calls["backup"].assert_called_once()
        self.assertFalse(calls["deploy"].call_args_list[0].kwargs["upgrade"])

    def test_the_upgrade_refuses_more_than_one_round(self):
        second = (1, "/tmp/inv-1/", {"web-app-matomo": 1}, (), ("web-app-matomo",))
        with self.assertRaisesRegex(SystemExit, "one pinned variant, not 2 rounds"):
            self._main({"INFINITO_UPGRADE_FROM": "main"}, [self.ROUND, second])

    def test_the_upgrade_refuses_the_mesh(self):
        with self.assertRaisesRegex(SystemExit, "direct transport"):
            self._main(
                {"INFINITO_UPGRADE_FROM": "main", "INFINITO_SWARM_VPN": "true"},
                [self.ROUND],
            )


def _deploy_is_update(cmd: list[str]) -> bool:
    """
    Args:
        cmd: argv of one swarm deploy pass.

    Returns:
        DEPLOY_IS_UPDATE as Ansible resolves it from every ``-e`` of the pass,
        ``@file`` extras included, the last one winning.
    """
    value: object = False
    for flag, arg in itertools.pairwise(cmd):
        if flag != "-e":
            continue
        if arg.startswith("@"):
            path = Path(arg[1:])
            extras = load_yaml_any(str(PROJECT_ROOT / path)) or {}
            value = extras.get("DEPLOY_IS_UPDATE", value)
        elif arg.startswith("DEPLOY_IS_UPDATE="):
            value = arg.split("=", 1)[1]
    return str(value).lower() == "true"


class TestSwarmPassFlag(unittest.TestCase):
    def _is_update(self, extras: dict, *, update_pass: bool) -> bool:
        with tempfile.TemporaryDirectory() as inv_dir:
            extras_path = Path(inv_dir) / "extras.yml"
            dump_yaml(extras_path, extras)
            with (
                unittest.mock.patch.dict(
                    os.environ,
                    {
                        **TOPOLOGY,
                        "INFINITO_IMAGE": "ghcr.io/infinito-nexus/core/arch:ci-0",
                    },
                ),
                unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0"),
                unittest.mock.patch.object(
                    swarm_deploy, "run_step", return_value=0
                ) as run,
            ):
                swarm_deploy.deploy_round(
                    app_id="web-app-semaphore",
                    inv_dir=inv_dir,
                    extras_path=str(extras_path),
                    round_index=0,
                    total=1,
                    update_pass=update_pass,
                )
            return _deploy_is_update(run.call_args.kwargs["cmd"])

    def test_only_the_second_pass_of_a_round_is_the_update_pass(self) -> None:
        self.assertFalse(self._is_update({}, update_pass=False))
        self.assertTrue(self._is_update({}, update_pass=True))

    def test_negative_control_extras_that_set_the_flag_turn_the_first_pass_into_an_update(
        self,
    ) -> None:
        self.assertTrue(self._is_update({"DEPLOY_IS_UPDATE": True}, update_pass=False))


class TestSwarmDeployImage(unittest.TestCase):
    def deploy_env(self, run):
        swarm_deploy.deploy_round(
            app_id="web-app-semaphore",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
        )
        return run.call_args.kwargs["env"]

    @unittest.mock.patch.dict(
        os.environ,
        {
            **TOPOLOGY,
            "INFINITO_IMAGE": "ghcr.io/infinito-nexus/core/arch:ci-0",
            "INFINITO_IMAGE_TAG": "latest",
        },
    )
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="ci-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_the_round_deploys_with_the_tag_of_this_checkout(self, run, _tag):
        env = self.deploy_env(run)
        self.assertEqual(env["INFINITO_IMAGE_TAG"], "ci-0")
        self.assertEqual(env["INFINITO_IMAGE"], "ghcr.io/infinito-nexus/core/arch:ci-0")

    @unittest.mock.patch.dict(os.environ, {**TOPOLOGY, "INFINITO_IMAGE": ""})
    @unittest.mock.patch.object(
        deploy_run.subprocess,
        "run",
        return_value=subprocess.CompletedProcess([], 0, stdout="core/arch\n"),
    )
    @unittest.mock.patch(DEPLOY_IMAGE_TAG, return_value="dev-0")
    @unittest.mock.patch.object(swarm_deploy, "run_step", return_value=0)
    def test_an_unresolved_image_becomes_the_local_image_name(self, run, _tag, resolve):
        env = self.deploy_env(run)
        self.assertEqual(env["INFINITO_IMAGE"], "core/arch")
        self.assertEqual(env["INFINITO_IMAGE_TAG"], "dev-0")
        self.assertEqual(
            resolve.call_args.args[0][-1], str(deploy_run._LOCAL_IMAGE_SCRIPT)
        )


if __name__ == "__main__":
    unittest.main()
