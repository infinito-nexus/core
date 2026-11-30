import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.domains.default_primary import default_domain_primary

TEMPLATES = Path(PROJECT_ROOT) / "roles" / "sys-svc-container" / "templates"
DOMAIN = default_domain_primary()
LOGGING = load_yaml_any(
    str(Path(PROJECT_ROOT) / "group_vars" / "all" / "22_logging.yml")
)


def _ansible_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip().lower() in {"y", "yes", "true", "on", "1"}
    return bool(value)


def _shim(exists):
    return SimpleNamespace(stat=SimpleNamespace(exists=exists))


DNS_SERVERS = ["192.0.2.53"]


def _lookup(name, *_args, **_kwargs):
    if name == "container_dns":
        return DNS_SERVERS
    raise AssertionError(f"unexpected lookup: {name}")


BASE = {
    "DEPLOYMENT_MODE": "swarm",
    "IS_STACK_HOST": False,
    "IS_SWARM_MANAGER": False,
    "DOCKER_IN_CONTAINER": True,
    "DOMAIN_PRIMARY": DOMAIN,
    "DOCKER_LOG_LABEL": LOGGING["DOCKER_LOG_LABEL"],
    "KATA_SHIM_BINARY": "/usr/bin/containerd-shim-kata-v2",
    "RUNSC_SHIM_BINARY": "/usr/local/bin/runsc",
    "NVIDIA_RUNTIME_BINARY": "/usr/bin/nvidia-container-runtime",
    "SANDBOX_RUNTIME": "runsc",
    "SYS_SVC_CONTAINER_DATA_ROOT": "",
    "swarm": {"registry": {"host": "reg", "port": 5000}},
    "inventory_hostname": "wrk-01",
    "groups": {
        "svc-registry-cache": [],
        "svc-swarm-manager": ["mgr-01", "mgr-02", "mgr-03"],
    },
    "group_names": ["svc-virt-kata"],
    "ansible_facts": {"os_family": "Debian"},
    "SYS_SVC_CONTAINER_DOCKER_FIREWALL_BACKEND_BY_OS_FAMILY": {"Debian": "iptables"},
    "NETWORK_DOCKER_ADDRESS_POOLS": [{"base": "10.208.0.0/12", "size": 24}],
    "SYS_DOCKER_DAEMONM_MTU": 1400,
    "sys_svc_container_kvm": _shim(False),
    "sys_svc_container_kata_shim": _shim(False),
    "sys_svc_container_runsc_shim": _shim(False),
    "sys_svc_container_nvidia_shim": _shim(False),
    "sys_svc_container_cgroup_driver": SimpleNamespace(stdout="cgroupfs\n"),
}


class TestSandboxRuntimeRegistration(unittest.TestCase):
    def _render(self, **overrides):
        env = Environment(
            loader=FileSystemLoader(str(TEMPLATES)),
            trim_blocks=True,
            lstrip_blocks=False,
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        env.filters["bool"] = _ansible_bool
        env.filters["to_json"] = json.dumps
        env.globals["lookup"] = _lookup
        variables = {**BASE, **overrides}
        mode = variables["DEPLOYMENT_MODE"]
        variables["IS_COMPOSE_MODE"] = mode == "compose"
        variables["IS_SWARM_MODE"] = mode == "swarm"
        raw = env.get_template("daemon.json.j2").render(variables)
        return json.loads(raw)

    def test_absent_shim_is_never_registered(self):
        parsed = self._render()
        self.assertNotIn("runtimes", parsed)
        self.assertNotIn("default-runtime", parsed)

    def test_a_present_nvidia_runtime_is_registered(self):
        parsed = self._render(sys_svc_container_nvidia_shim=_shim(True))
        self.assertEqual(
            parsed["runtimes"]["nvidia"]["path"], "/usr/bin/nvidia-container-runtime"
        )

    def test_the_nvidia_runtime_never_becomes_the_default(self):
        parsed = self._render(
            sys_svc_container_nvidia_shim=_shim(True),
            sys_svc_container_runsc_shim=_shim(True),
        )
        self.assertNotEqual(parsed.get("default-runtime"), "nvidia")

    def test_swarm_worker_defaults_to_the_installed_sandbox_runtime(self):
        parsed = self._render(sys_svc_container_runsc_shim=_shim(True))
        self.assertEqual(sorted(parsed["runtimes"]), ["runsc"])
        self.assertEqual(parsed["default-runtime"], "runsc")

    def test_every_manager_keeps_the_shared_kernel(self):
        for host in ("mgr-01", "mgr-03"):
            with self.subTest(host=host):
                parsed = self._render(
                    inventory_hostname=host,
                    IS_SWARM_MANAGER=True,
                    sys_svc_container_runsc_shim=_shim(True),
                )
                self.assertIn("runsc", parsed["runtimes"])
                self.assertNotIn("default-runtime", parsed)

    def test_compose_mode_never_sets_a_default_runtime(self):
        parsed = self._render(
            DEPLOYMENT_MODE="compose", sys_svc_container_runsc_shim=_shim(True)
        )
        self.assertIn("runsc", parsed["runtimes"])
        self.assertNotIn("default-runtime", parsed)

    def test_kata_wins_over_runsc_when_hardware_virtualization_is_present(self):
        parsed = self._render(
            DOCKER_IN_CONTAINER=False,
            SANDBOX_RUNTIME="kata",
            sys_svc_container_kvm=_shim(True),
            sys_svc_container_kata_shim=_shim(True),
            sys_svc_container_runsc_shim=_shim(True),
        )
        self.assertEqual(sorted(parsed["runtimes"]), ["kata", "runsc"])
        self.assertEqual(parsed["default-runtime"], "kata")

    def test_registration_follows_the_probe_not_the_inventory_group(self):
        parsed = self._render(
            group_names=["web-app-hermes"], sys_svc_container_runsc_shim=_shim(True)
        )
        self.assertEqual(sorted(parsed["runtimes"]), ["runsc"])
        self.assertEqual(parsed["default-runtime"], "runsc")

    def test_runsc_keeps_the_container_limits_under_systemd_cgroups(self):
        parsed = self._render(
            sys_svc_container_runsc_shim=_shim(True),
            sys_svc_container_cgroup_driver=SimpleNamespace(stdout="systemd\n"),
        )
        self.assertEqual(
            parsed["runtimes"]["runsc"]["runtimeArgs"],
            ["--network=host", "--systemd-cgroup"],
        )

    def test_a_bare_systemd_host_passes_only_the_cgroup_flag(self):
        parsed = self._render(
            DOCKER_IN_CONTAINER=False,
            sys_svc_container_runsc_shim=_shim(True),
            sys_svc_container_cgroup_driver=SimpleNamespace(stdout="systemd"),
        )
        self.assertEqual(
            parsed["runtimes"]["runsc"]["runtimeArgs"], ["--systemd-cgroup"]
        )

    def test_cgroupfs_never_gets_the_systemd_flag(self):
        parsed = self._render(sys_svc_container_runsc_shim=_shim(True))
        self.assertEqual(parsed["runtimes"]["runsc"]["runtimeArgs"], ["--network=host"])

    def test_an_unreadable_driver_adds_no_flag(self):
        parsed = self._render(
            DOCKER_IN_CONTAINER=False,
            sys_svc_container_runsc_shim=_shim(True),
            sys_svc_container_cgroup_driver=SimpleNamespace(stdout=""),
        )
        self.assertNotIn("runtimeArgs", parsed["runtimes"]["runsc"])

    def test_only_runsc_gets_the_cgroup_flag(self):
        parsed = self._render(
            sys_svc_container_runsc_shim=_shim(True),
            sys_svc_container_nvidia_shim=_shim(True),
            sys_svc_container_cgroup_driver=SimpleNamespace(stdout="systemd"),
        )
        self.assertNotIn("runtimeArgs", parsed["runtimes"]["nvidia"])

    def test_a_default_runtime_is_always_a_registered_one(self):
        for kata, runsc in ((False, False), (False, True), (True, True)):
            with self.subTest(kata=kata, runsc=runsc):
                parsed = self._render(
                    DOCKER_IN_CONTAINER=False,
                    sys_svc_container_kvm=_shim(kata),
                    sys_svc_container_kata_shim=_shim(kata),
                    sys_svc_container_runsc_shim=_shim(runsc),
                    SANDBOX_RUNTIME="kata" if kata else "runsc",
                )
                if "default-runtime" in parsed:
                    self.assertIn(parsed["default-runtime"], parsed["runtimes"])


class TestDaemonStorageDriver(unittest.TestCase):
    def _render(self, **overrides):
        env = Environment(
            loader=FileSystemLoader(str(TEMPLATES)),
            trim_blocks=True,
            lstrip_blocks=False,
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        env.filters["bool"] = _ansible_bool
        env.filters["to_json"] = json.dumps
        env.globals["lookup"] = _lookup
        variables = {**BASE, **overrides}
        mode = variables["DEPLOYMENT_MODE"]
        variables["IS_COMPOSE_MODE"] = mode == "compose"
        variables["IS_SWARM_MODE"] = mode == "swarm"
        raw = env.get_template("daemon.json.j2").render(variables)
        return json.loads(raw)

    def test_docker_in_docker_overrides_the_storage_driver(self):
        self.assertEqual(self._render()["storage-driver"], "fuse-overlayfs")

    def test_a_bare_host_keeps_the_native_storage_driver(self):
        self.assertNotIn("storage-driver", self._render(DOCKER_IN_CONTAINER=False))


if __name__ == "__main__":
    unittest.main()
