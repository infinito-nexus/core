from __future__ import annotations

import unittest

from jinja2 import DictLoader, Environment, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

AGENTS = {"web-app-hermes": "hermes", "web-app-openclaw": "openclaw"}
COMPOSE_BASE = "roles/sys-svc-compose/templates/base.yml.j2"
CONTAINER_BASE = "roles/sys-svc-container/templates/base.yml.j2"
DEVICES = ["/dev/ttyUSB0", "/dev/video0"]
HOTPLUG_CLASSES = load_yaml_any(
    str(PROJECT_ROOT / "roles" / "svc-ai-robot" / ROLE_FILE_VARS_MAIN),
    default_if_missing={},
)["ROBOT_HOTPLUG_CLASSES"]


def _lookup(name: str, *args, **_kwargs):
    if name == "compose_only":
        return f"{args[0]}: {args[1]}"
    if name == "config":
        return False
    if name == "template":
        return "build:\n  context: ."
    return ""


def _service(
    template: str,
    role: str,
    flavor: str,
    lookup=_lookup,
    **robot: list,
) -> dict:
    env = Environment(
        loader=DictLoader(
            {"compose": template, COMPOSE_BASE: "services:\n", CONTAINER_BASE: ""}
        ),
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    rendered = env.get_template("compose").render(
        application_id=role,
        group_names=["svc-ai-robot", role],
        **{"ROBOT_DEVICE_ALLOWLIST": DEVICES, "ROBOT_DEVICE_HOTPLUG": [], **robot},
        ROBOT_HOTPLUG_CLASSES=HOTPLUG_CLASSES,
        ROBOT_ISOLATION=flavor,
        SANDBOX_RUNTIME="kata",
        lookup=lookup,
    )
    return load_yaml_str(rendered)["services"][AGENTS[role]]


def _check(case: unittest.TestCase, lookup=_lookup) -> None:
    for role, template in TEMPLATES.items():
        kata = _service(template, role, "kata", lookup)
        case.assertEqual(kata.get("runtime"), "kata", role)
        case.assertEqual(kata.get("devices"), DEVICES, role)
        for flavor in ("incus-vm", "incus-container", "docker"):
            plain = _service(template, role, flavor, lookup)
            case.assertNotIn("runtime", plain, (role, flavor))
            case.assertEqual(plain.get("devices"), DEVICES, (role, flavor))


TEMPLATES = {
    role: read_text(str(PROJECT_ROOT / "roles" / role / ROLE_FILE_TEMPL_COMPOSE))
    for role in AGENTS
}


class TestAgentRuntime(unittest.TestCase):
    def test_the_kata_flavor_keeps_the_runtime_next_to_the_devices(self):
        _check(self)

    def test_dropping_the_kata_runtime_fails_the_check(self):
        def without_runtime(name: str, *args, **kwargs):
            return "" if name == "compose_only" else _lookup(name, *args, **kwargs)

        with self.assertRaises(AssertionError):
            _check(self, without_runtime)

    def test_a_hotplug_only_agent_carries_its_classes_and_no_devices(self):
        for role, template in TEMPLATES.items():
            hotplug = _service(
                template,
                role,
                "incus-container",
                ROBOT_DEVICE_ALLOWLIST=[],
                ROBOT_DEVICE_HOTPLUG=["video4linux"],
            )
            self.assertNotIn("devices", hotplug, role)
            self.assertEqual(
                hotplug.get("x-infinito-hotplug"),
                [{"glob": "/dev/video*", "major": 81, "bus": "usb"}],
                role,
            )
            static = _service(template, role, "incus-container")
            self.assertNotIn("x-infinito-hotplug", static, role)
            self.assertEqual(static.get("devices"), DEVICES, role)


if __name__ == "__main__":
    unittest.main()
