from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import jinja2

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.software import SOFTWARE_REPOSITORY

from . import PROJECT_ROOT
from .test_mirror import CONTEXT, PRODUCTION, TEMPLATE_DIR, TEMPLATE_NAME

REPLAY = PROJECT_ROOT / "roles" / "web-app-docs" / "files" / "test" / "replay.sh"
PLACEHOLDER = re.compile(r"<your-[a-z-]+>")
FILLED = re.compile(r"s#(<your-[a-z-]+>)#")
SERVER = "<your-server>"
DOCKERFILE = PROJECT_ROOT / "Dockerfile"
STAGE = re.compile(r"^FROM\s+\S+\s+AS\s+(\S+)\s*$", re.IGNORECASE | re.MULTILINE)
WHOLE_TREE = re.compile(r"^COPY\s+\.\s+\$\{INFINITO_SRC_DIR\}\s*$", re.MULTILINE)
RECORDER = '#!/usr/bin/env bash\nprintf "%s\\n" "$@" >"${0%/*}/args"\n'
BUILD_ONLY = (
    'set -euo pipefail; source <(sed -n "/^build_replay_image() {/,/^}/p" "$1"); '
    "build_replay_image probe/debian:replay"
)
HOST_INSTALL = f"git clone {SOFTWARE_REPOSITORY}\ncd core\nmake setup\n"
PUBLIC_DNS_RESOLVER = load_yaml_any(
    str(PROJECT_ROOT / "group_vars" / "all" / "08_networks.yml")
)["NETWORK_PUBLIC_DNS_RESOLVERS"][0]
TARGET_SSH = """#!/usr/bin/env bash
case "${*: -1}" in
*"bash -e -s")
	cat >/dev/null
	printf 'INFINITO_INVENTORY_DIR=/root/inventories/localhost\\n' >"${STACK_ENV}"
	touch "${REPLAYED}"
	;;
esac
"""


def _stage_bodies(dockerfile: str) -> dict[str, str]:
    heads = list(STAGE.finditer(dockerfile))
    ends = [head.start() for head in heads[1:]] + [len(dockerfile)]
    return {
        head.group(1): dockerfile[head.end() : end]
        for head, end in zip(heads, ends, strict=True)
    }


def _built_target() -> str | None:
    with TemporaryDirectory() as tmp:
        checkout = Path(tmp)
        scripts = checkout / "scripts" / "image"
        scripts.mkdir(parents=True)
        (scripts / "build.sh").write_text(RECORDER, encoding="utf-8")
        (checkout / ".env").write_text("INFINITO_DISTRO=debian\n", encoding="utf-8")
        subprocess.run(
            ["bash", "-c", BUILD_ONLY, "_", str(REPLAY)],
            check=True,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "DOCS_TEST_SRC_DIR": str(checkout),
                "ENV_FILE": str(checkout / ".env"),
            },
        )
        recorded = scripts / "args"
        args = recorded.read_text(
            encoding="utf-8"
        ).splitlines()  # nocheck: cache-read -- stub wrote it in this flow
    if "--target" not in args:
        return None
    return args[args.index("--target") + 1]


def _published(*, is_host: bool) -> set[str]:
    environment = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
        keep_trailing_newline=True,
        autoescape=jinja2.select_autoescape(),
    )
    rendered = environment.get_template(TEMPLATE_NAME).render(
        {
            **CONTEXT,
            "application_is_host": is_host,
            "application_needs_clearnet_resolver": True,
            "application_needs_service_provider_country": True,
        }
    )
    found = PRODUCTION.search(rendered)
    assert found, "the template publishes no Production block"
    return set(PLACEHOLDER.findall(found.group(1)))


class TestReplayFillsEveryPlaceholder(unittest.TestCase):
    def test_both_shapes_leave_nothing_for_the_guard(self) -> None:
        filled = set(FILLED.findall(read_text(str(REPLAY))))
        for is_host in (False, True):
            with self.subTest(is_host=is_host):
                published = _published(is_host=is_host) - {SERVER}
                self.assertEqual(published - filled, set())

    def test_the_recipe_names_its_server_through_host(self) -> None:
        self.assertIn(SERVER, _published(is_host=False))
        self.assertIn("s#^HOST=.*#HOST=", read_text(str(REPLAY)))


class TestReplayKeepsTheStackEnv(unittest.TestCase):
    def test_a_host_install_leaves_the_mounted_checkout_env_as_it_was(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src"
            source.mkdir()
            key = root / "target"
            stack_env = source / ".env"
            original = (
                "INFINITO_DOMAIN=example.com\n"
                "INFINITO_SRC_DIR=/opt/src/infinito\n"
                f"INFINITO_TARGET_KEY={key}\n"
                "INFINITO_INVENTORY_DIR=/home/runner/inventories/github\n"
            )
            stack_env.write_text(original, encoding="utf-8")
            (root / "target.address").write_text("172.30.0.20\n", encoding="utf-8")
            (root / "target.pub").write_text(
                "ssh-ed25519 AAAA replay@test\n", encoding="utf-8"
            )
            block = root / "block.sh"
            block.write_text(HOST_INSTALL, encoding="utf-8")
            bin_dir = root / "bin"
            bin_dir.mkdir()
            ssh = bin_dir / "ssh"
            ssh.write_text(TARGET_SSH, encoding="utf-8")
            ssh.chmod(0o755)
            replayed = root / "replayed"

            subprocess.run(
                ["bash", str(REPLAY), str(block)],
                check=True,
                capture_output=True,
                env={
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "HOME": str(root),
                    "TMPDIR": str(root),
                    "DOCS_TEST_COUNTRY": "DE",
                    "DOCS_TEST_DNS": PUBLIC_DNS_RESOLVER,
                    "DOCS_TEST_DOMAIN": "example.com",
                    "DOCS_TEST_ROLE": "web-svc-legal",
                    "DOCS_TEST_SRC_DIR": str(source),
                    "INFINITO_PULL_POLICY": "",
                    "STACK_ENV": str(stack_env),
                    "REPLAYED": str(replayed),
                },
                text=True,
            )

            restored = stack_env.read_text(
                encoding="utf-8"
            )  # nocheck: cache-read -- replay.sh rewrote this tempfile in the same flow

            self.assertTrue(replayed.exists())
            self.assertEqual(restored, original)


class TestReplayBuildsTheImageAReaderPulls(unittest.TestCase):
    def test_the_built_stage_carries_the_whole_tree(self) -> None:
        target = _built_target()
        self.assertIsNotNone(
            target,
            "replay.sh builds the local default, the toolchain stage, which carries no cli/ for the block's python -m",
        )
        stages = _stage_bodies(read_text(str(DOCKERFILE)))
        self.assertIn(target, stages)
        self.assertRegex(stages[target], WHOLE_TREE)


if __name__ == "__main__":
    unittest.main()
