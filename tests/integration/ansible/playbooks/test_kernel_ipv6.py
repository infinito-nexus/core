# covers: tasks/utils/constructor/kernel_ipv6.yml tasks/stages/01_constructor.yml playbook-sync.yml group_vars/all/08_networks.yml roles/sys-svc-webserver-core/templates/default_server.conf.j2
"""The front proxy listens on IPv6 only where the kernel of the host serves it."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils import PROJECT_ROOT
from tests.utils.role.listeners import listen_targets
from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

STEP = "tasks/utils/constructor/kernel_ipv6.yml"
CONTAINER = PROJECT_ROOT / "tests" / "utils" / "fixtures" / "node_shell.sh"
TEMPLATE = "roles/sys-svc-webserver-core/templates/default_server.conf.j2"


def steps() -> dict[str, list[dict]]:
    """Returns:
    The tasks of each playbook that renders a vhost.
    """
    (sync,) = load_yaml_any(PROJECT_ROOT / "playbook-sync.yml")
    return {
        "deploy": load_yaml_any(PROJECT_ROOT / "tasks/stages/01_constructor.yml"),
        "sync": sync["tasks"],
    }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestKernelIpv6(unittest.TestCase):
    def listens(self, tasks: list[dict], *, kernel_ipv6: bool) -> list[str]:
        """
        Args:
            tasks: the tasks of the playbook.
            kernel_ipv6: whether the kernel shows its list of IPv6 addresses.

        Returns:
            What the default server listens on after the step of the playbook.
        """
        (step,) = [
            task
            for task in tasks
            if str(task.get("ansible.builtin.include_tasks", "")).endswith(STEP)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "roles").symlink_to(PROJECT_ROOT / "roles")
            (base / "tasks").symlink_to(PROJECT_ROOT / "tasks")
            addresses = base / "if_inet6"
            if kernel_ipv6:
                addresses.touch()
            render = {"src": str(PROJECT_ROOT / TEMPLATE), "dest": str(base / "conf")}
            done = play_with_fake_container(
                base,
                CONTAINER,
                [step, {"ansible.builtin.template": render}],
                {
                    "DOMAIN_PRIMARY": "example.org",
                    "NETWORK_KERNEL_IPV6_FILE": str(addresses),
                    "SOFTWARE_NAME": "Infinito.Nexus",
                    "TLS_ENABLED": True,
                    "TLS_MODE": "self_signed",
                },
            )
            self.assertEqual(0, done["rc"], done["output"])
            return listen_targets(read_text(str(base / "conf")))

    def test_the_proxy_asks_only_for_what_the_kernel_serves(self) -> None:
        for playbook, tasks in steps().items():
            for kernel_ipv6, targets in (
                (True, ["80", "[::]:80", "443", "[::]:443"]),
                (False, ["80", "443"]),
            ):
                with self.subTest(playbook=playbook, kernel_ipv6=kernel_ipv6):
                    self.assertEqual(
                        targets, self.listens(tasks, kernel_ipv6=kernel_ipv6)
                    )


if __name__ == "__main__":
    unittest.main()
