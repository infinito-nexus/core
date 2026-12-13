from __future__ import annotations

import posixpath
import re
import shlex
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-ai-agent-orchestrator"
VARS = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))


def _instructions(dockerfile: str) -> list[tuple[str, str]]:
    """
    Args:
        dockerfile: the text of a Dockerfile.

    Returns:
        ``(INSTRUCTION, arguments)`` per instruction, continuation lines joined.
    """
    found = []
    for line in re.sub(r"\\\n", " ", dockerfile).splitlines():
        keyword, _, arguments = line.strip().partition(" ")
        if keyword and not keyword.startswith("#"):
            found.append((keyword.upper(), arguments.strip()))
    return found


class TestImageContents(unittest.TestCase):
    def test_the_image_installs_pinned_langgraph_and_copies_the_routines(self) -> None:  # nocheck: test.text-presence -- tokenizes the file into commands or directives; the rule taints tokenizer output  # fmt: skip
        pins = dict(
            line.split("==", 1)
            for line in read_text(str(ROLE / "files" / "requirements.txt")).split()
            if "==" in line
        )
        self.assertIn("langgraph", pins)
        instructions = _instructions(read_text(str(ROLE / "files" / "Dockerfile")))
        copies = dict(
            arguments.split()
            for keyword, arguments in instructions
            if keyword == "COPY"
        )
        runs = [
            shlex.split(arguments)
            for keyword, arguments in instructions
            if keyword == "RUN"
        ]
        self.assertTrue(
            any(
                argv[:2] == ["pip", "install"]
                and argv[argv.index("-r") + 1] == copies["requirements.txt"]
                for argv in runs
                if "-r" in argv
            )
        )
        routines_root = VARS["AGENT_ORCHESTRATOR_ROUTINES_DIR"].split("/")[0]
        self.assertEqual(
            copies[routines_root],
            posixpath.join(posixpath.dirname(copies["server.py"]), routines_root),
        )


if __name__ == "__main__":
    unittest.main()
