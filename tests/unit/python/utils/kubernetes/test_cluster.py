# covers: utils/kubernetes/cluster.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.kubernetes.cluster import (
    DEFAULT_CLASS,
    ClusterError,
    caller,
    default_class,
)


def _module(code: int = 0, output: str = "", error: str = "") -> mock.Mock:
    return mock.Mock(
        get_bin_path=mock.Mock(return_value="/usr/local/bin/kubectl"),
        run_command=mock.Mock(return_value=(code, output, error)),
    )


class TestCaller(unittest.TestCase):
    def test_an_access_file_comes_before_the_arguments(self) -> None:
        for kubeconfig, before in (
            ("/etc/access.yaml", ["--kubeconfig", "/etc/access.yaml"]),
            (None, []),
        ):
            with self.subTest(kubeconfig=kubeconfig):
                module = _module(output="done")
                run = caller(module, kubeconfig)
                self.assertEqual("done", run(["apply", "-f", "-"], "{}"))
                module.run_command.assert_called_once_with(
                    ["/usr/local/bin/kubectl", *before, "apply", "-f", "-"], data="{}"
                )

    def test_a_refusal_names_the_call_and_the_reason(self) -> None:
        run = caller(_module(code=1, error="connection refused\n"))
        with self.assertRaisesRegex(ClusterError, "^kubectl get: connection refused$"):
            run(["get", "pod"])


class TestDefaultClass(unittest.TestCase):
    def test_only_the_annotation_makes_a_class_the_default(self) -> None:
        def named(name: str, **notes: str) -> dict:
            return {"metadata": {"name": name, "annotations": notes or None}}

        slow, off = named("slow"), named("off", **{DEFAULT_CLASS: "false"})
        chosen = named("fast", **{DEFAULT_CLASS: "true"})
        self.assertEqual("fast", default_class([slow, off, chosen]))
        self.assertIsNone(default_class([slow, off]))


if __name__ == "__main__":
    unittest.main()
