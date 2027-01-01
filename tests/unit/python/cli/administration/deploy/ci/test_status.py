# covers: .github/workflows/call-test-deploy.yml meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import io
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout

from cli.administration.deploy.ci import runs
from cli.administration.deploy.ci.status import __main__ as status
from tests.utils.ci.job_names import deploy_job_name


def _job(mode: str, app: str, conclusion: str, url: str) -> dict:
    return {
        "name": deploy_job_name(mode, app, "0,1"),
        "status": "completed",
        "conclusion": conclusion,
        "url": url,
    }


_JOBS = [
    _job("docker", "web-app-x", "success", "https://gh/cx"),
    _job("swarm", "web-app-x", "failure", "https://gh/sx"),
    _job("swarm", "web-app-y", "success", "https://gh/sy"),
    _job("docker", "web-app-z", "failure", "https://gh/cz"),
    _job("swarm", "web-app-z", "success", "https://gh/sz"),
]

_URL = "https://github.com/o/r/actions/runs/123"  # nocheck: url


class TestBuildRows(unittest.TestCase):
    def test_run_column_joins_available_job_urls(self) -> None:
        statuses = runs.parse_role_statuses(_JOBS)
        urls = runs.parse_role_urls(_JOBS)
        rows = {r[0]: r for r in status._build_rows(statuses, urls)}
        self.assertEqual(rows["web-app-x"][-1], "https://gh/cx https://gh/sx")
        self.assertEqual(rows["web-app-y"][-1], "https://gh/sy")

    def test_emoji_cells_and_total(self) -> None:
        statuses = runs.parse_role_statuses(_JOBS)
        rows = {
            app: dict(zip(status._COLUMNS, cells, strict=False))
            for app, *cells in status._build_rows(statuses, {})
        }
        idle = {"kubernetes": runs.MISSING, "host": runs.MISSING}
        self.assertEqual(
            rows["web-app-x"],
            {"docker": runs.PASS, "swarm": runs.FAIL, **idle, "total": runs.FAIL},
        )
        self.assertEqual(
            rows["web-app-y"],
            {"docker": runs.MISSING, "swarm": runs.PASS, **idle, "total": runs.PASS},
        )
        self.assertEqual(
            rows["web-app-z"],
            {"docker": runs.FAIL, "swarm": runs.PASS, **idle, "total": runs.FAIL},
        )


class TestRender(unittest.TestCase):
    def test_table_has_run_header_after_total(self) -> None:
        rows = status._build_rows(
            runs.parse_role_statuses(_JOBS), runs.parse_role_urls(_JOBS)
        )
        out = status._render_table(rows)
        header = out.splitlines()[0]
        self.assertEqual(header.split(), ["role", *runs.MODES, "total", "run"])
        self.assertIn("https://gh/sx", out)

    def test_string_format_fields(self) -> None:
        rows = status._build_rows(
            runs.parse_role_statuses(_JOBS), runs.parse_role_urls(_JOBS)
        )
        out = status._render_string(rows)
        line = next(line for line in out.splitlines() if line.startswith("web-app-y"))
        self.assertEqual(
            line.split(),
            [
                "web-app-y",
                runs.MISSING,
                runs.PASS,
                runs.MISSING,
                runs.MISSING,
                runs.PASS,
                "https://gh/sy",
            ],
        )


class TestMain(unittest.TestCase):
    def _run(self, argv: list[str]) -> str:
        buf = io.StringIO()
        with (
            mock.patch.object(runs, "fetch_jobs", return_value=_JOBS),
            redirect_stdout(buf),
        ):
            rc = status.main([*argv, "--url", _URL])
        self.assertEqual(rc, 0)
        return buf.getvalue()

    def test_url_path_renders_all_roles(self) -> None:
        out = self._run([])
        self.assertIn("web-app-x", out)
        self.assertIn("web-app-y", out)

    def test_failed_swarm_filters_to_non_green_swarm(self) -> None:
        out = self._run(["--failed", "swarm"])
        self.assertIn("web-app-x", out)
        self.assertNotIn("web-app-y", out)

    def test_failed_compose_filters_to_non_green_docker(self) -> None:
        out = self._run(["--failed", "compose"])
        self.assertIn("web-app-z", out)
        self.assertNotIn("web-app-x", out)
        self.assertNotIn("web-app-y", out)


if __name__ == "__main__":
    unittest.main()
