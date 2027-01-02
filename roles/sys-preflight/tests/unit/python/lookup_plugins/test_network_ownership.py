import json
import types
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


def _context(group_names):
    return types.SimpleNamespace(
        vars={"group_names": group_names},
        templar=None,
        deployment_mode="compose",
        lookup_config=lambda role, path, default: CONFIG.get((role, path), default),
    )


class TestNetworkOwnershipLookup(unittest.TestCase):
    def _run(self, terms, closure=None, side_effect=None, subnet6=None, whitelist=()):
        applications = unittest.mock.Mock()
        applications.run.return_value = [{"web-app-matomo": {}}]
        deployment = unittest.mock.Mock()
        deployment.run.return_value = [{"whitelist": list(whitelist)}]
        application_closure = unittest.mock.Mock()
        application_closure.run.side_effect = lambda seeds, **_: [seeds[0]]
        with (
            unittest.mock.patch(
                f"{MODULE}.build_context", return_value=_context(terms[-1])
            ),
            unittest.mock.patch(
                f"{MODULE}.context_subnet6",
                side_effect=subnet6 or (lambda _ctx, _role, _mode: ""),
            ),
            unittest.mock.patch(
                f"{MODULE}.lookup_loader.get",
                side_effect=lambda name, **kwargs: {
                    "applications": applications,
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
                    "relocatable": {"matomo": ["192.168.31.0/24"]},
                    "borrowed": {},
                }
            ],
        )

    def test_a_network_of_a_role_outside_the_deploy_is_borrowed(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        result, _closure = self._run(
            [probe, ["web-app-gitea"]], closure={"web-app-gitea"}
        )
        self.assertEqual(
            result,
            [
                {
                    "errors": [],
                    "recreatable": [],
                    "relocatable": {},
                    "borrowed": {"matomo": ["192.168.31.0/24"]},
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
                    "relocatable": {"matomo": ["192.168.31.0/24"]},
                    "borrowed": {},
                }
            ],
        )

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
        self.assertEqual(
            result,
            [{"errors": [], "recreatable": [], "relocatable": {}, "borrowed": {}}],
        )

    def test_an_ipv4_only_network_of_a_dual_stack_role_is_relocatable(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.31.0/24"}]},
            }
        )
        result, _closure = self._run(
            [probe, ["web-app-matomo"]],
            subnet6=lambda _ctx, role, _mode: {"web-app-matomo": "fd00:1f::/64"}.get(
                role, ""
            ),
        )
        self.assertEqual(
            result[0]["relocatable"], {"matomo": ["192.168.31.0/24", "fd00:1f::/64"]}
        )

    def test_the_ipv6_block_follows_the_deployment_mode(self):
        modes = []
        self._run(
            [self._probe(), ["web-app-matomo"]],
            subnet6=lambda _ctx, _role, mode: modes.append(mode) or "",
        )
        self.assertEqual(modes, ["compose"])

    def test_an_unresolvable_ipv6_block_becomes_a_named_error(self):
        def _undefined(_ctx, _role, _mode):
            raise AnsibleError("NETWORK_ULA_PREFIX is required in variables")

        with self.assertRaisesRegex(AnsibleError, "^network_ownership: "):
            self._run([self._probe(), ["web-app-matomo"]], subnet6=_undefined)

    def test_a_drifted_network_of_a_foreign_project_is_no_relocation(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Labels": {"com.docker.compose.project": "nextcloud"},
                "IPAM": {"Config": [{"Subnet": "192.168.40.0/24"}]},
            }
        )
        result, _closure = self._run([probe, ["web-app-matomo"]])
        self.assertEqual(len(result[0]["errors"]), 2)
        self.assertEqual(result[0]["relocatable"], {})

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
