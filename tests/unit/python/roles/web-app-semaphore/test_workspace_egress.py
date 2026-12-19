# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/meta/services.yml roles/web-svc-seaweedfs/meta/services.yml
from __future__ import annotations

import ipaddress
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from urllib.parse import urlsplit

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
from jinja2 import Environment, select_autoescape

from plugins.lookup.node_hosts import SWARM_GROUP
from plugins.lookup.node_hosts import LookupModule as NodeHosts
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.networks.reachability import network, network_of
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from .test_export_config import EMAIL, VARS, _Stub, stubbed, templar

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
WORKSPACE_PY = ROLE / "files" / "python" / "workspace.py"
TEMPLATES = ROLE / "templates" / "workspace"
PLAYWRIGHT_ENV = ROLE / "templates" / "playwright.env.j2"
RUNNER_TASKS = ROLE / "tasks" / "utils" / "runner.yml"
EXPORT_EGRESS_STAGE = "🧱 Stage the egress proxy of the export runner"
HOST_ADDRESSES = "SEMAPHORE_WORKSPACE_HOST_ADDRESSES_JSON"
VOLUMES = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))
HOSTS_FILE = VOLUMES["semaphore_egress_hosts"]["mounts"][0]["target"]
PLATFORM = [
    {"host": "semaphore.example.org", "port": 443, "connect": True},
    {"host": "git.example.org", "port": 2201, "connect": True},
]
CLOSED = ["127.0.0.0/8", "169.254.0.0/16", "fe80::/10", "192.0.2.1"]
PUBLIC = "93.184.216.34"
LOOPBACK_PIN = "127.0.0.1 localhost"
NODES = {
    "manager": {
        "all_ipv4_addresses": ["192.0.2.10", "172.17.0.1"],
        "all_ipv6_addresses": ["2001:db8::10"],
    },
    "worker": {
        "all_ipv4_addresses": ["192.0.2.20", "172.17.0.1"],
        "all_ipv6_addresses": ["2001:db8::20"],
    },
}


def load(path, name):
    spec = spec_from_file_location(name, str(path))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def render(name, targets, platform=PLATFORM):
    """Args:
    name: ``squid.conf`` or ``hosts``.
    targets: the pinned targets.
    platform: the platform services the proxy lets through.

    Returns:
        The rendered file.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    return environment.from_string(read_text(str(TEMPLATES / f"{name}.j2"))).render(
        semaphore_workspace_platform=platform,
        semaphore_workspace_targets=targets,
        semaphore_workspace_closed=CLOSED,
        SEMAPHORE_EGRESS_HOSTS_FILE=HOSTS_FILE,
    )


def written_hosts(targets, source=None, pins=()):
    """Args:
    targets: the pinned targets.
    source: the template text, that of ``templates/workspace/hosts.j2`` when None.
    pins: the ``name:address`` pins of the onion platform hosts.

    Returns:
        The hosts file as the Ansible template module writes it, whose block
        tags swallow their newline.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False), trim_blocks=True
    )
    if source is None:
        source = read_text(str(TEMPLATES / "hosts.j2"))
    return environment.from_string(source).render(
        semaphore_workspace_targets=targets, semaphore_workspace_pins=list(pins)
    )


def swarm_config_findings(content):
    """Args:
    content: a file a swarm stack mounts as a config.

    Returns:
        Why ``docker stack deploy`` refuses to create the config.
    """
    size = len(content.encode("utf-8"))
    return [] if 0 < size < 1024000 else [f"config data of {size} bytes"]


def export_egress(declared=None):
    """Args:
    declared: ``SEMAPHORE_EXPORT_EGRESS`` as declared, that of ``vars/main.yml`` when None.

    Returns:
        ``(egress, variables)``: the rendered egress list of the export runner
        as ``(host, port)`` pairs and the rendered ``SEMAPHORE_EXPORT_VARIABLES``.
    """
    engine, stubs = templar()
    with stubbed(stubs):
        egress = engine.template(
            engine.available_variables["SEMAPHORE_EXPORT_EGRESS"]
            if declared is None
            else declared
        )
        variables = engine.template(
            engine.available_variables["SEMAPHORE_EXPORT_VARIABLES"]
        )
    return [(pair["host"], int(pair["port"])) for pair in egress], variables


def onion_export_egress():
    """Returns:
    The rendered ``SEMAPHORE_EXPORT_EGRESS`` on a node whose OpenBao and S3
    endpoint are onions while the issuer stays an https origin, answered by
    a ``tls`` lookup that, like the real one, hands out an ``http://`` origin
    wherever the network terminates no TLS.
    """

    def tls(term, want):
        host = term if "." in term else f"{term}.node.onion"
        scheme = "https" if network(network_of(host)).tls else "http"
        return {"url.origin": f"{scheme}://{host}"}[want]

    engine, stubs = templar()
    onion = {
        **stubs,
        "domain": _Stub(lambda app: f"{app}.node.onion"),
        "tls": _Stub(tls),
    }
    with stubbed(onion):
        return engine.template(engine.available_variables["SEMAPHORE_EXPORT_EGRESS"])


def export_egress_findings(egress, variables):
    """Args:
    egress: the egress list of the export runner as ``(host, port)`` pairs.
    variables: the rendered ``SEMAPHORE_EXPORT_VARIABLES``.

    Returns:
        Every service of OpenBao, Keycloak, the S3 endpoint and the mail relay
        the list lacks, and every pair it names beyond them.
    """
    services = {
        "OpenBao": variables["BAO_ADDR"],
        "Keycloak": variables["EXPORT_KEYCLOAK_URL"],
        "the S3 endpoint": variables["EXPORT_S3_ENDPOINT"],
    }
    allowed = {
        name: (parts.hostname, parts.port or 443)
        for name, parts in ((n, urlsplit(url)) for n, url in services.items())
    }
    allowed["the mail relay"] = (
        variables["EXPORT_MAIL_HOST"],
        int(variables["EXPORT_MAIL_PORT"]),
    )
    findings = [
        f"{name} is missing" for name, pair in allowed.items() if pair not in egress
    ]
    findings += [
        f"{host}:{port} is no export service"
        for host, port in egress
        if (host, port) not in allowed.values()
    ]
    return findings


def export_proxy(declared=None):
    """Args:
    declared: ``SEMAPHORE_EXPORT_PROXY`` as declared, that of ``vars/main.yml`` when None.

    Returns:
        ``(pairs, allowed)``: the rendered proxy list of the export runner and
        the task endpoints of ``SEMAPHORE_EXPORT_EGRESS`` it must hold,
        each as ``(host, port)``.
    """
    engine, stubs = templar()
    variables = engine.available_variables
    with stubbed(stubs):
        pairs = engine.template(
            variables["SEMAPHORE_EXPORT_PROXY"]
            if declared is None
            else trust_as_template(declared)
        )
    egress, _ = export_egress()
    return [(pair["host"], int(pair["port"])) for pair in pairs], egress


def export_proxy_findings(pairs, allowed):
    """Args:
    pairs: see :func:`export_proxy`.
    allowed: see :func:`export_proxy`.

    Returns:
        Every allowed pair the list lacks and every pair it names beyond them.
    """
    return [
        f"{host}:{port} is missing"
        for host, port in allowed
        if (host, port) not in pairs
    ] + [
        f"{host}:{port} is no export pair"
        for host, port in pairs
        if (host, port) not in allowed
    ]


def egress_closed(host, nodes, declared=None):
    """Args:
    host: the inventory host the render runs on.
    nodes: the hosts of the swarm group, none outside swarm.
    declared: ``SEMAPHORE_EGRESS_CLOSED`` as declared, that of ``vars/main.yml`` when None.

    Returns:
        The closed list the egress proxy of a workspace or of the export runner
        gets when *host* renders it.
    """
    engine, stubs = templar()
    variables = {
        **engine.available_variables,
        "inventory_hostname": host,
        "groups": {SWARM_GROUP: list(nodes)} if nodes else {},
        "hostvars": {name: {"ansible_facts": facts} for name, facts in NODES.items()},
        "ansible_facts": NODES[host],
    }
    engine = Templar(loader=DataLoader(), variables=variables)
    with stubbed({**stubs, "node_hosts": NodeHosts()}):
        return engine.template(
            variables["SEMAPHORE_EGRESS_CLOSED"]
            if declared is None
            else trust_as_template(declared)
        )


def host_addresses_line():
    """Returns:
    The ``HOST_ADDRESSES`` line of ``templates/playwright.env.j2``.
    """
    return next(
        entry
        for entry in read_text(str(PLAYWRIGHT_ENV)).splitlines()
        if entry.startswith(f"{HOST_ADDRESSES}=")
    )


def host_address_findings(line=None):
    """Args:
    line: the env line to render, that of ``templates/playwright.env.j2`` when None.

    Returns:
        Every address of ``NODES`` a render on one node of the two-node swarm
        leaves unprobed, every probed address the egress proxy leaves open,
        and every render that probes an address twice.
    """
    addresses = {
        address
        for facts in NODES.values()
        for family in ("all_ipv4_addresses", "all_ipv6_addresses")
        for address in facts[family]
    }
    findings = []
    for host in NODES:
        probed = probed_host_addresses(host, line=line)
        findings += [
            f"a render on {host} leaves {address} unprobed"
            for address in sorted(addresses - set(probed))
        ]
        findings += [
            f"a render on {host} probes {address}, which the proxy leaves open"
            for address in sorted(set(probed) - set(egress_closed(host, NODES)))
        ]
        if len(probed) != len(set(probed)):
            findings.append(f"a render on {host} probes an address twice")
    return findings


def probed_host_addresses(host, enabled=True, line=None):
    """Args:
    host: the inventory host the Playwright env renders on.
    enabled: ``SEMAPHORE_WORKSPACES_ENABLED``.
    line: the env line to render, that of ``templates/playwright.env.j2`` when None.

    Returns:
        The host addresses the egress spec probes as closed, rendered on a
        node of the two-node swarm of ``NODES``.
    """
    if line is None:
        line = host_addresses_line()
    expression = line.partition("=")[2].removesuffix(" | to_json | dotenv_quote }}")
    variables = {
        "inventory_hostname": host,
        "groups": {SWARM_GROUP: list(NODES)},
        "hostvars": {name: {"ansible_facts": facts} for name, facts in NODES.items()},
        "SEMAPHORE_WORKSPACES_ENABLED": enabled,
    }
    engine = Templar(loader=DataLoader(), variables=variables)
    with stubbed({"node_hosts": NodeHosts()}):
        return engine.template(trust_as_template(f"{expression} }}}}"))


def closed_findings(declared=None):
    """Args:
    declared: see :func:`egress_closed`.

    Returns:
        Every node address a render on one node of a two-node swarm leaves
        open, and every closed range of ``SEMAPHORE_WORKSPACE_CLOSED`` it drops.
    """
    ranges = templar()[0].available_variables["SEMAPHORE_WORKSPACE_CLOSED"]
    addresses = {
        address
        for facts in NODES.values()
        for family in ("all_ipv4_addresses", "all_ipv6_addresses")
        for address in facts[family]
    }
    findings = []
    for host in NODES:
        closed = set(egress_closed(host, NODES, declared))
        findings += [
            f"a render on {host} leaves {address} open"
            for address in sorted((addresses | set(ranges)) - closed)
        ]
    return findings


def runner_tasks():
    """Returns:
    The tasks of ``tasks/utils/runner.yml``.
    """
    return DataLoader().load_from_file(str(RUNNER_TASKS), trusted_as_template=True)


def refreshes_node_addresses(task):
    """Args:
    task: one task of ``tasks/utils/runner.yml``.

    Returns:
        Whether it gathers the network facts of every node into that node.
    """
    setup = task.get("ansible.builtin.setup")
    return (
        isinstance(setup, dict)
        and "network" in setup["gather_subset"]
        and task.get("delegate_facts") is True
        and "node_hosts" in str(task["loop"])
    )


def refresh_findings(tasks=None):
    """Args:
    tasks: the runner tasks, those of :func:`runner_tasks` when None.

    Returns:
        The export egress render when no task before it refreshes the node
        addresses, so it reads the facts of the play start, gathered before
        the deploy installs ``ip`` and starts the bridges.
    """
    if tasks is None:
        tasks = runner_tasks()
    render = [task["name"] for task in tasks].index(EXPORT_EGRESS_STAGE)
    if any(refreshes_node_addresses(task) for task in tasks[:render]):
        return []
    return [f"'{EXPORT_EGRESS_STAGE}' reads the node addresses of the play start"]


def connect_pairs(config, method="CONNECT"):
    """Args:
    config: a rendered ``squid.conf``.
    method: ``CONNECT`` for the tunnelled pairs, ``!CONNECT`` for the
        plain-http ones.

    Returns:
        The ``(host, port)`` pairs its platform rules let through that way.
    """
    lines = config.splitlines()
    hosts = {
        line.split()[1]: line.split()[3]
        for line in lines
        if line.startswith("acl platform_") and " dstdomain " in line
    }
    ports = {
        line.split()[1]: int(line.split()[3])
        for line in lines
        if line.startswith("acl platform_") and " port " in line
    }
    return [
        (hosts[rule.split()[3]], ports[rule.split()[4]])
        for rule in lines
        if rule.startswith(f"http_access allow {method} platform_")
    ]


def order_findings(config):
    """Args:
    config: a rendered ``squid.conf``.

    Returns:
        Why a target could reach a closed range or an unlisted pair.
    """
    rules = [line for line in config.splitlines() if line.startswith("http_access")]
    closed = (
        rules.index("http_access deny closed")
        if "http_access deny closed" in rules
        else None
    )
    findings = []
    if closed is None:
        findings.append("no rule denies the closed ranges")
    elif any("target_" in rule for rule in rules[:closed]):
        findings.append("a target is allowed before the closed ranges are denied")
    if rules[-1:] != ["http_access deny all"]:
        findings.append("the last rule does not deny every other target")
    return findings


class TestWorkspaceEgress(unittest.TestCase):
    def setUp(self):
        self.workspace = load(WORKSPACE_PY, "semaphore_workspace_egress")

    def pin(self, address, private=()):
        return self.workspace.pin_targets(
            [("target.example.org", 22)], list(private), lambda host: address
        )

    def test_apply_pins_target_addresses(self):
        pinned = self.pin(PUBLIC)
        self.assertEqual(
            pinned, [{"host": "target.example.org", "port": 22, "address": PUBLIC}]
        )
        self.assertIn(
            f"acl target_1_address dst {PUBLIC}", render("squid.conf", pinned)
        )
        self.assertEqual(
            written_hosts(pinned).splitlines(),
            [LOOPBACK_PIN, f"{PUBLIC} target.example.org"],
        )

    def test_the_onion_platform_pins_reach_the_hosts_file_the_proxy_reads(self):
        pinned = self.pin(PUBLIC)
        self.assertEqual(
            written_hosts(pinned, pins=["openbao.node.onion:172.17.0.1"]).splitlines(),
            [
                LOOPBACK_PIN,
                "172.17.0.1 openbao.node.onion",
                f"{PUBLIC} target.example.org",
            ],
        )

    def test_the_export_egress_hosts_file_is_a_valid_swarm_config(self):
        self.assertEqual(swarm_config_findings(written_hosts([])), [])
        self.assertEqual(written_hosts([]).splitlines(), [LOOPBACK_PIN])

    def test_the_fixed_pin_points_into_a_range_the_proxy_closes(self):
        address = ipaddress.ip_address(LOOPBACK_PIN.split(maxsplit=1)[0])
        ranges = templar()[0].available_variables["SEMAPHORE_WORKSPACE_CLOSED"]
        self.assertTrue(
            any(address in ipaddress.ip_network(entry) for entry in ranges), ranges
        )

    def test_negative_control_a_hosts_file_without_the_pin_is_refused_by_swarm(self):
        source = read_text(str(TEMPLATES / "hosts.j2"))
        unpinned = source.replace(f"{LOOPBACK_PIN}\n", "")
        self.assertNotEqual(unpinned, source)
        self.assertEqual(
            swarm_config_findings(written_hosts([], unpinned)),
            ["config data of 0 bytes"],
        )

    def test_apply_refuses_a_target_in_a_closed_range(self):
        for address, private in (
            ("169.254.169.254", ["169.254.0.0/16"]),
            ("127.0.0.1", ["127.0.0.0/8"]),
            ("::1", []),
            ("10.0.0.5", []),
        ):
            with self.subTest(address), self.assertRaises(self.workspace.RefusalError):
                self.pin(address, private)

    def test_a_private_target_needs_its_network_listed(self):
        self.assertEqual(
            self.pin("10.0.0.5", ["10.0.0.0/24"])[0]["address"], "10.0.0.5"
        )

    def test_the_proxy_denies_closed_ranges_before_any_target(self):
        config = render("squid.conf", self.pin(PUBLIC))
        self.assertEqual(order_findings(config), [])
        self.assertIn(
            "acl closed dst 127.0.0.0/8 169.254.0.0/16 fe80::/10 192.0.2.1", config
        )

    def test_negative_control_a_target_before_the_closed_deny_is_reported(self):
        config = render("squid.conf", self.pin(PUBLIC))
        rules = config.splitlines()
        target = next(
            line
            for line in rules
            if line.startswith("http_access allow CONNECT target_")
        )
        rules.remove(target)
        rules.insert(rules.index("http_access deny closed"), target)
        self.assertEqual(
            order_findings("\n".join(rules)),
            ["a target is allowed before the closed ranges are denied"],
        )

    def test_the_proxy_reads_the_hosts_file_where_the_egress_mounts_it(self):
        self.assertIn(f"hosts_file {HOSTS_FILE}\n", render("squid.conf", []))

    def test_an_empty_target_list_leaves_the_platform_services_only(self):
        config = render("squid.conf", [])
        allowed = [
            line for line in config.splitlines() if line.startswith("http_access allow")
        ]
        self.assertEqual(len(allowed), len(PLATFORM))
        self.assertEqual(order_findings(config), [])

    def test_the_export_runner_egress_list(self):
        egress, variables = export_egress()
        self.assertEqual(export_egress_findings(egress, variables), [])
        self.assertEqual(len(egress), 4)
        self.assertIn((EMAIL["host"], EMAIL["port"]), egress)
        self.assertIn(("auth.example.org", 443), egress)
        config = render(
            "squid.conf",
            [],
            platform=[{"host": h, "port": p, "connect": True} for h, p in egress],
        )
        self.assertEqual(connect_pairs(config), egress)
        self.assertEqual(order_findings(config), [])

    def test_onion_origins_are_let_through_as_plain_http_only(self):
        config = render("squid.conf", [], platform=onion_export_egress())
        onions = [
            ("web-app-openbao.node.onion", 80),
            ("web-svc-seaweedfs.node.onion", 80),
        ]
        self.assertEqual(connect_pairs(config, "!CONNECT"), onions)
        self.assertEqual(
            connect_pairs(config),
            [("auth.example.org", 443), (EMAIL["host"], EMAIL["port"])],
        )
        self.assertEqual(order_findings(config), [])

    def test_negative_control_an_unlisted_export_service_is_reported(self):
        declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
        gitea = declared["SEMAPHORE_WORKSPACE_PLATFORM"][1]
        self.assertIn("web-app-gitea", gitea["host"])
        egress, variables = export_egress(declared["SEMAPHORE_EXPORT_EGRESS"] + [gitea])
        self.assertEqual(
            export_egress_findings(egress, variables),
            ["web-app-gitea.example.org:443 is no export service"],
        )

    def test_negative_control_a_missing_export_service_is_reported(self):
        declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)[
            "SEMAPHORE_EXPORT_EGRESS"
        ]
        relay = [pair for pair in declared if "EXPORT_MAIL_HOST" not in pair["host"]]
        self.assertEqual(len(relay), len(declared) - 1)
        egress, variables = export_egress(relay)
        self.assertEqual(
            export_egress_findings(egress, variables), ["the mail relay is missing"]
        )

    def test_the_export_proxy_lets_through_exactly_the_tasks(self):
        pairs, allowed = export_proxy()
        self.assertTrue(allowed)
        self.assertEqual(export_proxy_findings(pairs, allowed), [])
        self.assertNotIn(("web-app-semaphore.example.org", 443), pairs)
        config = render(
            "squid.conf",
            [],
            platform=[{"host": h, "port": p, "connect": True} for h, p in pairs],
        )
        self.assertEqual(connect_pairs(config), pairs)
        self.assertEqual(order_findings(config), [])

    def test_negative_control_an_extra_proxy_pair_is_reported(self):
        declared = DataLoader().load_from_file(str(VARS), trusted_as_template=True)
        planted = declared["SEMAPHORE_EXPORT_PROXY"].replace(
            "SEMAPHORE_EXPORT_EGRESS",
            "SEMAPHORE_EXPORT_EGRESS + [SEMAPHORE_WORKSPACE_PLATFORM[1]]",
        )
        self.assertNotEqual(planted, declared["SEMAPHORE_EXPORT_PROXY"])
        pairs, allowed = export_proxy(planted)
        self.assertEqual(
            export_proxy_findings(pairs, allowed),
            ["web-app-gitea.example.org:443 is no export pair"],
        )

    def test_negative_control_a_proxy_list_with_the_server_is_reported(self):
        pairs, allowed = export_proxy(
            "{{ SEMAPHORE_EXPORT_EGRESS + [{'host': SEMAPHORE_WEB_ROOT"
            " | urlsplit('hostname'), 'port': 443}] }}"
        )
        self.assertEqual(
            export_proxy_findings(pairs, allowed),
            ["web-app-semaphore.example.org:443 is no export pair"],
        )

    def test_every_render_closes_the_addresses_of_every_swarm_node(self):
        self.assertEqual(closed_findings(), [])
        self.assertEqual(
            egress_closed("manager", NODES), egress_closed("worker", NODES)
        )

    def test_outside_swarm_the_render_closes_its_own_host(self):
        closed = egress_closed("manager", {})
        self.assertIn("192.0.2.10", closed)
        self.assertIn("2001:db8::10", closed)
        self.assertNotIn("192.0.2.20", closed)
        self.assertEqual(len(closed), len(set(closed)))

    def test_negative_control_the_render_hosts_own_facts_leave_a_node_open(self):
        planted = (
            "{{ SEMAPHORE_WORKSPACE_CLOSED + ansible_facts.all_ipv4_addresses"
            " + ansible_facts.all_ipv6_addresses }}"
        )
        self.assertEqual(
            closed_findings(planted),
            [
                "a render on manager leaves 192.0.2.20 open",
                "a render on manager leaves 2001:db8::20 open",
                "a render on worker leaves 192.0.2.10 open",
                "a render on worker leaves 2001:db8::10 open",
            ],
        )

    def test_the_export_egress_closes_freshly_gathered_node_addresses(self):
        self.assertEqual(refresh_findings(), [])

    def test_negative_control_an_export_egress_on_play_start_facts_is_reported(self):
        tasks = runner_tasks()
        planted = [task for task in tasks if not refreshes_node_addresses(task)]
        self.assertEqual(len(planted), len(tasks) - 1)
        self.assertEqual(
            refresh_findings(planted),
            [f"'{EXPORT_EGRESS_STAGE}' reads the node addresses of the play start"],
        )

    def test_the_spec_probes_every_node_address_the_proxy_closes(self):
        self.assertEqual(host_address_findings(), [])
        self.assertEqual(probed_host_addresses("manager", enabled=False), [])

    def test_negative_control_an_ipv4_only_probe_list_misses_the_ipv6_addresses(self):
        line = host_addresses_line()
        planted = line.replace("all_ipv6_addresses", "all_ipv4_addresses")
        self.assertNotEqual(planted, line)
        self.assertEqual(
            host_address_findings(planted),
            [
                "a render on manager leaves 2001:db8::10 unprobed",
                "a render on manager leaves 2001:db8::20 unprobed",
                "a render on worker leaves 2001:db8::10 unprobed",
                "a render on worker leaves 2001:db8::20 unprobed",
            ],
        )

    def test_the_templates_get_the_targets_as_pairs(self):
        filters = load(
            ROLE / "filter_plugins" / "semaphore_workspace.py", "semaphore_filters_env"
        )
        self.assertEqual(
            filters.semaphore_targets_env(
                [
                    {"host": "203.0.113.10", "port": 22},
                    {"host": "2001:db8::1", "port": 2222},
                ]
            ),
            "203.0.113.10:22,[2001:db8::1]:2222",
        )
        self.assertEqual(filters.semaphore_targets_env([]), "")


if __name__ == "__main__":
    unittest.main()
