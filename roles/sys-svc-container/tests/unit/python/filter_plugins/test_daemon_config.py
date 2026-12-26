import base64
import importlib.util
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

_ROLE = Path(PROJECT_ROOT) / "roles" / "sys-svc-container"
_spec = importlib.util.spec_from_file_location(
    "daemon_config", _ROLE / "filter_plugins" / "daemon_config.py"
)
daemon_config = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daemon_config)

_VARS = load_yaml_str(read_text(str(_ROLE / ROLE_FILE_VARS_MAIN)))
_MANAGED = _VARS["SYS_SVC_CONTAINER_DAEMON_MANAGED_KEYS"]
_BACKEND = "SYS_SVC_CONTAINER_DOCKER_FIREWALL_BACKEND"
_BACKEND_BY_OS_FAMILY = "SYS_SVC_CONTAINER_DOCKER_FIREWALL_BACKEND_BY_OS_FAMILY"
_DOCKER_LOG_LABEL = load_yaml_str(
    read_text(str(Path(PROJECT_ROOT) / "group_vars" / "all" / "22_logging.yml"))
)["DOCKER_LOG_LABEL"]
_DEBIAN_EXEC_START = (
    "{ path=/usr/bin/dockerd ; argv[]=/usr/bin/dockerd -H fd:// "
    "--containerd=/run/containerd/containerd.sock ; ignore_errors=no ; "
    "start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }"
)
_POOLS_IPV4 = [{"base": "10.208.0.0/12", "size": 24}]
_POOLS_IPV6 = [{"base": "fd3f:6fa1:8374:1000::/52", "size": 64}]


def _shim(exists):
    return SimpleNamespace(stat=SimpleNamespace(exists=exists))


def _lookup(name, *_args, **_kwargs):
    return {"container_dns": ["10.208.0.1"], "config": 5001}[name]


def _render(**overrides):
    """
    Args:
        **overrides: variables that differ from a bare compose host with every
            optional key switched on.

    Returns:
        The parsed daemon.json.j2 render.
    """
    env = Environment(
        loader=FileSystemLoader(str(_ROLE / "templates")),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = lambda value: value is True or str(value).lower() == "true"
    env.filters["to_json"] = json.dumps
    env.globals["lookup"] = _lookup
    variables = {
        "DEPLOYMENT_MODE": "compose",
        "IS_STACK_HOST": True,
        "DOCKER_IN_CONTAINER": False,
        "DOMAIN_PRIMARY": "infinito.test",
        "DOCKER_LOG_LABEL": _DOCKER_LOG_LABEL,
        "KATA_SHIM_BINARY": "/usr/bin/containerd-shim-kata-v2",
        "RUNSC_SHIM_BINARY": "/usr/local/bin/runsc",
        "NVIDIA_RUNTIME_BINARY": "/usr/bin/nvidia-container-runtime",
        "SANDBOX_RUNTIME": "kata",
        "SYS_SVC_CONTAINER_DATA_ROOT": "/srv/docker",
        "swarm": {"registry": {"host": "registry.infinito.test", "port": 5000}},
        "groups": {"svc-registry-cache": ["cache.infinito.test"]},
        "ansible_facts": {"os_family": "Archlinux"},
        _BACKEND_BY_OS_FAMILY: _VARS[_BACKEND_BY_OS_FAMILY],
        "SYS_SVC_CONTAINER_IPV6": True,
        "SYS_SVC_CONTAINER_ADDRESS_POOLS": _POOLS_IPV4 + _POOLS_IPV6,
        "sys_svc_container_kvm": _shim(True),
        "sys_svc_container_kata_shim": _shim(True),
        "sys_svc_container_runsc_shim": _shim(True),
        "sys_svc_container_nvidia_shim": _shim(True),
        **overrides,
    }
    mode = variables["DEPLOYMENT_MODE"]
    variables["IS_COMPOSE_MODE"] = mode == "compose"
    variables["IS_SWARM_MODE"] = mode == "swarm"
    variables[_BACKEND] = env.from_string(_VARS[_BACKEND]).render(variables)
    return json.loads(env.get_template("daemon.json.j2").render(variables))


_BARE_COMPOSE = _render()
_BARE_SWARM_WORKER = _render(DEPLOYMENT_MODE="swarm", IS_STACK_HOST=False)
_DOCKER_IN_DOCKER = _render(DOCKER_IN_CONTAINER=True, SYS_DOCKER_DAEMONM_MTU=1400)


class TestManagedKeys(unittest.TestCase):
    def test_the_role_manages_every_key_a_bare_host_render_holds_but_the_data_root(
        self,
    ):
        bare = set(_BARE_COMPOSE) | set(_BARE_SWARM_WORKER)
        self.assertEqual(sorted(_MANAGED), sorted(bare - {"data-root"}))

    def test_every_key_the_template_writes_names_its_flag(self):
        written = set(_BARE_COMPOSE) | set(_BARE_SWARM_WORKER) | set(_DOCKER_IN_DOCKER)
        self.assertEqual(sorted(written), sorted(daemon_config.DAEMON_FLAGS))


class TestFirewallBackend(unittest.TestCase):
    def test_only_arch_in_a_compose_container_runs_nftables(self):
        self.assertEqual("nftables", _DOCKER_IN_DOCKER["firewall-backend"])
        for overrides in (
            {"DEPLOYMENT_MODE": "swarm"},
            {"ansible_facts": {"os_family": "Debian"}},
        ):
            with self.subTest(overrides=overrides):
                self.assertNotIn(
                    "firewall-backend", _render(DOCKER_IN_CONTAINER=True, **overrides)
                )


class TestParsed(unittest.TestCase):
    def test_an_absent_file_is_an_empty_config(self):
        self.assertEqual(
            daemon_config.daemon_config_parsed(
                {"failed": True, "msg": "file not found: /etc/docker/daemon.json"}
            ),
            {},
        )

    def test_an_empty_file_is_an_empty_config(self):
        self.assertEqual(
            daemon_config.daemon_config_parsed({"content": "", "encoding": "base64"}),
            {},
        )

    def test_a_file_of_whitespace_is_an_empty_config(self):
        content = base64.b64encode(b" \n").decode()
        self.assertEqual(
            daemon_config.daemon_config_parsed(
                {"content": content, "encoding": "base64"}
            ),
            {},
        )

    def test_a_file_is_read_as_json(self):
        content = base64.b64encode(b'{"live-restore": true}').decode()
        self.assertEqual(
            daemon_config.daemon_config_parsed(
                {"content": content, "encoding": "base64"}
            ),
            {"live-restore": True},
        )

    def test_a_file_that_is_no_object_is_refused(self):
        content = base64.b64encode(b"[]").decode()
        with self.assertRaises(TypeError):
            daemon_config.daemon_config_parsed({"content": content})


class TestMerge(unittest.TestCase):
    def _merge(self, current, rendered):
        return daemon_config.daemon_config_merge(current, rendered, _MANAGED)

    def test_operator_keys_stay(self):
        current = {
            "live-restore": True,
            "storage-driver": "btrfs",
            "mtu": 1450,
            "data-root": "/srv/docker",
        }
        merged = self._merge(current, _BARE_COMPOSE)
        self.assertEqual(
            {key: merged[key] for key in current},
            current,
        )

    def test_the_render_wins_on_a_managed_key(self):
        merged = self._merge(
            {"userland-proxy": True, "log-driver": "local"}, _BARE_COMPOSE
        )
        self.assertIs(merged["userland-proxy"], False)
        self.assertEqual(merged["log-driver"], _BARE_COMPOSE["log-driver"])

    def test_a_managed_key_the_render_drops_goes(self):
        swarm_manager = _render(DEPLOYMENT_MODE="swarm", IS_STACK_HOST=True)
        merged = self._merge(_BARE_SWARM_WORKER, swarm_manager)
        self.assertNotIn("default-runtime", merged)

    def test_a_switch_to_legacy_drops_the_ipv6_keys(self):
        legacy = _render(
            SYS_SVC_CONTAINER_IPV6=False, SYS_SVC_CONTAINER_ADDRESS_POOLS=_POOLS_IPV4
        )
        merged = self._merge(_BARE_COMPOSE, legacy)
        self.assertNotIn("ip6tables", merged)
        self.assertEqual(merged["default-address-pools"], _POOLS_IPV4)

    def test_a_bare_host_keeps_its_firewall_backend(self):
        self.assertNotIn("firewall-backend", _BARE_COMPOSE)
        merged = self._merge({"firewall-backend": "nftables"}, _BARE_COMPOSE)
        self.assertEqual(merged["firewall-backend"], "nftables")

    def test_a_second_merge_changes_nothing(self):
        once = self._merge({"live-restore": True, "dns": ["192.0.2.53"]}, _BARE_COMPOSE)
        self.assertEqual(self._merge(once, _BARE_COMPOSE), once)


class TestFlagConflicts(unittest.TestCase):
    def test_the_packaged_unit_passes_no_managed_flag(self):
        self.assertEqual(
            daemon_config.daemon_flag_conflicts(_DEBIAN_EXEC_START, _BARE_COMPOSE),
            [],
        )

    def test_a_flag_with_its_value_attached_conflicts(self):
        exec_start = _DEBIAN_EXEC_START.replace(
            "-H fd://", "-H fd:// --log-driver=journald --log-opt max-size=1m"
        )
        self.assertEqual(
            daemon_config.daemon_flag_conflicts(exec_start, _BARE_COMPOSE),
            ["log-driver", "log-opts"],
        )

    def test_a_flag_sharing_a_prefix_does_not_conflict(self):
        exec_start = _DEBIAN_EXEC_START.replace(
            "-H fd://", "-H fd:// --dns-search=example.org"
        )
        self.assertEqual(
            daemon_config.daemon_flag_conflicts(exec_start, ["dns"]),
            [],
        )

    def test_a_runtime_added_by_flag_conflicts_with_the_runtimes_key(self):
        exec_start = _DEBIAN_EXEC_START.replace(
            "-H fd://", "-H fd:// --add-runtime runsc=/usr/local/bin/runsc"
        )
        self.assertEqual(
            daemon_config.daemon_flag_conflicts(exec_start, _BARE_SWARM_WORKER),
            ["runtimes"],
        )


if __name__ == "__main__":
    unittest.main()
