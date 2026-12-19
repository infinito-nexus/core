from __future__ import annotations

import ast
import os
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text

PYTHON = PROJECT_ROOT / "roles" / "web-app-semaphore" / "files" / "python"
SPAWN_CALLS = {
    "subprocess": {"Popen", "run", "call", "check_call", "check_output"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    "os": {
        "system",
        "popen",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
        "posix_spawn",
        "posix_spawnp",
    },
}
BARE_SPAWN_NAMES = {
    "Popen",
    "check_call",
    "check_output",
    "posix_spawn",
    "posix_spawnp",
}
PLANTED_SPAWN = '        subprocess.Popen(["tofu", "apply"])\n'
PLANT_ANCHOR = "    def run(self, *arguments, capture=False):\n"
DISGUISED_SPAWNS = (
    "from subprocess import Popen as P\nP(['tofu', 'apply'])\n",
    "from subprocess import run\nrun(['tofu', 'apply'])\n",
    "import subprocess as sp\nsp.run(['tofu', 'apply'])\n",
    "import subprocess\nARGV = ['tofu', 'apply']\nsubprocess.Popen(ARGV)\n",
    "import asyncio\nasyncio.create_subprocess_exec('tofu', 'apply')\n",
    "import os\nos.execvp('tofu', ['tofu', 'apply'])\n",
)


def modules():
    """Returns:
    ``{path below files/python: source}`` of every module there.
    """
    prefix = f"{PYTHON}{os.sep}"
    return {
        str(Path(path).relative_to(PYTHON)): read_text(path)
        for path in sorted(iter_project_files(extensions=(".py",)))
        if path.startswith(prefix)
    }


def _imports(tree):
    """Args:
        tree: a parsed module.

    Returns:
        ``({alias: module}, {name: (module, function)})`` of its ``import x
        as y`` and ``from x import f as g`` statements.
    """
    modules, functions = {}, {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                functions[alias.asname or alias.name] = (node.module, alias.name)
    return modules, functions


def _spawns(function, modules, functions):
    if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
        module = modules.get(function.value.id, function.value.id)
        return function.attr in SPAWN_CALLS.get(module, set())
    if not isinstance(function, ast.Name):
        return False
    module, name = functions.get(function.id, (None, function.id))
    return name in SPAWN_CALLS.get(module, set()) or name in BARE_SPAWN_NAMES


def _is_tofu(value):
    return value == "tofu" or value.startswith("tofu ") or value.endswith("/tofu")


def _constants_tofu(node):
    return any(
        isinstance(part, ast.Constant)
        and isinstance(part.value, str)
        and _is_tofu(part.value)
        for part in ast.walk(node)
    )


def _bound_tofu(tree):
    """Args:
        tree: a parsed module.

    Returns:
        Every name an assignment binds to a value naming ``tofu``.
    """
    return {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _constants_tofu(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _names_tofu(node, bound):
    return _constants_tofu(node) or any(
        isinstance(part, ast.Name) and part.id in bound for part in ast.walk(node)
    )


def direct_tofu_findings(sources):
    """Args:
        sources: :func:`modules`, possibly planted.

    Returns:
        One finding per call that starts a process naming ``tofu`` itself,
        directly, through an import alias or a name bound to its argv,
        instead of handing it to the run's sandbox.
    """
    findings = []
    for name, source in sorted(sources.items()):
        tree = ast.parse(source)
        modules, functions = _imports(tree)
        bound = _bound_tofu(tree)
        findings += [
            f"{name}:{node.lineno} starts tofu outside the run's sandbox"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _spawns(node.func, modules, functions)
            and _names_tofu(node, bound)
        ]
    return findings


class TestTheOneSpawnPoint(unittest.TestCase):
    def test_every_tofu_call_runs_in_the_run_sandbox(self):
        sources = modules()
        self.assertTrue(sources)
        self.assertEqual(direct_tofu_findings(sources), [])

    def test_negative_control_a_direct_tofu_spawn_is_caught(self):
        sources = modules()
        session = sources["provision/session.py"]
        planted = session.replace(PLANT_ANCHOR, PLANT_ANCHOR + PLANTED_SPAWN)
        self.assertNotEqual(planted, session)
        findings = direct_tofu_findings(sources | {"provision/session.py": planted})
        self.assertEqual(len(findings), 1)
        self.assertTrue(findings[0].startswith("provision/session.py:"), findings)

    def test_negative_control_an_aliased_or_bound_tofu_spawn_is_caught(self):
        for planted in DISGUISED_SPAWNS:
            with self.subTest(planted=planted):
                findings = direct_tofu_findings({"planted.py": planted})
                self.assertEqual(len(findings), 1, findings)


if __name__ == "__main__":
    unittest.main()
