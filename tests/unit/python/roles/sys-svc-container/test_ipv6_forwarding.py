"""IPv6 forwarding in ``standard`` without losing the uplink.

The kernel copies ``all/forwarding`` into ``default/forwarding`` when ``all``
is written, and enabling forwarding purges the default routes learned from
router advertisements on every interface whose ``accept_ra`` is not 2. The
tests walk ``tasks/utils/network/ipv6_forwarding.yml`` over a kernel that
behaves that way, and replay the persisted sysctl file as a boot would.
"""

import base64
import unittest
from pathlib import Path

from jinja2 import Environment

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

FORWARDING = Path(PROJECT_ROOT) / "tasks" / "utils" / "network" / "ipv6_forwarding.yml"
CORE = Path(PROJECT_ROOT) / "roles" / "sys-svc-container" / "tasks" / "00_core.yml"
INCLUDE = "utils/network/ipv6_forwarding.yml"
UPLINK = "eth0"
PROC = "/proc/sys/net/ipv6/conf/"
SYSCTL = "net.ipv6.conf."

_ENV = Environment(autoescape=True)
_ENV.filters["bool"] = bool
_ENV.filters["b64decode"] = lambda text: base64.b64decode(text).decode()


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

    def read(self, path: str) -> str:
        return self.values[path.removeprefix(PROC)] + "\n"

    def write(self, name: str, value: str) -> None:
        key = name.removeprefix(SYSCTL).replace(".", "/")
        self.values[key] = value
        if key == "all/forwarding":
            self.values["default/forwarding"] = value
            if value == "1" and self.values[f"{UPLINK}/accept_ra"] != "2":
                self.route = False


def _walk(kernel: Kernel, uplink: str) -> list[tuple[str, str]]:
    context = {
        "ansible_facts": {"default_ipv6": {"interface": uplink} if uplink else {}},
        "NETWORK_IPV6_FORWARDING_SYSCTL_FILE": "/etc/sysctl.d/test.conf",
    }
    persisted = []
    for task in load_yaml_any(str(FORWARDING)):
        if not _all_hold(task.get("when", []), context):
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
            elif "ansible.posix.sysctl" in task:
                module = _render(task["ansible.posix.sysctl"], scope)
                kernel.write(module["name"], module["value"])
                persisted.append((module["name"], module["value"]))
        if "register" in task:
            context[task["register"]] = (
                {"results": results} if "loop" in task else results[0]
            )
    return persisted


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

    def test_the_default_value_read_first_is_restored(self):
        for default in ("0", "1"):
            with self.subTest(default=default):
                kernel = Kernel("0", default, "1")
                _walk(kernel, UPLINK)
                self.assertEqual(default, kernel.values["default/forwarding"])

    def test_the_persisted_file_replays_in_a_safe_order_at_boot(self):
        kernel = _boot(_walk(Kernel("0", "0", "1"), UPLINK))
        self.assertTrue(kernel.route)
        self.assertEqual("1", kernel.values["all/forwarding"])
        self.assertEqual("0", kernel.values["default/forwarding"])

    def test_an_uplink_that_ignores_or_already_keeps_advertisements_is_left_alone(self):
        for accept_ra in ("0", "2"):
            with self.subTest(accept_ra=accept_ra):
                kernel = Kernel("0", "0", accept_ra)
                persisted = _walk(kernel, UPLINK)
                self.assertNotIn(f"{SYSCTL}{UPLINK}.accept_ra", dict(persisted))
                self.assertEqual(accept_ra, kernel.values[f"{UPLINK}/accept_ra"])
                self.assertEqual("1", kernel.values["all/forwarding"])

    def test_a_host_without_an_ipv6_default_route_only_forwards(self):
        kernel = Kernel("0", "0", "1")
        persisted = _walk(kernel, "")
        self.assertEqual(
            [f"{SYSCTL}all.forwarding", f"{SYSCTL}default.forwarding"],
            [name for name, _ in persisted],
        )


class TestContainerRoleWiring(unittest.TestCase):
    def setUp(self):
        self.tasks = load_yaml_any(str(CORE))
        self.include = next(
            index
            for index, task in enumerate(self.tasks)
            if task.get("ansible.builtin.include_tasks") == INCLUDE
        )

    def test_forwarding_is_set_before_the_daemon_is_installed(self):
        install = next(
            index for index, task in enumerate(self.tasks) if "package_install" in task
        )
        self.assertLess(self.include, install)

    def test_only_the_standard_flavor_forwards(self):
        when = self.tasks[self.include]["when"]
        self.assertTrue(_all_hold(when, {"SYS_SVC_CONTAINER_IPV6": True}))
        self.assertFalse(_all_hold(when, {"SYS_SVC_CONTAINER_IPV6": False}))


if __name__ == "__main__":
    unittest.main()
