# covers: utils/docker/gpu.py
import os
import subprocess
import unittest
import unittest.mock as mock

from utils.docker.gpu import accelerated


class TestAccelerated(unittest.TestCase):
    def setUp(self) -> None:
        patched = mock.patch.dict(os.environ, {}, clear=False)
        patched.start()
        os.environ.pop("INFINITO_GPU_COUNT", None)
        self.addCleanup(patched.stop)

    def _runtimes(self, stdout: str) -> mock.Mock:
        return mock.Mock(spec=subprocess.CompletedProcess, stdout=stdout)

    def test_the_reserved_count_overrides_the_daemon(self) -> None:
        listed = self._runtimes('{"nvidia":{"path":"nvidia-container-runtime"}}')
        os.environ["INFINITO_GPU_COUNT"] = "0"

        with mock.patch("subprocess.run", return_value=listed):
            self.assertFalse(accelerated())

    def test_a_reserved_count_enables_the_gpu_without_asking_the_daemon(self) -> None:
        os.environ["INFINITO_GPU_COUNT"] = "all"

        with mock.patch("subprocess.run", side_effect=AssertionError("asked docker")):
            self.assertTrue(accelerated())

    def test_an_empty_count_still_asks_the_daemon(self) -> None:
        listed = self._runtimes('{"nvidia":{"path":"nvidia-container-runtime"}}')
        os.environ["INFINITO_GPU_COUNT"] = "   "

        with mock.patch("subprocess.run", return_value=listed):
            self.assertTrue(accelerated())

    def test_a_registered_nvidia_runtime_enables_the_gpu(self) -> None:
        listed = self._runtimes('{"nvidia":{"path":"nvidia-container-runtime"}}')
        with mock.patch("subprocess.run", return_value=listed):
            self.assertTrue(accelerated())

    def test_a_host_without_the_toolkit_falls_back_to_the_cpu(self) -> None:
        listed = self._runtimes('{"runc":{"path":"runc"}}')
        with mock.patch("subprocess.run", return_value=listed):
            self.assertFalse(accelerated())

    def test_an_unavailable_docker_falls_back_to_the_cpu(self) -> None:
        with mock.patch("subprocess.run", return_value=self._runtimes("")):
            self.assertFalse(accelerated())

    def test_an_absent_docker_cli_falls_back_to_the_cpu(self) -> None:
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("docker")):
            self.assertFalse(accelerated())


if __name__ == "__main__":
    unittest.main()
