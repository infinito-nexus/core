import json
import types
import unittest
import unittest.mock

from ansible.errors import AnsibleError

from . import load_plugin

PLUGIN = load_plugin("network_ownership")
LookupModule = PLUGIN.LookupModule
MODULE = PLUGIN.__name__
SUBNETS = {"web-app-matomo": "192.168.31.0/24"}


def _context(group_names):
    return types.SimpleNamespace(
        vars={"group_names": group_names},
        templar=None,
        deployment_mode="compose",
        lookup_config=lambda role, _path, default: SUBNETS.get(role, default),
    )


class TestNetworkOwnershipLookup(unittest.TestCase):
    def _run(self, terms, closure=None, side_effect=None, subnet6=None):
        applications = unittest.mock.Mock()
        applications.run.return_value = [{"web-app-matomo": {}}]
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
                side_effect=lambda name, **kwargs: {"applications": applications}[name],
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
                    "relocatable": ["matomo"],
                }
            ],
        )

    def test_matching_networks_return_no_errors(self):
        probe = self._probe(
            {
                "Name": "matomo",
                "Labels": {"com.docker.compose.project": "matomo"},
                "IPAM": {"Config": [{"Subnet": "192.168.31.0/24"}]},
            }
        )
        result, _closure = self._run([probe, ["web-app-matomo"]])
        self.assertEqual(result, [{"errors": [], "relocatable": []}])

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
        self.assertEqual(result[0]["relocatable"], ["matomo"])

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
        self.assertEqual(result[0]["relocatable"], [])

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
