# covers: plugins/lookup/network_consumers.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError

from plugins.lookup import network_consumers
from plugins.lookup.network_consumers import LookupModule


class TestNetworkConsumers(unittest.TestCase):
    def test_the_registry_answers_for_the_role_that_is_asked_for(self) -> None:
        context = mock.Mock(deployment_mode="kubernetes", roles=["web-app-a"])
        with (
            mock.patch.object(network_consumers, "build_context", return_value=context),
            mock.patch.object(
                network_consumers, "network_consumers", return_value=["web-app-a"]
            ) as asked,
        ):
            found = LookupModule().run(["svc-db-x"], variables={})
        self.assertEqual([["web-app-a"]], found)
        registry, role, mode, roles, *_ = asked.call_args.args
        self.assertIs(context.registry, registry)
        self.assertEqual(("svc-db-x", "kubernetes", ["web-app-a"]), (role, mode, roles))

    def test_exactly_one_role_is_asked_for(self) -> None:
        for terms in ([], ["a", "b"]):
            with self.subTest(terms), self.assertRaises(AnsibleError):
                LookupModule().run(terms, variables={})


if __name__ == "__main__":
    unittest.main()
