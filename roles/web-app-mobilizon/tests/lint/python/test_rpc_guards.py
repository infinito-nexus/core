import importlib
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-mobilizon.tests.unit.python.test_rpc_guards"
)
ROLE = _unit.ROLE
PROGRAMS = ("account.exs", "design.exs", "rbac.exs")


def exits_fail_the_rpc(program):
    """Args:
        program: the text of an Elixir program run through ``mobilizon rpc``.

    Returns:
        Whether every statement after the log level runs inside a try whose exits raise.
    """
    lines = [line for line in program.splitlines() if line.strip()]
    body = lines[1:]
    if not body or "catch" not in body:
        return False
    catch = body.index("catch")
    return (
        body[0] == "try do"
        and body[-1] == "end"
        and body[catch + 1].strip().startswith(":exit, reason -> raise ")
        and all(line.startswith("  ") for line in body[1:catch])
    )


class TestRpcProgramsFailOnExit(unittest.TestCase):
    def test_every_program_raises_on_an_exit(self):  # nocheck: test.text-presence -- asserts Elixir that runs only inside the app container; no Elixir runner yet  # fmt: skip
        for name in PROGRAMS:
            with self.subTest(program=name):
                program = read_text(str(ROLE / "files" / "elixir" / name))
                self.assertTrue(exits_fail_the_rpc(program))

    def test_an_unguarded_program_is_rejected(self):
        self.assertFalse(
            exits_fail_the_rpc(
                "Logger.put_process_level(self(), :error)\n"
                'IO.puts("MOBILIZON_RBAC=done")\n'
            )
        )

    def test_a_program_that_swallows_the_exit_is_rejected(self):
        self.assertFalse(
            exits_fail_the_rpc(
                "Logger.put_process_level(self(), :error)\n"
                "try do\n"
                '  IO.puts("MOBILIZON_RBAC=done")\n'
                "catch\n"
                "  :exit, reason -> reason\n"
                "end\n"
            )
        )


if __name__ == "__main__":
    unittest.main()
