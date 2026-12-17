# covers: roles/test-e2e-playwright/** tests/unit/*/roles/test-e2e-playwright/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-nextcloud/meta/tests.yml roles/web-app-wordpress/meta/tests.yml
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from plugins.lookup.playwright_workers import ONION_CAP, compute_workers
from plugins.lookup.role_tests import LookupModule as RoleTestsLookup
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_TESTS

from . import PROJECT_ROOT


def _load_module(name: str, *parts: str):
    path = PROJECT_ROOT.joinpath("roles", "test-e2e-playwright", *parts)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_plugin = _load_module(
    "playwright_parallel_lookup", "lookup_plugins", "playwright_parallel.py"
)
_scheduler = _load_module("playwright_parallel_scheduler", "files", "run_parallel.py")


class TestRowCap(unittest.TestCase):
    def test_an_app_without_the_list_runs_one_container(self):
        self.assertEqual(_plugin.row_cap("web-app-x", None, 0), 1)

    def test_the_entry_of_the_round_variant_is_the_cap(self):
        self.assertEqual(_plugin.row_cap("web-app-x", [3, 1, 2], 2), 2)

    def test_a_round_beyond_the_declared_variants_runs_serially(self):
        self.assertEqual(_plugin.row_cap("web-app-x", [3], 1), 1)
        self.assertEqual(_plugin.row_cap("web-app-x", [3], 3), 1)

    def test_a_non_positive_or_non_integer_entry_is_rejected(self):
        for caps in ([0], [-1], ["3"], [True], 3, {"0": 3}):
            with self.subTest(caps=caps), self.assertRaises(AnsibleError):
                _plugin.validate_caps("web-app-x", caps)


class TestPlaywrightParallelLookup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="playwright_parallel_")
        self.addCleanup(self.tmp.cleanup)
        self.playbook_dir = Path(self.tmp.name)
        for role in ("web-app-a", "web-app-b", "web-app-c"):
            (self.playbook_dir / "roles" / role / "meta").mkdir(parents=True)
        dump_yaml(
            self.playbook_dir / "roles" / "web-app-a" / ROLE_FILE_META_TESTS,
            {"playwright": {"parallel": [3, 1]}},
        )
        dump_yaml(
            self.playbook_dir / "roles" / "web-app-b" / ROLE_FILE_META_TESTS,
            {"playwright": {"parallel": [2, 4]}},
        )

    def _cap(self, primary_apps, variant, playbook_dir=None) -> int:
        variables = {
            "playbook_dir": str(playbook_dir or self.playbook_dir),
            "PRIMARY_APPS": primary_apps,
            "VARIANT_INDEX": variant,
        }
        templar = Templar(loader=DataLoader(), variables=variables)
        lookup = _plugin.LookupModule(loader=DataLoader(), templar=templar)
        role_tests = RoleTestsLookup(loader=DataLoader(), templar=templar)
        with patch.object(_plugin, "lookup_loader") as loader:
            loader.get.return_value = role_tests
            return lookup.run([], variables=variables)[0]

    def test_primary_apps_term_reads_the_cli_string_and_the_list_form(self):
        for value in ('["web-app-a","web-app-b"]', ["web-app-a", "web-app-b"]):
            with self.subTest(value=value):
                variables = {"PRIMARY_APPS": value}
                templar = Templar(loader=DataLoader(), variables=variables)
                lookup = _plugin.LookupModule(loader=DataLoader(), templar=templar)
                self.assertEqual(
                    lookup.run(["primary_apps"], variables=variables),
                    [["web-app-a", "web-app-b"]],
                )

    def test_a_round_without_primary_apps_runs_one_container(self):
        self.assertEqual(self._cap([], 0), 1)

    def test_the_primary_app_row_sets_the_cap(self):
        self.assertEqual(self._cap(["web-app-a"], 0), 3)
        self.assertEqual(self._cap(["web-app-a"], 1), 1)

    def test_a_primary_app_that_did_not_opt_in_keeps_the_round_serial(self):
        self.assertEqual(self._cap(["web-app-a", "web-app-c"], 0), 1)

    def test_several_primary_apps_take_the_smallest_cap(self):
        self.assertEqual(self._cap(["web-app-a", "web-app-b"], 0), 2)
        self.assertEqual(self._cap(["web-app-a", "web-app-b"], 1), 1)

    def test_the_cli_string_form_of_primary_apps_opts_the_row_in(self):
        self.assertEqual(self._cap('["web-app-a"]', "0"), 3)
        self.assertEqual(self._cap('["web-app-wordpress"]', "0", PROJECT_ROOT), 3)
        self.assertEqual(self._cap("[]", "0"), 1)

    def test_a_primary_apps_value_that_is_no_list_warns_and_keeps_the_round_serial(
        self,
    ):
        for value in ("web-app-a", '"web-app-a"', '{"a": 1}', "[1]"):
            with self.subTest(value=value), patch.object(_plugin, "Display") as display:
                self.assertEqual(self._cap(value, "0"), 1)
                display.return_value.warning.assert_called_once()

    def test_a_multi_app_round_beyond_a_primary_variants_runs_serially(self):
        for variant in ("1", "2", "3"):
            with self.subTest(variant=variant):
                self.assertEqual(
                    self._cap(
                        '["web-app-wordpress","web-app-nextcloud"]',
                        variant,
                        PROJECT_ROOT,
                    ),
                    1,
                )
        self.assertEqual(self._cap('["web-app-a","web-app-b"]', "5"), 1)

    def test_a_malformed_cap_list_warns_and_keeps_the_round_serial(self):
        dump_yaml(
            self.playbook_dir / "roles" / "web-app-c" / ROLE_FILE_META_TESTS,
            {"playwright": {"parallel": "3"}},
        )
        with patch.object(_plugin, "Display") as display:
            self.assertEqual(self._cap(["web-app-c"], 0), 1)
            display.return_value.warning.assert_called_once()

    def test_the_sizing_terms_follow_playwright_workers(self):
        lookup = _plugin.LookupModule(
            loader=DataLoader(), templar=Templar(loader=DataLoader())
        )
        self.assertEqual(lookup.run(["memory_mb"], workers="1"), [1536])
        self.assertEqual(lookup.run(["memory_mb"], workers=2), [3072])
        self.assertEqual(lookup.run(["ram_fraction"]), [0.5])
        self.assertEqual(lookup.run(["onion_cap"]), [3])


class TestRunWorkers(unittest.TestCase):
    def setUp(self):
        self.lookup = _plugin.LookupModule(
            loader=DataLoader(), templar=Templar(loader=DataLoader())
        )
        self.onion = compute_workers(4, 16.0, True, onion=True)

    def _reserved(self, env: str) -> int:
        return self.lookup.run(["workers"], workers=str(self.onion), env=env)[0]

    def test_a_role_capped_at_one_worker_leaves_tor_room_for_another_onion_run(self):
        self.assertGreater(2 * self.onion, ONION_CAP)
        reserved = self._reserved("BASE_URL=x\nPLAYWRIGHT_MAX_WORKERS=1\n")
        with tempfile.TemporaryDirectory() as tmp:
            tor = _scheduler.TorReaders(Path(tmp) / "tor.lock", ONION_CAP)
            self.addCleanup(tor.release, "capped")
            self.addCleanup(tor.release, "uncapped")
            self.assertTrue(tor.acquire("capped", reserved))
            self.assertTrue(tor.acquire("uncapped", self.onion))

    def test_a_template_without_a_positive_lower_cap_reserves_every_worker(self):
        for env in (
            "BASE_URL=x\n",
            "PLAYWRIGHT_MAX_WORKERS=0\n",
            "PLAYWRIGHT_MAX_WORKERS=1\nPLAYWRIGHT_MAX_WORKERS={{ cap }}\n",
            "PLAYWRIGHT_MAX_WORKERS=1\nPLAYWRIGHT_MAX_WORKERS=0\n",
            f"PLAYWRIGHT_MAX_WORKERS={self.onion + 1}\n",
            "# PLAYWRIGHT_MAX_WORKERS=1\n",
        ):
            with self.subTest(env=env):
                self.assertEqual(self._reserved(env), self.onion)


if __name__ == "__main__":
    unittest.main()
