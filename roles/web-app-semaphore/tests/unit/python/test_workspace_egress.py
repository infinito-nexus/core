# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/meta/services.yml roles/web-svc-seaweedfs/meta/services.yml
from __future__ import annotations

import ipaddress
import re
import shlex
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
EGRESS_VARIABLES = load_yaml_str(read_text(str(VARS)))
EGRESS_DOCKERFILE = ROLE / "files" / "egress" / "Dockerfile"
SNI_HELPER = EGRESS_VARIABLES["SEMAPHORE_EGRESS_SNI_HELPER"]
PLATFORM = [
    {"host": "semaphore.example.org", "port": 443, "mode": "tls"},
    {"host": "git.example.org", "port": 443, "mode": "tls"},
    {"host": "git.example.org", "port": 2201, "mode": "tunnel"},
]
SERVED_ELSEWHERE = "internal.example.org"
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


def render(name, targets, platform=PLATFORM, closed=None):
    """Args:
    name: ``squid.conf`` or ``hosts``.
    targets: the pinned targets.
    platform: the platform services the proxy lets through.
    closed: the addresses the proxy never lets through, ``CLOSED`` when None.

    Returns:
        The rendered file.
    """
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    return environment.from_string(read_text(str(TEMPLATES / f"{name}.j2"))).render(
        semaphore_workspace_platform=platform,
        semaphore_workspace_targets=targets,
        semaphore_workspace_closed=CLOSED if closed is None else closed,
        SEMAPHORE_EGRESS_HOSTS_FILE=HOSTS_FILE,
        SEMAPHORE_EGRESS_TLS_CERT=EGRESS_VARIABLES["SEMAPHORE_EGRESS_TLS_CERT"],
        SEMAPHORE_EGRESS_TLS_KEY=EGRESS_VARIABLES["SEMAPHORE_EGRESS_TLS_KEY"],
        SEMAPHORE_EGRESS_SNI_HELPER=SNI_HELPER,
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
        line.split()[1]: line.split()[-1]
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


def named_lines(config, keyword):
    """
    Args:
        config: a rendered ``squid.conf``.
        keyword: a directive whose first value is a name, such as ``acl``.

    Returns:
        ``{name: the fields after it}`` of every line of that directive.
    """
    lines = (line.split() for line in config.splitlines())
    return {fields[1]: fields[2:] for fields in lines if fields[:1] == [keyword]}


def admits_reverse_name(config, host, port):
    """
    Args:
        config: a rendered ``squid.conf``.
        host: the reverse DNS name of the address a ``CONNECT`` request names.
        port: the port of the request.

    Returns:
        Whether a platform rule admits the request. Squid looks the reverse
        name of an address up for a ``dstdomain`` ACL without ``-n``, and the
        owner of the address chooses that name.
    """
    lines = [line.split() for line in config.splitlines()]
    acls = named_lines(config, "acl")

    def matches(name):
        kind, *values = acls[name]
        return {
            "dstdomain": host in values and "-n" not in values,
            "port": str(port) in values,
        }[kind]

    return any(
        all(matches(name) for name in fields[3:])
        for fields in lines
        if fields[:3] == ["http_access", "allow", "CONNECT"]
        and fields[-1].startswith("platform_")
    )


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


def port_findings(config):
    """
    Args:
        config: a rendered ``squid.conf``.

    Returns:
        Every ``ssl-bump`` port a runner reaches: Squid answers a ``CONNECT``
        its ``http_access`` rules deny with ``200`` there.
    """
    return [
        f"http_port {line.split()[1]} answers a refused CONNECT with 200"
        for line in config.splitlines()
        if line.startswith("http_port ")
        and "ssl-bump" in line.split()
        and not line.split()[1].startswith("127.0.0.1:")
    ]


def peer_findings(config):
    """
    Args:
        config: a rendered ``squid.conf``.

    Returns:
        Every peer on a port of the same Squid that is probed only once: Squid
        probes before it listens, so it is dead until a first tunnel failed.
    """
    tries = re.search(r"(?m)^connect_retries (\d+)$", config)
    if tries and int(tries[1]) > 1:
        return []
    ports = named_lines(config, "http_port")
    return [
        f"cache_peer {host}:{port} is dead until a tunnel failed"
        for host, (_, port, *_) in named_lines(config, "cache_peer").items()
        if f"{host}:{port}" in ports
    ]


def reads_client_hello(config, host, port):
    """
    Args:
        config: a rendered ``squid.conf``.
        host: the host of the ``CONNECT`` request a runner sends.
        port: its port.

    Returns:
        Whether Squid hands the tunnel to its inner ``ssl-bump`` port, which
        takes a ``cache_peer_access`` and a ``never_direct`` rule: without the
        first the peer is no way out, without the second Squid goes direct.
    """
    lines = [line.split() for line in config.splitlines()]
    acls = named_lines(config, "acl")

    def matches(reference):
        name = reference.removeprefix("!")
        kind, *values = acls[name]
        hit = {
            "method": "CONNECT" in values,
            "myportname": False,
            "dstdomain": host in values,
            "port": str(port) in values,
        }[kind]
        return hit != reference.startswith("!")

    def allowed(prefix):
        return any(
            all(matches(reference) for reference in fields[len(prefix) :])
            for fields in lines
            if fields[: len(prefix)] == prefix
        )

    return allowed(["cache_peer_access", "sni_check", "allow"]) and allowed(
        ["never_direct", "allow"]
    )


def bump_action(config, host, port, sni):
    """
    Args:
        config: a rendered ``squid.conf``.
        host: the host of the ``CONNECT`` request.
        port: its port.
        sni: the server name of the TLS client hello inside the tunnel, None
            for a client hello without one or a protocol that sends none.

    Returns:
        What Squid does with the tunnel, ``splice`` or ``terminate``: a
        tunnel the inner port never sees is spliced, for the others counts
        the first matching ``ssl_bump`` rule of step 1, after a ``peek``
        the first matching rule of step 2. Where no rule matches Squid
        splices, as it does without any ``ssl_bump`` rule. ``ssl::server_name``
        falls back to the ``CONNECT`` host before step 2 and wherever the
        client hello names no SNI, as Squid's ``src/acl/ServerName.cc`` does
        even under ``--client-requested``; an ``external`` ACL of the
        ``SEMAPHORE_EGRESS_SNI_HELPER`` matches only from step 2 on and only
        for a client hello that names a server.
    """
    if not reads_client_hello(config, host, port):
        return "splice"
    acls = named_lines(config, "acl")
    helpers = named_lines(config, "external_acl_type")
    rules = [rule.split() for rule in re.findall(r"(?m)^ssl_bump (.+)$", config)]

    def matches(reference, step):
        name = reference.removeprefix("!")
        kind, *values = ["all"] if name == "all" else acls[name]
        names = [value for value in values if not value.startswith("-")]
        helper = helpers.get(names[0]) if names else None
        hit = {
            "all": True,
            "at_step": names == [f"SslBump{step}"],
            "dstdomain": host in names,
            "port": str(port) in names,
            "ssl::server_name": (sni if step == 2 and sni else host) in names,
            "external": helper == ["%ssl::>sni", SNI_HELPER]
            and step == 2
            and sni is not None,
        }[kind]
        return hit != reference.startswith("!")

    action = "splice"
    for step in (1, 2):
        action = next(
            (
                rule[0]
                for rule in rules
                if all(matches(reference, step) for reference in rule[1:])
            ),
            "splice",
        )
        if action != "peek":
            return action
    return action


def sni_findings(config, platform):
    """
    Args:
        config: a rendered ``squid.conf``.
        platform: the platform services it was rendered for.

    Returns:
        Every tunnel to a ``tls`` pair Squid splices although the client hello
        names no SNI, another host the front proxy serves or another platform
        host, every such tunnel naming the pair's own host it does not splice,
        and every ``tunnel`` pair it does not splice unread.
    """
    hosts = sorted({pair["host"] for pair in platform if pair["mode"] == "tls"})
    findings = []
    for pair in platform:
        host, port = pair["host"], int(pair["port"])
        if pair["mode"] == "tunnel" and bump_action(config, host, port, None) != (
            "splice"
        ):
            findings.append(f"{host}:{port} is not spliced unread")
        if pair["mode"] != "tls":
            continue
        if bump_action(config, host, port, host) != "splice":
            findings.append(f"{host}:{port} refuses the SNI {host}")
        findings.extend(
            f"{host}:{port} lets the SNI {sni} through"
            for sni in (None, SERVED_ELSEWHERE, *hosts)
            if sni != host and bump_action(config, host, port, sni) != "terminate"
        )
    return findings


def image_findings(dockerfile, config):
    """
    Args:
        dockerfile: the text of ``files/egress/Dockerfile``.
        config: a rendered ``squid.conf``.

    Returns:
        Every certificate file and SNI helper ``squid.conf`` names that the
        image build does not write.
    """
    commands = [
        shlex.split(part) for part in dockerfile.replace("\\\n", " ").split("&&")
    ]
    findings = []
    written = {}
    for command in commands:
        if "openssl" in command and "req" in command:
            written["tls-cert"] = command[command.index("-out") + 1]
            written["tls-key"] = command[command.index("-keyout") + 1]
        if "sni_sent.sh" in command:
            written["external_acl_type"] = command[command.index("sni_sent.sh") + 1]
    port_line = re.search(r"(?m)^http_port .* ssl-bump .*$", config)[0]
    options = dict(field.split("=", 1) for field in port_line.split() if "=" in field)
    helper = named_lines(config, "external_acl_type").get("sni_sent")
    options["external_acl_type"] = helper[-1] if helper else None
    build_args = EGRESS_VARIABLES["SEMAPHORE_EGRESS_BUILD_ARGS"]
    environment = Environment(autoescape=select_autoescape(default_for_string=False))
    for option in ("tls-cert", "tls-key", "external_acl_type"):
        argument = re.fullmatch(r"\$\{(\w+)\}", written.get(option, ""))
        path = (
            environment.from_string(build_args[argument[1]]).render(**EGRESS_VARIABLES)
            if argument and argument[1] in build_args
            else None
        )
        if path != options.get(option):
            findings.append(
                f"squid.conf reads its {option} at {options.get(option)},"
                f" the image build writes {path}"
            )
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
            platform=[{"host": h, "port": p, "mode": "tls"} for h, p in egress],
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
            platform=[{"host": h, "port": p, "mode": "tls"} for h, p in pairs],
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

    def test_a_platform_tunnel_carries_only_the_sni_of_its_own_host(self):
        config = render("squid.conf", self.pin(PUBLIC))
        self.assertEqual(sni_findings(config, PLATFORM), [])
        self.assertEqual(bump_action(config, "target.example.org", 22, None), "splice")

    def test_an_address_that_borrows_a_platform_name_stays_out(self):
        config = render("squid.conf", self.pin(PUBLIC))
        looked_up = config.replace(" dstdomain -n ", " dstdomain ")
        for pair in PLATFORM:
            with self.subTest(pair=pair):
                request = (pair["host"], pair["port"])
                self.assertFalse(admits_reverse_name(config, *request))
                self.assertTrue(admits_reverse_name(looked_up, *request))

    def test_negative_control_the_proxy_without_ssl_bump_rules_is_reported(self):
        config = render("squid.conf", [])
        unbumped = "\n".join(
            line for line in config.splitlines() if not line.startswith("ssl_bump ")
        )
        self.assertEqual(
            sni_findings(unbumped, PLATFORM),
            [
                f"semaphore.example.org:443 lets the SNI {sni} through"
                for sni in (None, SERVED_ELSEWHERE, "git.example.org")
            ]
            + [
                f"git.example.org:443 lets the SNI {sni} through"
                for sni in (None, SERVED_ELSEWHERE, "semaphore.example.org")
            ],
        )

    def test_negative_control_each_dropped_splice_condition_is_reported(self):
        config = render("squid.conf", [])
        plants = {
            "platform_1_sni": [
                f"semaphore.example.org:443 lets the SNI {sni} through"
                for sni in (SERVED_ELSEWHERE, "git.example.org")
            ],
            "platform_1_host": [
                "git.example.org:443 lets the SNI semaphore.example.org through"
            ],
            "sni_sent": ["semaphore.example.org:443 lets the SNI None through"],
        }
        for dropped, expected in plants.items():
            with self.subTest(dropped):
                planted = "\n".join(
                    line.replace(f" {dropped}", "")
                    if line.startswith("ssl_bump splice platform_1_")
                    else line
                    for line in config.splitlines()
                )
                self.assertNotEqual(planted, config)
                self.assertEqual(sni_findings(planted, PLATFORM), expected)

    def test_negative_control_an_sni_helper_the_build_does_not_bake_is_reported(self):
        config = render("squid.conf", [])
        planted = config.replace(
            f"%ssl::>sni {SNI_HELPER}", "%ssl::>sni /usr/local/bin/other.sh"
        )
        self.assertNotEqual(planted, config)
        self.assertEqual(
            image_findings(read_text(str(EGRESS_DOCKERFILE)), planted),
            [
                (
                    "squid.conf reads its external_acl_type at /usr/local/bin/other.sh,"
                    f" the image build writes {SNI_HELPER}"
                )
            ],
        )

    def test_negative_control_a_peeked_ssh_tunnel_is_reported(self):
        config = render("squid.conf", [])
        last = "cache_peer_access sni_check deny all"
        planted = config.replace(
            last,
            "\n".join(
                [
                    f"{rule} allow !sni_port CONNECT platform_3_host platform_3_port"
                    for rule in ("cache_peer_access sni_check", "never_direct")
                ]
                + [last]
            ),
        )
        self.assertNotEqual(planted, config)
        self.assertEqual(
            sni_findings(planted, PLATFORM),
            ["git.example.org:2201 is not spliced unread"],
        )

    def test_no_port_the_runners_reach_reads_tls(self):
        config = render("squid.conf", self.pin(PUBLIC))
        self.assertEqual(port_findings(config) + peer_findings(config), [])

    def test_negative_control_a_front_port_that_reads_tls_is_reported(self):
        config = render("squid.conf", [])
        planted = re.sub(r"(?m)^(http_port \d+)$", r"\1 ssl-bump", config)
        self.assertNotEqual(planted, config)
        self.assertTrue(port_findings(planted))

    def test_negative_control_an_inner_port_probed_only_once_is_reported(self):
        config = render("squid.conf", [])
        planted = re.sub(r"(?m)^connect_retries .*\n", "", config)
        self.assertNotEqual(planted, config)
        self.assertTrue(peer_findings(planted))

    def test_negative_control_a_tls_pair_that_skips_the_inner_port_is_reported(self):
        config = render("squid.conf", [])
        for rule in ("cache_peer_access sni_check allow", "never_direct allow"):
            with self.subTest(rule):
                planted = "\n".join(
                    line
                    for line in config.splitlines()
                    if not (line.startswith(rule) and "platform_1_" in line)
                )
                self.assertNotEqual(planted, config)
                self.assertEqual(
                    sni_findings(planted, PLATFORM),
                    [
                        f"semaphore.example.org:443 lets the SNI {sni} through"
                        for sni in (None, SERVED_ELSEWHERE, "git.example.org")
                    ],
                )

    def test_squid_reads_the_certificate_the_image_build_writes(self):
        dockerfile = read_text(str(EGRESS_DOCKERFILE))
        self.assertEqual(image_findings(dockerfile, render("squid.conf", [])), [])

    def test_negative_control_a_certificate_the_build_does_not_write_is_reported(self):
        config = render("squid.conf", [])
        cert = EGRESS_VARIABLES["SEMAPHORE_EGRESS_TLS_CERT"]
        planted = config.replace(f"tls-cert={cert}", "tls-cert=/etc/squid/other.crt")
        self.assertNotEqual(planted, config)
        self.assertEqual(
            image_findings(read_text(str(EGRESS_DOCKERFILE)), planted),
            [
                (
                    "squid.conf reads its tls-cert at /etc/squid/other.crt,"
                    f" the image build writes {cert}"
                )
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
