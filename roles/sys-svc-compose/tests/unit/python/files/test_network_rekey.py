from __future__ import annotations

import importlib.util
import json
import unittest
from typing import TYPE_CHECKING, Any

from utils.cache import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

SYSCTLS = "com.docker.network.endpoint.sysctls"
IPV6_OFF = {SYSCTLS: "net.ipv6.conf.IFNAME.disable_ipv6=1"}
CREATE = ["container", "network", "create", "--label", "key=stalwart", "stalwart"]


def _load_module() -> ModuleType:
    path = PROJECT_ROOT / "roles/sys-svc-compose/files/python/network_rekey.py"
    spec = importlib.util.spec_from_file_location("network_rekey_mod", str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _settings(
    aliases: list[str] | None,
    address: str,
    address6: str = "",
    options: dict[str, str] | None = None,
) -> dict[str, Any]:
    fixed = {"IPv4Address": address, "IPv6Address": address6}
    return {
        "Aliases": aliases,
        "IPAMConfig": {key: value for key, value in fixed.items() if value} or None,
        "DriverOpts": options,
    }


class Docker:
    def __init__(self, members: dict[str, dict[str, Any]], refuse: str) -> None:
        """Args:
        members: container id -> its settings on the network ``stalwart``.
        refuse: subcommand of ``container network`` that fails once.
        """
        self.members = dict(members)
        self.network: str | None = "key=old"
        self.refuse = refuse

    def __call__(self, argv: list[str]) -> str:
        if argv[1] == "ps":
            return "".join(f"{member}\n" for member in self.members)
        if argv[1] == "inspect":
            return json.dumps({"stalwart": self.members[argv[-1]], "other": {}})
        action = argv[2]
        if action == self.refuse:
            self.refuse = ""
            raise RuntimeError(action)
        if action == "inspect":
            return json.dumps(
                {
                    "EnableIPv6": False,
                    "IPAM": {"Config": [{"Subnet": "192.168.9.0/24"}]},
                    "Labels": {"key": "old"},
                    "Options": {},
                }
            )
        if action == "disconnect":
            if self.members.pop(argv[-1], None) is None:
                raise RuntimeError("not connected")
        elif action == "rm":
            if self.members or self.network is None:
                raise RuntimeError("network has active endpoints")
            self.network = None
        elif action == "create":
            if self.network is not None:
                raise RuntimeError("network exists")
            self.network = argv[argv.index("--label") + 1]
        elif action == "connect":
            if self.network is None:
                raise RuntimeError("no such network")
            self.members[argv[-1]] = self._connected(argv[3:-2])
        else:
            raise AssertionError(argv)
        return ""

    @staticmethod
    def _connected(flags: list[str]) -> dict[str, Any]:
        pairs = list(zip(flags[::2], flags[1::2], strict=True))
        aliases = [value for flag, value in pairs if flag == "--alias"]
        address = "".join(value for flag, value in pairs if flag == "--ip")
        address6 = "".join(value for flag, value in pairs if flag == "--ip6")
        options = dict(
            value.split("=", 1) for flag, value in pairs if flag == "--driver-opt"
        )
        return _settings(aliases or None, address, address6, options or None)


class TestRekey(unittest.TestCase):
    def setUp(self) -> None:
        self.m = _load_module()

    def test_every_container_moves_over_under_its_names_and_address(self) -> None:
        members = {
            "mail": _settings(["stalwart", "mail"], ""),
            "discourse": _settings(["discourse"], ""),
            "resolver": _settings(None, "172.30.0.53", "fd3c:9a51:7e02:1::53"),
            "ipv4-only": _settings(["app"], "", "", IPV6_OFF),
        }
        docker = Docker(members, "")
        moved = self.m.rekey("stalwart", CREATE, docker)
        self.assertEqual(moved, ["resolver", "mail", "discourse", "ipv4-only"])
        self.assertEqual(docker.members, members)
        self.assertEqual(docker.network, "key=stalwart")

    def test_a_fixed_address_keeps_its_place_in_the_new_subnet(self) -> None:
        old = {"resolver": _settings(None, "192.168.9.53")}
        create = [*CREATE[:3], "--subnet", "10.192.9.0/24", *CREATE[3:]]
        docker = Docker(old, "")
        self.m.rekey("stalwart", create, docker)
        self.assertEqual(docker.members, {"resolver": _settings(None, "10.192.9.53")})
        failing = Docker(old, "connect")
        with self.assertRaisesRegex(RuntimeError, "^connect$"):
            self.m.rekey("stalwart", create, failing)
        self.assertEqual(failing.members, old)

    def test_an_address_without_a_place_in_the_new_subnets_is_dropped(self) -> None:
        old = ["192.168.0.0/16", "fd00:1::/64"]
        for address, new, moved in (
            ("fd00:1::53", ["10.192.9.0/24", "fd00:2::/64"], "fd00:2::53"),
            ("fd00:1::53", ["10.192.9.0/24"], ""),
            ("192.168.3.7", ["10.192.9.0/24"], ""),
            ("172.30.0.53", ["10.192.9.0/24"], "172.30.0.53"),
        ):
            with self.subTest(address=address, new=new):
                self.assertEqual(self.m.moved_address(address, old, new), moved)

    def test_a_moved_network_keeps_its_labels_without_the_compose_hash(self) -> None:
        state = {
            "EnableIPv6": False,
            "IPAM": {"Config": [{"Subnet": "192.168.9.0/24"}]},
            "Labels": {"key": "old", self.m.CONFIG_HASH_LABEL: "1f"},
            "Options": None,
        }
        self.assertEqual(
            self.m.resubnet_argv(
                "stalwart",
                ["10.192.9.0/24", "fd00:2::/64"],
                lambda _argv: json.dumps(state),
            ),
            [
                "container",
                "network",
                "create",
                "--ipv6",
                "--subnet",
                "10.192.9.0/24",
                "--subnet",
                "fd00:2::/64",
                "--label",
                "key=old",
                "stalwart",
            ],
        )

    def test_an_empty_network_is_only_created_anew(self) -> None:
        docker = Docker({}, "")
        self.assertEqual(self.m.rekey("stalwart", CREATE, docker), [])
        self.assertEqual(docker.network, "key=stalwart")

    def test_an_unreadable_container_leaves_the_old_network_untouched(self) -> None:
        docker = Docker({"mail": _settings(["stalwart"], "")}, "")
        docker.members["gone"] = {}
        with self.assertRaises(KeyError):
            self.m.rekey("stalwart", CREATE, docker)
        self.assertEqual(docker.network, "key=old")
        self.assertIn("mail", docker.members)

    def test_a_failing_step_puts_the_old_network_back_and_a_rerun_heals(self) -> None:
        members = {
            "mail": _settings(["stalwart"], ""),
            "resolver": _settings(None, "172.30.0.53"),
        }
        for step in ("disconnect", "rm", "create", "connect"):
            with self.subTest(step=step):
                docker = Docker(members, step)
                with self.assertRaisesRegex(RuntimeError, f"^{step}$"):
                    self.m.rekey("stalwart", CREATE, docker)
                self.assertEqual(docker.network, "key=old")
                self.assertEqual(docker.members, members)
                self.m.rekey("stalwart", CREATE, docker)
                self.assertEqual(docker.network, "key=stalwart")
                self.assertEqual(docker.members, members)

    def test_a_container_that_vanished_is_named_and_the_others_return(self) -> None:
        docker = Docker({"mail": _settings(None, ""), "gone": _settings(None, "")}, "")

        def run(argv: list[str]) -> str:
            if argv[2] == "connect" and argv[-1] == "gone":
                raise RuntimeError("no such container: gone")
            return docker(argv)

        with self.assertRaisesRegex(RuntimeError, "not put back: no such container"):
            self.m.rekey("stalwart", CREATE, run)
        self.assertEqual(docker.network, "key=old")
        self.assertEqual(list(docker.members), ["mail"])

    def test_an_old_network_that_cannot_return_is_named(self) -> None:
        docker = Docker({}, "")

        def run(argv: list[str]) -> str:
            if argv[2] == "create":
                raise RuntimeError("pool overlaps")
            return docker(argv)

        with self.assertRaisesRegex(RuntimeError, "not put back: pool overlaps"):
            self.m.rekey("stalwart", CREATE, run)
        self.assertIsNone(docker.network)

    def test_the_old_network_returns_with_its_ipv6_subnet(self) -> None:
        state = {
            "EnableIPv6": True,
            "IPAM": {
                "Config": [
                    {"Subnet": "10.192.9.0/24"},
                    {"Subnet": "fd3c:9a51:7e02:1::/64"},
                ]
            },
            "Labels": {"key": "old"},
            "Options": {},
        }
        self.assertEqual(
            self.m.restore_argv("stalwart", lambda _argv: json.dumps(state)),
            [
                "container",
                "network",
                "create",
                "--ipv6",
                "--subnet",
                "10.192.9.0/24",
                "--subnet",
                "fd3c:9a51:7e02:1::/64",
                "--label",
                "key=old",
                "stalwart",
            ],
        )


if __name__ == "__main__":
    unittest.main()
