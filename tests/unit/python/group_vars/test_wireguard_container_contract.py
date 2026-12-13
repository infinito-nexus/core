from __future__ import annotations

import sys
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any, ClassVar

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.networks.wireguard_provider import bridge_name

_WIREGUARD_VARS = Path(PROJECT_ROOT) / "group_vars" / "all" / "21_wireguard.yml"
_SCOPED = "web-app-agent"
_OTHER = "web-app-other"
_GROUPS = ["svc-net-wireguard", _SCOPED, _OTHER]
_APPLICATIONS = {
    "svc-net-wireguard": {
        "networks": {
            "provider": {
                "enabled": True,
                "dns": ["10.128.0.1"],
                "scope": {"roles": [_SCOPED], "bridges": []},
            }
        }
    }
}


def _plugin_module() -> Any:
    lookup_loader.add_directory(str(Path(PROJECT_ROOT) / "plugins" / "lookup"))
    plugin = lookup_loader.get("wireguard_provider_scope")
    return sys.modules[type(plugin).__module__]


class TestWireguardContainerContract(unittest.TestCase):
    group_vars: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.group_vars = DataLoader().load_from_file(
            str(_WIREGUARD_VARS), trusted_as_template=True
        )

    def _contract(self, application_id: str) -> tuple[Any, Any]:
        applications = mock.MagicMock()
        applications.get.return_value.run.side_effect = lambda terms, variables: [
            _APPLICATIONS.get(terms[0], terms[1])
        ]
        scope = {
            **self.group_vars,
            "application_id": application_id,
            "group_names": _GROUPS,
        }
        with mock.patch.object(_plugin_module(), "lookup_loader", applications):
            templar = Templar(loader=DataLoader(), variables=scope)
            return (
                templar.template(scope["container_dns"]),
                templar.template(scope["container_bridge_name"]),
            )

    def test_scoped_roles_get_the_container_contract(self) -> None:
        cases = {_SCOPED: (["10.128.0.1"], bridge_name(_SCOPED)), _OTHER: ([], "")}
        for application_id, expected in cases.items():
            with self.subTest(application_id=application_id):
                self.assertEqual(expected, self._contract(application_id))


if __name__ == "__main__":
    unittest.main()
