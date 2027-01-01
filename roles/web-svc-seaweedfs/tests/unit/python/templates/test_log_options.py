from __future__ import annotations

import json
import unittest

from jinja2 import DictLoader, StrictUndefined, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.seaweedfs import seaweedfs_command
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-svc-seaweedfs"


def command() -> list[str]:
    """
    Returns:
        The command of the ``seaweedfs`` service.
    """
    env = NativeEnvironment(
        loader=DictLoader(
            {
                ROLE_FILE_TEMPL_COMPOSE: read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE)),
                "roles/sys-svc-compose/templates/base.yml.j2": "services:",
                "roles/sys-svc-container/templates/base.yml.j2": "",
            }
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    env.filters["seaweedfs_command"] = seaweedfs_command
    env.filters["to_json"] = json.dumps
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    rendered = env.get_template(ROLE_FILE_TEMPL_COMPOSE).render(
        lookup=lambda *_terms, **_options: "",
        application_id="web-svc-seaweedfs",
        compose_mode="compose",
        DOCKER_BIND_HOST="127.0.0.1",
        SEAWEEDFS_CONTAINER="seaweedfs",
        SEAWEEDFS_COMMAND=env.from_string(declared["SEAWEEDFS_COMMAND"]).render(
            SEAWEEDFS_COLLECTION_COUNT=1,
            SEAWEEDFS_LOG_OPTIONS=declared["SEAWEEDFS_LOG_OPTIONS"],
            SEAWEEDFS_S3_CONFIG_TARGET="/etc/seaweedfs/s3/s3.json",
            SEAWEEDFS_WORKSPACES_MAX=0,
        ),
    )
    return load_yaml_str(rendered)["services"]["seaweedfs"]["command"]


class TestLogOptions(unittest.TestCase):
    def setUp(self) -> None:
        words = command()
        start = next(i for i, word in enumerate(words) if not word.startswith("-"))
        self.subcommand = words[start:]

    def test_the_server_keeps_its_own_arguments(self) -> None:
        self.assertEqual(
            self.subcommand,
            seaweedfs_command("/etc/seaweedfs/s3/s3.json", collections=1, workspaces=0),
        )


if __name__ == "__main__":
    unittest.main()
