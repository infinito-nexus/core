import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.plan import ula_blocks
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = Path(PROJECT_ROOT) / "roles" / "sys-svc-container"
ULA = "fd3c:9a51:7e02::/48"
IPV4_POOLS = [{"base": "10.208.0.0/12", "size": 24}]
LOGGING = load_yaml_any(
    str(Path(PROJECT_ROOT) / "group_vars" / "all" / "22_logging.yml")
)


def _bool(value):
    return value is True or str(value).lower() == "true"


def _expression(name):
    text = str(load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[name]).strip()
    return text.removeprefix("{{").removesuffix("}}").strip()


def _vars_value(name, **variables):
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.filters["bool"] = _bool
    env.globals["lookup"] = lambda plugin, term: {
        ("address_plan", "blocks"): ula_blocks(ULA)
    }[(plugin, term)]
    return env.compile_expression(_expression(name))(**variables)


def _shim():
    return SimpleNamespace(stat=SimpleNamespace(exists=False))


def _daemon_json(ipv6, pools):
    env = Environment(
        loader=FileSystemLoader(str(ROLE / "templates")),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = _bool
    env.filters["to_json"] = json.dumps
    env.globals["lookup"] = lambda name, *_a, **_k: []
    return json.loads(
        env.get_template("daemon.json.j2").render(
            IS_COMPOSE_MODE=True,
            IS_SWARM_MODE=False,
            IS_STACK_HOST=True,
            DOCKER_IN_CONTAINER=False,
            DOMAIN_PRIMARY="infinito.test",
            DOCKER_LOG_LABEL=LOGGING["DOCKER_LOG_LABEL"],
            KATA_SHIM_BINARY="/usr/bin/containerd-shim-kata-v2",
            RUNSC_SHIM_BINARY="/usr/local/bin/runsc",
            NVIDIA_RUNTIME_BINARY="/usr/bin/nvidia-container-runtime",
            SANDBOX_RUNTIME="runsc",
            SYS_SVC_CONTAINER_DATA_ROOT="",
            swarm={"registry": {"host": "", "port": 5000}},
            groups={"svc-registry-cache": []},
            ansible_facts={"os_family": "Debian"},
            SYS_SVC_CONTAINER_DOCKER_FIREWALL_BACKEND="",
            SYS_SVC_CONTAINER_ADDRESS_POOLS=pools,
            SYS_SVC_CONTAINER_IPV6=ipv6,
            sys_svc_container_kata_shim=_shim(),
            sys_svc_container_runsc_shim=_shim(),
            sys_svc_container_nvidia_shim=_shim(),
        )
    )


class TestIpv6Pools(unittest.TestCase):
    def test_the_flag_follows_the_flavor(self):
        for families, expected in ((["ipv4"], False), (["ipv6", "ipv4"], True)):
            with self.subTest(families=families):
                self.assertIs(
                    _vars_value("SYS_SVC_CONTAINER_IPV6", NETWORK_IP_FAMILIES=families),
                    expected,
                )

    def test_legacy_keeps_the_ipv4_pools_only(self):
        self.assertEqual(
            _vars_value(
                "SYS_SVC_CONTAINER_ADDRESS_POOLS",
                NETWORK_DOCKER_ADDRESS_POOLS=IPV4_POOLS,
                SYS_SVC_CONTAINER_IPV6=False,
            ),
            IPV4_POOLS,
        )

    def test_standard_adds_the_docker_block_in_slash_64_networks(self):
        self.assertEqual(
            _vars_value(
                "SYS_SVC_CONTAINER_ADDRESS_POOLS",
                NETWORK_DOCKER_ADDRESS_POOLS=IPV4_POOLS,
                SYS_SVC_CONTAINER_IPV6=True,
            ),
            [*IPV4_POOLS, {"base": "fd3c:9a51:7e02:1000::/52", "size": 64}],
        )

    def test_standard_sets_ip6tables(self):
        pools = [*IPV4_POOLS, {"base": "fd3c:9a51:7e02:1000::/52", "size": 64}]
        parsed = _daemon_json(True, pools)
        self.assertIs(parsed["ip6tables"], True)
        self.assertEqual(parsed["default-address-pools"], pools)

    def test_standard_gives_containers_no_search_domain(self):
        self.assertEqual(_daemon_json(True, IPV4_POOLS)["dns-search"], ["."])

    def test_legacy_searches_the_primary_domain(self):
        self.assertEqual(
            _daemon_json(False, IPV4_POOLS)["dns-search"], ["infinito.test"]
        )

    def test_legacy_renders_no_ip6tables_key(self):
        parsed = _daemon_json(False, IPV4_POOLS)
        self.assertNotIn("ip6tables", parsed)
        self.assertEqual(parsed["default-address-pools"], IPV4_POOLS)


if __name__ == "__main__":
    unittest.main()
