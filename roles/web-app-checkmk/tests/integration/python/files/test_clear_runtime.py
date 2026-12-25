# covers: roles/web-app-checkmk/files/shell/* roles/web-app-checkmk/meta/volumes.yml roles/web-app-checkmk/tasks/utils/stack/* roles/web-app-checkmk/templates/env.j2 roles/web-app-checkmk/vars/main.yml
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from ansible.plugins.filter.core import path_join
from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.lookup.container_volumes import container_volumes
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

APPLICATION_ID = "web-app-checkmk"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
STAGE = ROLE / "tasks/utils/stack/stage.yml"
HOOK_DIR = PurePosixPath("/docker-entrypoint.d/pre-entrypoint")
SITE = "cmk"
PID_FILES = ("tmp/apache/run/apache.pid", "tmp/run/mkeventd/pid")
RUNTIME_DATA = {
    "tmp/initialized": "",
    "tmp/check_mk/counters/host": "rates",
}
SITE_DATA = {
    "etc/htpasswd": "cmkadmin:hash",
    "var/check_mk/rrd/host/load.rrd": "history",
    "var/omd/tmpfs-dump.tar": "counters",
}


def _lookup(name: str, *terms: str) -> str:
    """Answer the lookups the paths of the hook are built from.

    Args:
        name: the lookup plugin.
        terms: its terms.

    Returns:
        The path in the repository for ``path_absolute``, else a placeholder
        that names the lookup.
    """
    if name == "path_absolute":
        return str(PROJECT_ROOT.joinpath(*terms))
    return "/" + "/".join((name, *terms))


def _environment() -> Environment:
    environment = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"roles/sys-svc-container/templates/env.j2": ""}),
                FileSystemLoader(ROLE / "templates"),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    environment.globals["lookup"] = _lookup
    environment.filters["path_join"] = path_join
    environment.filters["dotenv_quote"] = str
    return environment


def _staged() -> dict[str, tuple[Path, int]]:
    """
    Returns:
        The repository file and the mode behind every host path the role stages.
    """
    variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    environment = _environment()
    staged = {}
    for task in load_yaml_any(str(STAGE)):
        if not environment.compile_expression(str(task.get("when", True)))():
            continue
        for template in task["vars"]["role_templates"]:
            name = template["dest"].strip("{} ")
            dest = environment.from_string(variables[name]).render(
                application_id=APPLICATION_ID
            )
            source = Path(environment.from_string(template["src"]).render())
            staged[dest] = (source, int(template["mode"], 8))
    return staged


def _hooks(folder: Path) -> list[Path]:
    """Place the hooks the container finds in ``pre-entrypoint`` into a folder.

    Args:
        folder: the directory the hooks are written to, each with the rights that
            both its host file and its mount grant: swarm applies the mode of
            the mount, Compose may bind the host file as it is.

    Returns:
        The hooks in the order the entrypoint runs them.
    """
    rendered = load_yaml_str(container_volumes({}, APPLICATION_ID, "checkmk"))
    declared = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))
    hooks = []
    for config in rendered.get("configs", []):
        target = PurePosixPath(config["target"])
        if target.parent != HOOK_DIR:
            continue
        host_path = (
            _environment()
            .from_string(declared[config["source"]]["source"])
            .render(application_id=APPLICATION_ID)
        )
        source, staged_mode = _staged()[host_path]
        hook = folder / target.name
        hook.write_text(read_text(str(source)))
        hook.chmod(config["mode"] & staged_mode)
        hooks.append(hook)
    return sorted(hooks)


def _container_env(site_dir: Path) -> dict[str, str]:
    """Return the environment ``env.j2`` gives the container.

    Args:
        site_dir: the directory that stands for the site on the volume.
    """
    rendered = (
        _environment()
        .get_template("env.j2")
        .render(
            CHECKMK_SITE=SITE,
            CHECKMK_SITE_DIR=str(site_dir),
            CHECKMK_ADMIN_PASSWORD="unused",
        )
    )
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


def _pre_entrypoint(site_dir: Path) -> None:
    """Run the hooks the way ``exec_hook pre-entrypoint`` of the entrypoint does.

    Args:
        site_dir: the directory that stands for the site on the volume.
    """
    with tempfile.TemporaryDirectory() as folder:
        for hook in _hooks(Path(folder)):
            if os.access(hook, os.X_OK):
                subprocess.run(
                    [f"./{hook.name}"],
                    cwd=folder,
                    env={"PATH": os.environ["PATH"], **_container_env(site_dir)},
                    check=True,
                )


class TestClearRuntime(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site_dir = Path(folder.name) / SITE
        self._write(SITE_DATA)

    def _write(self, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = self.site_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def _data(self) -> dict[str, str]:
        found = {}
        for path in self.site_dir.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                name = str(path.relative_to(self.site_dir))
                found[name] = path.read_text()  # nocheck: cache-read tempdir
        return found

    def test_no_pid_file_of_another_container_names_a_live_process(self) -> None:
        self._write(dict.fromkeys(PID_FILES, f"{os.getpid()}\n"))
        _pre_entrypoint(self.site_dir)
        self.assertEqual(
            sorted(set(self._data()) - set(SITE_DATA)),
            [],
            "an init script of the image finds a live process behind the leftover "
            "number, reports 'already running' and starts no daemon",
        )

    def test_everything_but_the_pid_files_survives(self) -> None:
        self._write(RUNTIME_DATA)
        _pre_entrypoint(self.site_dir)
        self.assertEqual(
            self._data(),
            SITE_DATA | RUNTIME_DATA,
            "omd unpacks var/omd/tmpfs-dump.tar into an empty tmp, and a dump the "
            "kill cut off makes that start and every later one fail",
        )

    def test_a_site_without_a_runtime_directory_still_starts(self) -> None:
        _pre_entrypoint(self.site_dir)
        self.assertEqual(self._data(), SITE_DATA)


if __name__ == "__main__":
    unittest.main()
