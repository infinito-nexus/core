from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import jinja2

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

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
FIXTURES = Path(__file__).parent / "fixtures"
RECORDER = FIXTURES / "replay" / "recorder.sh"
BUILD_ONLY = FIXTURES / "replay" / "build_only.sh"
HOST_INSTALL = FIXTURES / "replay" / "host_install.sh"
PUBLIC_DNS_RESOLVER = load_yaml_any(
    str(PROJECT_ROOT / "group_vars" / "all" / "08_networks.yml")
)["NETWORK_PUBLIC_DNS_RESOLVERS"][0]
TARGET_SSH = FIXTURES / "replay" / "ssh.sh"
TARGET_MAKE_SETUP = FIXTURES / "replay" / "target_bash.sh"
RECIPE_DOCKER = FIXTURES / "replay" / "recipe_docker.sh"
HELD_IMAGE = FIXTURES / "replay" / "held_image.sh"
TRANSIENT_IMAGE = FIXTURES / "replay" / "transient_image.sh"
FAILING_DOCKER = FIXTURES / "replay" / "failing" / "docker.sh"
FAILING_RESTORE_CP = FIXTURES / "replay" / "failing" / "restore_cp.sh"
KEPT_SNAPSHOT = re.compile(r"its original stays in ([^;\s]+);")
UNDER_TEST_REPOSITORY = "ghcr.io/owner/core/fedora"
UNDER_TEST_TAG = "ci-0123456789abcdef"
UNDER_TEST = f"{UNDER_TEST_REPOSITORY}:{UNDER_TEST_TAG}"
NO_TAG = "is no <repository>:<tag> reference"
LATEST = "is tagged latest"
PROVISION_VARS = '--vars "{'
PULLED = {"DOCS_TEST_SECRETS": "", "INFINITO_PULL_POLICY": ""}


def _replayed_checkout(root: Path) -> Path:
    """Args:
        root: scratch directory that also holds the target's key and address.

    Returns:
        The checkout ``replay.sh`` builds the recipe image from.
    """
    source = root / "src"
    (source / "scripts" / "image").mkdir(parents=True)
    (source / "scripts" / "image" / "build.sh").symlink_to(RECORDER)
    (source / ".env").write_text(
        "INFINITO_DOMAIN=example.com\n"
        "INFINITO_SRC_DIR=/opt/src/infinito\n"
        f"INFINITO_TARGET_KEY={root / 'target'}\n"
        "INFINITO_DISTRO=fedora\n",
        encoding="utf-8",
    )
    (root / "target.address").write_text("172.30.0.20\n", encoding="utf-8")
    (root / "target.pub").write_text("ssh-ed25519 AAAA replay@test\n", encoding="utf-8")
    return source


def _recipe_replay(
    published: str,
    settings: dict[str, str],
    docker: Path,
    container: Path,
    rm_rc: int,
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Args:
        published: the recipe block as the site publishes it.
        settings: ``DOCS_TEST_SECRETS`` and ``INFINITO_PULL_POLICY`` of the replay.
        docker: stub the block's ``docker`` resolves to.
        container: stub ``replay.sh`` inspects and removes images with.
        rm_rc: exit status of ``container image rm`` under ``TRANSIENT_IMAGE``.

    Returns:
        The finished ``replay.sh`` run and the script the block's ``docker run``
        handed the recipe container, empty when it handed none.
    """
    with TemporaryDirectory() as directory:
        root = Path(directory)
        source = _replayed_checkout(root)
        block = root / "block.sh"
        block.write_text(published, encoding="utf-8")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "ssh").symlink_to(TARGET_SSH)
        (bin_dir / "docker").symlink_to(docker)
        (bin_dir / "container").symlink_to(container)
        recipe = root / "recipe.sh"

        result = subprocess.run(
            ["bash", str(REPLAY), str(block)],
            check=False,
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
                "RECIPE_SCRIPT": str(recipe),
                "STUB_RM_RC": str(rm_rc),
                **settings,
            },
            text=True,
        )
        if not recipe.exists():
            return result, ""
        return result, recipe.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read -- the docker stub wrote it in this flow


def _replayed_recipe(published: str, pull_policy: str) -> str:
    """Args:
        published: the recipe block as the site publishes it.
        pull_policy: ``INFINITO_PULL_POLICY`` of the replay.

    Returns:
        The script the block's ``docker run`` handed the recipe container.
    """
    settings = {**PULLED, "INFINITO_PULL_POLICY": pull_policy}
    result, handed = _recipe_replay(published, settings, RECIPE_DOCKER, HELD_IMAGE, 0)
    result.check_returncode()
    return handed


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
        (scripts / "build.sh").symlink_to(RECORDER)
        (checkout / ".env").write_text("INFINITO_DISTRO=debian\n", encoding="utf-8")
        subprocess.run(
            ["bash", str(BUILD_ONLY), str(REPLAY)],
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


def _host_install_env(
    root: Path, replay_src: Path, mounted: Path
) -> tuple[str, dict[str, str], Path]:
    """Args:
        root: scratch directory holding the key, the block and the stubs.
        replay_src: ``DOCS_TEST_SRC_DIR``, the checkout on the host that runs
            ``replay.sh``.
        mounted: the checkout the target mounts at ``INFINITO_SRC_DIR``,
            where the replayed ``make setup`` rewrites ``.env``.

    Returns:
        The ``.env`` both checkouts start with, the environment of a host
        install ``replay.sh`` run, which writes ``<root>/replayed`` when it
        reaches the block, and the block.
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
    block.write_text(read_text(str(HOST_INSTALL)), encoding="utf-8")
    bin_dir = root / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").symlink_to(TARGET_SSH)
    target_bin = root / "target-bin"
    target_bin.mkdir()
    (target_bin / "bash").symlink_to(TARGET_MAKE_SETUP)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(root),
        "TMPDIR": str(root),
        "DOCS_TEST_COUNTRY": "DE",
        "DOCS_TEST_DNS": PUBLIC_DNS_RESOLVER,
        "DOCS_TEST_DOMAIN": "example.com",
        "DOCS_TEST_ROLE": "web-svc-legal",
        "DOCS_TEST_SECRETS": "",
        "DOCS_TEST_SRC_DIR": str(replay_src),
        "INFINITO_PULL_POLICY": "",
        "TARGET_BIN": str(target_bin),
        "REPLAYED": str(root / "replayed"),
    }
    return original, env, block


def _host_install_replay(
    root: Path, replay_src: Path, mounted: Path
) -> tuple[str, str]:
    """Args:
        root: as for :func:`_host_install_env`.
        replay_src: as for :func:`_host_install_env`.
        mounted: as for :func:`_host_install_env`.

    Returns:
        The ``.env`` of *mounted* before and after the replay.
    """
    original, env, block = _host_install_env(root, replay_src, mounted)
    subprocess.run(
        ["bash", str(REPLAY), str(block)],
        check=True,
        capture_output=True,
        env=env,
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


class TestReplayEnvSnapshot(unittest.TestCase):
    def _replay(
        self, root: Path, mode: int, restorable: bool
    ) -> tuple[str, Path, subprocess.CompletedProcess[str]]:
        """Args:
            root: scratch directory of the run.
            mode: the mode of the ``.env`` of ``DOCS_TEST_SRC_DIR``.
            restorable: False makes every copy onto that ``.env`` fail.

        Returns:
            The ``.env`` the checkout starts with, its path and the finished
            ``replay.sh`` run.
        """
        original, env, block = _host_install_env(root, root / "node", root / "src")
        env_file = root / "node" / ".env"
        env_file.chmod(mode)
        if not restorable:
            env["REAL_CP"] = str(shutil.which("cp"))
            env["FAIL_COPY_TO"] = str(env_file)
            (root / "bin" / "cp").symlink_to(FAILING_RESTORE_CP)
        result = subprocess.run(
            ["bash", str(REPLAY), str(block)],
            check=False,
            capture_output=True,
            env=env,
            text=True,
        )
        return original, env_file, result

    def test_a_snapshot_kept_after_a_failed_restore_is_owner_only(self) -> None:
        with TemporaryDirectory() as directory:
            original, _env_file, result = self._replay(Path(directory), 0o644, False)
            self.assertEqual(result.returncode, 0, result.stderr)
            kept = KEPT_SNAPSHOT.findall(result.stderr)
            self.assertEqual(len(kept), 1, result.stderr)
            snapshot = Path(kept[0])
            self.assertEqual(stat.S_IMODE(snapshot.stat().st_mode), 0o600)
            kept_text = snapshot.read_text(
                encoding="utf-8"
            )  # nocheck: cache-read -- replay.sh wrote this tempfile in the same flow
            self.assertEqual(kept_text, original)

    def test_a_restored_env_gets_its_original_mode_back(self) -> None:
        for mode in (0o644, 0o640, 0o600):
            with self.subTest(mode=oct(mode)), TemporaryDirectory() as directory:
                original, env_file, result = self._replay(Path(directory), mode, True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), mode)
                restored = env_file.read_text(
                    encoding="utf-8"
                )  # nocheck: cache-read -- replay.sh rewrote this tempfile in the same flow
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


class TestReplayFillsTheSecretsOfTheRole(unittest.TestCase):
    def setUp(self) -> None:
        self.silent = _block(is_host=False).replace(
            CONTEXT["application_deploy_image"], UNDER_TEST
        )
        self.asking = 'SAMPLE_KEY="<your-sample-key>"\n' + self.silent

    def _replay(
        self, published: str, secrets: str
    ) -> tuple[subprocess.CompletedProcess[str], str]:
        settings = {**PULLED, "DOCS_TEST_SECRETS": secrets}
        return _recipe_replay(published, settings, RECIPE_DOCKER, HELD_IMAGE, 0)

    def test_a_block_that_asks_is_filled_and_deployed(self) -> None:
        result, handed = self._replay(self.asking, "<your-sample-key>=sample-value")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(handed)

    def test_a_block_that_never_asks_fails_before_the_deploy(self) -> None:
        result, handed = self._replay(self.silent, "<your-sample-key>=sample-value")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("never ask for <your-sample-key>", result.stderr)
        self.assertEqual(handed, "")

    def test_a_placeholder_without_a_test_value_fails_before_the_deploy(self) -> None:
        result, handed = self._replay(self.asking, "")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("<your-sample-key>", result.stderr)
        self.assertEqual(handed, "")


class TestReplayCleanup(unittest.TestCase):
    def setUp(self) -> None:
        self.published = _block(is_host=False).replace(
            CONTEXT["application_deploy_image"], UNDER_TEST
        )

    def test_an_image_the_daemon_cannot_remove_keeps_a_green_replay_green(
        self,
    ) -> None:
        result, _handed = _recipe_replay(
            self.published, PULLED, RECIPE_DOCKER, TRANSIENT_IMAGE, 1
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stderr.strip(), "a failed cleanup stays silent")

    def test_an_image_the_daemon_cannot_remove_keeps_a_red_replay_red(
        self,
    ) -> None:
        result, _handed = _recipe_replay(
            self.published, PULLED, FAILING_DOCKER, TRANSIENT_IMAGE, 1
        )
        self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_a_clean_cleanup_warns_nothing(self) -> None:
        result, _handed = _recipe_replay(
            self.published, PULLED, RECIPE_DOCKER, TRANSIENT_IMAGE, 0
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
