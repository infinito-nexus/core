"""Carrying a compose flavor homeserver over to the ansible flavor."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import ClassVar

from jinja2 import Environment, StrictUndefined, meta

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
TASK = ROLE / "tasks" / "flavor" / "ansible" / "01_carry_over_compose_data.yml"
MDAD_VARS = ROLE / "templates" / "flavor" / "ansible" / "vars.yml.j2"
HOMESERVER = (
    ROLE / "templates" / "flavor" / "compose" / "synapse" / "homeserver.yaml.j2"
)

FIXED: dict[str, str] = {
    "application_id": "web-app-matrix",
    "MATRIX_SERVER_NAME": "example.org",
    "MATRIX_SYNAPSE_DOMAIN": "matrix.example.org",
}


def _volume(application_id: str, name: str) -> dict[str, str]:
    """Answer ``lookup('volume', application_id, name)`` from meta/volumes.yml.

    Args:
        application_id: must be the role under test.
        name: the semantic volume key.
    """
    if application_id != FIXED["application_id"]:
        raise AssertionError(f"unexpected application {application_id!r}")
    entry = load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES))[name]
    (target,) = {mount["target"] for mount in entry["mounts"]}
    return {"name": entry.get("name") or name, "target": target}


def _lookup(kind: str, *terms: str) -> dict[str, str]:
    if kind == "users":
        (key,) = terms
        return get_user_defaults()[key]
    if kind != "volume":
        raise AssertionError(f"unexpected lookup {kind!r}")
    return _volume(*terms)


def _environment() -> Environment:
    env = Environment(undefined=StrictUndefined, autoescape=False)  # noqa: S701 - renders ansible expressions, not markup
    env.filters["path_join"] = lambda parts: str(Path(*parts))
    env.globals["lookup"] = _lookup
    return env


def _resolve(name: str):
    if name in FIXED:
        return FIXED[name]
    value = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))[name]
    return _render(value) if isinstance(value, str) else value


def _render(template: str) -> str:
    env = _environment()
    names = meta.find_undeclared_variables(env.parse(template)) - set(env.globals)
    return env.from_string(template).render({n: _resolve(n) for n in names})


def _task_environment() -> dict[str, str]:
    task = load_yaml_any(str(TASK), default_if_missing=[])[0]
    return {key: _render(value) for key, value in task["environment"].items()}


def _template_values(path: Path, keys: tuple[str, ...]) -> dict[str, str]:
    """Render the value of each top-level ``key: {{ ... }}`` line of a template.

    Args:
        path: the Jinja template to read.
        keys: the keys whose value must be rendered; a missing one fails.
    """
    found = {}
    for line in read_text(str(path)).splitlines():
        match = re.match(r'^(?P<key>[a-z_]+):\s*"?(?P<value>\{\{[^}]*\}\})"?\s*$', line)
        if match and match["key"] in keys:
            found[match["key"]] = _render(match["value"])
    missing = set(keys) - set(found)
    if missing:
        raise AssertionError(f"{path.name} sets none of {sorted(missing)}")
    return found


class TestTheScriptReadsAndWritesWhereSynapseDoes(unittest.TestCase):
    params: ClassVar[dict[str, str]] = _task_environment()

    def test_mdad_reads_the_signing_key_where_it_is_copied_to(self) -> None:
        mdad = _template_values(
            MDAD_VARS, ("matrix_synapse_config_dir_path", "matrix_server_fqn_matrix")
        )

        self.assertEqual(
            str(
                Path(mdad["matrix_synapse_config_dir_path"])
                / f"{mdad['matrix_server_fqn_matrix']}.signing.key"
            ),
            self.params["MATRIX_MDAD_SIGNING_KEY"],
        )

    def test_mdad_serves_the_media_store_it_is_copied_to(self) -> None:
        mdad = _template_values(
            MDAD_VARS,
            ("matrix_synapse_storage_path", "matrix_synapse_media_store_path"),
        )

        self.assertEqual(
            mdad["matrix_synapse_media_store_path"],
            self.params["MATRIX_MDAD_MEDIA_STORE"],
        )
        self.assertEqual(
            str(Path(mdad["matrix_synapse_media_store_path"]).parent),
            mdad["matrix_synapse_storage_path"],
        )

    def test_the_copies_belong_to_the_user_mdad_runs_synapse_as(self) -> None:
        mdad = _template_values(MDAD_VARS, ("matrix_user_uid", "matrix_user_gid"))

        self.assertEqual(
            (self.params["MATRIX_SYNAPSE_UID"], self.params["MATRIX_SYNAPSE_GID"]),
            (mdad["matrix_user_uid"], mdad["matrix_user_gid"]),
        )

    def test_mdad_keeps_its_data_on_the_volume_it_is_copied_to(self) -> None:
        mdad = _template_values(MDAD_VARS, ("matrix_base_data_path",))

        self.assertEqual(
            mdad["matrix_base_data_path"], self.params["MATRIX_MDAD_MOUNT"]
        )

    def test_the_compose_homeserver_wrote_where_it_is_copied_from(self) -> None:
        compose = _template_values(HOMESERVER, ("signing_key_path", "media_store_path"))

        self.assertEqual(
            compose["signing_key_path"], self.params["MATRIX_COMPOSE_SIGNING_KEY"]
        )
        self.assertEqual(
            compose["media_store_path"], self.params["MATRIX_COMPOSE_MEDIA_STORE"]
        )


class TestTheCarryOverRunsBeforeMdadStarts(unittest.TestCase):
    def test_it_precedes_every_step_that_can_start_the_mdad_playbook(self) -> None:
        steps = [
            task["include_tasks"]
            for task in load_yaml_any(
                str(ROLE / "tasks" / "flavor" / "ansible" / "main.yml"),
                default_if_missing=[],
            )
        ]

        position = steps.index(TASK.name)
        for starter in ("03_render_inventory.yml", "05_run_playbook.yml"):
            with self.subTest(starter=starter):
                self.assertLess(position, steps.index(starter))


if __name__ == "__main__":
    unittest.main()
