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
from .test_disc_space import _provisioned_vars
from .test_mirror import CONTEXT, PRODUCTION, TEMPLATE_DIR, TEMPLATE_NAME, _block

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
*"bash -e -s"*)
	remote_bash="$(command -v bash)"
	PATH="${TARGET_BIN}:${PATH}" exec "${remote_bash}" -c "${*: -1}"
	;;
esac
"""
TARGET_MAKE_SETUP = """#!/bin/sh
cat >/dev/null
printf 'INFINITO_INVENTORY_DIR=/root/inventories/localhost\\n' >.env
touch "${REPLAYED}"
"""
RECIPE_DOCKER = '#!/usr/bin/env bash\nprintf "%s" "${@: -1}" >"${RECIPE_SCRIPT}"\n'
HELD_IMAGE = "#!/usr/bin/env bash\nexit 0\n"
UNDER_TEST_REPOSITORY = "ghcr.io/owner/core/fedora"
UNDER_TEST_TAG = "ci-0123456789abcdef"
UNDER_TEST = f"{UNDER_TEST_REPOSITORY}:{UNDER_TEST_TAG}"
NO_TAG = "is no <repository>:<tag> reference"
LATEST = "is tagged latest"
PROVISION_VARS = '--vars "{'


def _executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _replayed_recipe(published: str, pull_policy: str) -> str:
    """Args:
        published: the recipe block as the site publishes it.
        pull_policy: ``INFINITO_PULL_POLICY`` of the replay.

    Returns:
        The script the block's ``docker run`` handed the recipe container.
    """
    with TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "src"
        (source / "scripts" / "image").mkdir(parents=True)
        _executable(source / "scripts" / "image" / "build.sh", RECORDER)
        key = root / "target"
        (source / ".env").write_text(
            "INFINITO_DOMAIN=example.com\n"
            "INFINITO_SRC_DIR=/opt/src/infinito\n"
            f"INFINITO_TARGET_KEY={key}\n"
            "INFINITO_DISTRO=fedora\n",
            encoding="utf-8",
        )
        (root / "target.address").write_text("172.30.0.20\n", encoding="utf-8")
        (root / "target.pub").write_text(
            "ssh-ed25519 AAAA replay@test\n", encoding="utf-8"
        )
        block = root / "block.sh"
        block.write_text(published, encoding="utf-8")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        _executable(bin_dir / "ssh", TARGET_SSH)
        _executable(bin_dir / "docker", RECIPE_DOCKER)
        _executable(bin_dir / "container", HELD_IMAGE)
        recipe = root / "recipe.sh"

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
                "DOCS_TEST_ROLE": "web-app-semaphore",
                "DOCS_TEST_SRC_DIR": str(source),
                "INFINITO_PULL_POLICY": pull_policy,
                "RECIPE_SCRIPT": str(recipe),
            },
            text=True,
        )
        return recipe.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read -- the docker stub wrote it in this flow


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


def _host_install_replay(
    root: Path, replay_src: Path, mounted: Path
) -> tuple[str, str]:
    """Args:
        root: scratch directory holding the key, the block and the stubs.
        replay_src: ``DOCS_TEST_SRC_DIR``, the checkout on the host that runs
            ``replay.sh``.
        mounted: the checkout the target mounts at ``INFINITO_SRC_DIR``,
            where the replayed ``make setup`` rewrites ``.env``.

    Returns:
        The ``.env`` of *mounted* before and after the replay, which wrote
        ``<root>/replayed`` when it reached the block.
    """
    key = root / "target"
    original = (
        "INFINITO_DOMAIN=example.com\n"
        f"INFINITO_SRC_DIR={mounted}\n"
        f"INFINITO_TARGET_KEY={key}\n"
        "INFINITO_INVENTORY_DIR=/home/runner/inventories/github\n"
    )
    for checkout in {replay_src, mounted}:
        checkout.mkdir()
        (checkout / ".env").write_text(original, encoding="utf-8")
    (root / "target.address").write_text("172.30.0.20\n", encoding="utf-8")
    (root / "target.pub").write_text("ssh-ed25519 AAAA replay@test\n", encoding="utf-8")
    block = root / "block.sh"
    block.write_text(HOST_INSTALL, encoding="utf-8")
    bin_dir = root / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "ssh", TARGET_SSH)
    target_bin = root / "target-bin"
    target_bin.mkdir()
    _executable(target_bin / "bash", TARGET_MAKE_SETUP)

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
            "DOCS_TEST_SRC_DIR": str(replay_src),
            "INFINITO_PULL_POLICY": "",
            "TARGET_BIN": str(target_bin),
            "REPLAYED": str(root / "replayed"),
        },
        text=True,
    )
    after = (mounted / ".env").read_text(
        encoding="utf-8"
    )  # nocheck: cache-read -- replay.sh rewrote this tempfile in the same flow
    return original, after


class TestReplayKeepsTheStackEnv(unittest.TestCase):
    def test_a_host_install_leaves_the_mounted_checkout_env_as_it_was(self) -> None:
        for layout, replay_src in (("compose", "src"), ("swarm", "node")):
            with self.subTest(layout=layout), TemporaryDirectory() as directory:
                root = Path(directory)
                original, after = _host_install_replay(
                    root, root / replay_src, root / "src"
                )

                self.assertTrue((root / "replayed").exists())
                self.assertEqual(after, original)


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


class TestReplayDeploysTheImageUnderTest(unittest.TestCase):
    def test_the_recipe_deploy_names_the_replay_image_as_its_own(self) -> None:
        published = _block(is_host=False).replace(
            CONTEXT["application_deploy_image"], UNDER_TEST
        )
        self.assertIn(UNDER_TEST, published)
        for pull_policy, build in (("", False), ("never", True)):
            with self.subTest(pull_policy=pull_policy):
                provisioned = _provisioned_vars(
                    _replayed_recipe(published, pull_policy)
                )
                self.assertEqual(
                    provisioned,
                    {
                        **_provisioned_vars(published),
                        "SOFTWARE_IMAGE": UNDER_TEST_REPOSITORY,
                        "SOFTWARE_IMAGE_TAG": UNDER_TEST_TAG,
                        "SOFTWARE_IMAGE_BUILD": build,
                    },
                )

    def test_a_replay_image_without_a_plain_tag_is_a_failure(self) -> None:
        for reference, refusal in (
            (UNDER_TEST_REPOSITORY, NO_TAG),
            (f"{UNDER_TEST}@sha256:{'0' * 64}", NO_TAG),
            ("registry.example:5000/core/fedora", NO_TAG),
            (f"{UNDER_TEST_REPOSITORY}:latest", LATEST),
        ):
            with self.subTest(reference=reference):
                published = _block(is_host=False).replace(
                    CONTEXT["application_deploy_image"], reference
                )
                with self.assertRaises(subprocess.CalledProcessError) as raised:
                    _replayed_recipe(published, "")
                self.assertIn(
                    f"the replay image '{reference}' {refusal}",
                    raised.exception.stderr,
                )

    def test_a_block_without_provision_vars_is_a_failure(self) -> None:
        published = (
            _block(is_host=False)
            .replace(CONTEXT["application_deploy_image"], UNDER_TEST)
            .replace(PROVISION_VARS, '--vars="{')
        )
        self.assertNotIn(PROVISION_VARS, published)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            _replayed_recipe(published, "")
        self.assertIn(
            f'the block hands provision no {PROVISION_VARS}...}}"',
            raised.exception.stderr,
        )


if __name__ == "__main__":
    unittest.main()
