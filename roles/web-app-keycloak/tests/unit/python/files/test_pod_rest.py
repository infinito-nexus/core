# covers: roles/web-app-keycloak/files/python/pod_rest.py roles/web-app-keycloak/files/python/keycloak_admin.py
from __future__ import annotations

import importlib.util
import sys
from types import SimpleNamespace
from unittest import TestCase, main, mock

from utils import PROJECT_ROOT

FOLDER = PROJECT_ROOT / "roles/web-app-keycloak/files/python"
with mock.patch.object(sys, "path", [str(FOLDER), *sys.path]):
    spec = importlib.util.spec_from_file_location("pod_rest", FOLDER / "pod_rest.py")
    pod_rest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pod_rest)


class TestPodEnvironment(TestCase):
    def _found(self, printed: str) -> dict[str, str]:
        answer = SimpleNamespace(stdout=printed)
        with mock.patch.object(pod_rest.subprocess, "run", return_value=answer):
            return pod_rest.pod_environment("web-app-x/app")

    def test_each_name_gets_the_value_the_pod_prints_for_it(self) -> None:
        values = [f"value {name}" for name in pod_rest.ADMIN_ENV_KEYS]
        found = self._found("\n".join(values) + "\n")
        self.assertEqual(dict(zip(pod_rest.ADMIN_ENV_KEYS, values, strict=True)), found)

    def test_a_missing_value_never_shifts_the_others(self) -> None:
        with self.assertRaises(ValueError):
            self._found("only one\n")


if __name__ == "__main__":
    main()
