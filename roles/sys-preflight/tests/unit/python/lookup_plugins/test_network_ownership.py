import json
import unittest
import unittest.mock

from ansible.errors import AnsibleError

from . import load_plugin

PLUGIN = load_plugin("network_ownership")
LookupModule = PLUGIN.LookupModule
MODULE = PLUGIN.__name__
CONFIG = {
    ("web-app-matomo", "networks.local.subnet"): "192.168.31.0/24",
    ("web-app-matomo", "networks.local.former_project"): "piwik",
}


def _config_run(terms, variables=None):
    role, path, default = terms
    return [CONFIG.get((role, path), default)]


class TestNetworkOwnershipLookup(unittest.TestCase):
    def _run(self, terms, closure=None, side_effect=None, whitelist=()):
        applications = unittest.mock.Mock()
        applications.run.return_value = [{"web-app-matomo": {}}]
        config = unittest.mock.Mock()
        config.run.side_effect = _config_run
        deployment = unittest.mock.Mock()
        deployment.run.return_value = [{"whitelist": list(whitelist)}]
        application_closure = unittest.mock.Mock()
        application_closure.run.side_effect = lambda seeds, **_: [seeds[0]]
        with (
            unittest.mock.patch(
                f"{MODULE}.lookup_loader.get",
                side_effect=lambda name, **kwargs: {
                    "applications": applications,
                    "config": config,
                    "deployment": deployment,
                    "application_closure": application_closure,
                }[name],
            ),
            unittest.mock.patch(
                f"{MODULE}.types_from_group_names", return_value=["server"]
            ),
            unittest.mock.patch(
                f"{MODULE}.deploy_closure",
                return_value=closure or {"web-app-matomo", "sys-ctl-hlth-csp"},
                side_effect=side_effect,
            ) as closure_mock,
            unittest.mock.patch(
                f"{MODULE}.entity_name", side_effect=lambda role: role.split("-", 2)[-1]
            ),
        ):
            result = LookupModule().run(terms, variables={"group_names": terms[-1]})
        return result, closure_mock

    @staticmethod
    def _probe(*networks):
        return {"rc": 0, "stdout": json.dumps(list(networks))}

    def test_roles_with_a_subnet_are_checked_against_the_networks(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        result, _closure = self._run([probe, ["web-app-matomo"]])
        self.assertEqual(
            result,
            [
                {
                    "errors": [
                        "network 'matomo' holds 192.168.40.0/24, but web-app-matomo declares 192.168.31.0/24"
                    ],
                    "recreatable": [],
                    "stacks": [],
                }
            ],
        )

    def test_a_drifted_local_network_is_recreated_instead_of_reported(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Scope": "local",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        result, _closure = self._run([probe, ["web-app-matomo"]])
        self.assertEqual(
            result,
            [
                {
                    "errors": [],
                    "recreatable": [
                        {
                            "name": "matomo",
                            "owners": ["matomo", "piwik", "web-app-matomo"],
                        }
                    ],
                    "stacks": [],
                }
            ],
        )

    def test_a_drifted_swarm_network_goes_with_its_stack_when_the_deploy_runs_it(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Id": "matomo-id",
                "Scope": "swarm",
                "Labels": {"com.docker.stack.namespace": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        terms = [probe, ["web-app-matomo", "web-app-gitea"]]
        own, _closure = self._run(terms)
        self.assertEqual(
            own,
            [
                {
                    "errors": [],
                    "recreatable": [],
                    "stacks": [
                        {"stack": "matomo", "name": "matomo", "id": "matomo-id"}
                    ],
                }
            ],
        )
        other, _closure = self._run(terms, whitelist=["web-app-gitea"])
        self.assertEqual(other[0]["stacks"], [])
        self.assertEqual(len(other[0]["errors"]), 1)

    def test_a_network_of_the_former_project_is_recreated(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Scope": "local",
                "Labels": {"com.docker.compose.project": "piwik"},
                "IPAM": {"Config": [{"Subnet": "192.168.31.0/24"}]},
            }
        )
        terms = [probe, ["web-app-matomo", "web-app-gitea"]]
        own, _closure = self._run(terms)
        self.assertEqual([entry["name"] for entry in own[0]["recreatable"]], ["matomo"])
        self.assertEqual(own[0]["errors"], [])
        other, _closure = self._run(terms, whitelist=["web-app-gitea"])
        self.assertEqual(other[0]["recreatable"], [])
        self.assertEqual(len(other[0]["errors"]), 1)

    def test_a_whitelist_recreates_only_the_networks_of_its_own_roles(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Scope": "local",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        terms = [probe, ["web-app-matomo", "web-app-gitea"]]
        other, _closure = self._run(terms, whitelist=["web-app-gitea"])
        self.assertEqual(other[0]["recreatable"], [])
        self.assertEqual(len(other[0]["errors"]), 1)
        own, _closure = self._run(terms, whitelist=["web-app-matomo"])
        self.assertEqual([entry["name"] for entry in own[0]["recreatable"]], ["matomo"])
        self.assertEqual(own[0]["errors"], [])

    def test_matching_networks_return_no_errors(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Scope": "local",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.31.0/24"}]},
            }
        )
        result, _closure = self._run([probe, ["web-app-matomo"]])
        self.assertEqual(result, [{"errors": [], "recreatable": [], "stacks": []}])

    def test_the_host_groups_seed_the_closure(self):
        _result, closure = self._run([self._probe(), ["web-app-matomo", "servers"]])
        self.assertEqual(closure.call_args.args[1], ["web-app-matomo", "servers"])
        self.assertEqual(closure.call_args.kwargs["host_types"], ["server"])

    def test_an_unparsable_probe_is_rejected(self):
        with self.assertRaises(AnsibleError):
            self._run([{"rc": 0, "stdout": "not json"}, ["web-app-matomo"]])

    def test_a_closure_error_becomes_an_ansible_error(self):
        with self.assertRaises(AnsibleError):
            self._run(
                [self._probe(), ["web-app-matomo"]], side_effect=ValueError("broken")
            )

    def test_a_wrong_term_count_is_rejected(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run([self._probe()])


if __name__ == "__main__":
    unittest.main()
