# covers: ansible.cfg plugins/lookup/** utils/**
"""Unit tests for plugins/lookup/provider_network.py."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import ClassVar

from ansible.errors import AnsibleError

from plugins.lookup.provider_network import LookupModule

REGISTRY = {
    "cache": {
        "role": "svc-db-cache",
        "entity_name": "cache",
        "overlay": {"modes": ["swarm"], "topology": "shared_net"},
    }
}


class _Templar:
    available_variables: ClassVar[dict] = {}

    def template(self, value, **_):
        return value


def _run(terms, mode="swarm"):
    """
    Args:
        terms: the terms of the lookup.
        mode: the deployment mode.
    """
    lookup = LookupModule()
    lookup._templar = _Templar()
    lookup._loader = mock.MagicMock()
    with (
        mock.patch(
            "utils.networks.lookup_context.build_service_registry_from_applications",
            return_value=REGISTRY,
        ),
        mock.patch("utils.networks.lookup_context.lookup_loader") as loader,
    ):
        loader.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [{}])
        return lookup.run(
            terms, variables={"DEPLOYMENT_MODE": mode, "application_id": "web-app-x"}
        )


class TestProviderNetwork(unittest.TestCase):
    def test_the_name_follows_the_mode(self) -> None:
        for mode, name in (
            ("swarm", "cache"),
            ("compose", "cache"),
            ("kubernetes", "svc-db-cache"),
        ):
            with self.subTest(mode):
                self.assertEqual([name], _run(["cache"], mode))

    def test_a_role_beside_the_network_gets_its_name_all_the_same(self) -> None:
        self.assertNotIn("compose", REGISTRY["cache"]["overlay"]["modes"])
        self.assertEqual(["cache"], _run(["cache"], "compose"))

    def test_an_unknown_service_fails(self) -> None:
        with self.assertRaisesRegex(AnsibleError, "no role provides 'cahce'"):
            _run(["cahce"])

    def test_a_wrong_call_fails(self) -> None:
        for terms in ([], ["cache", "other"]):
            with self.subTest(terms), self.assertRaises(AnsibleError):
                _run(terms)


if __name__ == "__main__":
    unittest.main()
