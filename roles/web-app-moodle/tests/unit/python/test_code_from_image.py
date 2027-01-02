from __future__ import annotations

import json
import re
import unittest
from pathlib import PurePosixPath

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.bind_any import LookupModule as BindAny
from plugins.lookup.container_volumes import container_volumes
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

APPLICATION_ID = "web-app-moodle"
LEGACY = {"NETWORK_IP_FAMILIES": ["ipv4"], "NETWORK_ULA_PREFIX": ""}
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE
DOCKERFILE = ROLE / "files/Dockerfile"
NGINX_CONF = ROLE / "templates/nginx-moodle.conf.j2"
VARS = ROLE / ROLE_FILE_VARS_MAIN
CODE_SERVICES = ("moodle", "cron", "nginx")
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
    "roles/sys-svc-container/templates/deploy.yml.j2": "",
}
STAGE = re.compile(r"^FROM\s+\S+\s+AS\s+(?P<name>\S+)\s*$", re.IGNORECASE)
COPY_FROM = re.compile(
    r"^COPY\s+--from=(?P<stage>\S+)\s+(?P<src>\S+)\s+(?P<dest>\S+)\s*$"
)
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)\}")


def literal_vars() -> dict[str, str]:
    """
    Returns:
        The code and webroot paths of vars/main.yml, resolved from their literal parts.
    """
    raw = load_yaml_str(read_text(str(VARS)))
    code = raw["MOODLE_CODE_DIR"]
    subdir = raw["MOODLE_WEBROOT_SUBDIR"]
    if "{{" in code or "{{" in subdir:
        raise AssertionError(
            "MOODLE_CODE_DIR and MOODLE_WEBROOT_SUBDIR must stay literal paths"
        )
    return {
        "MOODLE_CODE_DIR": code,
        "MOODLE_WEBROOT_DIR": str(PurePosixPath(code) / subdir),
    }


def _lookup(name, *terms, **_kwargs):
    if name == "container_image":
        return f'image: "{terms[0]}/{terms[1]}"'
    return ""


def _query_bind_any(name, *terms, **kwargs):
    if name != "bind_any":
        raise AssertionError(f"unexpected query({name!r}, {terms!r})")
    return BindAny().run(list(terms), variables=LEGACY, **kwargs)


def rendered_services(build_args: dict[str, str]) -> dict[str, dict]:
    """
    Args:
        build_args: value handed to the template as MOODLE_BUILD_ARGS.

    Returns:
        The services of the rendered compose file, every lookup but container_image blanked.
    """
    env = Environment(
        loader=DictLoader({**INCLUDES, "compose.yml.j2": read_text(str(COMPOSE))}),
        autoescape=select_autoescape(default_for_string=False),
    )
    env.globals["lookup"] = _lookup
    env.filters["to_json"] = json.dumps
    rendered = env.get_template("compose.yml.j2").render(
        application_id=APPLICATION_ID,
        MOODLE_BUILD_ARGS=build_args,
        MOODLE_CONTAINER="moodle",
        MOODLE_NGINX_CONTAINER="moodle-nginx",
        MOODLE_CRON_CONTAINER="moodle-cron",
        MOODLE_ENTRYPOINT_PATH="/usr/local/bin/moodle-entrypoint.sh",
        MOODLE_CLI_DIR="/var/www/html/admin/cli",
        MOODLE_CRON_FAILURE_LIMIT=3,
        DOCKER_BIND_HOST="127.0.0.1",
    )
    return load_yaml_str(rendered)["services"]


def mount_targets(service: str) -> list[str]:
    """
    Args:
        service: compose service key of web-app-moodle.

    Returns:
        The container path of every volume, config and secret meta/volumes.yml mounts into it.
    """
    block = (
        load_yaml_str(
            container_volumes({APPLICATION_ID: {}}, APPLICATION_ID, service) or "{}"
        )
        or {}
    )
    return [
        mount["target"] if isinstance(mount, dict) else str(mount).split(":")[1]
        for kind in ("volumes", "configs", "secrets")
        for mount in block.get(kind) or []
    ]


def stage_copies(build_args: dict[str, str]) -> dict[str, list[tuple[str, str, str]]]:
    """
    Args:
        build_args: values the build expands ``${NAME}`` with.

    Returns:
        Per Dockerfile stage, every ``COPY --from`` as (source stage, source, destination).
    """

    def expand(text: str) -> str:
        return VARIABLE.sub(lambda match: build_args[match.group("name")], text)

    stages: dict[str, list[tuple[str, str, str]]] = {}
    current = None
    for line in read_text(str(DOCKERFILE)).splitlines():
        stage = STAGE.match(line)
        if stage:
            current = stage.group("name")
            stages[current] = []
            continue
        copy = COPY_FROM.match(line)
        if copy and current is not None:
            stages[current].append(
                (
                    copy.group("stage"),
                    expand(copy.group("src")),
                    expand(copy.group("dest")),
                )
            )
    return stages


def nginx_root(webroot: str) -> str:
    """
    Args:
        webroot: value handed to the vhost as MOODLE_WEBROOT_DIR.

    Returns:
        The ``root`` directive of the rendered sidecar vhost.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = env.from_string(read_text(str(NGINX_CONF))).render(
        application_id=APPLICATION_ID,
        query=_query_bind_any,
        MOODLE_NGINX_PORT=80,
        NETWORK_DOCKER_DNS_NGINX_DIRECTIVE="",
        MOODLE_CONTAINER="moodle",
        MOODLE_FPM_PORT=9000,
        MOODLE_WEBROOT_DIR=webroot,
        MOODLE_UPLOAD_MAX_SIZE="100m",
        MOODLE_FASTCGI_READ_TIMEOUT=300,
    )
    return re.search(r"^\s*root\s+(\S+);", rendered, re.MULTILINE).group(1)


class TestMoodleRunsItsCodeFromTheImage(unittest.TestCase):
    def setUp(self) -> None:
        self.paths = literal_vars()
        self.build_args = dict(self.paths)

    def test_no_service_mounts_anything_over_the_code_tree(self) -> None:
        code = self.paths["MOODLE_CODE_DIR"]
        for service in CODE_SERVICES:
            with self.subTest(service=service):
                shadowing = [
                    target
                    for target in mount_targets(service)
                    if target == code
                    or code.startswith(target + "/")
                    or target.startswith(code + "/")
                ]
                self.assertEqual(
                    shadowing,
                    [],
                    f"'{service}' must run the Moodle tree of its image at {code}; a volume "
                    f"there has to be filled at start, and filling it over NFS under a lock "
                    f"deadlocked every replica of the swarm deploy",
                )

    def test_the_sidecar_and_the_php_services_share_one_build(self) -> None:
        services = rendered_services(self.build_args)
        moodle, nginx = services["moodle"]["build"], services["nginx"]["build"]
        for key in ("context", "dockerfile", "args"):
            with self.subTest(key=key):
                self.assertEqual(nginx.get(key), moodle.get(key))
        self.assertEqual(
            (moodle.get("target"), nginx.get("target")), ("moodle", "nginx")
        )
        self.assertEqual(services["cron"]["image"], services["moodle"]["image"])

    def test_the_sidecar_serves_the_public_tree_its_stage_copies_from_the_php_stage(
        self,
    ) -> None:
        webroot = self.paths["MOODLE_WEBROOT_DIR"]
        copies = stage_copies(self.build_args)
        self.assertIn("moodle", copies)
        self.assertIn(("moodle", webroot, webroot), copies.get("nginx", []))
        self.assertEqual(nginx_root(webroot), webroot)


if __name__ == "__main__":
    unittest.main()
