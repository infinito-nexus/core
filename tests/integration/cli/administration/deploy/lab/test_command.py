# covers: cli/administration/deploy/lab/command.py
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from cli.administration.deploy.lab.command import addresses, main, source_of
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_MAIN

NAME = "web-app-cst-lab"
DOMAIN = "lab.example.test"
RUN = subprocess.run


class TestLabCheckout(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.checkout = self.root / "checkout"
        self.role = self.checkout / "roles" / NAME
        (self.role / "meta").mkdir(parents=True)
        (self.role / ROLE_FILE_META_MAIN).touch()
        self._leave_the_surrounding_repository()
        self._git("init", "--quiet")
        self._git("config", "user.name", "Lab")
        self._git("config", "user.email", "lab@example.test")
        self._git("config", "commit.gpgsign", "false")
        self._git("add", ".")
        self._git("commit", "--quiet", "--message", "role")
        self.commit = self._git("rev-parse", "HEAD")
        self.made: list[tuple[list[str], dict[str, str]]] = []
        self.status = 2

    def _leave_the_surrounding_repository(self) -> None:
        bound = self._git("rev-parse", "--local-env-vars").split()
        free = {key: value for key, value in os.environ.items() if key not in bound}
        patcher = unittest.mock.patch.dict(os.environ, free, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _git(self, *args: str) -> str:
        return RUN(
            ["git", *args],
            cwd=self.checkout,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def _record_make(self, command: list[str], **options):
        if command[0] != "make":
            return RUN(command, **options)
        self.made.append((command, options["env"]))
        return subprocess.CompletedProcess(command, self.status)

    def _main(self, via_pool: str, **changed) -> int:
        lab = self.root / "lab.yml"
        dump_yaml(
            lab,
            {
                "custom": [str(self.role)],
                "apps": ["web-app-erpnext"],
                "disable": ["matomo", "email"],
                "variant": 1,
                **changed,
            },
        )
        with (
            unittest.mock.patch.dict(
                os.environ,
                {"INFINITO_DEPLOY_VIA_POOL": via_pool, "INFINITO_DOMAIN": DOMAIN},
            ),
            unittest.mock.patch("subprocess.run", side_effect=self._record_make),
        ):
            return main([str(lab), "--mode", "update"])

    def test_unchanged_checkout_is_pinned_to_its_commit(self) -> None:
        self.assertEqual(source_of(self.role)["version"], self.commit)

    def test_changed_checkout_is_placed_from_its_working_tree(self) -> None:
        (self.role / "README.md").touch()
        self.assertNotIn("version", source_of(self.role))

    def test_the_lab_reaches_the_deploy_and_its_status_comes_back(self) -> None:
        self.assertEqual(self._main("false"), 2)

        (pull, _), (deploy, environment) = self.made
        self.assertEqual(pull[:2], ["make", "roles-pull"])
        self.assertEqual(
            deploy,
            [
                "make",
                "compose-deploy",
                "mode=update",
                f"apps=web-app-erpnext,{NAME}",
                "disable=matomo,email",
                "variant=1",
            ],
        )
        declared = json.loads(environment["INFINITO_INVENTORY_EXTRA_VARS"])
        self.assertEqual(
            declared["applications"][NAME]["source"]["version"], self.commit
        )
        self.assertEqual(environment["INFINITO_EXTRA_MOUNTS"], str(self.checkout))

    def test_roles_of_one_variant_are_deployed_without_an_index(self) -> None:
        self._main("false", apps=[], variant=0)
        self.assertFalse([part for part in self.made[1][0] if "variant" in part])
        self._main("false", variant=0)
        self.assertIn("variant=0", self.made[3][0])

    def test_a_finished_lab_prints_where_its_sites_answer(self) -> None:
        self.status = 0
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(self._main("false"), 0)
        sites = printed.getvalue().splitlines()
        self.assertTrue(sites)
        self.assertEqual(sites, addresses(["web-app-erpnext"], DOMAIN))
        for site in sites:
            self.assertTrue(site.startswith("https://"))
            self.assertTrue(site.endswith(f".{DOMAIN}/"))

    def test_a_deploy_through_the_pool_is_refused_before_anything_runs(self) -> None:
        with self.assertRaisesRegex(SystemExit, "INFINITO_DEPLOY_VIA_POOL=false"):
            self._main("true")
        self.assertEqual(self.made, [])


if __name__ == "__main__":
    unittest.main()
