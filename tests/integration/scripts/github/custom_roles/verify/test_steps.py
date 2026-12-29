from __future__ import annotations

import unittest

from tests.integration.scripts.github.custom_roles.verify._checkout import (
    FAILER,
    RECORDER,
    Checkout,
)

ROLE = "web-app-notesexample"
RUNNER_HELPERS = (
    "mount_spare_disk.sh",
    "relocate_docker_dataroot.sh",
    "enlarge_swap.sh",
    "raise_sysctl_floors.sh",
    "reserve_compose_ports.sh",
)


def _lines(path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()  # nocheck: cache-read


class TestInstall(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        self.checkout.stub("bin/make", RECORDER)
        venv = self.checkout.base / "venv"
        self.checkout.stub("scripts/meta/env/load.sh", f"VENV={venv}\n")
        self.venv = venv
        self.path = self.checkout.base / "github-path"

    def test_the_venv_joins_the_next_steps_path(self):
        done = self.checkout.run("install.sh", GITHUB_PATH=str(self.path))
        self.assertEqual(
            (0, ["make install-force"], [f"{self.venv}/bin"]),
            (done.returncode, self.checkout.recorded(), _lines(self.path)),
        )

    def test_without_github_path_nothing_is_installed(self):
        done = self.checkout.run("install.sh")
        self.assertNotEqual(0, done.returncode)
        self.assertEqual([], self.checkout.recorded())


class TestPlan(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        self.listed = self.checkout.base / "job-list.json"
        self.listed.write_text('[{"apps":"x"}]', encoding="utf-8")
        self.output = self.checkout.base / "github-output"
        self.output.touch()

    def plan(self):
        return self.checkout.run(
            "plan.sh",
            "/role-repository",
            ROLE,
            str(self.listed),
            GITHUB_OUTPUT=str(self.output),
        )

    def test_the_list_is_written_then_checked_then_handed_on(self):
        self.checkout.stub("bin/python3", RECORDER)
        done = self.plan()
        commands = [line.split()[3] for line in self.checkout.recorded()]
        self.assertEqual(
            (0, ["jobs", "check"], ['jobs=[{"apps":"x"}]']),
            (done.returncode, commands, _lines(self.output)),
        )

    def test_a_failed_check_hands_on_no_job_list(self):
        self.checkout.stub("bin/python3", FAILER)
        self.assertNotEqual(0, self.plan().returncode)
        self.assertEqual([], _lines(self.output))


class TestDatabases(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        self.env = self.checkout.base / "github-env"
        self.env.touch()

    def databases(self, engine: str):
        return self.checkout.run("databases.sh", engine, GITHUB_ENV=str(self.env))

    def test_every_engine_reads_grype_beside_its_own_database(self):
        self.checkout.stub("bin/python3", RECORDER)
        for engine in ("grype", "trivy"):
            with self.subTest(engine=engine):
                self.checkout.calls.write_text("", encoding="utf-8")
                self.assertEqual(0, self.databases(engine).returncode)
                (call,) = self.checkout.recorded()
                engines = call.split("--engines ")[1].split()
                self.assertEqual(sorted({"grype", engine}), sorted(engines))

    def test_the_row_pins_its_engine_and_the_downloaded_databases(self):
        self.checkout.stub("bin/python3", RECORDER)
        self.databases("osv")
        pinned = dict(line.split("=", 1) for line in _lines(self.env))
        self.assertEqual(
            ("osv", str(self.checkout.root / "build" / "vulnerability-db")),
            (
                pinned["INFINITO_VULNERABILITY_ENGINE"],
                pinned["INFINITO_VULNERABILITY_DB_HOST_PATH"],
            ),
        )

    def test_a_failed_download_pins_nothing(self):
        self.checkout.stub("bin/python3", FAILER)
        self.assertNotEqual(0, self.databases("trivy").returncode)
        self.assertEqual([], _lines(self.env))


class TestRunner(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        for helper in RUNNER_HELPERS:
            self.checkout.stub(f"scripts/github/runner/{helper}", RECORDER)

    def test_every_helper_runs_in_order(self):
        self.assertEqual(0, self.checkout.run("runner.sh").returncode)
        self.assertEqual(
            list(RUNNER_HELPERS),
            [line.split()[0] for line in self.checkout.recorded()],
        )

    def test_a_failed_helper_stops_the_rest(self):
        self.checkout.stub(f"scripts/github/runner/{RUNNER_HELPERS[1]}", FAILER)
        self.assertNotEqual(0, self.checkout.run("runner.sh").returncode)
        self.assertEqual(
            [RUNNER_HELPERS[0]],
            [line.split()[0] for line in self.checkout.recorded()],
        )


if __name__ == "__main__":
    unittest.main()
