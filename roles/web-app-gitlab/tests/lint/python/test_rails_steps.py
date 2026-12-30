from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = (
    PROJECT_ROOT / "roles" / "web-app-gitlab" / "tasks" / "utils" / "platform_admin.yml"
)
SECRET_READS = re.compile(r"IFS= read -r (\w+)")


def _shell_task() -> dict:
    return next(
        task for task in load_yaml_any(str(TASKS)) if "ansible.builtin.shell" in task
    )


def _unchecked_reads(host: str) -> list[str]:
    """
    Args:
        host: the part of the script that runs before the exec.

    Returns:
        Every variable read from stdin and never checked for an empty value.

    Raises:
        ValueError: no read was recognised, so nothing could be checked.
    """
    reads = list(SECRET_READS.finditer(host))
    if not reads:
        raise ValueError("no `IFS= read -r <name>` in the script")
    return [
        read.group(1)
        for read in reads
        if f'"${{{read.group(1)}:?' not in host[read.end() :]
    ]


class TestRunnerSecrets(unittest.TestCase):
    def test_every_read_is_checked_for_an_empty_value_before_the_exec(self) -> None:
        host = _shell_task()["ansible.builtin.shell"]["cmd"].split("container exec")[0]
        self.assertEqual([], _unchecked_reads(host))

    def test_an_unchecked_read_and_an_unknown_form_are_noticed(self) -> None:
        self.assertEqual(
            ["b"], _unchecked_reads('IFS= read -r a\n: "${a:?empty}"\nIFS= read -r b\n')
        )
        with self.assertRaises(ValueError):
            _unchecked_reads('read -r a\n: "${a:?empty}"\n')


if __name__ == "__main__":
    unittest.main()
