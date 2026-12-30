"""Every relative include_tasks / import_tasks / include_vars path and every
relative ``src`` a role's task copies or renders must resolve to a real file
through ansible's search bases, and every such path below ``{{ role_path }}``
must exist in the role. A path holding any other expression is left out.

A file moved to another directory (e.g. by a renumbering refactor) otherwise
leaves a dangling path that only surfaces when that code path runs at
deploy time. include_tasks/import_tasks resolve relative to the including file's
directory (and the playbook's tasks/ for shared helpers); include_vars resolves
against the role's vars/ and defaults/; the ``src`` of a copy resolves against
the role's files/, that of a template against its templates/, and both against
the role and the playbook.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache import PROJECT_ROOT
from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any

_TASK_INCLUDES = frozenset({"include_tasks", "import_tasks"})
_VARS_INCLUDES = frozenset({"include_vars"})
_SOURCE_DIRS = {
    "copy": "files",
    "stack_host_copy": "files",
    "template": "templates",
    "stack_host_template": "templates",
}


def _file_ref(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict) and not value.get("remote_src"):
        ref = value.get("file") or value.get("src")
        return ref.strip() if isinstance(ref, str) else None
    return None


def _walk_tasks(node: object):
    if isinstance(node, list):
        for item in node:
            yield from _walk_tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in ("block", "rescue", "always"):
            child = node.get(key)
            if child:
                yield from _walk_tasks(child)


def _role_dir(f: Path) -> Path:
    parts = f.parts
    idx = parts.index("roles")
    return Path(*parts[: idx + 2])


def _tasks_root(f: Path) -> Path:
    parts = f.parts
    return Path(*parts[: parts.index("tasks") + 1])


def _bases(module: str, f: Path) -> tuple[Path, ...]:
    role = _role_dir(f)
    if module in _TASK_INCLUDES:
        return f.parent, _tasks_root(f), PROJECT_ROOT / "tasks", PROJECT_ROOT
    if module in _VARS_INCLUDES:
        return role / "vars", role / "defaults", f.parent, role
    if module in _SOURCE_DIRS:
        return role / _SOURCE_DIRS[module], role, PROJECT_ROOT
    return ()


def _resolves(ref: str | None, module: str, f: Path) -> bool:
    role = f"{_role_dir(f)}/"
    ref = (ref or "").replace("{{ role_path }}/", role)
    if not ref or "{{" in ref or (ref.startswith("/") and not ref.startswith(role)):
        return True
    found = Path.exists if module in _SOURCE_DIRS else Path.is_file
    return any(found(base / ref) for base in _bases(module, f))


class TestRelativeIncludesResolve(unittest.TestCase):
    def test_relative_includes_resolve(self) -> None:  # nocheck: test.text-presence -- parses every role task file  # fmt: skip
        offenders: list[str] = []
        for path_str in iter_project_files(extensions=(".yml", ".yaml")):
            f = Path(path_str)
            posix = f.as_posix()
            if "/roles/" not in posix or "/tasks/" not in posix:
                continue
            try:
                doc = load_yaml_any(path_str, default_if_missing=None)
            except (OSError, ValueError):
                continue
            for task in _walk_tasks(doc):
                for key, value in task.items():
                    module = key.rsplit(".", 1)[-1]
                    if not _bases(module, f):
                        continue
                    ref = _file_ref(value)
                    if not _resolves(ref, module, f):
                        offenders.append(
                            f"{f.relative_to(PROJECT_ROOT).as_posix()}: {module}: {ref}"
                        )
        self.assertEqual(
            [],
            offenders,
            f"{len(offenders)} unresolvable relative include, vars or src path(s); "
            "a moved file left a dangling reference:\n" + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
