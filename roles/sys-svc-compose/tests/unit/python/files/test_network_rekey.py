from __future__ import annotations

import importlib.util
import json
import unittest
from typing import TYPE_CHECKING, Any

from utils.cache import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

CREATE = ["container", "network", "create", "--label", "key=stalwart", "stalwart"]


def _load_module() -> ModuleType:
    path = PROJECT_ROOT / "roles/sys-svc-compose/files/python/network_rekey.py"
    spec = importlib.util.spec_from_file_location("network_rekey_mod", str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _settings(aliases: list[str] | None, address: str) -> dict[str, Any]:
    return {
        "Aliases": aliases,
        "IPAMConfig": {"IPv4Address": address} if address else None,
    }


class Docker:
    def __init__(self, members: dict[str, dict[str, Any]], refuse: str) -> None:
        """Args:
        members: container id -> its settings on the network ``stalwart``.
        refuse: subcommand of ``container network`` that fails.
        """
        self.members = dict(members)
        self.network: str | None = "old"
        self.refuse = refuse

    def __call__(self, argv: list[str]) -> str:
        if argv[1] == "ps":
            return "".join(f"{member}\n" for member in self.members)
        if argv[1] == "inspect":
            return json.dumps({"stalwart": self.members[argv[-1]], "other": {}})
        action = argv[2]
        if action == self.refuse:
            raise RuntimeError(action)
        if action == "disconnect":
            del self.members[argv[-1]]
        elif action == "rm":
            if self.members:
                raise RuntimeError("network has active endpoints")
            self.network = None
        elif action == "create":
            self.network = argv[4]
        elif action == "connect":
            self.members[argv[-1]] = self._connected(argv[3:-2])
        else:
            raise AssertionError(argv)
        return ""

    @staticmethod
    def _connected(flags: list[str]) -> dict[str, Any]:
        pairs = list(zip(flags[::2], flags[1::2], strict=True))
        aliases = [value for flag, value in pairs if flag == "--alias"]
        address = "".join(value for flag, value in pairs if flag == "--ip")
        return _settings(aliases or None, address)


class TestRekey(unittest.TestCase):
    def setUp(self) -> None:
        self.m = _load_module()

    def test_every_container_moves_over_under_its_names_and_address(self) -> None:
        members = {
            "mail": _settings(["stalwart", "mail"], ""),
            "discourse": _settings(["discourse"], ""),
            "resolver": _settings(None, "172.30.0.53"),
        }
        docker = Docker(members, "")
        moved = self.m.rekey("stalwart", CREATE, docker)
        self.assertEqual(moved, list(members))
        self.assertEqual(docker.members, members)
        self.assertEqual(docker.network, "key=stalwart")

    def test_an_empty_network_is_only_created_anew(self) -> None:
        docker = Docker({}, "")
        self.assertEqual(self.m.rekey("stalwart", CREATE, docker), [])
        self.assertEqual(docker.network, "key=stalwart")

    def test_an_unreadable_container_leaves_the_old_network_untouched(self) -> None:
        docker = Docker({"mail": _settings(["stalwart"], "")}, "")
        docker.members["gone"] = {}
        with self.assertRaises(KeyError):
            self.m.rekey("stalwart", CREATE, docker)
        self.assertEqual(docker.network, "old")
        self.assertIn("mail", docker.members)

    def test_a_failing_step_stops_the_deploy(self) -> None:
        for step in ("disconnect", "rm", "create", "connect"):
            with self.subTest(step=step), self.assertRaises(RuntimeError):
                self.m.rekey(
                    "stalwart", CREATE, Docker({"mail": _settings(None, "")}, step)
                )


if __name__ == "__main__":
    unittest.main()
