# covers: ansible.cfg
from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import role_subnets
from plugins.lookup.role_subnets import LookupModule

SUBNETS = {
    ("web-app-bigbluebutton", "networks.local.subnet"): "10.7.7.0/24",
    ("web-app-openpost", "networks.local.subnet"): "192.88.99.0/24",
    ("web-app-gitea", "networks.local.subnet"): "10.192.5.0/24",
}
DUAL_STACK = {"web-app-gitea": "fd3c:9a51:7e02:5::/64"}
CONTEXT = mock.MagicMock(deployment_mode="compose")


def _config(args, **_):
    if len(args) == 3:
        return [SUBNETS.get((args[0], args[1]), args[2])]
    return [SUBNETS.get((args[0], args[1]))]


class _Templar:
    def __init__(self, rendered):
        self.rendered = rendered
        self.calls: list[str] = []

    def template(self, value):
        self.calls.append(str(value))
        return self.rendered


def _run(terms, templar=None):
    lookup = LookupModule()
    lookup._templar = templar
    lookup._loader = mock.MagicMock()
    config = mock.MagicMock(run=_config)
    with (
        mock.patch.object(role_subnets, "lookup_loader") as loader,
        mock.patch.object(role_subnets, "build_context", return_value=CONTEXT),
        mock.patch.object(
            role_subnets,
            "context_subnet6",
            side_effect=lambda _ctx, role, _mode: DUAL_STACK.get(role, ""),
        ),
    ):
        loader.get.return_value = config
        return lookup.run(terms, variables={})[0]


class TestRoleSubnets(unittest.TestCase):
    def test_role_ids_and_lists_of_them_resolve_in_order(self):
        self.assertEqual(
            _run(["web-app-openpost", ["web-app-bigbluebutton"]]),
            ["192.88.99.0/24", "10.7.7.0/24"],
        )

    def test_a_dual_stack_64_follows_the_ipv4_subnet(self):
        self.assertEqual(
            _run(["web-app-gitea", "web-app-bigbluebutton"]),
            ["10.192.5.0/24", "fd3c:9a51:7e02:5::/64", "10.7.7.0/24"],
        )

    def test_an_unrendered_group_var_is_rendered_before_its_ids_are_read(self):
        templar = _Templar(["web-app-bigbluebutton", "web-app-openpost"])
        self.assertEqual(
            _run(["{{ lookup('role_subnet_exceptions') }}"], templar),
            ["10.7.7.0/24", "192.88.99.0/24"],
        )
        self.assertEqual(templar.calls, ["{{ lookup('role_subnet_exceptions') }}"])

    def test_a_plain_role_id_is_not_templated(self):
        templar = _Templar(["unused"])
        _run(["web-app-openpost"], templar)
        self.assertEqual(templar.calls, [])

    def test_a_role_without_a_subnet_fails(self):
        with self.assertRaises(AnsibleError):
            _run(["web-app-unknown"])

    def test_no_role_fails(self):
        with self.assertRaises(AnsibleError):
            _run([])


if __name__ == "__main__":
    unittest.main()
