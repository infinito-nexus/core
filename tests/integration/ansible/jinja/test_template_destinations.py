from __future__ import annotations

import re
import unittest
from collections import defaultdict
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import iter_project_files
from utils.roles.invocations import LOOP_KEYS, iter_tasks
from utils.roles.mapping import ROLE_FILE_DEFAULTS_MAIN
from utils.templating.ansible import _trust_as_template
from utils.tests.caches import reset_caches

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

ROLES_DIR = PROJECT_ROOT / "roles"
STACK_ROLE = "sys-svc-compose"
LOOP_VAR = "item"
TEMPLATE_MODULES = ("template", "ansible.builtin.template", "stack_host_template")
FACT_MODULES = ("set_fact", "ansible.builtin.set_fact")
HOST = {
    "ansible_facts": {
        "processor_vcpus": 4,
        "memtotal_mb": 8192,
        "os_family": "Archlinux",
    },
    "applications": {},
    "users": {},
    "groups": {},
    "group_names": ["svc-registry-cache", "web-app-dashboard"],
    "networks": {"internet": {"ip4": "198.51.100.7", "ip6": "", "dns": ""}},
    "inventory_hostname": "localhost",
    "playbook_dir": str(PROJECT_ROOT),
    "DOMAIN_PRIMARY": "infinito.test",
    "SYSTEM_EMAIL_DOMAIN": "infinito.test",
}
ARGUMENTS = {
    "MATRIX_BRIDGES": [{"bridge_name": "example"}],
    "_database_consumer_id": "web-app-gitlab",
    "_tpl": {"dest": "/judged/at/the/role_templates/entry"},
    "domain": _trust_as_template("{{ lookup('domain', 'web-app-dashboard') }}"),
    "item": "example.j2",
    "legal_document": {"name": "example", "lang": "en"},
    "paused_entry": {"key": "example"},
    "sso_proxy_instance": {
        "config_file": "example.cfg",
        "alpha_config_file": "example.yml",
    },
    "semaphore_platform_runner": _trust_as_template(
        "{{ SEMAPHORE_PLATFORM_RUNNERS[0] }}"
    ),
    "system_service_id": "sys-ctl-alm-compose",
}

_UNDEFINED = re.compile(r"'(?P<name>\w+)' is undefined")


@cache
def _load(path: Path) -> Any:
    """
    Args:
        path: a YAML file; one that does not exist is empty.
    """
    if not path.is_file():
        return {}
    return DataLoader().load_from_file(str(path), trusted_as_template=True) or {}


@cache
def _role_files() -> dict[tuple[str, str], list[Path]]:
    found: dict[tuple[str, str], list[Path]] = defaultdict(list)
    globs = [f"roles/*/{folder}/**" for folder in ("tasks", "handlers", "vars")]
    for name in sorted(iter_project_files(extensions=(".yml",), globs=globs)):
        path = Path(name)
        role, folder = path.relative_to(ROLES_DIR).parts[:2]
        found[role, folder].append(path)
    return found


def _task_files(role: str) -> list[Path]:
    return _role_files()[role, "handlers"] + _role_files()[role, "tasks"]


def _loop(task: dict[str, Any]) -> tuple[str, Any]:
    """
    Args:
        task: one task.

    Returns:
        The name of the loop variable and the items as the task spells them, None
        without a loop.
    """
    control = task.get("loop_control")
    named = control.get("loop_var") if isinstance(control, dict) else None
    return named or LOOP_VAR, next(
        (task[key] for key in LOOP_KEYS if key in task), None
    )


def handed_over(tasks: Any) -> dict[str, list[tuple[bool, Any]]]:
    """
    Args:
        tasks: a parsed task file.

    Returns:
        What the tasks give each name through ``vars``, ``set_fact`` or a loop, as
        ``(is_loop, value)`` pairs; the value of a loop holds its items.
    """
    found: dict[str, list[tuple[bool, Any]]] = defaultdict(list)
    for task in iter_tasks(tasks):
        for key in ("vars", *FACT_MODULES):
            given = task.get(key)
            for name, value in (given if isinstance(given, dict) else {}).items():
                found[str(name)].append((False, value))
        name, items = _loop(task)
        if items is not None and name != LOOP_VAR:
            found[name].append((True, items))
    return found


def destinations(task: dict[str, Any]) -> Iterator[Any]:
    """
    Args:
        task: one task; ``role_templates`` entries count like template tasks.

    Yields:
        Each path the task renders a template to, or the whole spelling when it
        does not show the path, which no judgement passes.
    """
    given = task.get("vars")
    entries = given.get("role_templates") if isinstance(given, dict) else None
    specs = [task[module] for module in TEMPLATE_MODULES if module in task]
    specs += entries if isinstance(entries, list) else [entries] if entries else []
    for spec in specs:
        if isinstance(spec, dict):
            yield spec.get("dest_dir") or spec.get("dest")
        else:
            yield spec


class Renderer:
    """
    Args:
        scope: the variables the role has in every play.
        values: name to what task files hand over, see ``handed_over``.
    """

    def __init__(
        self,
        scope: dict[str, Any],
        values: defaultdict[str, list[tuple[bool, Any]]],
    ) -> None:
        self.scope = scope
        self.values = values

    def _marked(self, raw: Any, scope: dict[str, Any]) -> tuple[Any, str, list[str]]:
        """
        Args:
            raw: the expression as the task file spells it.
            scope: the known variables.

        Returns:
            The result with a marker in place of every unknown name, the reason
            there is none, and the unknown names.
        """
        unknown: list[str] = []
        while True:
            try:
                templar = Templar(loader=DataLoader(), variables=scope)
                return templar.template(raw), "", unknown
            except AnsibleError as error:
                missing = _UNDEFINED.search(str(error))
                if not missing or missing["name"] in scope:
                    return None, " ".join(str(error).split()), unknown
                unknown.append(missing["name"])
                scope = {
                    **scope,
                    unknown[-1]: ARGUMENTS.get(unknown[-1], f"<{unknown[-1]}>"),
                }

    def _candidates(self, name: str) -> Iterator[Any]:
        """
        Args:
            name: the unknown name.

        Yields:
            Each value a task file gives it.
        """
        for is_loop, value in self.values[name]:
            if not is_loop:
                yield value
                continue
            items = self._marked(value, self.scope)[0]
            yield from items if isinstance(items, list) else []

    def judge(self, raw: Any, given: dict[str, Any]) -> list[str]:
        """
        Args:
            raw: the destination as the task file spells it.
            given: the variables of the task.

        Returns:
            What is wrong with it, nothing when it is absolute.
        """
        result, problem, unknown = self._marked(raw, {**self.scope, **given})
        text = str(result)
        if not problem:
            if text.startswith("/"):
                return []
            if not text.startswith("<"):
                return [f"{raw} is relative, it renders to {text!r}"]
            unknown = [name for name in unknown if text.startswith(f"<{name}>")]
        if handed := self._handed(unknown, given):
            return [found for each in handed for found in self.judge(raw, each)]
        return [f"{raw} cannot be rendered: {problem or text}"]

    def _handed(self, unknown: list[str], given: dict[str, Any]) -> list[dict]:
        """
        Args:
            unknown: the names a destination needs and the role does not hold.
            given: the variables of the task.

        Returns:
            The variables with each value task files give the first of the names
            any of them gives one.
        """
        for name in unknown:
            if values := list(self._candidates(name)):
                return [{**given, name: value} for value in values]
        return []

    def findings(self, tasks: Any) -> list[str]:
        """
        Args:
            tasks: the parsed task file.

        Returns:
            What is wrong with its template destinations.
        """
        return [
            finding
            for task in iter_tasks(tasks)
            for raw in destinations(task)
            for given in self._passes(task)
            for finding in self.judge(raw, given)
        ]

    def _passes(self, task: dict[str, Any]) -> list[dict[str, Any]]:
        """
        Args:
            task: one task.

        Returns:
            The variables of the task for each pass of its loop, once without one.
        """
        given = task.get("vars")
        given = given if isinstance(given, dict) else {}
        name, items = _loop(task)
        if items is not None and not isinstance(items, list):
            items = self._items(items, given)
        if not items:
            return [given]
        return [{**given, name: item} for item in items]

    def _items(self, raw: Any, given: dict[str, Any]) -> list[Any]:
        """
        Args:
            raw: the items of a loop as the task spells them.
            given: the variables of the task.

        Returns:
            The items, a list another task hands over included.
        """
        result, _, unknown = self._marked(raw, {**self.scope, **given})
        if isinstance(result, list):
            return result
        return [
            item
            for each in self._handed(unknown, given)
            for item in self._items(raw, each)
        ]


@cache
def _group_variables() -> dict[str, Any]:
    merged: dict[str, Any] = {}
    globs = ("group_vars/all/**",)
    for name in sorted(iter_project_files(extensions=(".yml",), globs=globs)):
        merged.update(_load(Path(name)))
    return merged


def role_scope(role_dir: Path) -> dict[str, Any]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        The variables the role renders its destinations with.
    """
    scope = {**_load(role_dir / ROLE_FILE_DEFAULTS_MAIN), **_group_variables()}
    for path in _role_files()[role_dir.name, "vars"]:
        scope.update(_load(path))
    return {
        **scope,
        **HOST,
        "application_id": role_dir.name,
        "role_path": str(role_dir),
    }


class TestTemplateDestinations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        reset_caches(files_changed=False)

    def test_every_role_renders_its_templates_to_an_absolute_path(self) -> None:
        found: list[str] = []
        for role_dir in sorted(p for p in ROLES_DIR.iterdir() if p.is_dir()):
            files = _task_files(role_dir.name)
            values: dict[str, list[tuple[bool, Any]]] = defaultdict(list)
            for path in [*files, *_task_files(STACK_ROLE)]:
                for name, given in handed_over(_load(path)).items():
                    values[name] += given
            renderer = Renderer(role_scope(role_dir), values)
            for path in files:
                rel = path.relative_to(PROJECT_ROOT)
                found += [f"{rel}: {item}" for item in renderer.findings(_load(path))]
        self.assertEqual(
            [],
            found,
            "\n" + "\n".join(found) + "\n\nFix: start the destination at an absolute "
            "directory, such as lookup('container', application_id, "
            "'directories.instance'). For a name only a caller in another role hands "
            "over, add an example to ARGUMENTS.",
        )


class TestTheCheckCatchesWhatItGuards(unittest.TestCase):
    ENTRY = "roles/sys-svc-compose/tasks/utils/render_replicated_templates.yml"

    def _findings(self, *tasks: dict[str, Any], **scope: Any) -> list[str]:
        values: dict[str, list[tuple[bool, Any]]] = defaultdict(list)
        for name, given in handed_over(list(tasks)).items():
            values[name] += given
        return Renderer(scope, values).findings(list(tasks))

    def _entry(self, **entry: Any) -> dict[str, Any]:
        return {
            "ansible.builtin.include_tasks": {"file": self.ENTRY},
            "vars": {"role_templates": [{"src": "a.conf.j2", **entry}]},
        }

    def test_a_relative_destination_is_named_with_what_it_renders_to(self) -> None:
        dest = _trust_as_template("{{ DEMO_DIR }}/a.conf")
        for task in (
            {"ansible.builtin.template": {"src": "a.conf.j2", "dest": dest}},
            {"stack_host_template": {"src": "a.conf.j2", "dest": dest}},
            {"block": [{"template": {"src": "a.conf.j2", "dest": dest}}]},
            self._entry(dest=dest),
            self._entry(dest_dir=dest),
        ):
            with self.subTest(task=task):
                (finding,) = self._findings(task, DEMO_DIR="config")
                self.assertIn("'config/a.conf'", finding)
                self.assertEqual([], self._findings(task, DEMO_DIR="/opt/config"))

    def test_a_spelling_that_hides_the_destination_does_not_pass(self) -> None:
        for task in (
            {"ansible.builtin.template": "src=a.conf.j2 dest=/etc/a.conf"},
            {
                "include_tasks": "one.yml",
                "vars": {"role_templates": _trust_as_template("{{ DEMO_LIST }}")},
            },
        ):
            with self.subTest(task=task):
                self.assertEqual(
                    1, len(self._findings(task, DEMO_LIST=[{"dest": "/etc/a.conf"}]))
                )

    def test_an_empty_directory_variable_is_relative_too(self) -> None:
        dest = _trust_as_template("{{ [DEMO_DIR, 'a.conf'] | path_join }}")
        self.assertEqual(1, len(self._findings(self._entry(dest=dest), DEMO_DIR="")))

    def test_every_item_of_a_loop_is_judged(self) -> None:
        task = {
            "ansible.builtin.template": {
                "src": "a.j2",
                "dest": _trust_as_template("{{ item.dest }}"),
            },
            "loop": [{"dest": "/etc/a.conf"}, {"dest": "b.conf"}],
        }
        (finding,) = self._findings(task)
        self.assertIn("'b.conf'", finding)

    def test_a_loop_over_what_another_task_hands_over_is_judged(self) -> None:
        fact = {"ansible.builtin.set_fact": {"demo_files": {"/etc/a": 1, "b": 2}}}
        task = {
            "ansible.builtin.template": {
                "src": "a.j2",
                "dest": _trust_as_template("{{ demo_file.key ~ '.conf' }}"),
            },
            "loop": _trust_as_template("{{ demo_files | dict2items }}"),
            "loop_control": {"loop_var": "demo_file"},
        }
        (finding,) = self._findings(fact, task)
        self.assertIn("'b.conf'", finding)

    def test_a_directory_handed_over_by_another_task_is_judged(self) -> None:
        dest = _trust_as_template("{{ demo_dir }}/a.conf")
        for task in (
            {"ansible.builtin.set_fact": {"demo_dir": "config"}},
            {"include_tasks": "one.yml", "vars": {"demo_dir": "config"}},
            {
                "include_tasks": "one.yml",
                "loop": ["config"],
                "loop_control": {"loop_var": "demo_dir"},
            },
        ):
            with self.subTest(task=task):
                (finding,) = self._findings(task, self._entry(dest=dest))
                self.assertIn("'config/a.conf'", finding)

    def test_a_directory_nobody_hands_over_is_named(self) -> None:
        dest = _trust_as_template("{{ demo_dir }}/a.conf")
        (finding,) = self._findings(self._entry(dest=dest))
        self.assertIn("cannot be rendered: <demo_dir>/a.conf", finding)


if __name__ == "__main__":
    unittest.main()
