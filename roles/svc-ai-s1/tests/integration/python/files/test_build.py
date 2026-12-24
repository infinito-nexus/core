from __future__ import annotations

import itertools
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-ai-s1/files/shell/build.sh"
RECORD = Path(__file__).parent / "fixtures" / "record.sh"
APT_LISTS = "/tmp/apt-lists"
REPOSITORY = "https://git.example.org/jeff.git"
COMMIT = "0123456789abcdef"
FLAVORS = ("laya", "torch", "onnx")
SERVERS = ("laya", "jeff")
GPU, CPU = "true", "false"


class TestBuild(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertIn(APT_LISTS, source)
        self.script = self.root / SCRIPT.name
        self.script.write_text(source.replace(APT_LISTS, str(self.root / "apt-lists")))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("apt-get", "pip"):
            (self.bin / name).symlink_to(RECORD)

    def build(self, flavor: str, gpu: str, failing: str) -> tuple[int, list[list[str]]]:
        """
        Args:
            flavor: the server the image is built for.
            gpu: whether the deploy resolved a usable GPU.
            failing: the program that fails.

        Returns:
            The exit status and the arguments of every pip call.
        """
        log = self.root / "calls.log"
        log.write_text("")
        built = subprocess.run(
            ["bash", str(self.script)],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
                "STUB_FAIL": failing,
                "S1_FLAVOR": flavor,
                "S1_GPU": gpu,
                "S1_JEFF_REPOSITORY": REPOSITORY,
                "S1_JEFF_REF": COMMIT,
                "TORCH_VERSION": "9.8.7",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        lines = log.read_text().splitlines()  # nocheck: cache-read tempdir
        calls = [shlex.split(line)[1:] for line in lines]
        return built.returncode, [args for name, *args in calls if name == "pip"]

    def servers(self, flavor: str, gpu: str) -> list[str]:
        code, calls = self.build(flavor, gpu, failing="")
        self.assertEqual(code, 0)
        return [arg for call in calls for arg in call if arg.startswith(SERVERS)]

    def test_only_a_host_without_a_gpu_gets_the_cpu_wheel_of_torch(self) -> None:
        for gpu, cpu_wheel in ((GPU, False), (CPU, True)):
            for flavor in FLAVORS:
                with self.subTest(gpu=gpu, flavor=flavor):
                    code, calls = self.build(flavor, gpu, failing="")
                    self.assertEqual(code, 0)
                    self.assertEqual(
                        any(arg.endswith("/whl/cpu") for arg in calls[0]), cpu_wheel
                    )

    def test_only_a_gpu_build_of_laya_brings_the_fast_extra(self) -> None:
        for gpu, extras in ((GPU, "serve,fast"), (CPU, "serve")):
            with self.subTest(gpu=gpu):
                (laya,) = self.servers("laya", gpu)
                self.assertEqual(laya.partition("==")[0], f"laya[{extras}]")

    def test_the_jeff_flavors_install_the_pinned_commit(self) -> None:
        for flavor, name in (("torch", "jeff"), ("onnx", "jeff[onnx]")):
            with self.subTest(flavor=flavor):
                self.assertEqual(
                    self.servers(flavor, CPU), [f"{name} @ git+{REPOSITORY}@{COMMIT}"]
                )

    def test_every_flavor_installs_the_shared_requirements(self) -> None:
        for flavor in FLAVORS:
            with self.subTest(flavor=flavor):
                _code, calls = self.build(flavor, CPU, failing="")
                files = [
                    value
                    for call in calls
                    for option, value in itertools.pairwise(call)
                    if option == "-r"
                ]
                self.assertEqual(files, ["/opt/s1/requirements.txt"])

    def test_a_failed_torch_install_fails_the_build_before_the_server(self) -> None:
        for flavor in FLAVORS:
            with self.subTest(flavor=flavor):
                code, calls = self.build(flavor, CPU, failing="pip")
                self.assertNotEqual(code, 0)
                self.assertEqual(len(calls), 1, calls)


if __name__ == "__main__":
    unittest.main()
