from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

ACCESS_CONF = PROJECT_ROOT / "roles/sys-svc-webserver-core/tasks/utils/access/conf.yml"
DEFAULTS = Path("group_vars/all/09_access.yml")
NARROWED_CLASSES = {
    "ACCESS_CLASSES": {
        "public": ["any"],
        "internal": ["mesh", "docker"],
        "administrator": ["mesh"],
    }
}
PLAYBOOK = """---
- name: Refuse access settings beside the edge
  hosts: all
  gather_facts: false
  tasks:
    - name: Run the shadow assert of access/conf.yml
      ansible.builtin.include_tasks: assert.yml
"""


def admin_class(klass: str) -> dict:
    return {
        "applications": {
            "web-app-keycloak": {"routes": {"paths": {"admin": {"class": klass}}}}
        }
    }


def shadow_assert() -> dict:
    return next(
        task
        for task in load_yaml_any(str(ACCESS_CONF))
        if "access_shadows"
        in str((task.get("ansible.builtin.assert") or {}).get("that"))
    )


def run_assert(
    edge_vars: dict, app_vars: dict, *, tor: bool
) -> subprocess.CompletedProcess:
    """
    Args:
        edge_vars: the host_vars of ``edge-1``, the only OpenResty host.
        app_vars: the host_vars of ``app-1``.
        tor: whether the inventory puts ``app-1`` into ``svc-net-tor``.
    """
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        (workdir / DEFAULTS).parent.mkdir(parents=True)
        (workdir / DEFAULTS).write_text(
            read_text(str(PROJECT_ROOT / DEFAULTS)), encoding="utf-8"
        )
        (workdir / "host_vars").mkdir()
        for host, values in (("edge-1", edge_vars), ("app-1", app_vars)):
            (workdir / "host_vars" / f"{host}.yml").write_text(
                json.dumps(values), encoding="utf-8"
            )
        local = f"ansible_connection=local ansible_python_interpreter={sys.executable}"
        (workdir / "inventory.ini").write_text(
            f"[svc-prx-openresty]\nedge-1 {local}\n[apps]\napp-1 {local}\n"
            + ("[svc-net-tor]\napp-1\n" if tor else ""),
            encoding="utf-8",
        )
        (workdir / "assert.yml").write_text(
            json.dumps([shadow_assert()]), encoding="utf-8"
        )
        (workdir / "play.yml").write_text(PLAYBOOK, encoding="utf-8")
        env = {
            **os.environ,
            "ANSIBLE_FILTER_PLUGINS": str(PROJECT_ROOT / "plugins/filter"),
            "PYTHONPATH": str(PROJECT_ROOT),
        }
        return subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(workdir / "inventory.ini"),
                str(workdir / "play.yml"),
            ],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestAccessShadowAssert(unittest.TestCase):
    def assert_passes(
        self, edge_vars: dict, app_vars: dict, *, tor: bool = False
    ) -> None:
        result = run_assert(edge_vars, app_vars, tor=tor)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def assert_refuses(
        self, edge_vars: dict, app_vars: dict, finding: str, *, tor: bool = False
    ) -> None:
        result = run_assert(edge_vars, app_vars, tor=tor)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(finding, result.stdout)

    def test_a_narrowing_on_the_edge_host_passes(self) -> None:
        self.assert_passes(NARROWED_CLASSES, {})

    def test_a_class_narrowing_on_an_app_host_is_refused(self) -> None:
        self.assert_refuses({}, NARROWED_CLASSES, "app-1: ACCESS_CLASSES")

    def test_a_restated_shipped_route_class_passes(self) -> None:
        self.assert_passes({}, admin_class("administrator"))

    def test_a_route_narrowing_on_an_app_host_is_refused(self) -> None:
        self.assert_refuses({}, admin_class("internal"), "app-1: routes")
        self.assert_passes(admin_class("internal"), admin_class("internal"))

    def test_an_onion_switch_off_the_tor_group_is_refused_even_on_the_edge(
        self,
    ) -> None:
        onion = {"ACCESS_ONION_ENABLED": True}
        self.assert_refuses({}, onion, "app-1: ACCESS_ONION_ENABLED")
        self.assert_refuses(onion, onion, "edge-1: ACCESS_ONION_ENABLED")
        self.assert_passes({"ACCESS_ONION_ENABLED": False}, {})

    def test_with_tor_deployed_the_switch_must_stay_on_even_on_the_edge(
        self,
    ) -> None:
        self.assert_passes({}, {}, tor=True)
        self.assert_passes(
            {"ACCESS_ONION_ENABLED": True}, {"ACCESS_ONION_ENABLED": True}, tor=True
        )
        self.assert_refuses(
            {"ACCESS_ONION_ENABLED": False},
            {},
            "edge-1: ACCESS_ONION_ENABLED",
            tor=True,
        )


if __name__ == "__main__":
    unittest.main()
