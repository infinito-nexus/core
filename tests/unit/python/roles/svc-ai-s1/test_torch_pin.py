from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from urllib.parse import urlsplit

from tests.lint.repository import dockerfile_instructions
from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.env.context import BuildContext, EnvBuilder
from utils.env.handlers.infinito.cache import hosts as cache_hosts
from utils.env.handlers.infinito.cache import http_hosts
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

gates = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_engine_gates"
)
compose_wrapper = importlib.import_module(
    "tests.unit.python.roles.sys-svc-compose.files.test_compose"
).load_script_module()

PIN = "AI_TORCH_VERSION"
TORCH_PIN = "9.8.7"
GROUP_VARS = PROJECT_ROOT / "group_vars" / "all" / "16_ai.yml"
TORCH = 'TORCH="torch==${TORCH_VERSION:?'
BUILD_RUN = "bash /usr/local/bin/build.sh"
BUILD_CONTEXT = "build:\n  context: .\n  dockerfile: Dockerfile"
COMPOSE_BASE = {"roles/sys-svc-compose/templates/base.yml.j2": "services:\n"}
TORCH_TOKEN = re.compile(r"^torch(?:[=<>!~\[]|$)")
STUBBED = ("apt-get", "hf", "mkdir", "pip", "python", "rm")
STUB = Path(__file__).parent / "fixtures" / "log_call.sh"
INDEX_URL = "--index-url"
PIP_DEFAULT_INDEX = "https://pypi.org/simple"
PYTORCH_INDEX = "download.pytorch.org"
WHEEL_HOST = {
    PYTORCH_INDEX: "download-r2.pytorch.org",
    "pypi.org": "files.pythonhosted.org",
}
PYTORCH = frozenset({PYTORCH_INDEX, WHEEL_HOST[PYTORCH_INDEX]})
CA_INSTALLER = "package-frontend-ca.sh"
FRONTEND_IP = "172.30.0.4"
BUILT = "image"
BUILDS = {
    "svc-ai-nllb-engine": [
        {"NLLB_SERVICE": "nllb-engine", "NLLB_GPU": gpu} for gpu in ("true", "false")
    ],
    "svc-ai-s1": [
        {
            "S1_GPU": gpu,
            "S1_FLAVOR": flavor,
            "S1_LAYA_REPOS": "org/laya-a,org/laya-b",
            "S1_JEFF_REPOSITORY": "https://git.example.org/jeff.git",
            "S1_JEFF_REF": "0123456789abcdef",
            "S1_JEFF_MODEL_REPO": "org/jeff",
            "S1_JEFF_MODEL_PATH": "/models/jeff",
            "S1_JEFF_IMAGE_MODEL_PATH": "/opt/jeff",
        }
        for gpu in ("true", "false")
        for flavor in ("laya", "torch", "onnx")
    ],
}
CACHED_BUILDS = ("svc-ai-nllb-engine",)
UNDECLARED = (
    ("dockerfile", "ARG TORCH_VERSION\n"),
    ("compose", '        TORCH_VERSION: "{{ AI_TORCH_VERSION }}"\n'),
)
UNPINNED_S1 = (
    'if [ "${S1_GPU}" = "true" ]; then\n'
    "\tpip install --no-cache-dir torch\n"
    "else\n"
    "\tpip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch\n"
    "fi\n"
)


def _texts(role: str) -> dict[str, str]:
    base = PROJECT_ROOT / "roles" / role
    return {
        "build": read_text(str(base / "files" / "shell" / "build.sh")),
        "dockerfile": read_text(str(base / "files" / "Dockerfile")),
        "compose": read_text(str(base / ROLE_FILE_TEMPL_COMPOSE)),
    }


def _build_args(compose: str, variables: dict) -> dict:
    """
    Args:
        compose: the role's compose template.
        variables: the variables it reads beside ``AI_TORCH_VERSION``.

    Returns:
        The build args of the one service the rendered compose file builds.
    """
    rendered = gates.render(
        compose,
        {**variables, PIN: TORCH_PIN},
        lambda name, *_terms, **_kwargs: BUILD_CONTEXT if name == "template" else "",
        includes=COMPOSE_BASE,
    )
    (args,) = [
        service["build"]["args"]
        for service in load_yaml_str(rendered)["services"].values()
        if "build" in service
    ]
    return args


def _declared(dockerfile: str) -> set[str]:
    """
    Args:
        dockerfile: text of the Dockerfile.

    Returns:
        The build args its stage declares before the build step, the only
        ones Docker hands to that step's environment.
    """
    declared: set[str] = set()
    for keyword, arguments in dockerfile_instructions(dockerfile):
        if keyword == "FROM":
            declared = set()
        elif keyword == "ARG":
            declared.add(arguments.split("=", 1)[0])
        elif keyword == "RUN" and arguments == BUILD_RUN:
            return declared
    return set()


def _build(
    texts: dict[str, str], variables: dict
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Args:
        texts: the role's build script, Dockerfile and compose template.
        variables: the compose variables of one build variant.

    Returns:
        The finished build and every torch requirement its pip calls install.
    """
    done, calls = _run(texts, variables)
    return done, _torch(calls)


def _torch(calls: list[list[str]]) -> list[str]:
    """Args:
        calls: the arguments of every pip call a build makes.

    Returns:
        Every torch requirement those calls install.
    """
    return [token for call in calls for token in call if TORCH_TOKEN.match(token)]


def _run(
    texts: dict[str, str], variables: dict
) -> tuple[subprocess.CompletedProcess, list[list[str]]]:
    """Args:
        texts: the role's build script, Dockerfile and compose template.
        variables: the compose variables of one build variant.

    Returns:
        The finished build and the arguments of every pip call it makes.
    """
    declared = _declared(texts["dockerfile"])
    env = {
        name: str(value)
        for name, value in _build_args(texts["compose"], variables).items()
        if name in declared and value is not None
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, script, log = root / "bin", root / "build.sh", root / "calls.log"
        bin_dir.mkdir()
        log.touch()
        script.write_text(texts["build"], encoding="utf-8")
        for name in STUBBED:
            (bin_dir / name).symlink_to(STUB)
        done = subprocess.run(
            ["bash", str(script)],
            cwd=root,
            env={
                **env,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return done, [
        call.split()[1:] for call in written.splitlines() if call.startswith("pip ")
    ]


def _torch_hosts(calls: list[list[str]]) -> set[str]:
    """Args:
        calls: the arguments of every pip call a build makes.

    Returns:
        The index host of every call that installs torch, and the host that
        index links its wheels to.
    """
    indexes = {
        urlsplit(
            call[call.index(INDEX_URL) + 1] if INDEX_URL in call else PIP_DEFAULT_INDEX
        ).hostname
        for call in calls
        if _torch([call])
    }
    return indexes | {WHEEL_HOST[index] for index in indexes}


def _cache_env(dropped: frozenset[str] = frozenset()) -> dict[str, str]:
    """Args:
        dropped: declared hosts to leave out, as a tree lacking their
            declaration derives the environment.

    Returns:
        The host lists ``make dotenv`` writes for the compose wrapper.
    """
    eb = EnvBuilder()
    context = BuildContext(
        static={},
        static_comments={},
        repo_root=PROJECT_ROOT,
        on_gha=False,
        on_act=False,
    )
    for handler in (cache_hosts, http_hosts):
        handler.apply(eb, context)
    return {
        handler.KEY: ",".join(
            host for host in eb.values[handler.KEY].split(",") if host not in dropped
        )
        for handler in (cache_hosts, http_hosts)
    }


def _build_hosts(dockerfile: str, env: dict[str, str]) -> set[str]:
    """Args:
        dockerfile: text of the image's Dockerfile.
        env: the host lists the compose wrapper reads from the environment.

    Returns:
        The hosts the compose wrapper resolves to the cache frontend while it
        builds that image.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Dockerfile").write_text(dockerfile, encoding="utf-8")
        (root / "ca.crt").write_text("CA", encoding="utf-8")
        base = root / "compose.yml"
        base.write_text(
            json.dumps({"services": {BUILT: {"build": {"context": str(root)}}}}),
            encoding="utf-8",
        )
        with unittest.mock.patch.dict(
            os.environ,
            {
                **env,
                "INFINITO_CACHE_PACKAGE_FRONTEND_IP": FRONTEND_IP,
                "INFINITO_CACHE_PACKAGE_FRONTEND_CA_FILE": str(root / "ca.crt"),
            },
        ):
            override = compose_wrapper.generate_cache_override(root, base)
        services = load_yaml_str(read_text(str(override)))["services"]
    return {
        entry.rsplit(":", 1)[0] for entry in services[BUILT]["build"]["extra_hosts"]
    }


class TestTorchPin(unittest.TestCase):
    def test_every_build_installs_torch_at_the_one_pin(self) -> None:
        for role, variants in BUILDS.items():
            texts = _texts(role)
            for variables in variants:
                with self.subTest(role=role, variables=variables):
                    done, torch = _build(texts, variables)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(set(torch), {f"torch=={TORCH_PIN}"})

    def test_the_pin_is_declared_once(self) -> None:  # nocheck: test.text-presence -- parses the pin from group_vars YAML and lints all group_vars for a second holder  # fmt: skip
        self.assertRegex(
            str(load_yaml(str(GROUP_VARS))[PIN]), r"^[0-9]+\.[0-9]+\.[0-9]+$"
        )
        group_vars = f"{PROJECT_ROOT / 'group_vars'}{os.sep}"
        holders = [
            Path(path).relative_to(PROJECT_ROOT).as_posix()
            for path in iter_project_files(extensions=(".yml",))
            if path.startswith(group_vars)
            and re.search(rf"^{PIN}:", read_text(path), re.MULTILINE)
        ]
        self.assertEqual(holders, ["group_vars/all/16_ai.yml"])

    def test_negative_control_an_unpinned_or_self_pinned_build_is_caught(
        self,
    ) -> None:
        texts = _texts("svc-ai-s1")
        start = texts["build"].index('if [ "${S1_GPU}" = "true" ]; then\n')
        end = texts["build"].index("fi\n", start) + len("fi\n")
        for build in (
            texts["build"][:start] + UNPINNED_S1 + texts["build"][end:],
            texts["build"].replace(
                TORCH, 'TORCH_VERSION=2.9.1\nTORCH="torch==${TORCH_VERSION:?'
            ),
        ):
            with self.subTest(build=build):
                self.assertNotEqual(build, texts["build"])
                _done, torch = _build({**texts, "build": build}, BUILDS["svc-ai-s1"][0])
                self.assertNotEqual(set(torch), {f"torch=={TORCH_PIN}"})

    def test_negative_control_a_pin_the_build_step_never_gets_fails_the_build(
        self,
    ) -> None:
        for role, variants in BUILDS.items():
            texts = _texts(role)
            for key, line in UNDECLARED:
                with self.subTest(role=role, source=key):
                    dropped = texts[key].replace(line, "")
                    self.assertNotEqual(dropped, texts[key])
                    done, torch = _build({**texts, key: dropped}, variants[0])
                    self.assertNotEqual(done.returncode, 0)
                    self.assertEqual(torch, [])


class TestTorchThroughTheCache(unittest.TestCase):
    def test_every_torch_install_reaches_its_index_and_wheels_through_the_cache(
        self,
    ) -> None:
        env = _cache_env()
        for role in CACHED_BUILDS:
            texts = _texts(role)
            served = _build_hosts(texts["dockerfile"], env)
            reached: set[str] = set()
            for variables in BUILDS[role]:
                with self.subTest(role=role, variables=variables):
                    done, calls = _run(texts, variables)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    needed = _torch_hosts(calls)
                    self.assertTrue(needed)
                    self.assertLessEqual(needed, served)
                    reached |= needed
            with self.subTest(role=role):
                self.assertLessEqual(PYTORCH, reached)

    def test_negative_control_a_build_that_skips_the_ca_misses_the_pytorch_hosts(
        self,
    ) -> None:
        env = _cache_env()
        for role in CACHED_BUILDS:
            dockerfile = _texts(role)["dockerfile"]
            untrusting = "".join(
                line
                for line in dockerfile.splitlines(keepends=True)
                if CA_INSTALLER not in line
            )
            with self.subTest(role=role):
                self.assertNotEqual(untrusting, dockerfile)
                self.assertFalse(PYTORCH & _build_hosts(untrusting, env))

    def test_negative_control_an_undeclared_wheel_host_is_caught(self) -> None:
        wheels = WHEEL_HOST[PYTORCH_INDEX]
        env = _cache_env(frozenset({wheels}))
        for role in CACHED_BUILDS:
            texts = _texts(role)
            served = _build_hosts(texts["dockerfile"], env)
            needed: set[str] = set()
            for variables in BUILDS[role]:
                needed |= _torch_hosts(_run(texts, variables)[1])
            with self.subTest(role=role):
                self.assertEqual(needed - served, {wheels})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
