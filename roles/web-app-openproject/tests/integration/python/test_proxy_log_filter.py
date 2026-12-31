# covers: roles/web-app-openproject/files/Dockerfile
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

DOCKERFILE = PROJECT_ROOT / "roles" / "web-app-openproject" / "files" / "Dockerfile"
CADDYFILE = "/app/docker/prod/Caddyfile.erb"
GLOBAL_OPTIONS = "{\n\tadmin off\n\tpersist_config off\n}\n"
DOCKER_LINE_BYTES = 16384
FILTER = re.compile(
    r"^\t{4}request>(\w+) (delete|regexp)(?: (\S+) (\S+))?$", re.MULTILINE
)


def patched(caddyfile: str) -> subprocess.CompletedProcess[str]:
    """
    Args:
        caddyfile: the configuration of the upstream image.

    Returns:
        The build step that adds the filter, with the changed configuration as its output.
    """
    (step,) = re.findall(
        rf"^RUN (f={re.escape(CADDYFILE)}; (?:.*\\\n)*.*)$",
        read_text(str(DOCKERFILE)),
        re.MULTILINE,
    )
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "Caddyfile.erb")
        path.write_text(caddyfile, encoding="utf-8")
        script = step.replace(CADDYFILE, str(path)) + ' && cat "$f"'
        return subprocess.run(
            ["sh", "-c", script], capture_output=True, text=True, check=False
        )


def logged(request: dict) -> dict:
    """
    Args:
        request: the request as Caddy describes it in an error line.

    Returns:
        What the filter of the role leaves of it.
    """
    left = dict(request)
    for name, action, pattern, replacement in FILTER.findall(
        patched(GLOBAL_OPTIONS).stdout
    ):
        if action == "delete":
            del left[name]
        else:
            left[name] = re.sub(pattern, replacement.replace("$", "\\"), left[name])
    return left


class TestProxyLogFilter(unittest.TestCase):
    def test_an_error_line_keeps_the_path_and_drops_query_and_headers(self) -> None:
        self.assertEqual(
            logged(
                {
                    "client_ip": "203.0.113.7",
                    "method": "GET",
                    "uri": "/account/lost_password?token=T0KEN",
                    "headers": {"Referer": ["https://project.example/?token=T0KEN"]},
                }
            ),
            {
                "client_ip": "203.0.113.7",
                "method": "GET",
                "uri": "/account/lost_password",
            },
        )

    def test_a_visitor_cannot_reach_the_length_at_which_docker_cuts(self) -> None:
        line = json.dumps(
            logged(
                {
                    "client_ip": "203.0.113.7",
                    "method": "A" * 20000,
                    "uri": "/" + "%FF" * 9000,
                    "headers": {"X-Forwarded-For": ["\ufffd" * 9000]},
                }
            )
        )
        self.assertLess(len(line), DOCKER_LINE_BYTES)

    def test_the_build_stops_when_upstream_moves_the_options(self) -> None:
        self.assertNotEqual(patched("{\n\tauto_https off\n}\n").returncode, 0)


if __name__ == "__main__":
    unittest.main()
