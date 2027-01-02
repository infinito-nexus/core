from __future__ import annotations

import shlex
import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment, StrictUndefined, select_autoescape

from tests.utils.ansible_assert import assert_task, evaluate, holds, message
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
CORE = ROLE / "tasks" / "00_core.yml"
CORE_TASKS = load_yaml_any(str(CORE), default_if_missing=[])
ZABBLY_TASKS = load_yaml_any(str(ROLE / "tasks" / "zabbly.yml"), default_if_missing=[])
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES), default_if_missing={})
GENERAL = load_yaml_any(
    str(PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"), default_if_missing={}
)
TEMPLATE = read_text(str(ROLE / "templates" / "zabbly.sources.j2"))
SOURCE = assert_task(CORE, "🛑 Refuse an Incus source the role does not know")
DISTRIBUTION = assert_task(
    CORE, "🛑 Refuse the Zabbly source on a distribution it is not added on"
)


def _task(tasks: list, name: str) -> dict:
    for task in tasks:
        if task.get("name") == name:
            return task
    raise AssertionError(f"no task named {name}")


def _environment() -> Environment:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(CoreFilters().filters())
    return env


def _facts(distribution: str, release: str, architecture: str) -> dict:
    return {
        "distribution": distribution,
        "distribution_release": release,
        "architecture": architecture,
    }


def _scope(source: str, facts: dict) -> dict:
    return {
        "INCUS_SOURCE": source,
        "INCUS_SOURCES": VARS["INCUS_SOURCES"],
        "INCUS_ZABBLY": VARS["INCUS_ZABBLY"],
        "HOST_ARCHITECTURE_BY_KERNEL": GENERAL["HOST_ARCHITECTURE_BY_KERNEL"],
        "ansible_facts": facts,
        "inventory_hostname": "host",
        "role_path": str(ROLE),
    }


def _sources(scope: dict) -> dict:
    rendered = _environment().from_string(TEMPLATE).render(**scope)
    return dict(line.split(": ", 1) for line in rendered.splitlines() if line)


def _key_arguments(scope: dict) -> dict:
    task = _task(
        ZABBLY_TASKS,
        "🔑 Install the Zabbly signing key once its fingerprint matches the pin",
    )
    argv = shlex.split(
        _environment()
        .from_string(task["ansible.builtin.script"]["cmd"])
        .render(**scope)
    )
    return dict(zip(argv[1::2], argv[2::2], strict=True))


def _zabbly_runs(source: str) -> bool:
    include = _task(CORE_TASKS, "📦 Add the Zabbly Incus LTS 6.0 repository")
    return bool(evaluate(include["when"], {"INCUS_SOURCE": source}))


class TestZabblySource(unittest.TestCase):
    def test_default_installs_incus_from_the_distribution(self):
        default = SERVICES["incus"]["source"]
        self.assertFalse(_zabbly_runs(default))
        for distribution in ("Debian", "Archlinux", "Fedora"):
            scope = _scope(default, _facts(distribution, "any", "x86_64"))
            self.assertTrue(holds(SOURCE, scope), distribution)
            self.assertTrue(holds(DISTRIBUTION, scope), distribution)

    def test_zabbly_source_follows_the_host_facts(self):
        self.assertTrue(_zabbly_runs("zabbly"))
        architectures = GENERAL["HOST_ARCHITECTURE_BY_KERNEL"]
        for release, kernel in (("trixie", "x86_64"), ("bookworm", "aarch64")):
            scope = _scope("zabbly", _facts("Debian", release, kernel))
            self.assertTrue(holds(DISTRIBUTION, scope))
            sources = _sources(scope)
            self.assertEqual(sources["Suites"], release)
            self.assertEqual(sources["Architectures"], architectures[kernel])

    def test_zabbly_source_and_key_follow_the_role_settings(self):
        scope = _scope("zabbly", _facts("Debian", "trixie", "x86_64"))
        scope["INCUS_ZABBLY"] = {
            **VARS["INCUS_ZABBLY"],
            "uri": "https://mirror.invalid/incus",
            "key_url": "https://mirror.invalid/key.asc",
            "keyring": "/etc/apt/keyrings/mirror.asc",
            "fingerprint": "F" * 40,
        }
        sources = _sources(scope)
        arguments = _key_arguments(scope)
        self.assertEqual(sources["URIs"], scope["INCUS_ZABBLY"]["uri"])
        self.assertEqual(arguments["--url"], scope["INCUS_ZABBLY"]["key_url"])
        self.assertEqual(
            arguments["--fingerprint"], scope["INCUS_ZABBLY"]["fingerprint"]
        )
        self.assertEqual(arguments["--dest"], scope["INCUS_ZABBLY"]["keyring"])
        self.assertEqual(sources["Signed-By"], arguments["--dest"])

    def test_zabbly_is_refused_off_debian(self):
        for distribution in ("Ubuntu", "Archlinux", "Fedora"):
            scope = _scope("zabbly", _facts(distribution, "any", "x86_64"))
            self.assertFalse(holds(DISTRIBUTION, scope), distribution)
            self.assertIn(distribution, message(DISTRIBUTION, scope))

    def test_unknown_source_is_refused(self):
        scope = _scope("backports", _facts("Debian", "trixie", "x86_64"))
        self.assertFalse(holds(SOURCE, scope))
        self.assertIn("backports", message(SOURCE, scope))


if __name__ == "__main__":
    unittest.main()
