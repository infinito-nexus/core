"""The guard that keeps Stalwart 1.x from opening a store from before 1.0.

The marker a finished 1.x deploy leaves on the stack host passes the guard
without touching the store. Without the marker the guard reads every store
that exists, stops when a dedicated database is not running, migrates a store
from before 1.0, stops when the migration leaves it unmigrated, and lets a
fresh install through.
"""

from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.roles.invocations import NESTED_KEYS
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
GUARD = ROLE / "tasks" / "store_guard.yml"
MANAGER_OPS = ROLE / "tasks" / "manager_ops.yml"
VARS = ROLE / ROLE_FILE_VARS_MAIN
CLUSTER = PROJECT_ROOT / "roles" / "svc-db-postgres" / "files" / "python" / "cluster.py"

PASS = "pass"
ENGINE_DOWN = "Ensure the dedicated store database runs"
PRE_1_0 = "Ensure Stalwart opens no store from before 1.0"
OLD_MAJOR = "Ensure PostgreSQL opens the dedicated store database"
MIGRATION = "store_guard/migrate.yml"

SKIPPED = {"skipped": True, "changed": False}
NO_MARKER = {
    "stalwart_store_marker_file": {"changed": False, "stat": {"exists": False}}
}


def _render(template: str, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


def _holds(condition: str, facts: dict) -> bool:
    return _render("{{ (" + condition + ") | bool }}", **facts)


def _module(task: dict, name: str) -> dict | None:
    return task.get(f"ansible.builtin.{name}") or task.get(name)


def _conditions(task: dict) -> list[str]:
    if "when" not in task:
        return []
    when = task["when"]
    return when if isinstance(when, list) else [when]


def _walk(tasks: list[dict], gates: list[str]) -> Iterator[tuple[dict, list[str]]]:
    for task in tasks:
        conditions = gates + _conditions(task)
        nested = [key for key in NESTED_KEYS if key in task]
        if not nested:
            yield task, conditions
        for key in nested:
            yield from _walk(task[key], conditions)


def _layout_version() -> str:
    return load_yaml_any(str(VARS), default_if_missing={})[
        "STALWART_STORE_LAYOUT_VERSION"
    ]


def _written_marker() -> str:
    tasks = load_yaml_any(str(MANAGER_OPS), default_if_missing=[])
    copy = next(
        t["stack_host_copy"]
        for t in tasks
        if t.get("stack_host_copy", {}).get("dest")
        == "{{ STALWART_STORE_MARKER_FILE }}"
    )
    return _render(copy["content"], STALWART_STORE_LAYOUT_VERSION=_layout_version())


def _stop(task: dict, facts: dict) -> str | None:
    failure = _module(task, "fail")
    if failure is not None:
        return f"{task['name']}: {_render(failure['msg'], **facts)}"
    assertion = _module(task, "assert")
    if assertion is None:
        return None
    message = _render(assertion["fail_msg"], **facts)
    if all(_holds(condition, facts) for condition in assertion["that"]):
        return None
    return f"{task['name']}: {message}"


def _facts(*, shared: bool) -> dict:
    return {
        "application_id": ROLE.name,
        "inventory_hostname": "host",
        "lookup": lambda *words: "/".join(words),
        "STALWART_MIGRATE_DIR": "/migrate",
        "STALWART_MIGRATE_SCRIPT": "/migrate/run",
        "STALWART_STORE_MARKER_FILE": "/marker",
        "STALWART_DATABASE_SHARED": shared,
        "STALWART_STORE_LAYOUT_VERSION": _layout_version(),
    }


def _guard(results: dict[str, dict], *, shared: bool) -> str:
    """Walk store_guard.yml in task order, the way Ansible runs it.

    Args:
      results: the result of every task that runs, keyed by its register name,
        and the layout the migration leaves, keyed by MIGRATION; a task that
        runs without an entry fails the test with a KeyError.
      shared: whether the store lives on the shared PostgreSQL.

    Returns:
      the name and the message of the first task that stops, or PASS.
    """
    facts = _facts(shared=shared)
    for task, conditions in _walk(load_yaml_any(str(GUARD), default_if_missing=[]), []):
        if not all(_holds(c, facts) for c in conditions):
            if "register" in task:
                facts[task["register"]] = SKIPPED
            continue
        stop = _stop(task, facts)
        if stop is not None:
            return stop
        set_fact = _module(task, "set_fact")
        include = _module(task, "include_tasks")
        if set_fact is not None:
            facts.update({k: _render(v, **facts) for k, v in set_fact.items()})
        elif include is not None:
            facts["stalwart_store_layout"] = results[include]
        elif _module(task, "assert") is None:
            facts[task["register"]] = results[task["register"]]
    return PASS


def _marker(content: str) -> dict:
    return {
        "stalwart_store_marker_file": {"changed": False, "stat": {"exists": True}},
        "stalwart_store_marker": {
            "changed": False,
            "content": base64.b64encode(content.encode()).decode(),
        },
    }


def _rows(value: str) -> dict:
    return {"changed": False, "rows": [[value]]}


def _stdout(value: str) -> dict:
    return {"changed": False, "stdout": value}


def _detect(root: str, pinned: str) -> str:
    spec = importlib.util.spec_from_file_location("store_guard_cluster", CLUSTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        module.main(["detect", "--root", root, "--target", pinned])
    return printed.getvalue()


def _volume(written_by: str | None, pinned: str) -> dict:
    """Args:
      written_by: the PostgreSQL major of the cluster in the volume, or None
        for a host without the volume.
      pinned: the PostgreSQL major the deploy pins.

    Returns:
      the results by register name; the cluster comes from the real detection
      run on a volume directory with that cluster.
    """
    if written_by is None:
        return {
            "stalwart_store_mountpoint": {"rc": 1, "stderr": "no such volume"},
        }
    with tempfile.TemporaryDirectory() as root:
        cluster = Path(root) / written_by / "docker"
        (cluster / "global").mkdir(parents=True)
        (cluster / "PG_VERSION").write_text(f"{written_by}\n", encoding="utf-8")
        (cluster / "global" / "pg_control").touch()
        detected = _detect(root, pinned)
    return {
        "stalwart_store_mountpoint": {"rc": 0, "stdout": root},
        "stalwart_store_cluster": {"rc": 0, "stdout": detected},
    }


def _shared(layout: str) -> dict:
    return {
        **NO_MARKER,
        "stalwart_store_database": _rows("1"),
        "stalwart_store_layout": _rows(layout),
    }


def _dedicated(engine: str, layout: str | None = None) -> dict:
    results = {
        **NO_MARKER,
        **_volume("19", "19"),
        "stalwart_store_volume": _stdout("stalwart_database\n"),
        "stalwart_store_engine": _stdout(engine),
    }
    if layout is not None:
        results["stalwart_store_layout"] = _rows(layout)
    return results


class TestTheMarkerOfA1xDeployPassesWithoutTheStore(unittest.TestCase):
    def test_a_marked_dedicated_store_passes_with_its_database_down(self):
        results = {**_volume("19", "19"), **_marker(_written_marker())}
        self.assertEqual(_guard(results, shared=False), PASS)

    def test_a_marked_shared_store_passes_without_a_query(self):
        self.assertEqual(_guard(_marker(_written_marker()), shared=True), PASS)

    def test_a_marker_of_another_layout_leaves_the_store_to_be_read(self):
        results = {**_dedicated(""), **_marker("0\n")}
        self.assertIn(ENGINE_DOWN, _guard(results, shared=False))


class TestAHostWithoutAStoreIsAFreshInstall(unittest.TestCase):
    def test_no_store_database_on_the_shared_postgres_passes(self):
        results = {**NO_MARKER, "stalwart_store_database": _rows("0")}
        self.assertEqual(_guard(results, shared=True), PASS)

    def test_no_dedicated_volume_passes(self):
        results = {
            **NO_MARKER,
            **_volume(None, "19"),
            "stalwart_store_volume": _stdout(""),
        }
        self.assertEqual(_guard(results, shared=False), PASS)


class TestASharedStoreIsRead(unittest.TestCase):
    def test_a_store_from_before_1_0_is_migrated(self):
        results = {**_shared("bigint"), MIGRATION: _rows("bytea")}
        self.assertEqual(_guard(results, shared=True), PASS)

    def test_a_store_the_migration_leaves_before_1_0_stops_the_deploy(self):
        results = {**_shared("bigint"), MIGRATION: _rows("bigint")}
        self.assertIn(PRE_1_0, _guard(results, shared=True))

    def test_a_1_x_store_passes(self):
        self.assertEqual(_guard(_shared("bytea"), shared=True), PASS)

    def test_a_database_without_a_store_passes(self):
        self.assertEqual(_guard(_shared("absent"), shared=True), PASS)


class TestADedicatedStoreIsReadInItsRunningDatabase(unittest.TestCase):
    def test_a_stopped_database_stops_the_deploy_before_any_query(self):
        self.assertIn(ENGINE_DOWN, _guard(_dedicated(""), shared=False))

    def test_a_store_from_before_1_0_is_migrated(self):
        results = {**_dedicated("4f2a9c1e7b3d\n", "bigint"), MIGRATION: _rows("bytea")}
        self.assertEqual(_guard(results, shared=False), PASS)

    def test_a_store_the_migration_leaves_before_1_0_stops_the_deploy(self):
        results = {**_dedicated("4f2a9c1e7b3d\n", "bigint"), MIGRATION: _rows("bigint")}
        self.assertIn(PRE_1_0, _guard(results, shared=False))

    def test_a_1_x_store_passes(self):
        self.assertEqual(
            _guard(_dedicated("4f2a9c1e7b3d\n", "bytea"), shared=False), PASS
        )


class TestADedicatedVolumeOfAnOlderPostgresStopsTheDeploy(unittest.TestCase):
    def test_a_marked_host_stops_before_the_newer_postgres_replaces_the_old(self):
        results = {**_volume("18", "19"), **_marker(_written_marker())}
        self.assertIn(OLD_MAJOR, _guard(results, shared=False))

    def test_an_unmarked_host_stops_before_its_store_is_read(self):
        self.assertIn(
            OLD_MAJOR, _guard({**NO_MARKER, **_volume("18", "19")}, shared=False)
        )

    def test_the_message_names_the_pin_that_keeps_the_data_readable(self):
        results = {**_volume("18", "19"), **_marker(_written_marker())}
        self.assertIn(
            f'applications.{ROLE.name}.services.postgres.version to "18"',
            _guard(results, shared=False),
        )

    def test_a_store_from_before_18_is_never_told_to_pin_its_major(self):
        stop = _guard(
            {**_volume("17", "19"), **_marker(_written_marker())}, shared=False
        )
        self.assertIn(OLD_MAJOR, stop)
        self.assertNotIn("services.postgres.version", stop)

    def test_the_older_major_pinned_in_the_inventory_passes(self):
        results = {**_volume("18", "18"), **_marker(_written_marker())}
        self.assertEqual(_guard(results, shared=False), PASS)


if __name__ == "__main__":
    unittest.main()
