from __future__ import annotations

import functools
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from cli.meta.env.__main__ import HOST_OWNED_KEY
from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "act" / "workflow.sh"
SHARED = "INFINITO_CACHE_SHARED_HOST_PATH"
SHARED_PATH = "/var/cache/infinito/core/cache/shared"
RESOLVER = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "image" / "service_ref.sh"
DB_ENV = "INFINITO_VULNERABILITY_DB_HOST_PATH"
DB_PATH = "vulnerability-db"
FIXTURES = Path(__file__).parent / "fixtures"
ACT_STUB = FIXTURES / "act.sh"
PYTHON_STUB = FIXTURES / "python.sh"
WORKFLOW = """on: workflow_dispatch
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
          cache: pip
          cache-dependency-path: pyproject.toml
      - uses: actions/setup-node@v6
        with:
          cache: npm
"""
HOST_OWNED = f"{HOST_OWNED_KEY}=true"
EXTRA_VARS = json.dumps(
    {
        "applications": {
            "web-app-erpnext": {"services": {"erpnext": {"server_scripts": True}}},
            "web-app-cst-demo": {"billing": {"bank": "Verify Bank, IBAN DE00 0000"}},
        }
    }
)


@functools.cache
def upstream_ref() -> str:
    """
    Returns:
        The act runner image ``make dotenv`` writes to ``ACT_PLATFORM_IMAGE``.
    """
    return subprocess.run(
        ["bash", str(RESOLVER), "svc-runner", "act-runner", "upstream"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def scratch_script(tmp: Path, custom_role: bool) -> Path:
    """
    Args:
        tmp: scratch directory of the run.
        custom_role: build a scratch checkout that holds a pulled
            ``roles/web-app-cst-*`` role instead of using this repository.

    Returns:
        The ``workflow.sh`` the run invokes.
    """
    if not custom_role:
        return SCRIPT
    root = tmp / "repo"
    (root / "roles" / "web-app-cst-demo").mkdir(parents=True)
    (root / ".github" / "workflows").mkdir(parents=True)
    script = root / "scripts" / "tests" / "deploy" / "act" / "workflow.sh"
    script.parent.parent.mkdir(parents=True)
    script.parent.symlink_to(SCRIPT.parent)
    return script


def stub_env(
    tmp: Path,
    act_env: str,
    act_bind: str | None,
    shared_cache: str,
    frontend: bool,
) -> dict[str, str]:
    """
    Args:
        tmp: scratch directory holding the ``act``, ``docker`` and infra CLI
            (``PYTHON``) stubs.
        act_env: value of ``ACT_ENV``.
        act_bind: value of ``ACT_BIND``, or None to leave it unset.
        shared_cache: value of ``INFINITO_CACHE_SHARED_HOST_PATH``; empty
            leaves it unset.
        frontend: whether the package-cache frontend container exists.

    Returns:
        The wrapper's environment: no mirror, a tagged mirror and working
        pulls for the docker stub, and scratch logs for the stubs.
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("BASH_ENV", SHARED, DB_ENV, "ACT_CONTAINER_OPTIONS", "ACT_BIND")
    }
    if shared_cache:
        env[SHARED] = shared_cache
    if act_bind is not None:
        env["ACT_BIND"] = act_bind
    workflow = tmp / "call-test-deploy.yml"
    workflow.write_text(WORKFLOW)
    env.update(
        PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}",
        STUB_LOG=str(tmp / "act.argv"),
        STUB_WORKFLOW=str(tmp / "act.workflow"),
        STUB_FRONTEND="1" if frontend else "",
        PYTHON=str(tmp / "python-stub"),
        EVENT_LOG=str(tmp / "events"),
        DOCKER_MIRROR_TAGGED="true",
        DOCKER_PULL_OK="true",
        INFINITO_GHCR_MIRROR="false",
        INFINITO_GHCR_MIRROR_REPOSITORY="infinito-nexus/core",
        ACT_WORKFLOW=str(workflow),
        ACT_ENV=act_env,
        ACT_ACTION_CACHE_PATH=str(tmp / "actcache"),
        INFINITO_CONTAINER="infinito-test",
        ACT_PLATFORM_IMAGE=upstream_ref(),
    )
    return env


def run_act(
    db_host_path: str | None,
    act_env: str = "",
    shared_cache: str = "",
    frontend: bool = True,
    *,
    act_bind: str | None = None,
    custom_role: bool = False,
    overrides: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess, list[str], Path, bool, str]:
    """
    Args:
        db_host_path: value of ``INFINITO_VULNERABILITY_DB_HOST_PATH`` below a
            scratch directory, or None to leave it unset.
        act_env: value of ``ACT_ENV``.
        shared_cache: value of ``INFINITO_CACHE_SHARED_HOST_PATH``; empty
            stands for a checkout without the shared cache folder.
        frontend: whether the package-cache frontend container exists.
        act_bind: value of ``ACT_BIND``, or None to leave it unset.
        custom_role: run the wrapper from a scratch checkout that holds a
            pulled ``roles/web-app-cst-*`` role instead of this repository.
        overrides: environment entries that replace the ``stub_env`` ones,
            or None to keep them.

    Returns:
        The finished process, the argv act received (one list item per
        argument), the shared database directory the run was given, whether
        it existed afterwards, and the workflow file the wrapper handed act
        (empty when act never ran).
    """
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        script = scratch_script(tmp, custom_role)
        shutil.copy(ACT_STUB, tmp / "act")
        shutil.copy(FIXTURES / "docker.sh", tmp / "docker")
        shutil.copy(PYTHON_STUB, tmp / "python-stub")
        env = stub_env(tmp, act_env, act_bind, shared_cache, frontend)
        env.update(overrides or {})
        log = Path(env["STUB_LOG"])
        log.touch()
        handed = Path(env["STUB_WORKFLOW"])
        handed.touch()
        Path(env["EVENT_LOG"]).touch()
        shared = tmp / "cache" / (db_host_path or "unset")
        if db_host_path is not None:
            env[DB_ENV] = str(shared)
        done = subprocess.run(
            ["bash", str(script)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        argv = log.read_text().split("\0")[:-1]  # nocheck: cache-read  stub argv log
        copy = handed.read_text()  # nocheck: cache-read  stub workflow copy
        return done, argv, shared, shared.is_dir(), copy


def act_run(
    act_env: str, shared_cache: str = "", frontend: bool = True
) -> tuple[list[str], str]:
    """Run the act wrapper with the vulnerability databases pinned.

    Args:
        act_env: value of ``ACT_ENV``.
        shared_cache: value of ``INFINITO_CACHE_SHARED_HOST_PATH``.
        frontend: whether the package-cache frontend container exists.

    Returns:
        The arguments the act stub received, one list item per argument,
        and the workflow file the wrapper handed it.
    """
    done, argv, _shared, _created, workflow = run_act(
        DB_PATH, act_env, shared_cache, frontend
    )
    done.check_returncode()
    return argv, workflow


def act_argv(act_env: str, shared_cache: str = "") -> list[str]:
    """Return the argv act got, with the cache frontend present.

    Args:
        act_env: value of ``ACT_ENV``.
        shared_cache: value of ``INFINITO_CACHE_SHARED_HOST_PATH``.

    Returns:
        The arguments the act stub received, one list item per argument.
    """
    return act_run(act_env, shared_cache)[0]


def option(argv: list[str], flag: str) -> list[str]:
    return [argv[index + 1] for index, value in enumerate(argv[:-1]) if value == flag]


def env_items(argv: list[str]) -> list[str]:
    """Collect the ``ACT_ENV`` values passed behind each ``--env`` flag.

    Args:
        argv: arguments the act stub received.

    Returns:
        Every ``--env`` value in order, without the wrapper's own
        ``INFINITO_VULNERABILITY_DB_HOST_PATH`` and host-owned ``.env`` pins.
    """
    return [
        value
        for value in option(argv, "--env")
        if not value.startswith(f"{DB_ENV}=") and value != HOST_OWNED
    ]


def container_options(argv: list[str]) -> str:
    """Return the value passed behind ``--container-options``.

    Args:
        argv: arguments the act stub received.

    Returns:
        The job container options act was handed.
    """
    return option(argv, "--container-options")[0]


class TestRunnerLabels(unittest.TestCase):
    def test_every_label_a_job_may_ask_for_runs_the_platform_image(self) -> None:
        labels = {"amd64": "ubuntu-98.04", "arm64": "ubuntu-98.10-arm"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "scripts" / "tests" / "deploy" / "act"
            script.parent.mkdir(parents=True)
            script.symlink_to(SCRIPT.parent)
            table = root / "utils" / "github" / "variant" / "pools.py"
            table.parent.mkdir(parents=True)
            table.write_text(f"RUNNERS = {json.dumps(labels)}\n")
            workflow = root / ".github" / "workflows" / "build.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text("jobs:\n  build:\n    runs-on: ubuntu-99.04-arm\n")
            image = upstream_ref()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            for name in ("act", "docker"):
                shutil.copy(FIXTURES / f"{name}.sh", bin_dir / name)
            shutil.copy(PYTHON_STUB, bin_dir / "python-stub")
            env = stub_env(bin_dir, "", None, "", frontend=True)
            env[DB_ENV] = str(root / DB_PATH)
            Path(env["EVENT_LOG"]).touch()
            subprocess.run(
                ["bash", str(script / SCRIPT.name)],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            argv = Path(env["STUB_LOG"]).read_text()  # nocheck: cache-read  stub log
        self.assertEqual(
            {f"{name}={image}" for name in (*labels.values(), "ubuntu-99.04-arm")}
            | {f"ubuntu-latest={image}"},
            set(option(argv.split("\0"), "-P")),
        )


class TestActSharedPipCache(unittest.TestCase):
    def test_the_job_containers_share_the_hosts_pip_cache(self) -> None:
        argv = act_argv("disable=css", shared_cache=SHARED_PATH)
        words = shlex.split(container_options(argv))
        bind = words.index(f"{SHARED_PATH}:{SHARED_PATH}")
        self.assertEqual(words[bind - 1], "-v")
        self.assertIn(f"PIP_CACHE_DIR={SHARED_PATH}/pip", env_items(argv))

    def test_a_path_with_a_space_stays_one_bind(self) -> None:
        spaced = "/srv/shared cache"
        words = shlex.split(container_options(act_argv("", shared_cache=spaced)))
        self.assertIn(f"{spaced}:{spaced}", words)

    def test_the_default_job_container_options_survive_the_mount(self) -> None:
        options = container_options(act_argv("", shared_cache=SHARED_PATH))
        self.assertTrue(options.startswith("--privileged --label infinito.worktree="))

    def test_a_checkout_without_the_shared_folder_mounts_nothing(self) -> None:
        argv = act_argv("disable=css")
        self.assertNotIn("-v", shlex.split(container_options(argv)))
        self.assertEqual(env_items(argv), ["disable=css"])

    def test_without_the_cache_frontend_nothing_is_mounted(self) -> None:
        argv, workflow = act_run("disable=css", SHARED_PATH, frontend=False)
        self.assertNotIn("-v", shlex.split(container_options(argv)))
        self.assertEqual(env_items(argv), ["disable=css"])
        self.assertIn("          cache: pip\n", workflow)

    def test_setup_python_stops_snapshotting_the_shared_folder(self) -> None:
        _argv, workflow = act_run("", SHARED_PATH)
        self.assertNotIn("cache: pip", workflow)
        self.assertIn('          cache: ""\n', workflow)
        self.assertIn("          cache: npm\n", workflow)
        self.assertIn("cache-dependency-path: pyproject.toml", workflow)

    def test_setup_python_keeps_its_cache_without_the_shared_folder(self) -> None:
        _argv, workflow = act_run("", "")
        self.assertEqual(workflow, WORKFLOW)


class TestMatrixRowsShareOneDockerDaemon(unittest.TestCase):
    def test_the_rows_of_both_agents_workflows_run_one_after_the_other(self) -> None:
        for name in ("call-test-agents-local.yml", "call-test-agents-saas.yml"):
            with self.subTest(workflow=name):
                source = PROJECT_ROOT / ".github" / "workflows" / name
                done, _argv, _shared, _created, workflow = run_act(
                    DB_PATH, overrides={"ACT_WORKFLOW": str(source)}
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("    strategy:\n      max-parallel: 1\n", workflow)

    def test_a_limit_the_workflow_already_sets_is_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "limited.yml"
            source.write_text(
                "jobs:\n  deploy:\n    strategy:\n      fail-fast: false\n"
                "      max-parallel: 4\n      matrix:\n        row: [1, 2]\n"
            )
            done, _argv, _shared, _created, workflow = run_act(
                DB_PATH, overrides={"ACT_WORKFLOW": str(source)}
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(workflow.count("max-parallel:"), 1)
        self.assertIn("    strategy:\n      max-parallel: 1\n", workflow)


class TestVulnerabilityDatabaseBind(unittest.TestCase):
    def test_the_shared_databases_sit_at_the_host_path_in_the_job_container(
        self,
    ) -> None:
        done, argv, shared, _created, _workflow = run_act(DB_PATH)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"--volume {shared}:{shared}", container_options(argv))

    def test_the_job_steps_receive_the_host_path(self) -> None:
        _done, argv, shared, _created, _workflow = run_act(DB_PATH)
        self.assertIn(f"{DB_ENV}={shared}", option(argv, "--env"))

    def test_the_directory_exists_before_act_binds_it(self) -> None:
        _done, _argv, _shared, created, _workflow = run_act(DB_PATH)
        self.assertTrue(created)

    def test_the_job_container_keeps_the_host_daemon_socket(self) -> None:
        _done, argv, _shared, _created, _workflow = run_act(DB_PATH)
        self.assertNotIn("--container-daemon-socket", argv)

    def test_the_default_options_survive(self) -> None:
        _done, argv, _shared, _created, _workflow = run_act(DB_PATH)
        self.assertTrue(
            container_options(argv).startswith(
                "--privileged --label infinito.worktree=infinito-test "
            )
        )

    def test_an_unset_host_path_starts_no_act_run(self) -> None:
        done, argv, _shared, created, _workflow = run_act(None)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual((argv, created), ([], False))

    def test_the_shared_pip_cache_and_the_databases_share_one_option(self) -> None:
        argv = act_argv("", shared_cache=SHARED_PATH)
        words = shlex.split(container_options(argv))
        self.assertIn(f"{SHARED_PATH}:{SHARED_PATH}", words)
        self.assertEqual(len(option(argv, "--container-options")), 1)
        self.assertIn("--volume", words)


class TestActWorkflowEnv(unittest.TestCase):
    def test_json_with_spaces_reaches_act_as_one_env_item(self) -> None:
        items = env_items(
            act_argv(
                "INFINITO_DEPLOY_MODE=swarm; "
                f"INFINITO_INVENTORY_EXTRA_VARS={EXTRA_VARS}; "
                "disable=matomo"
            )
        )
        self.assertEqual(
            items,
            [
                "INFINITO_DEPLOY_MODE=swarm",
                f"INFINITO_INVENTORY_EXTRA_VARS={EXTRA_VARS}",
                "disable=matomo",
            ],
        )

    def test_an_empty_value_still_passes_as_its_own_item(self) -> None:
        items = env_items(act_argv("INFINITO_INVENTORY_EXTRA_VARS=; disable=css"))
        self.assertEqual(items, ["INFINITO_INVENTORY_EXTRA_VARS=", "disable=css"])


class TestBoundCheckoutKeepsTheHostDotenv(unittest.TestCase):
    def test_an_explicit_bind_keeps_the_host_dotenv(self) -> None:
        done, argv, _shared, _created, _workflow = run_act(DB_PATH, act_bind="true")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--bind", argv)
        self.assertIn(HOST_OWNED, option(argv, "--env"))

    def test_a_bind_for_pulled_custom_roles_keeps_the_host_dotenv(self) -> None:
        done, argv, _shared, _created, _workflow = run_act(DB_PATH, custom_role=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--bind", argv)
        self.assertIn(HOST_OWNED, option(argv, "--env"))

    def test_the_marker_travels_only_with_the_bind(self) -> None:
        done, argv, _shared, _created, _workflow = run_act(DB_PATH, act_bind="false")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual("--bind" in argv, HOST_OWNED in option(argv, "--env"))


def mirrored_run(
    ghcr_mirror: bool, *, mirror_untagged: bool = False, pull_fails: bool = False
) -> tuple[subprocess.CompletedProcess, list[str], list[str]]:
    """
    Args:
        ghcr_mirror: value of ``INFINITO_GHCR_MIRROR``.
        mirror_untagged: the GHCR mirror lacks the runner image tag.
        pull_fails: ``docker pull`` fails.

    Returns:
        The finished process, the argv act received, and the docker and act
        calls in order (``docker <args>`` or ``act``).
    """
    with tempfile.TemporaryDirectory() as tmp:
        events = Path(tmp) / "events"
        done, argv, _shared, _created, _workflow = run_act(
            "vulnerability-db",
            overrides={
                "EVENT_LOG": str(events),
                "INFINITO_GHCR_MIRROR": str(ghcr_mirror).lower(),
                "DOCKER_MIRROR_TAGGED": str(not mirror_untagged).lower(),
                "DOCKER_PULL_OK": str(not pull_fails).lower(),
            },
        )
        calls = events.read_text()  # nocheck: cache-read  stub event log
        return done, argv, calls.splitlines()


def pulls(events: list[str]) -> list[str]:
    return [line.split()[2] for line in events if line.startswith("docker pull ")]


class TestPlatformImageFromTheGhcrMirror(unittest.TestCase):
    def test_the_mirror_copy_is_tagged_as_the_platform_image_before_act_starts(
        self,
    ) -> None:
        done, _argv, events = mirrored_run(True)
        self.assertEqual(done.returncode, 0, done.stderr)
        [pulled] = pulls(events)
        self.assertNotEqual(pulled, upstream_ref())
        tag = f"docker tag {pulled} {upstream_ref()}"
        self.assertLess(events.index(tag), events.index("act"))

    def test_an_untagged_mirror_leaves_the_upstream_pull_to_act(self) -> None:
        done, argv, events = mirrored_run(True, mirror_untagged=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(pulls(events), [])
        self.assertIn(f"ubuntu-latest={upstream_ref()}", option(argv, "-P"))

    def test_a_failed_mirror_pull_still_starts_act_on_upstream(self) -> None:
        done, argv, events = mirrored_run(True, pull_fails=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(any(line.startswith("docker tag ") for line in events))
        self.assertIn(f"ubuntu-latest={upstream_ref()}", option(argv, "-P"))

    def test_mirror_off_keeps_docker_untouched(self) -> None:
        done, _argv, events = mirrored_run(False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(events, ["act"])


if __name__ == "__main__":
    unittest.main()
