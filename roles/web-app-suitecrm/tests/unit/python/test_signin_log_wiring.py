from __future__ import annotations

import posixpath
import re
import unittest
from pathlib import PurePosixPath

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.applications.config import get
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION_ID = "web-app-suitecrm"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
KEY = "SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES"


def _lookup(plugin: str, application_id: str, path: str) -> object:
    """
    Args:
        plugin: name of the lookup plugin.
        application_id: application the lookup is asked for.
        path: dotted path of the wanted value, or the key of a volume.

    Returns:
        The value of the role's own metadata, the first mount of a volume, or a stand-in directory for the container lookup.
    """
    if (plugin, path) == ("container", "directories.config"):
        return "/host/config"
    if plugin == "volume":
        return load_yaml(ROLE / ROLE_FILE_META_VOLUMES)[path]["mounts"][0]
    if plugin != "config" or application_id != APPLICATION_ID:
        raise AssertionError(f"unexpected lookup {plugin} {application_id} {path}")
    services = load_yaml(ROLE / ROLE_FILE_META_SERVICES)
    return get({APPLICATION_ID: {"services": services}}, APPLICATION_ID, path)


def _render(text: str, **variables: object) -> str:
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["path_join"] = lambda parts: posixpath.join(*parts)
    return env.from_string(text).render(
        lookup=_lookup,
        application_id=APPLICATION_ID,
        entity_name="suitecrm",
        SOFTWARE_DOMAIN="infinito.nexus",
        **variables,
    )


def _constant(name: str) -> str:
    return _render(load_yaml(ROLE / ROLE_FILE_VARS_MAIN)[name])


def _targets() -> dict[str, str]:
    """
    Returns:
        Path in the container per file on the host that meta/volumes.yml mounts.
    """
    return {
        _render(
            volume["source"], FILE_PHP_HARDENING_INI="/host/hardening.ini"
        ): _render(volume["mounts"][0]["target"])
        for volume in load_yaml(ROLE / ROLE_FILE_META_VOLUMES).values()
        if volume["type"] == "config"
    }


def _deployed() -> dict[str, str]:
    """
    Returns:
        Path on the host per file of the role that tasks/01_manager_ops.yml deploys for the log.
    """
    deployed = {}
    for task in load_yaml_any(ROLE / "tasks" / "01_manager_ops.yml"):
        module = task.get("stack_host_copy") or task.get("stack_host_template") or {}
        for item in task.get("loop", [module]) if module else []:
            name = re.fullmatch(r"\{\{ (SUITECRM_\w+) \}\}", item["dest"]).group(1)
            deployed[item["src"]] = _constant(name)
    return deployed


class TestSigninLogWiring(unittest.TestCase):
    def test_the_cap_of_the_metadata_reaches_the_container(self) -> None:
        env = read_text(ROLE / "templates" / "env.j2")
        line = re.search(rf"^{KEY}=.*$", env, re.MULTILINE)

        self.assertIsNotNone(
            line, "without the variable every account is cut to nothing"
        )
        self.assertRegex(
            _render(line.group(0), **{KEY: _constant(KEY)}), rf"^{KEY}=[1-9]\d*$"
        )

    def test_the_mount_of_the_log_class_leaves_nothing_behind_in_the_volume(
        self,
    ) -> None:
        volumes = load_yaml(ROLE / ROLE_FILE_META_VOLUMES)
        mount = volumes["iam_signin_log"]["mounts"][0]["target"]

        self.assertFalse(
            PurePosixPath(mount).is_relative_to(volumes["data"]["mounts"][0]["target"]),
            "Docker leaves an empty file in the volume below a mount",
        )

    def test_the_entrypoint_is_told_where_the_log_class_is_mounted(self) -> None:
        env = read_text(ROLE / "templates" / "env.j2")
        line = re.search(r"^SUITECRM_IAM_SIGNIN_LOG=.*$", env, re.MULTILINE).group(0)
        name = "SUITECRM_IAM_SIGNIN_LOG_DOCKER"

        self.assertEqual(
            _render(line, **{name: _constant(name)}).partition("=")[2],
            _targets()[_deployed()["php/iam/signin_log.php"]],
        )


if __name__ == "__main__":
    unittest.main()
