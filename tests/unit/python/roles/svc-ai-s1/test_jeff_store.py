from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

gates = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_engine_gates"
)

ROLE = "svc-ai-s1"
BUILD = PROJECT_ROOT / "roles" / ROLE / "files" / "shell" / "build.sh"
VOLUMES = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_VOLUMES
STUB = Path(__file__).parent / "fixtures" / "log_call.sh"
STUBBED = ("apt-get", "hf", "mkdir", "pip", "python", "rm")
JEFF_FLAVORS = ("torch", "onnx")
MODEL_FETCHERS = ("hf", "python")
BUILD_ENV = {
    "S1_GPU": "false",
    "S1_LAYA_CHECKPOINTS": "org/laya-a",
    "S1_JEFF_REPOSITORY": "https://git.example.org/jeff.git",
    "S1_JEFF_REF": "0123456789abcdef",
    "S1_JEFF_MODEL_REPO": "org/jeff",
    "TORCH_VERSION": "9.8.7",
}
IMAGE_DOWNLOAD = 'hf download "${S1_JEFF_MODEL_REPO}" --local-dir /opt/jeff\n'
ONNX_LINE = "JEFF_ONNX_PATH={{ S1_JEFF_ONNX_PATH }}\n"
ONNX_FILE = "encoder.int8.onnx"


def _programs(build: str, flavor: str) -> list[str]:
    """Args:
        build: the text of the build script.
        flavor: the S1_FLAVOR it builds.

    Returns:
        The program name of every stubbed call the build makes.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, script, log = root / "bin", root / "build.sh", root / "calls.log"
        bin_dir.mkdir()
        log.touch()
        script.write_text(build, encoding="utf-8")
        for name in STUBBED:
            (bin_dir / name).symlink_to(STUB)
        done = subprocess.run(
            ["bash", str(script)],
            cwd=root,
            env={
                **BUILD_ENV,
                "S1_FLAVOR": flavor,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return [line.split()[0] for line in written.splitlines()]


def _model_root() -> str:
    (mount,) = load_yaml_str(read_text(str(VOLUMES)))["models"]["mounts"]
    return mount["target"]


def _onnx_file(env_template: str) -> PurePosixPath:
    """Args:
        env_template: the role's env template.

    Returns:
        The file the onnx backend loads, or exports to when it is missing:
        ``JEFF_ONNX_PATH``, else ``onnx/<file>`` below ``JEFF_MODEL``.
    """
    texts = gates.sources(ROLE)
    values = gates.resolve(
        ROLE,
        texts["vars"],
        ("S1_ARTEFACTS", "S1_STORED", "S1_JEFF_MODEL_SOURCE", "S1_JEFF_ONNX_PATH"),
        {
            "S1_FLAVOR": "onnx",
            "S1_JEFF_MODEL_PATH": "/opt/jeff",
            "S1_MODEL_ROOT": _model_root(),
        },
        {"model": gates.ENTRY},
    )
    env = gates.env_entries(env_template, values)
    if env.get("JEFF_ONNX_PATH"):
        return PurePosixPath(env["JEFF_ONNX_PATH"])
    return PurePosixPath(env["JEFF_MODEL"], "onnx", ONNX_FILE)


class TestJeffReadsTheStore(unittest.TestCase):
    def test_a_jeff_build_fetches_no_model(self) -> None:
        build = read_text(str(BUILD))
        for flavor in JEFF_FLAVORS:
            with self.subTest(flavor=flavor):
                fetchers = set(_programs(build, flavor)) & set(MODEL_FETCHERS)
                self.assertEqual(fetchers, set())

    def test_negative_control_a_build_time_download_is_caught(self) -> None:
        build = read_text(str(BUILD)) + IMAGE_DOWNLOAD
        self.assertIn("hf", _programs(build, JEFF_FLAVORS[0]))

    def test_the_onnx_export_lands_on_the_writable_model_mount(self) -> None:
        path = _onnx_file(gates.sources(ROLE)["env"])
        self.assertTrue(path.is_relative_to(_model_root()), path)
        self.assertFalse(path.is_relative_to(gates.STORE), path)

    def test_negative_control_an_onnx_path_left_to_jeff_lands_in_the_store(
        self,
    ) -> None:
        env = gates.sources(ROLE)["env"]
        dropped = env.replace(ONNX_LINE, "")
        self.assertNotEqual(dropped, env)
        path = _onnx_file(dropped)
        self.assertTrue(path.is_relative_to(gates.STORE), path)


if __name__ == "__main__":
    unittest.main()
