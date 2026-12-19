from __future__ import annotations

import tempfile
import unittest
import unittest.mock

from utils.tests.swarm import matrix


class TestSwarmDeployCommands(unittest.TestCase):
    @unittest.mock.patch.object(matrix, "_run", return_value=0)
    def test_round_deploy_keeps_the_placed_custom_roles(self, run):
        matrix._deploy(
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
            unittest.mock.patch.dict(matrix.os.environ, env, clear=True),
            unittest.mock.patch.object(matrix, "_run", return_value=0) as run,
        ):
            matrix._deploy(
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
                "ASYNC_ENABLED=true",
                "--migrate",
                "-e",
                '{"NETWORK_IP_FAMILIES": ["ipv4"]}',
            ],
        )
        self.assertIn("--migrate", label)

    def test_the_update_pass_without_a_switch_does_not_migrate(self):
        cmd, label = self._update_pass({"INFINITO_IP_FLAVOR": "standard"})
        self.assertEqual(cmd[-1], "ASYNC_ENABLED=true")
        self.assertNotIn("--migrate", cmd)
        self.assertEqual(label, "update pass (round 1/1)")

    @unittest.mock.patch.object(matrix, "_run", return_value=0)
    def test_the_upgrade_migrates_the_sync_pass_and_prints_its_diff(self, run):
        matrix._deploy(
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

    @unittest.mock.patch.object(matrix, "_run", return_value=0)
    def test_the_sync_pass_without_an_upgrade_keeps_its_arguments(self, run):
        matrix._deploy(
            app_id="web-app-cst-demo",
            inv_dir="/tmp/inv-0",
            extras_path="/tmp/extras.yml",
            round_index=0,
            total=1,
        )
        self.assertNotIn("--migrate", run.call_args.kwargs["cmd"])
        self.assertNotIn("--diff", run.call_args.kwargs["cmd"])
        self.assertEqual(run.call_args.kwargs["label"], "deploy round 1/1")

    @unittest.mock.patch.object(matrix, "_run", return_value=0)
    def test_backup_host_deploy_keeps_the_placed_custom_roles(self, run):
        with tempfile.TemporaryDirectory() as inv_dir:
            matrix._deploy_backup_host(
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
            unittest.mock.patch.dict(matrix.os.environ, env, clear=True),
            unittest.mock.patch(
                "cli.administration.deploy.development.inventory.plan_dev_inventory_matrix",
                return_value=plan,
            ),
            unittest.mock.patch(
                "cli.administration.deploy.development.variant_select.apply_variant_filter",
                side_effect=lambda rounds, _args: rounds,
            ),
            patch(matrix, "deploy_inventory_overrides", return_value={}),
            patch(matrix, "_over_the_release", return_value=0) as release,
            patch(matrix, "_prepare_round", return_value=0) as prepare,
            patch(matrix, "_drill_is_coming", return_value=True) as drill_probe,
            patch(matrix, "_backup_phase", return_value=0) as backup,
            patch(matrix, "_deploy", return_value=0) as deploy,
            patch(matrix, "_converge_and_verify", return_value=0),
            patch(matrix, "_reset_credentials", return_value=0),
            patch(matrix, "_verify_recovered_marker", return_value=0) as marker,
        ):
            rc = matrix.main(["--id", "web-app-matomo"])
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
        sync, update = calls["deploy"].call_args_list
        self.assertTrue(sync.kwargs["upgrade"])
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

    def test_the_release_must_have_left_its_inventory(self):
        with (
            tempfile.TemporaryDirectory() as inv_dir,
            self.assertRaisesRegex(SystemExit, "devices.yml"),
        ):
            matrix._over_the_release(
                inv_dir=inv_dir, extras_path=f"{inv_dir}/x.yml", upgrade="main"
            )

    @unittest.mock.patch.object(matrix, "_write_extras", return_value=0)
    def test_the_release_inventory_gets_this_commits_extras(self, write):
        with tempfile.TemporaryDirectory() as inv_dir:
            matrix.Path(inv_dir, "devices.yml").write_text("all: {}\n")
            rc = matrix._over_the_release(
                inv_dir=inv_dir, extras_path=f"{inv_dir}/x.yml", upgrade="main"
            )
        self.assertEqual(rc, 0)
        write.assert_called_once_with(extras_path=f"{inv_dir}/x.yml")


if __name__ == "__main__":
    unittest.main()
