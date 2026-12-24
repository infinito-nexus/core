from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-ai-agent-orchestrator"
VARS = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
MODULES = ROLE / "files" / "python"
STAGED_MODULE = re.compile(r"/files/python/(\w+\.py)'")
PROBE = """
import importlib, sys
sys.meta_path[:] = [f for f in sys.meta_path if not getattr(f, "__module__", "").startswith("__editable__")]
sys.path.insert(0, ".")
from agents.routines import discover, load
names = discover()
for name in names:
    load(name)
for module in sys.argv[1:]:
    importlib.import_module(module)
print(len(names))
"""


def _imported_from() -> list[ast.ImportFrom]:
    return [
        node
        for path in sorted(MODULES.glob("*.py"))
        for node in ast.walk(ast.parse(read_text(str(path))))
        if isinstance(node, ast.ImportFrom)
    ]


def _server_imports() -> list[str]:
    modules = []
    for node in _imported_from():
        if (MODULES / f"{node.module}.py").is_file():
            modules.append(node.module)
        elif node.module.split(".")[0] in ("utils", "agents"):
            modules.extend(
                f"{node.module}.{alias.name}"
                if (
                    PROJECT_ROOT / node.module.replace(".", "/") / f"{alias.name}.py"
                ).is_file()
                else node.module
                for alias in node.names
            )
    return sorted(set(modules))


def _image_modules() -> set[str]:
    """Returns:
    The files of ``files/python`` the role stages and its Dockerfile copies.
    """
    copied = {
        source
        for line in read_text(str(ROLE / "files" / "Dockerfile")).splitlines()
        if line.startswith("COPY ")
        for source in line.split()[1:-1]
    }
    tasks = read_text(str(ROLE / "tasks" / "00_core.yml"))
    return copied.intersection(STAGED_MODULE.findall(tasks))


def _stage(build: Path) -> None:
    for name in _image_modules():
        shutil.copyfile(MODULES / name, build / name)
    for relative in VARS["AGENT_ORCHESTRATOR_LIBS"]:
        target = build / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT / relative, target)
    routines = VARS["AGENT_ORCHESTRATOR_ROUTINES_DIR"]
    shutil.copytree(
        PROJECT_ROOT / routines,
        build / routines,
        ignore=shutil.ignore_patterns("__pycache__"),
    )


class TestImageContents(unittest.TestCase):
    def test_the_staged_files_load_every_routine_and_server_import(self) -> None:
        modules = _server_imports()
        self.assertIn("utils.orchestrator.scheduler", modules)
        self.assertIn("measured_load", modules)
        self.assertIn("server.py", _image_modules())
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            _stage(build)
            result = subprocess.run(
                [sys.executable, "-I", "-c", PROBE, *modules],
                cwd=build,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertGreater(int(result.stdout.strip()), 0)


if __name__ == "__main__":
    unittest.main()
