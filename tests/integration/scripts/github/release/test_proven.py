from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "release" / "proven.sh"
WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
STUBS = {
    "git": "#!/usr/bin/env bash\necho 0123456789abcdef\n",
    "gh": (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'for arg in "$@"; do\n'
        '  [[ "${arg}" == check_name=* ]] && name="${arg#check_name=}"\n'
        "done\n"
        "jq --arg name \"${name}\" '.check_runs |= map(select(.name == $name))' "
        '<<<"${STUB_CHECKS}" | jq -r "${@: -1}"\n'
    ),
}


def finish_check() -> str:
    """
    Returns:
        The name GitHub gives the last check of a full pipeline on a push.
    """
    push = load_yaml_any(str(WORKFLOWS / "entry-push-latest.yml"))["jobs"]
    called = load_yaml_any(str(WORKFLOWS / "call-orchestrator.yml"))["jobs"]
    full = re.search(r"\|\| '([^']+)'", called["done"]["name"])[1]
    return f"{push['ci-orchestrator']['name']} / {full}"


def check(conclusion: str | None, name: str, app: str = "github-actions") -> dict:
    """
    Args:
        conclusion: result of the check, ``None`` while it runs.
        name: name of the check.
        app: slug of the App that wrote the check.
    """
    return {"name": name, "conclusion": conclusion, "app": {"slug": app}}


def proven(*checks: dict) -> str:
    """
    Args:
        checks: check runs GitHub holds for the commit of the tag.

    Returns:
        The lines the script appends to ``GITHUB_OUTPUT``.
    """
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        for name, body in STUBS.items():
            (tmp / name).write_text(body)
            (tmp / name).chmod(0o755)
        output = tmp / "github_output"
        subprocess.run(
            [str(SCRIPT)],
            env={
                **{k: v for k, v in os.environ.items() if k != "BASH_ENV"},
                "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
                "STUB_CHECKS": json.dumps({"check_runs": checks}),
                "TAG": "v1.2.3",
                "GITHUB_REPOSITORY": "acme/core",
                "GITHUB_OUTPUT": str(output),
            },
            capture_output=True,
            text=True,
            check=True,
        )
        return read_text(str(output))


class TestProven(unittest.TestCase):
    def test_a_green_pipeline_releases(self) -> None:
        name = finish_check()
        self.assertEqual(
            "proven=true\n", proven(check("failure", name), check("success", name))
        )

    def test_everything_else_releases_nothing(self) -> None:
        name = finish_check()
        for reason, checks in {
            "no pipeline ran": (),
            "red": (check("failure", name),),
            "still running": (check(None, name),),
            "another job was green": (check("success", "🧹 Lint"),),
            "another App wrote it": (check("success", name, app="stranger"),),
        }.items():
            with self.subTest(reason):
                self.assertEqual("proven=false\n", proven(*checks))


if __name__ == "__main__":
    unittest.main()
