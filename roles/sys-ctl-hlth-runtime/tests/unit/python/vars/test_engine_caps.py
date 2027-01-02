# covers: roles/sys-ctl-hlth-runtime/** roles/sys-ctl-hlth-runtime/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest import TestCase, main, mock

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.carrier import (
    APPLICATIONS_RENDERED_FACT,
    merged_applications_cache_key,
)
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.security.engine import ROLE
from utils.security.pipeline import pipeline, role_services

from . import PROJECT_ROOT

_ROLE_VARS = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_VARS_MAIN
_CAPS = ("cpus", "mem_limit")
_CAP_FLAGS = {"--cpus", "--memory", "--memory-swap"}
_CI_RUNTIMES = ("act", "github")
_HOST_RUNTIMES = ("dev", "host")
SCRIPT = pipeline()


def _caps(runtime: str, host_cpus: int) -> dict[str, Any]:
    """
    Args:
        runtime: the ``RUNTIME`` the role deploys under.
        host_cpus: the CPU count the host's facts report.

    Returns:
        The ``cpus`` and ``mem_limit`` entries of ``HEALTH_RUNTIME_SCAN``, as
        ``HEALTH_RUNTIME_SCAN | to_json`` hands them to the scan.
    """
    _reset_cache_for_tests()
    role_vars = load_yaml(str(_ROLE_VARS))
    variables: dict[str, Any] = {
        "HEALTH_RUNTIME_SCAN": {
            key: trust_as_template(role_vars["HEALTH_RUNTIME_SCAN"][key])
            for key in _CAPS
        },
        "HEALTH_RUNTIME_ENGINE_CAPS": trust_as_template(
            role_vars["HEALTH_RUNTIME_ENGINE_CAPS"]
        ),
        "RUNTIME": runtime,
        "application_id": ROLE,
        "ansible_facts": {"processor_vcpus": host_cpus, "memtotal_mb": 16384},
    }
    key = merged_applications_cache_key(variables)
    variables[APPLICATIONS_RENDERED_FACT] = {
        "key": [key[0], list(key[1])],
        "applications": {ROLE: {"services": role_services()}},
    }
    templar = Templar(loader=DataLoader(), variables=variables)
    return json.loads(
        templar.template(trust_as_template("{{ HEALTH_RUNTIME_SCAN | to_json }}"))
    )


def _argv(caps: dict[str, Any], host_cpus: int) -> tuple[str, ...]:
    runtime = role_services()["runtime"]
    config = SCRIPT.scan_config(
        {
            "targets": runtime["targets"],
            "engines": runtime["engines"],
            "severity": runtime["severity"],
            "fixed_only": runtime["fixed_only"],
            "workers": runtime["workers"],
            "db_update": runtime["db_update"],
            "trivy_unmatched_os": [],
            "skipped_packages": runtime["skipped_packages"],
            "osv_db_max_age_hours": role_services()["osv"]["db_max_age_hours"],
            **caps,
        }
    )
    layout = SCRIPT.Layout(
        runtime=("container", "run"),
        cpus=config.cpus,
        mem_limit=config.mem_limit,
        databases=Path("/var/cache/v/db"),
        sbom=Path("/var/cache/v/sbom"),
        work=Path("/var/cache/v/run"),
        excludes=(),
        exclude_names=(),
    )
    with mock.patch.object(
        SCRIPT.os, "sched_getaffinity", return_value=set(range(host_cpus))
    ):
        return SCRIPT.run_argv(
            layout,
            "syft",
            "syft:1",
            [],
            target=SCRIPT.host_target("node"),
            extra_env={},
            scratch="tmp-x",
        )


class TestEngineCaps(TestCase):
    def setUp(self) -> None:
        self.addCleanup(_reset_cache_for_tests)

    def test_a_ci_scan_runs_its_engines_uncapped(self) -> None:
        for runtime in _CI_RUNTIMES:
            with self.subTest(runtime=runtime):
                caps = _caps(runtime, 8)
                self.assertEqual(caps, dict.fromkeys(_CAPS))
                self.assertFalse(_CAP_FLAGS & set(_argv(caps, 8)))

    def test_a_host_scan_runs_every_engine_under_both_caps(self) -> None:
        for runtime in _HOST_RUNTIMES:
            for host_cpus in (4, 64):
                with self.subTest(runtime=runtime, host_cpus=host_cpus):
                    caps = _caps(runtime, host_cpus)
                    argv = _argv(caps, host_cpus)
                    self.assertEqual(
                        (
                            float(argv[argv.index("--cpus") + 1]),
                            argv[argv.index("--memory") + 1],
                            argv[argv.index("--memory-swap") + 1],
                        ),
                        (caps["cpus"], caps["mem_limit"], caps["mem_limit"]),
                    )

    def test_the_cpu_cap_is_a_share_of_the_host(self) -> None:
        small, large = _caps("host", 8)["cpus"], _caps("host", 16)["cpus"]
        self.assertLess(0, small)
        self.assertLess(small, 8)
        self.assertEqual(large, 2 * small)


if __name__ == "__main__":
    main()
