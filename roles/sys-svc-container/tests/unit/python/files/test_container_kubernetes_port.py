# covers: roles/sys-svc-container/files/python/container_kubernetes_port.py
from __future__ import annotations

import importlib.util
import tempfile
from pathlib import Path
from unittest import TestCase, main, mock

from utils import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/sys-svc-container/files/python/container_kubernetes_port.py"
)
spec = importlib.util.spec_from_file_location("container_kubernetes_port", SCRIPT)
port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(port)
CALLER, SERVER = ("127.0.0.1", 40000), ("127.0.0.1", 8080)
CLOSING = "06"


class TestOwner(TestCase):
    def _owner(self, caller: tuple[str, int], state: str) -> int | None:
        """
        Args:
            caller: where the listed call comes from.
            state: its state as the kernel writes it.

        Returns:
            The account the program finds for a call from ``CALLER``.
        """
        ends = f"{port._written(caller)} {port._written(SERVER)}"
        with tempfile.TemporaryDirectory() as folder:
            listed = Path(folder, "tcp")
            listed.write_text(f"sl local\n0: {ends} {state} 0:0 0:0 0 1000 0\n")
            with mock.patch.object(port, "CONNECTIONS", listed):
                return port.owner_of(CALLER, SERVER)

    def test_only_the_open_call_itself_names_its_account(self) -> None:
        self.assertEqual(1000, self._owner(CALLER, port.ESTABLISHED))
        self.assertIsNone(self._owner(CALLER, CLOSING))
        self.assertIsNone(self._owner(("127.0.0.1", 40001), port.ESTABLISHED))


class TestMain(TestCase):
    def test_the_command_starts_after_the_first_separator(self) -> None:
        with mock.patch.object(port, "run", return_value=3) as run:
            code = port.main(["r/s", "8080", "nc", "--", "curl", "--", "x"])
        self.assertEqual(3, code)
        connect, there, command, _ = run.call_args.args
        self.assertEqual(["r/s", "nc"], connect[-2:])
        self.assertEqual("8080", there)
        self.assertEqual(["curl", "--", "x"], command)


if __name__ == "__main__":
    main()
