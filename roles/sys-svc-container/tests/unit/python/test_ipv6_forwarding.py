"""IPv6 forwarding in ``standard`` without losing the uplink.

The kernel copies ``all/forwarding`` into ``default/forwarding`` when ``all``
is written, and enabling forwarding purges the default routes learned from
router advertisements on every interface whose ``accept_ra`` is not 2.
Docker's iptables backend enables forwarding with its first dual-stack bridge
network, and sets the ip6tables forward policy to DROP only when it did. The
tests walk ``uplink.yml`` and ``forwarding.yml`` of ``tasks/utils/network/ipv6``
over a kernel and a Docker that behave that way, on a minimal image without
``/etc/sysctl.d``, and replay the persisted sysctl file as a boot would.
"""

import base64
import posixpath
import unittest
from pathlib import Path

from jinja2 import Environment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

IPV6_TASKS = Path(PROJECT_ROOT) / "tasks" / "utils" / "network" / "ipv6"
FORWARDING = IPV6_TASKS / "forwarding.yml"
UPLINK_ONLY = IPV6_TASKS / "uplink.yml"
UPLINK = "eth0"
PROC = "/proc/sys/net/ipv6/conf/"
SYSCTL = "net.ipv6.conf."

_ENV = Environment(autoescape=True)
_ENV.filters["bool"] = bool
_ENV.filters["b64decode"] = lambda text: base64.b64decode(text).decode()
_ENV.filters["dirname"] = posixpath.dirname
_ENV.globals["lookup"] = lambda _plugin, path: str(Path(PROJECT_ROOT) / path)


def _render(value, context: dict):
    if isinstance(value, dict):
        return {key: _render(inner, context) for key, inner in value.items()}
    if isinstance(value, str):
        return _ENV.from_string(value).render(**context)
    return value


def _all_hold(expressions, context: dict) -> bool:
    guards = expressions if isinstance(expressions, list) else [expressions]
    return all(bool(_ENV.compile_expression(expr)(**context)) for expr in guards)


class Kernel:
    """The IPv6 sysctls of one host with an uplink that learned its default route.

    Args:
        forwarding: ``all/forwarding`` at the start.
        default: ``default/forwarding`` at the start.
        accept_ra: the uplink's ``accept_ra`` at the start.
    """

    def __init__(self, forwarding: str, default: str, accept_ra: str):
        self.values = {
            "all/forwarding": forwarding,
            "default/forwarding": default,
            f"{UPLINK}/accept_ra": accept_ra,
        }
        self.route = accept_ra != "0"
        self.forward_policy = "ACCEPT"

    def read(self, path: str) -> str:
        return self.values[path.removeprefix(PROC)] + "\n"

    def write(self, name: str, value: str) -> None:
        key = name.removeprefix(SYSCTL).replace(".", "/")
        self.values[key] = value
        if key == "all/forwarding":
            self.values["default/forwarding"] = value
            if value == "1" and self.values[f"{UPLINK}/accept_ra"] != "2":
                self.route = False

    def docker_creates_a_dual_stack_bridge(self) -> None:
        if self.values["all/forwarding"] == self.values["default/forwarding"] == "1":
            return
        self.write(f"{SYSCTL}default.forwarding", "1")
        self.write(f"{SYSCTL}all.forwarding", "1")
        self.forward_policy = "DROP"


def _walk(
    kernel: Kernel, uplink: str, task_file: Path = FORWARDING
) -> list[tuple[str, str]]:
    context = {
        "ansible_facts": {"default_ipv6": {"interface": uplink} if uplink else {}},
        "NETWORK_IPV6_FORWARDING_SYSCTL_FILE": "/etc/sysctl.d/test.conf",
        "NETWORK_IPV6_FORWARDING_SYSCTL_DIR_MODE": "0755",
    }
    persisted: list[tuple[str, str]] = []
    _walk_file(task_file, kernel, context, {"/etc"}, persisted)
    return persisted


def _walk_file(
    task_file: Path,
    kernel: Kernel,
    context: dict,
    directories: set[str],
    persisted: list[tuple[str, str]],
) -> None:
    for task in load_yaml_any(str(task_file)):
        if not _all_hold(task.get("when", []), context):
            continue
        if "ansible.builtin.include_tasks" in task:
            included = Path(_render(task["ansible.builtin.include_tasks"], context))
            _walk_file(included, kernel, context, directories, persisted)
            continue
        results = []
        for item in task.get("loop") or [None]:
            scope = {**context, "item": _render(item, context)}
            if "ansible.builtin.set_fact" in task:
                for key, value in task["ansible.builtin.set_fact"].items():
                    context[key] = _render(value, scope)
            elif "ansible.builtin.slurp" in task:
                path = _render(task["ansible.builtin.slurp"]["src"], scope)
                content = base64.b64encode(kernel.read(path).encode()).decode()
                results.append({"content": content})
            elif "ansible.builtin.file" in task:
                module = _render(task["ansible.builtin.file"], scope)
                if module["state"] == "directory":
                    directories.add(module["path"])
            elif "ansible.posix.sysctl" in task:
                module = _render(task["ansible.posix.sysctl"], scope)
                if posixpath.dirname(module["sysctl_file"]) not in directories:
                    raise FileNotFoundError(module["sysctl_file"])
                kernel.write(module["name"], module["value"])
                persisted.append((module["name"], module["value"]))
        if "register" in task:
            context[task["register"]] = (
                {"results": results} if "loop" in task else results[0]
            )


def _boot(persisted: list[tuple[str, str]]) -> Kernel:
    kernel = Kernel("0", "0", "1")
    for name, value in persisted:
        kernel.write(name, value)
    return kernel


class TestForwarding(unittest.TestCase):
    def test_a_slaac_uplink_keeps_its_default_route(self):
        kernel = Kernel("0", "0", "1")
        _walk(kernel, UPLINK)
        self.assertTrue(kernel.route)
        self.assertEqual("2", kernel.values[f"{UPLINK}/accept_ra"])
        self.assertEqual("1", kernel.values["all/forwarding"])

    def test_interfaces_created_later_forward_too(self):
        for default in ("0", "1"):
            with self.subTest(default=default):
                kernel = Kernel("0", default, "1")
                _walk(kernel, UPLINK)
                self.assertEqual("1", kernel.values["default/forwarding"])

    def test_the_persisted_file_replays_in_a_safe_order_at_boot(self):
        kernel = _boot(_walk(Kernel("0", "0", "1"), UPLINK))
        self.assertTrue(kernel.route)
        self.assertEqual("1", kernel.values["all/forwarding"])
        self.assertEqual("1", kernel.values["default/forwarding"])

    def test_an_uplink_that_ignores_or_already_keeps_advertisements_is_left_alone(self):
        for accept_ra in ("0", "2"):
            with self.subTest(accept_ra=accept_ra):
                kernel = Kernel("0", "0", accept_ra)
                persisted = _walk(kernel, UPLINK)
                self.assertNotIn(f"{SYSCTL}{UPLINK}.accept_ra", dict(persisted))
                self.assertEqual(accept_ra, kernel.values[f"{UPLINK}/accept_ra"])
                self.assertEqual("1", kernel.values["all/forwarding"])

    def test_a_host_without_the_drop_in_directory_persists_the_values(self):
        persisted = _walk(Kernel("0", "0", "1"), UPLINK)
        self.assertIn((f"{SYSCTL}all.forwarding", "1"), persisted)

    def test_a_host_without_an_ipv6_default_route_only_forwards(self):
        kernel = Kernel("0", "0", "1")
        persisted = _walk(kernel, "")
        self.assertEqual(
            [f"{SYSCTL}all.forwarding", f"{SYSCTL}default.forwarding"],
            [name for name, _ in persisted],
        )


class TestUplinkOnly(unittest.TestCase):
    def test_docker_enables_forwarding_and_drops_what_is_not_its_own(self):
        kernel = Kernel("0", "0", "1")
        _walk(kernel, UPLINK, UPLINK_ONLY)
        self.assertEqual("0", kernel.values["all/forwarding"])
        kernel.docker_creates_a_dual_stack_bridge()
        self.assertEqual("DROP", kernel.forward_policy)
        self.assertTrue(kernel.route)

    def test_docker_does_so_again_after_a_reboot(self):
        kernel = _boot(_walk(Kernel("0", "0", "1"), UPLINK, UPLINK_ONLY))
        kernel.docker_creates_a_dual_stack_bridge()
        self.assertEqual("DROP", kernel.forward_policy)
        self.assertTrue(kernel.route)

    def test_a_second_deploy_keeps_the_values_docker_set(self):
        kernel = Kernel("0", "0", "1")
        _walk(kernel, UPLINK, UPLINK_ONLY)
        kernel.docker_creates_a_dual_stack_bridge()
        self.assertEqual([], _walk(kernel, UPLINK, UPLINK_ONLY))
        self.assertEqual("1", kernel.values["all/forwarding"])


if __name__ == "__main__":
    unittest.main()
