# covers: ansible.cfg
import unittest
from unittest.mock import patch

from ansible.errors import AnsibleError

from plugins.lookup import deployment
from plugins.lookup.deployment import LookupModule


class TestDeploymentLookup(unittest.TestCase):
    def setUp(self):
        deployment._reset_cache_for_tests()

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_returns_dict_with_all_keys(self, mock_list):
        mock_list.return_value = ["web-app-friendica", "web-app-baserow"]
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": ["web-app-friendica"],
                "group_names": ["web-app-friendica", "web-app-baserow"],
            },
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(
            set(result[0].keys()),
            {
                "whitelist",
                "primary",
                "running",
                "groups",
                "inventory",
                "deployed",
                "runtime",
                "ephemeral",
                "all",
            },
        )

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_running_falls_back_to_groups_when_whitelist_empty(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": [],
                "group_names": ["a", "b"],
            },
        )
        self.assertEqual(result[0]["running"], ["a", "b"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_running_uses_whitelist_when_non_empty(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": ["a"],
                "group_names": ["a", "b"],
            },
        )
        self.assertEqual(result[0]["running"], ["a"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_whitelist_reflects_raw_input(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": ["web-app-foo"],
                "group_names": ["web-app-bar"],
            },
        )
        self.assertEqual(result[0]["whitelist"], ["web-app-foo"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_groups_reflects_raw_input(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": [],
                "group_names": ["a", "b", "c"],
            },
        )
        self.assertEqual(result[0]["groups"], ["a", "b", "c"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_all_reflects_invokable_apps(self, mock_list):
        mock_list.return_value = ["x", "y", "z"]
        result = LookupModule().run([], variables={"group_names": []})
        self.assertEqual(result[0]["all"], ["x", "y", "z"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_missing_vars_treated_as_empty(self, mock_list):
        mock_list.return_value = ["a"]
        result = LookupModule().run([], variables={})
        self.assertEqual(result[0]["whitelist"], [])
        self.assertEqual(result[0]["groups"], [])
        self.assertEqual(result[0]["running"], [])
        self.assertEqual(result[0]["all"], ["a"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_inventory_is_play_wide_not_host_scoped(self, mock_list):
        mock_list.return_value = []
        worker = {
            "group_names": ["web-app-mattermost"],
            "groups": {
                "svc-ai-litellm": ["mgr-01"],
                "svc-ai-ollama": ["mgr-01"],
                "web-app-mattermost": ["mgr-01", "wrk-01"],
            },
        }
        result = LookupModule().run([], variables=worker)
        self.assertEqual(result[0]["groups"], ["web-app-mattermost"])
        self.assertEqual(
            result[0]["inventory"],
            ["svc-ai-litellm", "svc-ai-ollama", "web-app-mattermost"],
        )

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_inventory_skips_groups_without_hosts(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "group_names": [],
                "groups": {"has-hosts": ["h1"], "empty": [], "also-empty": None},
            },
        )
        self.assertEqual(result[0]["inventory"], ["has-hosts"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_inventory_drops_the_implicit_groups(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "group_names": ["web-app-mattermost"],
                "groups": {
                    "all": ["mgr-01", "wrk-01"],
                    "ungrouped": ["mgr-01"],
                    "web-app-mattermost": ["mgr-01", "wrk-01"],
                },
            },
        )
        self.assertEqual(result[0]["inventory"], ["web-app-mattermost"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_inventory_empty_without_the_magic_var(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run([], variables={"group_names": ["a"]})
        self.assertEqual(result[0]["inventory"], [])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_cache_key_separates_hosts_with_equal_group_names(self, mock_list):
        mock_list.return_value = []
        first = LookupModule().run(
            [],
            variables={"group_names": ["a"], "groups": {"a": ["h1"]}},
        )
        second = LookupModule().run(
            [],
            variables={"group_names": ["a"], "groups": {"a": ["h1"], "b": ["h2"]}},
        )
        self.assertEqual(first[0]["inventory"], ["a"])
        self.assertEqual(second[0]["inventory"], ["a", "b"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_caches_same_input(self, mock_list):
        mock_list.return_value = ["a"]
        LookupModule().run(
            [], variables={"APPLICATIONS_WHITELIST": [], "group_names": ["a"]}
        )
        LookupModule().run(
            [], variables={"APPLICATIONS_WHITELIST": [], "group_names": ["a"]}
        )
        self.assertEqual(mock_list.call_count, 1)

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_whitelist_csv_string_tokenized(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": "web-app-foo,web-app-bar",
                "group_names": [],
            },
        )
        self.assertEqual(result[0]["whitelist"], ["web-app-foo", "web-app-bar"])
        self.assertEqual(result[0]["running"], ["web-app-foo", "web-app-bar"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_groups_csv_string_tokenized(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": [],
                "group_names": "a,b,c",
            },
        )
        self.assertEqual(result[0]["groups"], ["a", "b", "c"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_whitelist_csv_string_whitespace_trimmed(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "APPLICATIONS_WHITELIST": " app1 , app2 ,, ",
                "group_names": [],
            },
        )
        self.assertEqual(result[0]["whitelist"], ["app1", "app2"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_primary_reads_the_json_text_of_the_matrix_deploy(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "PRIMARY_APPS": '["web-app-gitea","web-app-lam"]',
                "APPLICATIONS_WHITELIST": "web-app-semaphore,web-app-gitea,web-app-lam",
                "group_names": ["web-app-semaphore", "web-app-gitea", "web-app-lam"],
            },
        )
        self.assertEqual(result[0]["primary"], ["web-app-gitea", "web-app-lam"])
        self.assertEqual(
            result[0]["running"], ["web-app-semaphore", "web-app-gitea", "web-app-lam"]
        )

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_primary_takes_the_whitelist_without_primary_apps(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "PRIMARY_APPS": [],
                "APPLICATIONS_WHITELIST": "web-app-gitea",
                "group_names": ["web-app-semaphore", "web-app-gitea"],
            },
        )
        self.assertEqual(result[0]["primary"], ["web-app-gitea"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_primary_takes_every_group_without_any_selection(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={
                "PRIMARY_APPS": [],
                "APPLICATIONS_WHITELIST": [],
                "group_names": ["web-app-semaphore", "web-app-gitea"],
            },
        )
        self.assertEqual(result[0]["primary"], ["web-app-semaphore", "web-app-gitea"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_primary_apps_that_are_no_json_list_fail_naming_the_value(self, mock_list):
        mock_list.return_value = []
        for raw in (
            '["web-app-gitea",',
            "web-app-gitea,web-app-lam",
            '"web-app-gitea"',
        ):
            deployment._reset_cache_for_tests()
            with self.subTest(raw=raw), self.assertRaises(AnsibleError) as raised:
                LookupModule().run(
                    [],
                    variables={"PRIMARY_APPS": raw, "group_names": ["web-app-gitea"]},
                )
            self.assertIn(repr(raw), str(raised.exception))

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_the_whitelist_is_not_json_decoded(self, mock_list):
        mock_list.return_value = []
        result = LookupModule().run(
            [],
            variables={"APPLICATIONS_WHITELIST": '["a","b"]', "group_names": []},
        )
        self.assertEqual(result[0]["whitelist"], ['["a"', '"b"]'])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_cache_key_separates_primary_apps(self, mock_list):
        mock_list.return_value = []
        base = {"APPLICATIONS_WHITELIST": "a,b", "group_names": ["a", "b"]}
        first = LookupModule().run([], variables={**base, "PRIMARY_APPS": '["a"]'})
        second = LookupModule().run([], variables={**base, "PRIMARY_APPS": '["b"]'})
        self.assertEqual(first[0]["primary"], ["a"])
        self.assertEqual(second[0]["primary"], ["b"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_deployed_uses_running_in_ephemeral_runtime(self, mock_list):
        mock_list.return_value = []
        for runtime in ("act", "github"):
            deployment._reset_cache_for_tests()
            result = LookupModule().run(
                [],
                variables={
                    "APPLICATIONS_WHITELIST": ["only-this"],
                    "group_names": ["only-this", "and-this", "and-that"],
                    "RUNTIME": runtime,
                },
            )
            self.assertEqual(result[0]["deployed"], ["only-this"])
            self.assertEqual(result[0]["runtime"], runtime)
            self.assertTrue(result[0]["ephemeral"])

    @patch("plugins.lookup.deployment.list_invokable_app_ids")
    def test_deployed_uses_groups_in_persistent_runtime(self, mock_list):
        mock_list.return_value = []
        for runtime in ("host", "dev", ""):
            deployment._reset_cache_for_tests()
            result = LookupModule().run(
                [],
                variables={
                    "APPLICATIONS_WHITELIST": ["partial"],
                    "group_names": ["partial", "still-running", "also-running"],
                    "RUNTIME": runtime,
                },
            )
            self.assertEqual(
                result[0]["deployed"],
                ["partial", "still-running", "also-running"],
            )
            self.assertFalse(result[0]["ephemeral"])


if __name__ == "__main__":
    unittest.main()
