from __future__ import annotations

import importlib
import unittest
from typing import ClassVar

from utils.cache.files import PROJECT_ROOT
from utils.tests.buckets import buckets, register

_unit = importlib.import_module(
    "roles.sys-front-inj-design.tests.unit.python.test_resolve_render_once"
)
DOMAIN = _unit.DOMAIN
ONION = _unit.ONION
resolve_tasks = _unit.resolve_tasks
run_tasks = _unit.run_tasks

SOURCES = (
    "templates/style.css.j2",
    "files/style.css",
    "files/logo.css",
    "templates/design.js.j2",
    "templates/design.js",
)
SHALLOW = "lookup('template_shallow', "
BUILTIN = "lookup('template', "


def _roles_with_design_sources() -> list[str]:
    return sorted(
        role.name
        for role in (PROJECT_ROOT / "roles").iterdir()
        if any((role / source).is_file() for source in SOURCES)
    )


def _builtin(value):
    if isinstance(value, str):
        return value.replace(SHALLOW, BUILTIN)
    if isinstance(value, dict):
        return {key: _builtin(item) for key, item in value.items()}
    return value


def base_tasks():
    """Return the resolve tasks with every shallow lookup swapped back.

    Returns:
        ``[style_task, script_task]`` rendering through ``ansible.builtin.template``.
    """
    return [_builtin(task) for task in resolve_tasks()]


def _outcome(tasks, app, vhost, logo) -> tuple[object, ...]:
    try:
        facts, renders = run_tasks(tasks, app, vhost, logo)
    except Exception as error:
        causes = []
        while error is not None:
            causes.append(f"{type(error).__name__}: {error}".replace(SHALLOW, BUILTIN))
            error = error.__cause__
        return ("error", causes)
    return ("facts", facts, {k: type(v) for k, v in facts.items()}, renders)


class _ShallowMatchesBuiltinForEveryRole:
    """
    Args:
        roles: the roles with design sources the class renders.
    """

    roles: ClassVar[tuple[str, ...]]

    def test_every_role_variant_sets_identical_facts_or_fails_identically(
        self,
    ) -> None:
        shallow_tasks, builtin_tasks = resolve_tasks(), base_tasks()
        self.assertNotEqual(shallow_tasks, builtin_tasks)
        self.assertNotIn(SHALLOW, repr(builtin_tasks))
        rendered = 0
        for app in self.roles:
            for vhost in (f"x.app.{DOMAIN}", f"x.app.{ONION}"):
                for logo in (True, False):
                    with self.subTest(app=app, vhost=vhost, logo=logo):
                        shallow = _outcome(shallow_tasks, app, vhost, logo)
                        builtin = _outcome(builtin_tasks, app, vhost, logo)
                        self.assertEqual(shallow, builtin)
                        rendered += shallow[0] == "facts"
        self.assertGreater(rendered, len(self.roles))


ROLE_BUCKETS = buckets(_roles_with_design_sources(), 6)
for _index, _bucket in enumerate(ROLE_BUCKETS):
    register(
        globals(),
        f"TestShallowMatchesBuiltinForEveryRole_bucket_{_index}",
        _ShallowMatchesBuiltinForEveryRole,
        roles=_bucket,
    )


if __name__ == "__main__":
    unittest.main()
