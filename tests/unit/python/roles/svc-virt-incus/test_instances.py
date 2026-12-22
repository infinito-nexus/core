from __future__ import annotations

import unittest
import unittest.mock
from collections import Counter

from ansible.errors import AnsibleFilterError

from tests.utils.ansible_assert import assert_task
from utils.cache.yaml import load_yaml_any

from ._incus import (
    INCUS,
    INSTANCE_FILTERS,
    LISTENER,
    NFTABLES,
    PROXY_FILTERS,
    ROLE,
    ROUTING,
    SCRIPTLET,
    SNAPSHOT_FILTERS,
    TABLE,
    UPLINK,
    VARS,
    dropped,
    evaluate,
    holds,
    render,
    ruleset,
)

TASKS = ROLE / "tasks" / "00_core.yml"
INVALID = assert_task(TASKS, "🛑 Refuse an invalid persistent instance")
MISSING_SOURCE = assert_task(
    TASKS, "🛑 Refuse a shared directory {{ inventory_hostname }} does not hold"
)
EXCLUSIVE = assert_task(
    TASKS, "🛑 Refuse a snapshot certificate next to workspaces or without the API"
)
NETWORK = INCUS["instance_network"]
POOL = INCUS["storage_pool"]["name"]
GPU = "restricted.devices.gpu"
UNIX_CHAR = "restricted.devices.unix-char"
USB = "restricted.devices.usb"
DISK = "restricted.devices.disk"
DISK_PATHS = "restricted.devices.disk.paths"
OPTED_IP = "192.168.244.10"
OTHER_IP = "192.168.244.11"


def _instance(kind: str, **overrides) -> dict:
    instance = {
        "type": kind,
        "image": "images:debian/13",
        "limits": {"cpu": 2, "memory": "4GiB", "disk": "32GiB"},
        "ipv4": OPTED_IP,
    }
    instance.update(overrides)
    return instance


def _container(**overrides) -> dict:
    return _instance("container", **overrides)


def _vm(**overrides) -> dict:
    return _instance("virtual-machine", **overrides)


def _check_device_kinds(case: unittest.TestCase, project) -> None:
    kinds = (GPU, UNIX_CHAR, USB)
    for devices, allowed in (
        ({}, set()),
        ({"usb": ["046d:0825"]}, {USB}),
        ({"gpu": True}, {GPU}),
        ({"unix_char": ["/dev/ttyUSB0"]}, {UNIX_CHAR}),
    ):
        config = project("pi", _container(devices=devices), NETWORK)
        for kind in kinds:
            case.assertEqual(
                config[kind], "allow" if kind in allowed else "block", (devices, kind)
            )


def _check_devices(case: unittest.TestCase, render_devices) -> None:
    declared = _container(
        devices={
            "gpu": True,
            "unix_char": ["/dev/ttyUSB0", "/dev/video0"],
            "usb": ["046d:0825"],
        },
        shared_directory={"source": "/srv/pi", "path": "/mnt/pi", "readonly": True},
    )
    devices = render_devices("pi", declared, NETWORK, POOL)
    case.assertEqual(
        Counter(device["type"] for device in devices.values()),
        Counter({"disk": 2, "nic": 1, "gpu": 1, "unix-char": 2, "usb": 1}),
    )
    shared = [
        device
        for device in devices.values()
        if device["type"] == "disk" and device.get("path") != "/"
    ]
    case.assertEqual(
        shared,
        [{"type": "disk", "source": "/srv/pi", "path": "/mnt/pi", "readonly": "true"}],
    )
    case.assertEqual(
        {
            (d["path"], d["required"])
            for d in devices.values()
            if d["type"] == "unix-char"
        },
        {("/dev/ttyUSB0", "false"), ("/dev/video0", "false")},
    )
    case.assertEqual(
        [
            f"{d['vendorid']}:{d['productid']}"
            for d in devices.values()
            if d["type"] == "usb"
        ],
        ["046d:0825"],
    )
    bare = render_devices("pi", _container(), NETWORK, POOL)
    case.assertEqual(
        Counter(device["type"] for device in bare.values()),
        Counter({"disk": 1, "nic": 1}),
    )
    case.assertNotIn("gid", str(devices))
    owned = render_devices(
        "pi",
        _container(devices={**declared["devices"], "gid": 44}),
        NETWORK,
        POOL,
    )
    case.assertEqual(
        {
            d["type"]: d.get("gid")
            for d in owned.values()
            if d["type"] in ("gpu", "unix-char", "usb")
        },
        {"gpu": "44", "unix-char": "44", "usb": "44"},
    )


def _snapshot_instances(instances: dict) -> list:
    return evaluate(VARS["INCUS_SNAPSHOT_INSTANCES"], {"INCUS_INSTANCES": instances})


def _routing(instances: dict, opted) -> dict:
    scope = {
        "INCUS_INSTANCES": instances,
        "INCUS_SNAPSHOT_INSTANCES": opted(instances),
        "lookup": lambda *_terms: "def authorize(details, object, entitlement):",
    }
    return {
        key: evaluate(value, scope)
        for key, value in VARS["INCUS_AUTHORIZATION_CONFIG"].items()
    }


def _check_opt_in(case: unittest.TestCase, opted) -> None:
    for instances in (
        {},
        {"pi": _container()},
        {"pi": _container(snapshot_certificate=False), "vm": _vm()},
    ):
        case.assertEqual(
            _routing(instances, opted), {ROUTING: "", SCRIPTLET: ""}, instances
        )
    routed = _routing({"pi": _container(snapshot_certificate=True)}, opted)
    case.assertEqual(routed[ROUTING], "scriptlet")
    case.assertTrue(routed[SCRIPTLET])


class TestInstanceRendering(unittest.TestCase):
    def test_the_project_allows_only_listed_device_kinds(self):
        _check_device_kinds(self, INSTANCE_FILTERS.incus_instance_project)

    def test_a_project_allowing_usb_without_a_usb_device_fails_the_check(self):
        real = INSTANCE_FILTERS.incus_instance_project

        def broken(*args):
            return {**real(*args), USB: "allow"}

        with self.assertRaises(AssertionError):
            _check_device_kinds(self, broken)

    def test_nesting_follows_the_declaration(self):
        for nesting in (True, False):
            declared = _container(nesting=nesting)
            project = INSTANCE_FILTERS.incus_instance_project("pi", declared, NETWORK)
            config = INSTANCE_FILTERS.incus_instance_config("pi", declared)
            self.assertEqual(
                project["restricted.containers.nesting"] == "allow", nesting
            )
            self.assertEqual(config["security.nesting"] == "true", nesting)

    def test_the_project_admits_only_the_declared_network(self):
        other = {**NETWORK, "name": "otherbr0"}
        for network in (NETWORK, other):
            project = INSTANCE_FILTERS.incus_instance_project(
                "pi", _container(), network
            )
            self.assertEqual(project["restricted.networks.access"], network["name"])

    def test_the_project_admits_only_the_declared_shared_directory(self):
        shared = INSTANCE_FILTERS.incus_instance_project(
            "pi",
            _container(shared_directory={"source": "/srv/pi", "path": "/mnt/pi"}),
            NETWORK,
        )
        self.assertEqual((shared[DISK], shared[DISK_PATHS]), ("allow", "/srv/pi"))
        bare = INSTANCE_FILTERS.incus_instance_project("pi", _container(), NETWORK)
        self.assertEqual((bare[DISK], bare[DISK_PATHS]), ("managed", ""))

    def test_the_instance_gets_exactly_its_devices(self):
        _check_devices(self, INSTANCE_FILTERS.incus_instance_devices)

    def test_a_second_disk_device_fails_the_check(self):
        real = INSTANCE_FILTERS.incus_instance_devices

        def broken(*args):
            return {
                **real(*args),
                "host": {"type": "disk", "source": "/", "path": "/host"},
            }

        with self.assertRaises(AssertionError):
            _check_devices(self, broken)

    def test_the_nic_carries_the_declared_address_on_the_network(self):
        for address in (OPTED_IP, OTHER_IP):
            nic = INSTANCE_FILTERS.incus_instance_devices(
                "pi", _vm(ipv4=address), NETWORK, POOL
            )["eth0"]
            self.assertEqual(
                (nic["network"], nic["ipv4.address"]), (NETWORK["name"], address)
            )

    def test_limits_follow_the_declaration(self):
        for limits in (
            {"cpu": 4, "memory": "8GiB", "disk": "64GiB"},
            {"cpu": 1, "memory": "512MiB", "disk": "8GiB"},
        ):
            declared = _vm(limits=limits)
            config = INSTANCE_FILTERS.incus_instance_config("pi", declared)
            root = INSTANCE_FILTERS.incus_instance_devices(
                "pi", declared, NETWORK, POOL
            )["root"]
            self.assertEqual(
                (config["limits.cpu"], config["limits.memory"], root["size"]),
                (str(limits["cpu"]), limits["memory"], limits["disk"]),
            )
            self.assertEqual(root["pool"], POOL)

    def test_switches_follow_the_declaration_and_their_defaults(self):
        render_config = INSTANCE_FILTERS.incus_instance_config
        for key, setting, make, default in (
            ("boot.autostart", "autostart", _container, True),
            ("security.secureboot", "secure_boot", _vm, True),
            ("security.nesting", "nesting", _container, False),
        ):
            on = render_config("pi", make(**{setting: True}))[key]
            off = render_config("pi", make(**{setting: "false"}))[key]
            self.assertNotEqual(on, off, key)
            self.assertEqual(
                render_config("pi", make())[key], on if default else off, key
            )
        self.assertNotIn("security.secureboot", render_config("pi", _container()))
        self.assertNotIn("security.nesting", render_config("pi", _vm()))


class TestInstanceRefusals(unittest.TestCase):
    def test_each_invalid_instance_is_refused(self):
        cases = {
            "second shared directory": _container(
                shared_directory=[
                    {"source": "/srv/a", "path": "/a"},
                    {"source": "/srv/b", "path": "/b"},
                ]
            ),
            "relative source": _container(
                shared_directory={"source": "srv/a", "path": "/a"}
            ),
            "gpu on a vm": _vm(devices={"gpu": True}),
            "unix_char on a vm": _vm(devices={"unix_char": ["/dev/ttyUSB0"]}),
            "gid on a vm": _vm(devices={"gid": 44}),
            "gid as text": _container(devices={"gid": "video"}),
            "gid out of range": _container(devices={"gid": 70000}),
            "nesting on a vm": _vm(nesting=True),
            "secure_boot on a container": _container(secure_boot=False),
            "lan_egress with host bits": _container(
                lan_egress=[{**LAN_ALLOWED, "cidr": "192.168.1.10/24"}]
            ),
            "lan_egress over icmp": _container(
                lan_egress=[{**LAN_ALLOWED, "proto": "icmp"}]
            ),
            "lan_egress to port 0": _container(lan_egress=[{**LAN_ALLOWED, "port": 0}]),
            "uppercase usb pair": _container(devices={"usb": ["046D:0825"]}),
            "short usb pair": _container(devices={"usb": ["46d:825"]}),
            "unknown type": _instance("lxc"),
        }
        for case, declared in cases.items():
            with self.subTest(case):
                scope = {"INCUS_INSTANCES": {"pi": declared}}
                self.assertFalse(holds(INVALID, scope))
                with self.assertRaises(AnsibleFilterError):
                    INSTANCE_FILTERS.incus_instance_config("pi", declared)

    def test_valid_instances_pass(self):
        scope = {
            "INCUS_INSTANCES": {
                "pi": _container(
                    devices={"gpu": True, "usb": ["046d:0825"]},
                    shared_directory={"source": "/srv/pi", "path": "/mnt/pi"},
                    nesting=True,
                ),
                "vm": _vm(devices={"usb": ["1d6b:0002"]}),
            }
        }
        self.assertTrue(holds(INVALID, scope))

    def test_a_missing_shared_directory_is_refused(self):
        declared = {"key": "pi", "value": _container()}
        for exists, isdir, admitted in (
            (False, False, False),
            (True, False, False),
            (True, True, True),
        ):
            item = {"stat": {"exists": exists, "isdir": isdir}, "item": declared}
            self.assertEqual(holds(MISSING_SOURCE, {"item": item}), admitted)

    def test_snapshot_certificate_excludes_workspaces(self):
        for opted, workspaces, admitted in (
            (True, True, False),
            (True, False, True),
            (False, True, True),
        ):
            instances = {"pi": _container(snapshot_certificate=opted)}
            scope = {
                "INCUS_SNAPSHOT_INSTANCES": _snapshot_instances(instances),
                "INCUS_WORKSPACES": {"enabled": workspaces},
                "INCUS_API": {"enabled": True},
            }
            self.assertEqual(holds(EXCLUSIVE, scope), admitted, (opted, workspaces))

    def test_snapshot_certificate_needs_the_api(self):
        scope = {
            "INCUS_SNAPSHOT_INSTANCES": ["pi"],
            "INCUS_WORKSPACES": {"enabled": False},
            "INCUS_API": {"enabled": False},
        }
        self.assertFalse(holds(EXCLUSIVE, scope))


class TestSnapshotOptIn(unittest.TestCase):
    def test_the_snapshot_certificate_is_opt_in(self):
        _check_opt_in(self, _snapshot_instances)

    def test_routing_whenever_instances_exist_fails_the_check(self):
        with self.assertRaises(AssertionError):
            _check_opt_in(self, list)

    def test_an_opted_in_instance_reaches_the_api(self):
        instances = {
            "pi": _container(snapshot_certificate=True),
            "other": _container(ipv4=OTHER_IP),
        }
        snapshot = _snapshot_instances(instances)
        sources = evaluate(
            VARS["INCUS_API_SOURCES"],
            {
                "INCUS_API": {"allowed_sources": []},
                "INCUS_SNAPSHOT_SOURCES": evaluate(
                    VARS["INCUS_SNAPSHOT_SOURCES"],
                    {
                        "INCUS_INSTANCES": instances,
                        "INCUS_SNAPSHOT_INSTANCES": snapshot,
                    },
                ),
            },
        )
        port = LISTENER.api_listener_port(INCUS["api"]["listen"], "listen")
        text = render(
            NFTABLES,
            {
                "FIREWALL_TABLE": TABLE,
                "INCUS_API_SOURCES": sources,
                "INCUS_API_PORT": port,
                "INCUS_WORKSPACES": INCUS["workspaces"],
                "INCUS_NETWORK": INCUS["network"],
                "INCUS_INSTANCES": instances,
                "INCUS_INSTANCE_NETWORK": NETWORK,
                "INCUS_INSTANCE_UPLINK": UPLINK,
                "INCUS_INSTANCE_PRIVATE_RANGES": VARS["INCUS_INSTANCE_PRIVATE_RANGES"],
            },
        )
        packet = {"family": "ipv4", "dport": port, "iif": NETWORK["name"]}
        self.assertFalse(dropped(text, "input", saddr=OPTED_IP, **packet))
        self.assertTrue(dropped(text, "input", saddr=OTHER_IP, **packet))


def _check_bridge_filter(case: unittest.TestCase, text: str) -> None:
    bridge = NETWORK["name"]
    api = LISTENER.api_listener_port(INCUS["api"]["listen"], "listen")
    inbound = {"family": "ipv4", "saddr": OPTED_IP, "iif": bridge}
    for label, packet, refused in (
        ("api", {"dport": api}, False),
        ("dns over udp", {"proto": "udp", "dport": 53}, False),
        ("dns over tcp", {"dport": 53}, False),
        ("dhcp", {"proto": "udp", "dport": 67}, False),
        ("a reply to the host", {"dport": 40000, "state": "established"}, False),
        ("ssh on the gateway", {"dport": 22}, True),
        ("a web port on the gateway", {"dport": 443}, True),
        ("a udp service on the gateway", {"proto": "udp", "dport": 5353}, True),
    ):
        case.assertEqual(
            dropped(text, "input", **inbound, **packet), refused, f"input {label}"
        )
    case.assertFalse(
        dropped(text, "input", family="ipv4", saddr=OTHER_IP, iif=UPLINK, dport=22)
    )
    for iif, oif, refused in (
        (bridge, UPLINK, False),
        (UPLINK, bridge, False),
        (bridge, "docker0", True),
        (bridge, INCUS["network"]["name"], True),
        ("docker0", bridge, True),
    ):
        case.assertEqual(
            dropped(text, "forward", iif=iif, oif=oif), refused, f"{iif} -> {oif}"
        )


LAN_ALLOWED = {"cidr": "192.168.1.10/32", "proto": "tcp", "port": 1883}


def _check_lan(case: unittest.TestCase, text: str) -> None:
    bridge = NETWORK["name"]
    for label, saddr, daddr, port, family, refused in (
        ("internet", OPTED_IP, "203.0.113.10", 443, "ipv4", False),
        ("the declared lan port", OPTED_IP, "192.168.1.10", 1883, "ipv4", False),
        ("another port of that host", OPTED_IP, "192.168.1.10", 22, "ipv4", True),
        ("another lan host", OPTED_IP, "192.168.1.20", 1883, "ipv4", True),
        ("the grant of another instance", OTHER_IP, "192.168.1.10", 1883, "ipv4", True),
        ("rfc1918 10/8", OPTED_IP, "10.0.0.5", 443, "ipv4", True),
        ("rfc1918 172.16/12", OPTED_IP, "172.20.0.5", 443, "ipv4", True),
        ("carrier nat", OPTED_IP, "100.64.0.1", 443, "ipv4", True),
        ("link local metadata", OPTED_IP, "169.254.169.254", 80, "ipv4", True),
        ("ipv6 ula", "fd00::2", "fd00::1", 443, "ipv6", True),
        ("ipv6 link local", "fd00::2", "fe80::1", 443, "ipv6", True),
    ):
        packet = {
            "iif": bridge,
            "oif": UPLINK,
            "family": family,
            "saddr": saddr,
            "daddr": daddr,
            "dport": port,
        }
        case.assertEqual(dropped(text, "forward", **packet), refused, label)


class TestInstanceBridgeFirewall(unittest.TestCase):
    def test_the_lan_is_closed_but_for_the_declared_ports(self):
        instances = {
            "pi": _container(lan_egress=[LAN_ALLOWED]),
            "other": _container(ipv4=OTHER_IP),
        }
        _check_lan(self, ruleset(NFTABLES, [OPTED_IP], instances=instances))

    def test_a_ruleset_without_the_declared_grant_fails_the_check(self):
        instances = {"pi": _container(), "other": _container(ipv4=OTHER_IP)}
        with self.assertRaises(AssertionError):
            _check_lan(self, ruleset(NFTABLES, [OPTED_IP], instances=instances))

    def test_a_ruleset_without_the_lan_drop_fails_the_check(self):
        open_lan = {**VARS["INCUS_INSTANCE_PRIVATE_RANGES"], "ipv4": ["0.0.0.0/32"]}
        instances = {"pi": _container(lan_egress=[LAN_ALLOWED])}
        with (
            unittest.mock.patch.dict(VARS, {"INCUS_INSTANCE_PRIVATE_RANGES": open_lan}),
            self.assertRaises(AssertionError),
        ):
            _check_lan(self, ruleset(NFTABLES, [OPTED_IP], instances=instances))

    def test_the_bridge_reaches_only_its_services_and_the_uplink(self):
        _check_bridge_filter(
            self, ruleset(NFTABLES, [OPTED_IP], instances={"pi": _container()})
        )

    def test_a_ruleset_blind_to_the_instances_fails_the_check(self):
        with self.assertRaises(AssertionError):
            _check_bridge_filter(self, ruleset(NFTABLES, [OPTED_IP]))


class TestSnapshotGrants(unittest.TestCase):
    def test_only_a_role_certificate_restricted_to_its_project_is_granted(self):
        marker = VARS["INCUS_SNAPSHOT_MARKER"]

        def entry(fingerprint: str, **overrides) -> dict:
            certificate = {
                "name": "snap-pi",
                "fingerprint": fingerprint,
                "description": marker,
                "restricted": True,
                "projects": ["home-pi"],
            }
            certificate.update(overrides)
            return certificate

        certificates = [
            entry("a"),
            entry("b", restricted=False, projects=[]),
            entry("c", projects=["home-pi", "default"]),
            entry("d", name="ws-x"),
            entry("e", description="added by the operator"),
        ]
        grants = SNAPSHOT_FILTERS.incus_snapshot_grants(
            ["pi"], certificates, "home-", "snap-", marker
        )
        self.assertEqual(
            grants, [{"fingerprint": "a", "project": "home-pi", "instance": "pi"}]
        )


def _check_opt_in_reading(case: unittest.TestCase, opted) -> None:
    for value, expected in (
        (True, ["pi"]),
        ("true", ["pi"]),
        ("True", ["pi"]),
        (False, []),
        ("false", []),
    ):
        case.assertEqual(
            opted({"pi": _container(snapshot_certificate=value)}), expected, value
        )
    case.assertEqual(opted({"pi": _container()}), [])


class TestSnapshotOptInReading(unittest.TestCase):
    def test_the_opt_in_reads_like_the_validator(self):
        _check_opt_in_reading(self, _snapshot_instances)

    def test_a_truthiness_reading_fails_the_check(self):
        def broken(instances):
            return [
                name
                for name, instance in instances.items()
                if instance.get("snapshot_certificate")
            ]

        with self.assertRaises(AssertionError):
            _check_opt_in_reading(self, broken)


def _check_reconcile(case: unittest.TestCase, wanted) -> None:
    declared = _container()
    config = INSTANCE_FILTERS.incus_instance_config("pi", declared)
    devices = INSTANCE_FILTERS.incus_instance_devices("pi", declared, NETWORK, POOL)
    drifted = {
        "name": "pi",
        "architecture": "x86_64",
        "profiles": ["default"],
        "config": {
            **config,
            "security.privileged": "true",
            "raw.lxc": "lxc.apparmor.profile=unconfined",
            "volatile.uuid": "1",
            "image.os": "Debian",
        },
        "devices": {**devices, "host": {"type": "disk", "source": "/", "path": "/h"}},
    }
    body = wanted(drifted, config, devices)
    case.assertEqual(body["profiles"], [])
    case.assertEqual(body["devices"], devices)
    case.assertEqual(
        body["config"], {**config, "volatile.uuid": "1", "image.os": "Debian"}
    )
    case.assertEqual(body["architecture"], "x86_64")
    case.assertNotEqual(body, drifted)
    case.assertEqual(wanted(body, config, devices), body)


class TestInstanceReconcile(unittest.TestCase):
    def test_out_of_band_keys_and_profile_devices_are_dropped(self):
        _check_reconcile(self, INSTANCE_FILTERS.incus_instance_wanted)

    def test_a_merging_reconcile_fails_the_check(self):
        def broken(current, config, devices):
            return {
                **current,
                "config": {**current["config"], **config},
                "devices": devices,
            }

        with self.assertRaises(AssertionError):
            _check_reconcile(self, broken)

    def test_out_of_band_project_restrictions_are_unset(self):
        wanted = INSTANCE_FILTERS.incus_instance_project("pi", _container(), NETWORK)
        current = {
            **wanted,
            "restricted.devices.unix-block": "allow",
            "restricted.idmap.uid": "0",
            "limits.cpu": "64",
            "features.images": "true",
        }
        self.assertEqual(
            INSTANCE_FILTERS.incus_project_strays(current, wanted),
            ["limits.cpu", "restricted.devices.unix-block", "restricted.idmap.uid"],
        )
        self.assertEqual(INSTANCE_FILTERS.incus_project_strays(wanted, wanted), [])


RENDER = next(
    task
    for task in load_yaml_any(str(ROLE / "tasks" / "instances" / "apply.yml"))
    if task["name"].startswith("🧾 Render")
)["ansible.builtin.set_fact"]
PROXY = "restricted.devices.proxy"
WEB = {"listen": "tcp:0.0.0.0:8080", "connect": "tcp:127.0.0.1:80"}
DNS = {"listen": "udp:0.0.0.0:5353", "connect": "udp:127.0.0.1:53"}


def _applied(declared: dict) -> tuple[dict, dict]:
    scope = {
        "svc_virt_incus_home_name": "pi",
        "svc_virt_incus_instance": {"key": "pi", "value": declared},
        "INCUS_INSTANCE_NETWORK": NETWORK,
        "INCUS_STORAGE_POOL": INCUS["storage_pool"],
    }
    return (
        evaluate(RENDER["svc_virt_incus_home_devices"], scope),
        evaluate(RENDER["svc_virt_incus_home_project_config"], scope),
    )


def _instance_filters_only(declared: dict) -> tuple[dict, dict]:
    return (
        INSTANCE_FILTERS.incus_instance_devices("pi", declared, NETWORK, POOL),
        INSTANCE_FILTERS.incus_instance_project("pi", declared, NETWORK),
    )


def _check_proxy(case: unittest.TestCase, render) -> None:
    devices, project = render(_container(devices={"proxy": [WEB, DNS]}))
    case.assertEqual(
        {key: value for key, value in devices.items() if value["type"] == "proxy"},
        {"proxy0": {"type": "proxy", **WEB}, "proxy1": {"type": "proxy", **DNS}},
    )
    case.assertEqual(project.get(PROXY), "allow")
    devices, project = render(_container())
    case.assertNotIn("proxy", {value["type"] for value in devices.values()})
    case.assertEqual(project.get(PROXY), "block")


INVALID_PROXIES = {
    "icmp": [{**WEB, "listen": "icmp:0.0.0.0:8080"}],
    "port 0": [{**WEB, "listen": "tcp:0.0.0.0:0"}],
    "port 65536": [{**WEB, "connect": "tcp:127.0.0.1:65536"}],
    "hostname": [{**WEB, "connect": "tcp:localhost:80"}],
    "missing connect": [{"listen": WEB["listen"]}],
    "mixed protocols": [{**WEB, "connect": "udp:127.0.0.1:80"}],
    "no mapping": [WEB["listen"]],
    "one host port twice": [WEB, {**WEB, "connect": "tcp:127.0.0.1:81"}],
}


def _invalid_proxy_declarations() -> dict[str, dict]:
    cases = {
        case: {"pi": _container(devices={"proxy": proxies})}
        for case, proxies in INVALID_PROXIES.items()
    }
    cases["mapping instead of a list"] = {"pi": _container(devices={"proxy": WEB})}
    cases["proxy on a vm"] = {"pi": _vm(devices={"proxy": [WEB]})}
    cases["host port of another instance"] = {
        "pi": _container(devices={"proxy": [WEB]}),
        "cam": _container(
            ipv4=OTHER_IP,
            devices={"proxy": [{**WEB, "connect": "tcp:127.0.0.1:8000"}]},
        ),
    }
    return cases


def _check_proxy_refusals(case: unittest.TestCase, invalid: dict) -> None:
    for name, instances in _invalid_proxy_declarations().items():
        case.assertFalse(holds(invalid, {"INCUS_INSTANCES": instances}), name)


class TestInstanceProxy(unittest.TestCase):
    def test_each_proxy_lands_as_an_incus_proxy_device(self):
        _check_proxy(self, _applied)

    def test_a_render_without_the_proxy_devices_fails_the_check(self):
        with self.assertRaises(AssertionError):
            _check_proxy(self, _instance_filters_only)

    def test_each_invalid_proxy_is_refused(self):
        _check_proxy_refusals(self, INVALID)

    def test_a_validator_blind_to_proxies_fails_the_check(self):
        blind = {
            "ansible.builtin.assert": {
                "that": ["INCUS_INSTANCES | incus_instance_errors | length == 0"]
            }
        }
        with self.assertRaises(AssertionError):
            _check_proxy_refusals(self, blind)

    def test_the_renderer_raises_on_each_invalid_proxy(self):
        for case, proxies in INVALID_PROXIES.items():
            with self.subTest(case), self.assertRaises(AnsibleFilterError):
                PROXY_FILTERS.incus_proxy_devices(
                    "pi", _container(devices={"proxy": proxies})
                )

    def test_valid_proxies_pass(self):
        instances = {
            "pi": _container(devices={"proxy": [WEB, DNS]}),
            "cam": _container(
                ipv4=OTHER_IP,
                devices={"proxy": [{**DNS, "listen": "udp:0.0.0.0:8080"}]},
            ),
            "vm": _vm(ipv4="192.168.244.12"),
        }
        self.assertTrue(holds(INVALID, {"INCUS_INSTANCES": instances}))

    def test_a_redeploy_puts_nothing(self):
        padded = _container(devices={"proxy": [{**WEB, "listen": "tcp:0.0.0.0:08080"}]})
        devices, _ = _applied(padded)
        self.assertEqual(devices["proxy0"], {"type": "proxy", **WEB})
        config = INSTANCE_FILTERS.incus_instance_config("pi", padded)
        current = {"name": "pi", "profiles": [], "config": config, "devices": devices}
        self.assertEqual(
            INSTANCE_FILTERS.incus_instance_wanted(current, config, devices), current
        )


class TestInstanceRecords(unittest.TestCase):
    def test_a_record_carries_each_field_the_cli_test_reads(self):
        declared = _container(devices={"gpu": "true", "usb": ["046d:0825"]})
        record = INSTANCE_FILTERS.incus_instance_records({"pi": declared})
        name, kind, cpu, memory, autostart, gpu, usb, unix_char, image = record.split(
            "|"
        )
        self.assertEqual(
            (name, kind, cpu, memory, autostart, gpu, usb, unix_char, image),
            (
                "pi",
                "container",
                "2",
                "4GiB",
                "true",
                "true",
                "046d:0825",
                "",
                "images:debian/13",
            ),
        )
        two = INSTANCE_FILTERS.incus_instance_records(
            {"pi": declared, "vm": _vm(ipv4=OTHER_IP)}
        )
        self.assertEqual(len(two.split(" ")), 2)


if __name__ == "__main__":
    unittest.main()
