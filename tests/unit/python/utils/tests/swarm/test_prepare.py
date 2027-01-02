# covers: utils/tests/swarm/prepare.py
from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.tests.swarm import prepare


class TestOverTheRelease(unittest.TestCase):
    def test_the_release_must_have_left_its_inventory(self):
        with (
            tempfile.TemporaryDirectory() as inv_dir,
            self.assertRaisesRegex(SystemExit, "devices.yml"),
        ):
            prepare.over_the_release(
                inv_dir=inv_dir, extras_path=f"{inv_dir}/x.yml", upgrade="main"
            )

    @unittest.mock.patch.object(prepare, "_write_extras", return_value=0)
    def test_the_release_inventory_gets_this_commits_extras(self, write):
        with tempfile.TemporaryDirectory() as inv_dir:
            Path(inv_dir, "devices.yml").write_text("all: {}\n")
            rc = prepare.over_the_release(
                inv_dir=inv_dir, extras_path=f"{inv_dir}/x.yml", upgrade="main"
            )
        self.assertEqual(rc, 0)
        write.assert_called_once_with(extras_path=f"{inv_dir}/x.yml")

    @unittest.mock.patch.object(prepare, "run_step", return_value=0)
    def test_the_extras_writer_runs_as_a_watched_step(self, run):
        self.assertEqual(prepare._write_extras(extras_path="/tmp/x.yml"), 0)
        self.assertEqual(
            run.call_args.args[0], ["python3", "-m", "utils.tests.swarm.write.extras"]
        )
        self.assertEqual(run.call_args.kwargs["env"]["OUT_PATH"], "/tmp/x.yml")


class TestSwarmProvisionPayload(unittest.TestCase):
    @unittest.mock.patch.object(prepare, "run_step", return_value=0)
    def test_the_vars_payload_keeps_its_declared_key_order(self, run):
        canonical = {"web": "multi.example", "provider": "provider.multi.example"}
        prepare._provision(
            app_id="web-app-multi",
            inv_dir="/inv",
            round_variants={"web-app-multi": 1},
            vars_payload={
                "applications": {"web-app-multi": {"domains": {"canonical": canonical}}}
            },
        )
        payload = json.loads(run.call_args.kwargs["env"]["INFINITO_VARS_PAYLOAD"])
        self.assertEqual(
            list(payload["applications"]["web-app-multi"]["domains"]["canonical"]),
            ["web", "provider"],
        )


if __name__ == "__main__":
    unittest.main()
