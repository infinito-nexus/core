from __future__ import annotations

import ipaddress
import json
import os
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.wireguard_provider import plan
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = f"{PROJECT_ROOT}/roles/svc-net-wireguard"
TEMPLATE = f"{ROLE}/templates/provider.conf.j2"
DECLARED = load_yaml_any(f"{ROLE}/{ROLE_FILE_VARS_MAIN}")
TABLE = DECLARED["WIREGUARD_PROVIDER_TABLE"]
SUPPRESS = DECLARED["WIREGUARD_PROVIDER_SUPPRESS_PRIORITY"]
SCOPE = DECLARED["WIREGUARD_PROVIDER_SCOPE_PRIORITY"]
KEEPALIVE = DECLARED["WIREGUARD_PROVIDER_KEEPALIVE"]
PRIVATE = "C" * 43 + "="
PUBLIC = "D" * 43 + "="
PRESHARED = "E" * 43 + "="
PINNED = "198.51.100.40"

PROFILE = {
    "enabled": True,
    "address": "10.150.20.30/32",
    "public_key": PUBLIC,
    "endpoint": {"host": "vpn.example.org", "port": 1637},
    "allowed_ips": ["0.0.0.0/0"],
    "dns": ["10.128.0.1"],
    "scope": {
        "roles": ["web-app-agent"],
        "bridges": [{"name": "agentbr0", "subnet": "192.168.243.0/24"}],
    },
    "forwards": [],
    "lan_ports": [],
    "lan_egress": [],
    "mesh": [],
}


def render(
    preshared: str = "", source: str | None = None, profile: dict = PROFILE
) -> str:
    environment = Environment(
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return environment.from_string(source or read_text(TEMPLATE)).render(
        WIREGUARD_PROVIDER=profile,
        WIREGUARD_PROVIDER_PLAN=plan(
            profile,
            meshes={},
            role_subnets={"web-app-agent": "192.168.101.0/24"},
            local_v4=[],
        ),
        WIREGUARD_PROVIDER_PRIVATE_KEY=PRIVATE,
        WIREGUARD_PROVIDER_PRESHARED_KEY=preshared,
        WIREGUARD_PROVIDER_TABLE=TABLE,
        WIREGUARD_PROVIDER_SUPPRESS_PRIORITY=SUPPRESS,
        WIREGUARD_PROVIDER_SCOPE_PRIORITY=SCOPE,
        WIREGUARD_PROVIDER_KEEPALIVE=KEEPALIVE,
        wireguard_mtu=1360,
        wireguard_underlay={"vpn.example.org": PINNED},
    )


def sections(rendered: str) -> dict[str, list[tuple[str, str]]]:
    parsed: dict[str, list[tuple[str, str]]] = {}
    current = None
    for raw in rendered.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            parsed.setdefault(current, [])
        elif "=" in line and current is not None:
            key, value = line.split("=", 1)
            parsed[current].append((key.strip(), value.strip()))
    return parsed


def values(section: list[tuple[str, str]], key: str) -> list[str]:
    return [value for name, value in section if name == key]


def rule(command: str) -> tuple[str, dict[str, str]]:
    argv = shlex.split(command)
    if argv[:3] != ["ip", "-4", "rule"]:
        raise AssertionError(f"not an ip rule command: {command}")
    words = argv[4:]
    return argv[3], dict(zip(words[::2], words[1::2], strict=True))


FAKE_IP = Path(__file__).with_name("fixtures") / "ip"
RUN_HOOKS = FAKE_IP.with_name("run_hooks.sh")


class Kernel:
    def __init__(self, root: str) -> None:
        self.bin = Path(root)
        (self.bin / "ip").symlink_to(FAKE_IP)

    def rules(self) -> list[dict[str, str]]:
        state = self.bin / "rules.json"
        if not state.exists():
            return []
        return json.loads(state.read_text())  # nocheck: cache-read stub state

    def journal(self) -> list[tuple[str, dict[str, str]]]:
        state = self.bin / "journal.json"
        if not state.exists():
            return []
        entries = json.loads(state.read_text())  # nocheck: cache-read stub state
        return [(verb, selector) for verb, selector in entries]

    def hooks(self, rendered: str, *keys: str) -> list[str]:
        """
        Args:
            rendered: a rendered provider interface.
            keys: the wg-quick hooks to run, in order.

        Returns:
            Every hook command that exited non-zero, as wg-quick runs them.
        """
        conf = self.bin / "wg-provider.conf"
        conf.write_text(rendered)
        env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        done = subprocess.run(
            [str(RUN_HOOKS), str(conf), *keys],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.splitlines()


def ordering_findings(rendered: str, scope_v4: list[str]) -> list[str]:
    post_up = [
        rule(command) for command in values(sections(rendered)["Interface"], "PostUp")
    ]
    expected_suppress = {
        "priority": str(SUPPRESS),
        "lookup": "main",
        "suppress_prefixlength": "0",
    }
    if not post_up or post_up[0] != ("add", expected_suppress):
        return ["the first PostUp rule is not the suppress rule"]
    scope_rules = [
        {"priority": str(SCOPE), "from": subnet, "lookup": str(TABLE)}
        for subnet in scope_v4
    ]
    if [selector for _, selector in post_up[1:]] != scope_rules:
        return ["the scope rules do not follow the suppress rule one per subnet"]
    if not int(SUPPRESS) < int(SCOPE):
        return ["the suppress rule does not precede the scope rules in priority"]
    return []


HOOK_VARIANTS = FAKE_IP.with_name("hooks")
WIDER = {
    **PROFILE,
    "scope": {
        **PROFILE["scope"],
        "bridges": [
            *PROFILE["scope"]["bridges"],
            {"name": "oldbr0", "subnet": "192.168.244.0/24"},
        ],
    },
}


def variant(key: str, replacement: str = "") -> str:
    """
    Args:
        key: the wg-quick hook whose rendering loop the variant replaces.
        replacement: the path of a loop below fixtures/hooks to render instead;
            empty drops the hook.

    Returns:
        The provider template with that one hook loop replaced.
    """
    source = read_text(TEMPLATE)
    loop = re.search(
        rf"^{{% for [^\n]*%}}\n{key} = [^\n]*\n{{% endfor %}}\n",
        source,
        re.MULTILINE,
    )
    if loop is None:
        raise AssertionError(f"the template renders no {key} loop")
    instead = read_text(str(HOOK_VARIANTS / replacement)) if replacement else ""
    return source.replace(loop.group(0), instead)


def added_rules(rendered: str) -> list[dict[str, str]]:
    return [
        rule(command)[1]
        for command in values(sections(rendered)["Interface"], "PostUp")
    ]


def teardown_findings(rendered: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        failed = kernel.hooks(rendered, "PreUp", "PostUp")
        added = kernel.journal()
        failed += kernel.hooks(rendered, "PreDown")
        removed = kernel.journal()[len(added) :]
        left = kernel.rules()
    expected = [("del", selector) for _, selector in reversed(added)]
    findings = [f"a hook failed: {command}" for command in failed]
    if not added or removed != expected:
        findings.append("PreDown does not delete the PostUp rules in reverse order")
    if left:
        findings.append(f"PreDown left {left}")
    return findings


def restart_findings(rendered: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        clean = kernel.hooks(rendered, "PreUp", "PostUp")
        unclean = kernel.hooks(rendered, "PreUp", "PostUp")
        left = kernel.rules()
    findings = [*clean, *unclean]
    if left != added_rules(rendered):
        findings.append(f"the restart left {left}")
    return findings


def rescope_findings(before: str, after: str) -> list[str]:
    with tempfile.TemporaryDirectory() as root:
        kernel = Kernel(root)
        kernel.hooks(before, "PreUp", "PostUp")
        failed = kernel.hooks(after, "PreDown", "PreUp", "PostUp")
        left = kernel.rules()
    findings = [f"a hook failed: {command}" for command in failed]
    if left != added_rules(after):
        findings.append(f"the restart left {left}")
    return findings


class TestProviderRendering(unittest.TestCase):
    def setUp(self) -> None:
        self.rendered = render()
        self.parsed = sections(self.rendered)
        self.interface = self.parsed["Interface"]
        self.peer = self.parsed["Peer"]

    def test_the_provider_interface_routes_into_its_own_table_only(self) -> None:
        self.assertEqual([str(TABLE)], values(self.interface, "Table"))
        self.assertEqual(
            ipaddress.ip_interface(PROFILE["address"]),
            ipaddress.ip_interface(values(self.interface, "Address")[0]),
        )
        self.assertEqual([PRIVATE], values(self.interface, "PrivateKey"))
        self.assertEqual(["1360"], values(self.interface, "MTU"))
        for absent in ("DNS", "FwMark"):
            with self.subTest(key=absent):
                self.assertEqual([], values(self.interface, absent))
        self.assertEqual(["Interface", "Peer"], list(self.parsed))
        self.assertEqual([PUBLIC], values(self.peer, "PublicKey"))
        self.assertEqual(["0.0.0.0/0"], values(self.peer, "AllowedIPs"))

    def test_the_endpoint_is_the_pinned_ipv4_address(self) -> None:
        (endpoint,) = values(self.peer, "Endpoint")
        host, port = endpoint.rsplit(":", 1)
        self.assertEqual(4, ipaddress.ip_address(host).version)
        self.assertEqual((PINNED, PROFILE["endpoint"]["port"]), (host, int(port)))
        self.assertEqual([str(KEEPALIVE)], values(self.peer, "PersistentKeepalive"))

    def test_the_preshared_key_is_rendered_only_when_set(self) -> None:
        self.assertEqual([], values(self.peer, "PresharedKey"))
        self.assertEqual(
            [PRESHARED], values(sections(render(PRESHARED))["Peer"], "PresharedKey")
        )

    def test_scope_rules_follow_the_suppress_rule(self) -> None:
        scope_v4 = ["192.168.101.0/24", "192.168.243.0/24"]
        self.assertEqual([], ordering_findings(self.rendered, scope_v4))
        without = read_text(TEMPLATE).replace(
            "{% set _rules = [_suppress] %}", "{% set _rules = [] %}"
        )
        self.assertTrue(ordering_findings(render(source=without), scope_v4))

    def test_predown_deletes_what_postup_added(self) -> None:
        self.assertEqual([], teardown_findings(self.rendered))
        unreversed = variant("PreDown", "pre/down/unreversed")
        self.assertTrue(teardown_findings(render(source=unreversed)))

    def test_a_restart_after_an_unclean_stop_finds_no_stale_rule(self) -> None:
        self.assertEqual([], restart_findings(self.rendered))
        controls = {
            "without PreUp": variant("PreUp"),
            "intolerant PreUp": variant("PreUp", "pre/up/intolerant"),
        }
        for name, source in controls.items():
            with self.subTest(control=name):
                self.assertTrue(restart_findings(render(source=source)))

    def test_a_rescoped_restart_keeps_only_the_new_scope_rules(self) -> None:
        wider = render(profile=WIDER)
        self.assertEqual([], rescope_findings(wider, self.rendered))
        self.assertEqual([], rescope_findings(self.rendered, wider))
        per_rule = variant("PreUp", "pre/up/per_rule")
        self.assertTrue(rescope_findings(wider, render(source=per_rule)))
        intolerant = variant("PreDown", "pre/down/intolerant")
        self.assertTrue(
            rescope_findings(self.rendered, render(source=intolerant, profile=WIDER))
        )


if __name__ == "__main__":
    unittest.main()
