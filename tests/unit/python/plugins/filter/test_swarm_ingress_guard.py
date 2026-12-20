# covers: roles/svc-swarm-node/tasks/utils/ingress_guard/read.yml
import ipaddress
import shlex
import unittest
from itertools import pairwise

import jinja2
from ansible.errors import AnsibleFilterError

from plugins.filter.swarm_ingress_guard import (
    FilterModule,
    swarm_access_ports,
    swarm_ingress_guarded,
    swarm_ingress_published,
    swarm_ingress_sections,
    swarm_node_addresses,
    swarm_onion_guarded,
    swarm_public_ports,
)
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_ROUTES

READ_TASK = PROJECT_ROOT / "roles/svc-swarm-node/tasks/utils/ingress_guard/read.yml"


class TestSwarmIngressSections(unittest.TestCase):
    def test_the_read_task_prints_exactly_the_tags_the_filter_splits(self):
        (task,) = load_yaml_any(str(READ_TASK))
        words = shlex.split(task["ansible.builtin.shell"])
        tags = {
            value.split()[0]
            for option, value in pairwise(words)
            if option == "--format"
        }
        self.assertEqual(tags, set(swarm_ingress_sections([])))

    def test_splits_the_one_read_into_service_and_node_lines(self):
        ports = '[{"Protocol":"tcp","TargetPort":5432,"PublishedPort":5432,"PublishMode":"ingress"}]'
        lines = [
            f"port {ports}",
            "port null",
            "",
            "node 10.0.0.7",
            "node fd00::2",
        ]
        self.assertEqual(
            swarm_ingress_sections(lines),
            {"port": [ports, "null"], "node": ["10.0.0.7", "fd00::2"]},
        )

    def test_feeds_the_published_and_address_filters_unchanged(self):
        ports = '[{"Protocol":"udp","TargetPort":3478,"PublishedPort":3478,"PublishMode":"ingress"}]'
        sections = swarm_ingress_sections([f"port {ports}", "node 10.0.0.3"])
        self.assertEqual(
            swarm_ingress_published(sections["port"]),
            swarm_ingress_published([ports]),
        )
        self.assertEqual(
            swarm_node_addresses(sections["node"]),
            swarm_node_addresses(["10.0.0.3"]),
        )

    def test_a_node_without_an_address_yields_no_peer(self):
        sections = swarm_ingress_sections(["node"])
        self.assertEqual(sections, {"port": [], "node": [""]})
        self.assertEqual(
            swarm_node_addresses(sections["node"]), {"ipv4": [], "ipv6": []}
        )

    def test_no_output_means_empty_sections(self):
        self.assertEqual(swarm_ingress_sections([]), {"port": [], "node": []})

    def test_refuses_an_untagged_line(self):
        with self.assertRaises(AnsibleFilterError):
            swarm_ingress_sections(["Error: This node is not a swarm manager."])

    def test_a_tagged_line_that_is_not_json_still_fails_downstream(self):
        sections = swarm_ingress_sections(["port Error: no such service"])
        with self.assertRaises(AnsibleFilterError):
            swarm_ingress_published(sections["port"])


class TestSwarmIngressPublished(unittest.TestCase):
    def test_keeps_ingress_entries_only(self):
        lines = [
            '[{"Protocol":"tcp","TargetPort":5432,"PublishedPort":5432,"PublishMode":"ingress"}]',
            '[{"Protocol":"tcp","TargetPort":80,"PublishedPort":80,"PublishMode":"host"}]',
            "null",
            (
                '[{"Protocol":"udp","TargetPort":3478,"PublishedPort":3478,"PublishMode":"ingress"},'
                '{"Protocol":"tcp","TargetPort":5000,"PublishedPort":30001,"PublishMode":"ingress"}]'
            ),
        ]
        self.assertEqual(
            swarm_ingress_published(lines),
            [
                {"protocol": "tcp", "port": 5432},
                {"protocol": "tcp", "port": 30001},
                {"protocol": "udp", "port": 3478},
            ],
        )

    def test_a_port_two_services_publish_appears_once(self):
        line = '[{"Protocol":"tcp","TargetPort":1,"PublishedPort":8080,"PublishMode":"ingress"}]'
        self.assertEqual(
            swarm_ingress_published([line, line]),
            [{"protocol": "tcp", "port": 8080}],
        )

    def test_no_output_means_no_published_port(self):
        self.assertEqual(swarm_ingress_published([]), [])

    def test_refuses_a_line_that_is_not_json(self):
        with self.assertRaises(AnsibleFilterError):
            swarm_ingress_published(["Error: no such service"])

    def test_refuses_an_unknown_protocol(self):
        line = '[{"Protocol":"sctp","TargetPort":1,"PublishedPort":9,"PublishMode":"ingress"}]'
        with self.assertRaises(AnsibleFilterError):
            swarm_ingress_published([line])


class TestSwarmPublicPorts(unittest.TestCase):
    def test_collects_single_ports_and_expands_ranges(self):
        applications = {
            "web-app-gitea": {
                "services": {"gitea": {"ports": {"public": {"ssh": 2201}}}}
            },
            "web-svc-coturn": {
                "services": {
                    "coturn": {
                        "ports": {
                            "public": {
                                "stun_turn": 3478,
                                "relay": {"start": 49160, "end": 49162},
                            }
                        }
                    }
                }
            },
            "web-app-moodle": {
                "services": {"moodle": {"ports": {"local": {"http": 8033}}}}
            },
            "svc-empty": {"services": None},
        }
        self.assertEqual(
            swarm_public_ports(applications),
            [2201, 3478, 49160, 49161, 49162],
        )


class TestSwarmIngressGuarded(unittest.TestCase):
    def test_drops_the_ports_declared_public(self):
        published = [
            {"protocol": "tcp", "port": 2201},
            {"protocol": "tcp", "port": 5432},
            {"protocol": "udp", "port": 3478},
            {"protocol": "tcp", "port": 30001},
        ]
        self.assertEqual(
            swarm_ingress_guarded(published, [2201, 3478]),
            [{"protocol": "tcp", "port": 5432}, {"protocol": "tcp", "port": 30001}],
        )


def _host(port, protocol="tcp"):
    return (
        f'[{{"Protocol":"{protocol}","TargetPort":{port},'
        f'"PublishedPort":{port},"PublishMode":"host"}}]'
    )


class TestSwarmOnionGuarded(unittest.TestCase):
    def test_keeps_a_port_a_live_service_still_publishes_in_host_mode(self):
        self.assertEqual(
            swarm_onion_guarded(
                [
                    {
                        "application": "svc-db-openldap",
                        "service": "openldap",
                        "port": 389,
                    }
                ],
                [_host(3306), _host(443), "null"],
                [443],
            ),
            [389, 3306],
        )

    def test_ingress_and_udp_entries_stay_with_the_ingress_guard(self):
        ingress = '[{"Protocol":"tcp","TargetPort":1,"PublishedPort":5432,"PublishMode":"ingress"}]'
        self.assertEqual(swarm_onion_guarded([], [ingress, _host(53, "udp")], []), [])

    def test_a_port_leaves_once_nothing_publishes_it(self):
        self.assertEqual(swarm_onion_guarded([], [], [443]), [])

    def test_refuses_a_backend_list_that_did_not_render(self):
        for backends in ("{{ hostvars[STACK_HOST]['unset'] }}", None, [{"port": 1}, 2]):
            with self.subTest(backends=backends), self.assertRaises(AnsibleFilterError):
                swarm_onion_guarded(backends, [], [])

    def test_refuses_a_read_that_is_not_json(self):
        with self.assertRaises(AnsibleFilterError):
            swarm_onion_guarded([], ["Error: no such service"], [])


class TestSwarmNodeAddresses(unittest.TestCase):
    def test_splits_by_family_and_drops_the_unspecified_address(self):
        unspecified = str(ipaddress.IPv4Address(0))
        lines = ["10.0.0.7", unspecified, "fd00::2", "10.0.0.3", "", "10.0.0.7"]
        self.assertEqual(
            swarm_node_addresses(lines),
            {"ipv4": ["10.0.0.3", "10.0.0.7"], "ipv6": ["fd00::2"]},
        )

    def test_no_output_means_no_peer(self):
        self.assertEqual(swarm_node_addresses([]), {"ipv4": [], "ipv6": []})

    def test_refuses_a_line_that_is_not_an_address(self):
        with self.assertRaises(AnsibleFilterError):
            swarm_node_addresses(["Error: This node is not a swarm manager."])


LITELLM_PORT = 8081
MESH = "10.100.0.0/16"
PEER = "10.0.0.2"
ACCESS_SOURCES = {
    "any": ["0.0.0.0/0", "::/0"],
    "mesh": [MESH],
    "lan": ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"],
    "docker": ["10.208.0.0/24"],
    "tor": [],
}
ACCESS_CLASSES = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/09_access.yml"))[
    "ACCESS_CLASSES"
]
APPLICATIONS = {
    "svc-ai-litellm": {
        "services": {"litellm": {"ports": {"local": {"http": LITELLM_PORT}}}},
        "routes": load_yaml_any(
            str(PROJECT_ROOT / "roles/svc-ai-litellm" / ROLE_FILE_META_ROUTES)
        ),
    },
    "svc-db-postgres": {
        "services": {"postgres": {"ports": {"local": {"postgres": 5432}}}}
    },
}
NFT_TEMPLATE = PROJECT_ROOT / "roles/svc-swarm-node/templates/nftables.conf.j2"


def nft_ruleset(access_ports, template_text=None) -> str:
    environment = jinja2.Environment(
        trim_blocks=True,
        undefined=jinja2.StrictUndefined,
        autoescape=jinja2.select_autoescape(default_for_string=False),
    )
    return environment.from_string(
        template_text or read_text(str(NFT_TEMPLATE))
    ).render(
        FIREWALL_TABLE="infinito_svc_swarm_node",
        SWARM_INGRESS_GUARDED_PORTS=[
            {"protocol": "tcp", "port": LITELLM_PORT},
            {"protocol": "tcp", "port": 5432},
        ],
        SWARM_INGRESS_PEER_ADDRESSES={"ipv4": [PEER], "ipv6": []},
        SWARM_ONION_GUARDED_PORTS=[],
        SWARM_ACCESS_PORTS=access_ports,
    )


def admitted_before_drop(ruleset: str, port: int, cidr: str) -> bool:
    """
    Args:
        ruleset: the rendered nft table.
        port: the published port.
        cidr: a source the accept set must hold.

    Returns:
        Whether the prerouting chain accepts ``cidr`` on ``port`` before the
        guard drop.
    """
    lines = [line.strip() for line in ruleset.splitlines()]
    accept = next(
        (i for i, line in enumerate(lines) if line.endswith(f"dport {port} accept")),
        None,
    )
    drop = next(i for i, line in enumerate(lines) if "dport @guarded_tcp drop" in line)
    set_name = lines[accept].split("@", 1)[1].split()[0] if accept is not None else ""
    in_set = (
        any(
            line.startswith("elements") and cidr in line
            for line in lines[lines.index(f"set {set_name} {{") :][:5]
        )
        if set_name
        else False
    )
    return accept is not None and accept < drop and in_set


class TestSwarmAccessPorts(unittest.TestCase):
    def test_a_classed_port_admits_its_class(self):
        ports = swarm_access_ports(APPLICATIONS, ACCESS_SOURCES, ACCESS_CLASSES)
        self.assertEqual(
            ports,
            [
                {
                    "protocol": "tcp",
                    "port": LITELLM_PORT,
                    "ipv4": [MESH, "10.208.0.0/24"],
                    "ipv6": [],
                }
            ],
        )
        self.assertTrue(admitted_before_drop(nft_ruleset(ports), LITELLM_PORT, MESH))

    def test_an_unclassed_port_admits_only_peers(self):
        ruleset = nft_ruleset(
            swarm_access_ports(APPLICATIONS, ACCESS_SOURCES, ACCESS_CLASSES)
        )
        self.assertFalse(
            any(
                line.strip().endswith("dport 5432 accept")
                for line in ruleset.splitlines()
            )
        )
        self.assertIn(f"elements = {{ {PEER} }}", ruleset)

    def test_the_accept_precedes_the_drop(self):
        ports = swarm_access_ports(APPLICATIONS, ACCESS_SOURCES, ACCESS_CLASSES)
        self.assertTrue(admitted_before_drop(nft_ruleset(ports), LITELLM_PORT, MESH))

    def test_the_order_check_catches_an_accept_after_the_drop(self):
        text = read_text(str(NFT_TEMPLATE))
        accept_loop = text[
            text.index(
                "{% for access_port in SWARM_ACCESS_PORTS %}\n{% for family, match"
            ) :
        ]
        accept_loop = accept_loop[
            : accept_loop.index("{% endfor %}\n{% endfor %}\n")
            + len("{% endfor %}\n{% endfor %}\n")
        ]
        moved = text.replace(accept_loop, "").replace("  }\n}", accept_loop + "  }\n}")
        self.assertNotEqual(moved, text)
        ports = swarm_access_ports(APPLICATIONS, ACCESS_SOURCES, ACCESS_CLASSES)
        self.assertFalse(
            admitted_before_drop(nft_ruleset(ports, moved), LITELLM_PORT, MESH)
        )

    def test_an_unknown_class_fails_the_filter(self):
        broken = {
            "svc-ai-litellm": {
                **APPLICATIONS["svc-ai-litellm"],
                "routes": {"ports": {"litellm": {"http": "ops"}}},
            }
        }
        with self.assertRaises(AnsibleFilterError):
            swarm_access_ports(broken, ACCESS_SOURCES, ACCESS_CLASSES)


class TestFilterModule(unittest.TestCase):
    def test_registers_the_seven_filters(self):
        self.assertEqual(
            set(FilterModule().filters()),
            {
                "swarm_access_ports",
                "swarm_ingress_sections",
                "swarm_ingress_published",
                "swarm_public_ports",
                "swarm_ingress_guarded",
                "swarm_onion_guarded",
                "swarm_node_addresses",
            },
        )


if __name__ == "__main__":
    unittest.main()
