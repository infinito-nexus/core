# covers: ** reason: it opens SQLite, whose file reads observe cannot record
from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import fcntl
import importlib.util
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main, mock

from cli.administration.deploy.development.common import DEV_INVENTORY_VARS_FILE
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.cache.yaml import load_yaml
from utils.security.engine import ROLE
from utils.security.pipeline import role_services

from . import PROJECT_ROOT


def _load_script():
    path = (
        PROJECT_ROOT
        / "roles"
        / "sys-ctl-hlth-runtime"
        / "files"
        / "python"
        / "script.py"
    )
    spec = importlib.util.spec_from_file_location("hlth_runtime_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


SCRIPT = _load_script()
MARKER = SCRIPT.PROBE_MARKER
TODAY = dt.date(2026, 10, 31)
JAMMY_PHP = "8.1.2-1ubuntu2.28"

TRIVY_HOST = {
    "SchemaVersion": 2,
    "ArtifactName": "/host",
    "ArtifactType": "filesystem",
    "Results": [
        {
            "Target": "/host (ubuntu 22.04)",
            "Class": "os-pkgs",
            "Type": "ubuntu",
            "Vulnerabilities": [
                {
                    "VulnerabilityID": "CVE-2022-3602",
                    "PkgName": "libssl3",
                    "InstalledVersion": "3.0.2-0ubuntu1",
                    "FixedVersion": "3.0.2-0ubuntu1.7",
                    "Status": "fixed",
                    "Severity": "HIGH",
                },
                {
                    "VulnerabilityID": "CVE-2017-7189",
                    "PkgName": "php8.1-cli",
                    "InstalledVersion": JAMMY_PHP,
                    "Status": "affected",
                    "Severity": "LOW",
                },
            ],
        },
        {
            "Target": "Node.js",
            "Class": "lang-pkgs",
            "Type": "node-pkg",
            "Vulnerabilities": [
                {
                    "VulnerabilityID": "CVE-2021-44906",
                    "VendorIDs": ["GHSA-xvch-5gv4-984h"],
                    "PkgName": "minimist",
                    "InstalledVersion": "1.2.0",
                    "FixedVersion": "1.2.6, 0.2.4",
                    "Status": "fixed",
                    "Severity": "CRITICAL",
                }
            ],
        },
    ],
}

GRYPE_HOST = {
    "matches": [
        {
            "vulnerability": {
                "id": "CVE-2022-3602",
                "namespace": "ubuntu:distro:ubuntu:22.04",
                "severity": "High",
                "fix": {"versions": ["3.0.2-0ubuntu1.7"], "state": "fixed"},
            },
            "relatedVulnerabilities": [{"id": "CVE-2022-3602", "namespace": "nvd:cpe"}],
            "artifact": {"name": "libssl3", "version": "3.0.2-0ubuntu1", "type": "deb"},
        },
        {
            "vulnerability": {
                "id": "GHSA-p6mc-m468-83gw",
                "namespace": "github:language:javascript",
                "severity": "High",
                "fix": {"versions": ["4.17.19"], "state": "fixed"},
            },
            "relatedVulnerabilities": [{"id": "CVE-2020-8203", "namespace": "nvd:cpe"}],
            "artifact": {"name": "lodash", "version": "4.17.15", "type": "npm"},
        },
        {
            "vulnerability": {
                "id": "CVE-2017-7189",
                "namespace": "ubuntu:distro:ubuntu:22.04",
                "severity": "Low",
                "fix": {"versions": [], "state": "not-fixed"},
            },
            "relatedVulnerabilities": [{"id": "CVE-2017-7189", "namespace": "nvd:cpe"}],
            "artifact": {"name": "php8.1-cli", "version": JAMMY_PHP, "type": "deb"},
        },
    ],
    "distro": {"name": "ubuntu", "version": "22.04", "idLike": ["debian"]},
}

OSV_SOURCE = "/work/host.osv.cdx.json"
OSV_HOST = {
    "results": [
        {
            "source": {"path": OSV_SOURCE, "type": "sbom"},
            "packages": [
                {
                    "package": {
                        "name": "lodash",
                        "version": "4.17.15",
                        "ecosystem": "npm",
                    },
                    "vulnerabilities": [
                        {
                            "id": "GHSA-p6mc-m468-83gw",
                            "aliases": ["CVE-2020-8203"],
                            "affected": [
                                {
                                    "package": {"name": "lodash", "ecosystem": "npm"},
                                    "ranges": [
                                        {
                                            "type": "SEMVER",
                                            "events": [
                                                {"introduced": "3.7.0"},
                                                {"fixed": "4.17.19"},
                                            ],
                                        }
                                    ],
                                },
                                {
                                    "package": {
                                        "name": "lodash-es",
                                        "ecosystem": "npm",
                                    },
                                    "ranges": [
                                        {
                                            "type": "SEMVER",
                                            "events": [
                                                {"introduced": "0"},
                                                {"fixed": "4.17.20"},
                                            ],
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                    "groups": [
                        {
                            "ids": ["GHSA-p6mc-m468-83gw"],
                            "aliases": ["CVE-2020-8203", "GHSA-p6mc-m468-83gw"],
                            "max_severity": "7.4",
                        }
                    ],
                },
                {
                    "package": {
                        "name": "openssl",
                        "version": "3.0.2-0ubuntu1",
                        "ecosystem": "Ubuntu:22.04:LTS",
                    },
                    "vulnerabilities": [
                        {
                            "id": "UBUNTU-CVE-2022-1292",
                            "upstream": ["CVE-2022-1292"],
                            "affected": [
                                {
                                    "package": {
                                        "name": "openssl",
                                        "ecosystem": "Ubuntu:22.04:LTS",
                                    },
                                    "ranges": [
                                        {
                                            "type": "ECOSYSTEM",
                                            "events": [
                                                {"introduced": "0"},
                                                {"fixed": "3.0.2-0ubuntu1.1"},
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    "groups": [
                        {
                            "ids": ["USN-5402-1", "UBUNTU-CVE-2022-1292"],
                            "aliases": [
                                "CVE-2022-1292",
                                "UBUNTU-CVE-2022-1292",
                                "USN-5402-1",
                            ],
                            "max_severity": "9.8",
                        }
                    ],
                },
                {
                    "package": {
                        "name": "php8.1",
                        "version": JAMMY_PHP,
                        "ecosystem": "Ubuntu:22.04:LTS",
                    },
                    "vulnerabilities": [
                        {
                            "id": "UBUNTU-CVE-2017-7189",
                            "upstream": ["CVE-2017-7189"],
                            "affected": [
                                {
                                    "package": {
                                        "name": "php8.1",
                                        "ecosystem": "Ubuntu:22.04:LTS",
                                    },
                                    "ranges": [
                                        {
                                            "type": "ECOSYSTEM",
                                            "events": [{"introduced": "0"}],
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    "groups": [
                        {
                            "ids": ["UBUNTU-CVE-2017-7189"],
                            "aliases": ["CVE-2017-7189", "UBUNTU-CVE-2017-7189"],
                            "max_severity": "7.5",
                        }
                    ],
                },
            ],
        }
    ]
}

SYFT_PHP_IMAGE = {
    "artifacts": [
        {
            "id": "a1",
            "name": "curl",
            "version": "8.22.0-r0",
            "type": "apk",
            "purl": "pkg:apk/alpine/curl@8.22.0-r0",
        },
        {
            "id": "a2",
            "name": "php-cli",
            "version": "8.4.26",
            "type": "binary",
            "foundBy": "php-interpreter-cataloger",
            "purl": "pkg:generic/php-cli@8.4.26",
            "cpes": [
                {
                    "cpe": "cpe:2.3:a:php:php:8.4.26:*:*:*:*:*:*:*",
                    "source": "nvd-cpe-dictionary",
                }
            ],
            "locations": [{"path": "/usr/local/bin/php"}],
        },
    ],
    "artifactRelationships": [{"parent": "a1", "child": "f1", "type": "contains"}],
    "files": [{"id": "f1", "location": {"path": "/usr/bin/curl"}}],
    "source": {"type": "image", "metadata": {"userInput": "php:8.4.26-cli-alpine"}},
    "distro": {"id": "alpine", "versionID": "3.24.2"},
    "descriptor": {"name": "syft", "version": "1.55.0"},
    "schema": {"version": "16.1.11"},
}

GRYPE_PHP_RUNTIME = {
    "matches": [
        {
            "vulnerability": {
                "id": "CVE-2026-109618",
                "namespace": "nvd:cpe",
                "severity": "Critical",
                "fix": {
                    "versions": ["8.2.35", "8.3.36", "8.4.27", "8.5.12"],
                    "state": "fixed",
                },
            },
            "relatedVulnerabilities": [],
            "artifact": {"name": "php-cli", "version": "8.4.26", "type": "binary"},
        },
        {
            "vulnerability": {
                "id": "CVE-2026-109619",
                "namespace": "nvd:cpe",
                "severity": "High",
                "fix": {
                    "versions": ["8.2.35", "8.3.36", "8.4.27", "8.5.12"],
                    "state": "fixed",
                },
            },
            "relatedVulnerabilities": [],
            "artifact": {"name": "php-cli", "version": "8.4.26", "type": "binary"},
        },
    ]
}

CYCLONEDX = {
    "bomFormat": "CycloneDX",
    "components": [
        {
            "type": "library",
            "name": "lodash",
            "version": "4.17.15",
            "purl": "pkg:npm/lodash@4.17.15",
        },
        {
            "type": "library",
            "name": "libssl3",
            "version": "3.0.2-0ubuntu1",
            "purl": "pkg:deb/ubuntu/libssl3@3.0.2-0ubuntu1?arch=amd64&distro=ubuntu-22.04&upstream=openssl",
        },
        {
            "type": "library",
            "name": "libc6",
            "version": "2.36-9+deb12u4",
            "purl": "pkg:deb/debian/libc6@2.36-9+deb12u4?arch=amd64&upstream=glibc%402.36-9%2Bdeb12u4&distro=debian-12",
        },
        {
            "type": "library",
            "name": "zlib",
            "version": "1.3.2-r0",
            "purl": "pkg:apk/alpine/zlib@1.3.2-r0?arch=x86_64&distro=alpine-3.24.2",
        },
        {"type": "operating-system", "name": "ubuntu", "version": "22.04"},
    ],
}


def _os_sbom(name, version):
    return {
        "bomFormat": "CycloneDX",
        "components": [
            {"type": "operating-system", "name": name, "version": version},
        ],
    }


CENTOS_10 = _os_sbom("centos", "10")
CENTOS_TARGET = SCRIPT.Target(
    "abc",
    "container",
    "sha256:abc",
    "quay.io/centos/centos:stream10",
    (("sys-os", "centos"),),
    (),
)
SEED_LAYERS = ["sha256:l1", "sha256:l2"]
UNMATCHED_OS = [
    {"name": "centos", "version": "10", "until": "2026-11-30"},
    {"name": "rhel", "version": "10", "until": "2026-11-30"},
]


SEVERITY = {"CRITICAL": "fail", "HIGH": "warn"}
STRICT = {"CRITICAL": "fail", "HIGH": "fail"}


def _config(**overrides):
    raw = {
        "targets": ["host", "container"],
        "engines": ["trivy", "grype", "osv", "syft"],
        "severity": SEVERITY,
        "fixed_only": True,
        "workers": 2,
        "cpus": 2.0,
        "mem_limit": "4g",
        "db_update": True,
        "trivy_unmatched_os": [],
        "osv_db_max_age_hours": 6,
    }
    raw.update(overrides)
    return SCRIPT.scan_config(raw)


def _finding(**fields):
    defaults = {
        "engine": "trivy",
        "target": "host",
        "package": "openssl",
        "installed": "1.0",
        "fixed": "1.1",
        "ids": ("CVE-2026-0001",),
        "severity": "HIGH",
    }
    defaults.update(fields)
    return SCRIPT.Finding(**defaults)


def _suppressions(containers=None, host=None):
    return SCRIPT.Suppressions(containers=containers or {}, host=host or {})


def _rule(cve="CVE-2026-0001", until=TODAY):
    return SCRIPT.Suppression(id=cve, image_tag=None, until=until)


def _tag_rule(tag, until=TODAY):
    return SCRIPT.Suppression(id=None, image_tag=tag, until=until)


def _container(name, stack=None, service=None, image="sha256:img"):
    return SCRIPT.Container(
        id=f"id-{name}",
        name=name,
        stack=stack,
        service=service,
        image=image,
        image_name=f"{name}:1",
    )


def _legacy_floor_violation(version, floors):
    current = tuple(
        int(part) for part in re.match(r"^(\d+)\.(\d+)\.(\d+)", version).groups()
    )
    line = f"{current[0]}.{current[1]}"
    if line in floors:
        floor = tuple(int(part) for part in floors[line].split("."))
        return f"below {floors[line]}" if current < floor else None
    newest = max(tuple(int(part) for part in key.split(".")) for key in floors)
    return (
        None if current[:2] > newest else f"{version} runs the end-of-life line {line}"
    )


class TestNegativeControl(TestCase):
    def test_the_removed_floor_flagged_the_patched_jammy_build(self):
        floors = {"8.2": "8.2.35", "8.3": "8.3.36", "8.4": "8.4.27", "8.5": "8.5.12"}
        self.assertEqual(
            _legacy_floor_violation(JAMMY_PHP, floors),
            f"{JAMMY_PHP} runs the end-of-life line 8.1",
        )

    def test_every_engine_passes_the_patched_jammy_build(self):
        findings = (
            [
                f
                for f in SCRIPT.parse_trivy(TRIVY_HOST, "host")
                if f.package.startswith("php")
            ]
            + [
                f
                for f in SCRIPT.parse_grype(GRYPE_HOST, "host")
                if f.package.startswith("php")
            ]
            + [
                f
                for f in SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")
                if f.package.startswith("php")
            ]
        )
        self.assertEqual(len(findings), 3)
        failures, warnings, _infos = SCRIPT.evaluate(
            findings,
            {"host": SCRIPT.host_target("node")},
            _config(),
            _suppressions(),
            TODAY,
        )
        self.assertEqual((failures, warnings), ([], []))

    def test_a_fixable_critical_fails(self):
        findings = [
            f for f in SCRIPT.parse_trivy(TRIVY_HOST, "host") if f.package == "minimist"
        ]
        failures, _warnings, _infos = SCRIPT.evaluate(
            findings,
            {"host": SCRIPT.host_target("node")},
            _config(),
            _suppressions(),
            TODAY,
        )
        self.assertEqual(
            failures,
            [
                "trivy host node: CVE-2021-44906 CRITICAL minimist 1.2.0 (fixed in 1.2.6, 0.2.4) at Node.js"
            ],
        )


class TestSourceBuiltRuntime(TestCase):
    def test_runtime_sbom_keeps_only_binary_packages(self):
        reduced = SCRIPT.runtime_sbom(SYFT_PHP_IMAGE)
        self.assertEqual([a["name"] for a in reduced["artifacts"]], ["php-cli"])

    def test_runtime_sbom_drops_files_and_relationships(self):
        reduced = SCRIPT.runtime_sbom(SYFT_PHP_IMAGE)
        self.assertEqual(
            (reduced["artifactRelationships"], "files" in reduced), ([], False)
        )

    def test_runtime_sbom_keeps_the_distro(self):
        self.assertEqual(
            SCRIPT.runtime_sbom(SYFT_PHP_IMAGE)["distro"], SYFT_PHP_IMAGE["distro"]
        )

    def test_an_sbom_without_binaries_needs_no_runtime_pass(self):
        sbom = {**SYFT_PHP_IMAGE, "artifacts": SYFT_PHP_IMAGE["artifacts"][:1]}
        self.assertIsNone(SCRIPT.runtime_sbom(sbom))

    def _php_runtime(self):
        target = SCRIPT.Target(
            "img",
            "container",
            "sha256:img",
            "roundcube:1.7.5-apache",
            (("roundcube", "roundcube"),),
            ((("roundcube", "roundcube"), "1.7.5-apache"),),
        )
        return SCRIPT.evaluate(
            SCRIPT.parse_grype(GRYPE_PHP_RUNTIME, "img"),
            {"img": target},
            _config(),
            _suppressions(),
            TODAY,
        )

    def test_source_built_php_8_4_26_fails_on_its_critical(self):
        failures, _warnings, _infos = self._php_runtime()
        self.assertEqual(len(failures), 1)
        self.assertIn("CVE-2026-109618 CRITICAL php-cli 8.4.26", failures[0])
        self.assertIn("8.4.27", failures[0])

    def test_source_built_php_8_4_26_warns_on_its_high(self):
        _failures, warnings, _infos = self._php_runtime()
        self.assertEqual(len(warnings), 1)
        self.assertIn("CVE-2026-109619 HIGH php-cli 8.4.26", warnings[0])

    def test_trivy_and_osv_without_grype_still_run_the_runtime_pass(self):
        for engine in ("trivy", "osv"):
            with self.subTest(engine=engine):
                self.assertTrue(_config(engines=["syft", engine]).runtime_pass())

    def test_a_pinned_engine_reads_the_grype_database_too(self):
        self.assertEqual(
            _config(engines=["syft", "trivy"]).databases(), ("trivy", "grype")
        )

    def test_grype_in_the_list_needs_no_extra_pass(self):
        self.assertFalse(_config(engines=["syft", "grype"]).runtime_pass())


class TestScanConfig(TestCase):
    def test_the_role_default_is_valid(self):
        config = _config()
        self.assertEqual(config.scanners(), ("trivy", "grype", "osv"))

    def test_an_unknown_engine_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "unknown engines: clair"):
            _config(engines=["clair"])

    def test_syft_alone_names_no_scanner(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "no scanner"):
            _config(engines=["syft"])

    def test_osv_without_syft_cannot_scan_the_host(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "osv reads no OS packages"):
            _config(engines=["osv", "grype"])

    def test_osv_without_syft_may_scan_containers(self):
        self.assertFalse(
            _config(engines=["osv", "grype"], targets=["container"]).reads_sbom("osv")
        )

    def test_trivy_without_syft_or_grype_misses_source_built_runtimes(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "source-built runtimes"):
            _config(engines=["trivy"])

    def test_a_missing_key_is_rejected(self):
        raw = {
            "targets": ["host"],
            "engines": ["grype"],
            "severity": {"HIGH": "fail"},
            "fixed_only": True,
            "workers": 1,
        }
        with self.assertRaisesRegex(SCRIPT.ConfigError, "db_update"):
            SCRIPT.scan_config(raw)

    def test_the_severity_mapping_is_kept_in_severity_order(self):
        config = _config(severity={"HIGH": "warn", "CRITICAL": "fail"})
        self.assertEqual(
            list(config.severity.items()), [("CRITICAL", "fail"), ("HIGH", "warn")]
        )

    def test_the_retired_list_form_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "list form"):
            _config(severity=["CRITICAL", "HIGH"])

    def test_an_unknown_action_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "HIGH: ignore"):
            _config(severity={"CRITICAL": "fail", "HIGH": "ignore"})

    def test_an_unknown_severity_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "unknown severity: SEVERE"):
            _config(severity={"SEVERE": "fail"})

    def test_an_empty_mapping_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "non-empty mapping"):
            _config(severity={})

    def test_a_string_bool_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "fixed_only"):
            _config(fixed_only="True")

    def test_zero_workers_are_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "workers"):
            _config(workers=0)

    def test_a_cpus_cap_that_is_no_positive_number_is_rejected(self):
        for cpus in (0, 0.0, -1.0, True, "2.0"):
            with (
                self.subTest(cpus=cpus),
                self.assertRaisesRegex(SCRIPT.ConfigError, "cpus"),
            ):
                _config(cpus=cpus)

    def test_a_missing_key_is_named_with_where_to_set_it(self):
        for key in ("cpus", "mem_limit", "osv_db_max_age_hours"):
            raw = {
                "targets": ["host"],
                "engines": ["grype"],
                "severity": {"HIGH": "fail"},
                "fixed_only": True,
                "workers": 1,
                "cpus": 1.0,
                "mem_limit": "1g",
                "db_update": True,
                "trivy_unmatched_os": [],
                "osv_db_max_age_hours": 6,
            }
            del raw[key]
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(
                    SCRIPT.ConfigError, f"lacks {key}; set it in the --scan JSON"
                ),
            ):
                SCRIPT.scan_config(raw)

    def test_an_osv_database_age_that_is_no_positive_number_is_rejected(self):
        for hours in (0, -6, True, "6", None):
            with (
                self.subTest(hours=hours),
                self.assertRaisesRegex(SCRIPT.ConfigError, "osv_db_max_age_hours"),
            ):
                _config(osv_db_max_age_hours=hours)

    def test_a_memory_cap_that_is_no_positive_size_is_rejected(self):
        for mem_limit in ("0g", "0", "4", "4gb", "-1g", "", 4, True):
            with (
                self.subTest(mem_limit=mem_limit),
                self.assertRaisesRegex(SCRIPT.ConfigError, "mem_limit"),
            ):
                _config(mem_limit=mem_limit)

    def test_a_cap_of_none_leaves_the_engines_uncapped(self):
        config = _config(cpus=None, mem_limit=None)
        self.assertEqual((config.cpus, config.mem_limit), (None, None))

    def test_a_memory_cap_with_a_unit_is_kept(self):
        for mem_limit in ("4g", "1.5G", "512m"):
            with self.subTest(mem_limit=mem_limit):
                self.assertEqual(_config(mem_limit=mem_limit).mem_limit, mem_limit)

    def test_an_unmatched_os_entry_without_until_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "until"):
            _config(trivy_unmatched_os=[{"name": "centos", "version": "10"}])

    def test_an_unmatched_os_version_with_a_minor_part_is_rejected(self):
        with self.assertRaisesRegex(SCRIPT.ConfigError, "'10.0' of rhel is no bare"):
            _config(
                trivy_unmatched_os=[
                    {"name": "rhel", "version": "10.0", "until": "2026-11-30"}
                ]
            )

    def test_a_host_exclude_of_the_root_or_a_relative_path_is_rejected(self):
        for path in ("/", "//", "srv/models", "/.", "/./", "/..", "/srv/../etc"):
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(SCRIPT.ConfigError, "host_excludes"),
            ):
                SCRIPT.host_excludes(["/home", path])

    def test_host_excludes_that_are_no_list_of_strings_are_rejected(self):
        for value in ("/home", None, ["/home", 7]):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(SCRIPT.ConfigError, "list of path strings"),
            ):
                SCRIPT.host_excludes(value)

    def test_absolute_host_excludes_pass_unchanged(self):
        self.assertEqual(
            SCRIPT.host_excludes(["/home", "/srv/models"]), ["/home", "/srv/models"]
        )

    def test_repeated_and_trailing_separators_collapse(self):
        self.assertEqual(
            SCRIPT.host_excludes(["//srv//models/", "/home/"]),
            ["/srv/models", "/home"],
        )


class TestTrivyOsArgs(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.layout = SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=root,
            sbom=root,
            work=root,
            excludes=(),
            exclude_names=(),
        )
        self.target = CENTOS_TARGET

    def tearDown(self):
        self.tmp.cleanup()

    def _args(self, sbom, *, scanners=SCRIPT.SCANNERS, today=TODAY):
        SCRIPT.sbom_paths(self.layout, self.target)[1].write_text(
            json.dumps(sbom), encoding="utf-8"
        )
        config = _config(trivy_unmatched_os=UNMATCHED_OS)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            args = SCRIPT.trivy_os_args(
                self.layout, self.target, scanners, config, today
            )
        return args, out.getvalue()

    def test_a_centos_10_sbom_leaves_its_os_packages_to_grype(self):
        info = (
            "ℹ️ trivy quay.io/centos/centos:stream10: OS packages of centos 10 "
            "left to grype until 2026-11-30\n"
        )
        self.assertEqual(self._args(CENTOS_10), (["--pkg-types", "library"], info))

    def test_a_rhel_10_minor_release_matches_its_major_version(self):
        self.assertEqual(
            self._args(_os_sbom("rhel", "10.0"))[0], ["--pkg-types", "library"]
        )

    def test_debian_and_ubi_9_sboms_keep_the_os_packages_in_trivy(self):
        for sbom in (_os_sbom("debian", "13"), _os_sbom("rhel", "9.6")):
            with self.subTest(sbom=sbom["components"][0]):
                self.assertEqual(self._args(sbom), ([], ""))

    def test_an_expired_entry_keeps_the_os_packages_in_trivy(self):
        self.assertEqual(self._args(CENTOS_10, today=dt.date(2026, 12, 1)), ([], ""))

    def test_without_grype_trivy_keeps_the_os_packages(self):
        self.assertEqual(self._args(CENTOS_10, scanners=("trivy", "osv")), ([], ""))


class TestParsers(TestCase):
    def test_trivy_reads_package_versions_and_severity(self):
        finding = SCRIPT.parse_trivy(TRIVY_HOST, "host")[0]
        self.assertEqual(
            (
                finding.package,
                finding.installed,
                finding.fixed,
                finding.severity,
                finding.id,
            ),
            ("libssl3", "3.0.2-0ubuntu1", "3.0.2-0ubuntu1.7", "HIGH", "CVE-2022-3602"),
        )

    def test_trivy_without_a_fixed_version_has_no_fix(self):
        self.assertEqual(SCRIPT.parse_trivy(TRIVY_HOST, "host")[1].fixed, "")

    def test_trivy_vendor_ids_become_aliases(self):
        finding = SCRIPT.parse_trivy(TRIVY_HOST, "host")[2]
        self.assertEqual(finding.ids, ("CVE-2021-44906", "GHSA-xvch-5gv4-984h"))

    def test_trivy_without_results_reports_nothing(self):
        self.assertEqual(SCRIPT.parse_trivy({"SchemaVersion": 2}, "host"), [])

    def test_grype_prefers_the_related_cve_id(self):
        finding = SCRIPT.parse_grype(GRYPE_HOST, "host")[1]
        self.assertEqual(
            (finding.id, finding.ids),
            ("CVE-2020-8203", ("CVE-2020-8203", "GHSA-p6mc-m468-83gw")),
        )

    def test_grype_severity_is_upper_case(self):
        self.assertEqual(SCRIPT.parse_grype(GRYPE_HOST, "host")[0].severity, "HIGH")

    def test_grype_not_fixed_has_no_fix(self):
        self.assertEqual(SCRIPT.parse_grype(GRYPE_HOST, "host")[2].fixed, "")

    def test_osv_maps_the_group_cvss_to_a_severity(self):
        severities = [
            f.severity for f in SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")
        ]
        self.assertEqual(severities, ["HIGH", "CRITICAL", "HIGH"])

    def test_osv_takes_fixed_from_the_ranges_of_the_same_package(self):
        lodash = SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")[0]
        self.assertEqual(lodash.fixed, "4.17.19")

    def test_osv_without_a_fixed_event_has_no_fix(self):
        php = SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")[2]
        self.assertEqual(php.fixed, "")

    def test_osv_collects_upstream_and_group_aliases(self):
        openssl = SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")[1]
        self.assertEqual(openssl.ids[0], "CVE-2022-1292")
        self.assertIn("USN-5402-1", openssl.ids)

    def test_osv_maps_each_source_to_its_target(self):
        seen = []
        SCRIPT.parse_osv(OSV_HOST, lambda path: seen.append(path) or "host")
        self.assertEqual(seen, [OSV_SOURCE])

    def _detail(self, finding):
        return SCRIPT.Verdict(
            finding,
            SCRIPT.host_target("node"),
            (None, None),
            None,
            False,
            "fail",
        ).detail()

    def test_trivy_location_is_the_pkg_path_before_the_result_target(self):
        report = {
            "Results": [
                {
                    "Target": "Go",
                    "Vulnerabilities": [
                        {
                            "VulnerabilityID": "CVE-2026-1",
                            "PkgName": "stdlib",
                            "InstalledVersion": "1.23.0",
                            "Severity": "HIGH",
                            "PkgPath": "usr/bin/echo",
                        },
                        {
                            "VulnerabilityID": "CVE-2026-2",
                            "PkgName": "grpc",
                            "InstalledVersion": "1.59.0",
                            "Severity": "HIGH",
                        },
                    ],
                }
            ]
        }
        with_path, without_path = SCRIPT.parse_trivy(report, "host")
        self.assertTrue(self._detail(with_path).endswith(" at usr/bin/echo"))
        self.assertTrue(self._detail(without_path).endswith(" at Go"))

    def test_grype_location_is_the_first_artifact_location(self):
        report = json.loads(json.dumps(GRYPE_HOST))
        report["matches"][0]["artifact"]["locations"] = [
            {"path": "/usr/lib64/libssl.so.3"},
            {"path": "/other"},
        ]
        finding = SCRIPT.parse_grype(report, "host")[0]
        self.assertTrue(self._detail(finding).endswith(" at /usr/lib64/libssl.so.3"))

    def test_osv_location_is_the_source_path(self):
        finding = SCRIPT.parse_osv(OSV_HOST, lambda _path: "host")[0]
        self.assertTrue(self._detail(finding).endswith(f" at {OSV_SOURCE}"))

    def test_a_finding_without_a_location_has_no_at_suffix(self):
        self.assertNotIn(" at ", self._detail(_finding()))

    def test_findings_differing_only_in_location_dedupe_to_one(self):
        first = _finding(location="/usr/bin/a")
        second = _finding(location="/usr/bin/b")
        self.assertEqual(first, second)
        self.assertEqual(len({first, second}), 1)
        judged = SCRIPT.verdicts(
            [first, second],
            {"host": SCRIPT.host_target("node")},
            _config(),
            _suppressions(),
            TODAY,
        )
        self.assertEqual(len(judged), 1)


class TestCvssSeverity(TestCase):
    def test_boundaries(self):
        cases = {
            "9.0": "CRITICAL",
            "8.9": "HIGH",
            "7.0": "HIGH",
            "6.9": "MEDIUM",
            "4.0": "MEDIUM",
            "0.1": "LOW",
            "0.0": "NONE",
            "": "UNKNOWN",
        }
        for score, severity in cases.items():
            with self.subTest(score=score):
                self.assertEqual(SCRIPT.cvss_severity(score), severity)


def _python_component(name, syft_id):
    purl = f"pkg:pypi/{name}@1.0"
    return {
        "type": "library",
        "name": name,
        "purl": purl,
        "bom-ref": f"{purl}?package-id={syft_id}",
    }


DISTRO_BUILD = "1.0-5+deb13u4"


def _owned_by(parent_type, parent_version):
    return {
        "artifacts": [
            {"id": "parent", "type": parent_type, "version": parent_version},
            {"id": "pil", "type": "python", "version": "1.0"},
            {"id": "wheel", "type": "python", "version": "1.0"},
        ],
        "artifactRelationships": [
            {"parent": "parent", "child": "pil", "type": "ownership-by-file-overlap"},
            {"parent": "parent", "child": "wheel", "type": "dependency-of"},
        ],
    }


PYTHON_CYCLONEDX = {
    "components": [
        _python_component("pillow", "pil"),
        _python_component("wheel", "wheel"),
    ]
}


class TestOsvSbomOwnership(TestCase):
    def _names(self, syft):
        return [
            c["name"] for c in SCRIPT.osv_sbom(PYTHON_CYCLONEDX, syft)["components"]
        ]

    def test_a_package_a_distro_package_owns_is_dropped(self):
        for parent_type in ("deb", "rpm", "apk"):
            with self.subTest(parent_type):
                self.assertEqual(
                    self._names(_owned_by(parent_type, DISTRO_BUILD)), ["wheel"]
                )

    def test_ownership_by_a_language_package_keeps_it(self):
        self.assertEqual(
            self._names(_owned_by("python", DISTRO_BUILD)), ["pillow", "wheel"]
        )

    def test_a_copy_vendored_at_its_own_version_is_kept(self):
        self.assertEqual(
            self._names(_owned_by("deb", "78.1.1-0.1")), ["pillow", "wheel"]
        )

    def test_a_bare_bom_ref_is_the_syft_id(self):
        cdx = {
            "components": [
                {"name": "pillow", "purl": "pkg:pypi/pillow@1.0", "bom-ref": "pil"}
            ]
        }
        self.assertEqual(
            SCRIPT.osv_sbom(cdx, _owned_by("deb", DISTRO_BUILD))["components"], []
        )

    def test_an_owned_package_without_a_version_is_kept(self):
        syft = _owned_by("deb", DISTRO_BUILD)
        syft["artifacts"][1]["version"] = ""
        self.assertEqual(self._names(syft), ["pillow", "wheel"])


class TestOsvSbom(TestCase):
    def _purls(self):
        return [c.get("purl") for c in SCRIPT.osv_sbom(CYCLONEDX, {})["components"]]

    def test_a_deb_purl_names_the_source_package(self):
        self.assertTrue(
            self._purls()[1].startswith("pkg:deb/ubuntu/openssl@3.0.2-0ubuntu1?")
        )

    def test_a_source_version_replaces_the_binary_version(self):
        self.assertTrue(
            self._purls()[2].startswith("pkg:deb/debian/glibc@2.36-9+deb12u4?")
        )

    def test_a_purl_without_upstream_is_kept(self):
        self.assertEqual(self._purls()[3], CYCLONEDX["components"][3]["purl"])

    def test_a_language_purl_is_kept(self):
        self.assertEqual(self._purls()[0], "pkg:npm/lodash@4.17.15")

    def test_the_input_is_not_changed(self):
        SCRIPT.osv_sbom(CYCLONEDX, {})
        self.assertIn("libssl3@", CYCLONEDX["components"][1]["purl"])

    def test_only_components_osv_can_match_are_kept(self):
        files = [
            {"type": "file", "name": f"/usr/lib/f{index}", "bom-ref": f"f{index}"}
            for index in range(3)
        ]
        cpe_only = {"type": "library", "name": "zlib", "cpe": "cpe:2.3:a:zlib:zlib"}
        document = {**CYCLONEDX, "components": [*CYCLONEDX["components"], *files]}
        document["components"].append(cpe_only)
        kept = SCRIPT.osv_sbom(document, {})["components"]
        self.assertEqual(
            [c["name"] for c in kept],
            [c["name"] for c in document["components"] if "purl" in c or "cpe" in c],
        )
        self.assertIn(cpe_only, kept)

    def test_a_nested_unmatchable_component_is_dropped(self):
        parent = {
            "type": "library",
            "name": "app",
            "purl": "pkg:npm/app@1.0.0",
            "components": [{"type": "file", "name": "/srv/app/index.js"}],
        }
        kept = SCRIPT.osv_sbom({"components": [parent]}, {})["components"]
        self.assertEqual([c["name"] for c in kept], ["app"])
        self.assertNotIn("components", kept[0])

    def test_a_matchable_child_of_an_unmatchable_parent_is_kept(self):
        child = {
            "type": "library",
            "name": "left-pad",
            "purl": "pkg:npm/left-pad@1.3.0",
        }
        grandchild = {"type": "library", "name": "zlib", "cpe": "cpe:2.3:a:zlib:zlib"}
        parent = {
            "type": "file",
            "name": "/srv/app",
            "components": [
                child,
                {"type": "file", "name": "/srv/app/lib", "components": [grandchild]},
            ],
        }
        kept = SCRIPT.osv_sbom({"components": [parent]}, {})["components"]
        self.assertEqual(kept, [child, grandchild])

    def test_a_document_without_components_stays_without(self):
        self.assertNotIn("components", SCRIPT.osv_sbom({"bomFormat": "CycloneDX"}, {}))


class TestThreshold(TestCase):
    def test_a_fixable_critical_maps_to_fail(self):
        self.assertEqual(
            SCRIPT.threshold(_finding(severity="CRITICAL"), _config()), "fail"
        )

    def test_a_fixable_high_maps_to_warn(self):
        self.assertEqual(SCRIPT.threshold(_finding(), _config()), "warn")

    def test_an_unfixed_critical_is_below_the_threshold_while_fixed_only(self):
        self.assertIsNone(
            SCRIPT.threshold(_finding(severity="CRITICAL", fixed=""), _config())
        )

    def test_an_unfixed_critical_fails_without_fixed_only(self):
        self.assertEqual(
            SCRIPT.threshold(
                _finding(severity="CRITICAL", fixed=""), _config(fixed_only=False)
            ),
            "fail",
        )

    def test_an_unmapped_severity_is_below_the_threshold(self):
        self.assertIsNone(SCRIPT.threshold(_finding(severity="MEDIUM"), _config()))


class TestVerdict(TestCase):
    def _verdict(self, suppressed, action):
        return SCRIPT.Verdict(
            _finding(),
            SCRIPT.host_target("node"),
            (None, None),
            _rule() if suppressed else None,
            suppressed,
            action,
        )

    def test_an_unsuppressed_verdict_is_its_action(self):
        self.assertEqual(
            [self._verdict(False, action).verdict for action in SCRIPT.ACTIONS],
            ["fail", "warn"],
        )

    def test_a_suppressed_verdict_is_suppressed_whatever_its_action(self):
        self.assertEqual(
            {self._verdict(True, action).verdict for action in SCRIPT.ACTIONS},
            {"suppressed"},
        )


class TestSuppressions(TestCase):
    def _container_target(self, owners, tag="2.4.0p39"):
        return SCRIPT.Target(
            "img",
            "container",
            "sha256:img",
            "checkmk/check-mk-raw:2.4.0p39",
            owners,
            tuple((owner, tag) for owner in owners),
        )

    def _evaluate(self, target, suppressions, finding=None):
        return SCRIPT.evaluate(
            [finding or _finding(target=target.key)],
            {target.key: target},
            _config(severity=STRICT),
            suppressions,
            TODAY,
        )

    def test_a_suppression_of_the_owning_role_silences_its_container(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, infos = self._evaluate(
            target, _suppressions({"checkmk": {"checkmk": (_rule(),)}})
        )
        self.assertEqual((failures, len(infos)), ([], 1))

    def test_a_suppression_of_another_role_does_not_apply(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, _infos = self._evaluate(
            target, _suppressions({"nextcloud": {"checkmk": (_rule(),)}})
        )
        self.assertEqual(len(failures), 1)

    def test_a_suppression_of_another_service_of_the_role_does_not_apply(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, _infos = self._evaluate(
            target, _suppressions({"checkmk": {"checkmkmcp": (_rule(),)}})
        )
        self.assertEqual(len(failures), 1)

    def test_a_shared_image_fails_for_the_owner_without_suppression(self):
        target = self._container_target((("checkmk", "checkmk"), ("other", "app")))
        failures, _warnings, _infos = self._evaluate(
            target, _suppressions({"checkmk": {"checkmk": (_rule(),)}})
        )
        self.assertEqual(
            failures,
            [
                "trivy container other/app checkmk/check-mk-raw:2.4.0p39: CVE-2026-0001 HIGH openssl 1.0 (fixed in 1.1)"
            ],
        )

    def test_an_expired_suppression_fails_and_says_so(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, infos = self._evaluate(
            target,
            _suppressions(
                {"checkmk": {"checkmk": (_rule(until=TODAY - dt.timedelta(days=1)),)}}
            ),
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("expired on 2026-10-30", infos[0])

    def test_a_suppression_matches_an_alias(self):
        target = self._container_target((("checkmk", "checkmk"),))
        finding = _finding(target="img", ids=("CVE-2026-0002", "GHSA-aaaa-bbbb-cccc"))
        failures, _warnings, _infos = self._evaluate(
            target,
            _suppressions({"checkmk": {"checkmk": (_rule("CVE-2026-0002"),)}}),
            finding,
        )
        self.assertEqual(failures, [])

    def test_a_host_suppression_covers_only_its_engine(self):
        target = SCRIPT.host_target("node")
        suppressions = _suppressions(host={"grype": (_rule(),)})
        failures, _warnings, _infos = SCRIPT.evaluate(
            [_finding(engine="trivy"), _finding(engine="grype")],
            {"host": target},
            _config(severity=STRICT),
            suppressions,
            TODAY,
        )
        self.assertEqual(
            failures, ["trivy host node: CVE-2026-0001 HIGH openssl 1.0 (fixed in 1.1)"]
        )

    def test_an_unmanaged_container_cannot_be_suppressed(self):
        target = self._container_target(((None, None),))
        failures, _warnings, _infos = self._evaluate(target, _suppressions())
        self.assertIn("unmanaged container", failures[0])

    def test_an_image_tag_suppression_silences_every_finding_of_that_tag(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, infos = SCRIPT.evaluate(
            [
                _finding(target="img", ids=("CVE-2026-0001",)),
                _finding(target="img", ids=("CVE-2026-0002",), severity="CRITICAL"),
            ],
            {target.key: target},
            _config(severity=STRICT),
            _suppressions({"checkmk": {"checkmk": (_tag_rule("2.4.0p39"),)}}),
            TODAY,
        )
        self.assertEqual((failures, len(infos)), ([], 2))

    def test_an_image_tag_suppression_of_another_tag_does_not_apply(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, infos = self._evaluate(
            target, _suppressions({"checkmk": {"checkmk": (_tag_rule("2.4.0p38"),)}})
        )
        self.assertEqual((len(failures), infos), (1, []))

    def test_an_expired_image_tag_suppression_fails_and_names_the_tag(self):
        target = self._container_target((("checkmk", "checkmk"),))
        failures, _warnings, infos = self._evaluate(
            target,
            _suppressions(
                {
                    "checkmk": {
                        "checkmk": (
                            _tag_rule("2.4.0p39", TODAY - dt.timedelta(days=1)),
                        )
                    }
                }
            ),
        )
        self.assertEqual(len(failures), 1)
        self.assertIn("image tag 2.4.0p39 expired on 2026-10-30", infos[0])

    def test_each_owner_of_a_shared_image_is_judged_by_its_own_tag(self):
        hugo, moodle = ("hugo", "nginx"), ("moodle", "nginx")
        target = SCRIPT.Target(
            "img",
            "container",
            "sha256:img",
            "nginx:1.31.8-alpine",
            (hugo, moodle),
            ((hugo, "1.31-alpine"), (moodle, "1.31.8-alpine")),
        )
        rule = (_tag_rule("1.31-alpine"),)
        failures, _warnings, _infos = self._evaluate(
            target, _suppressions({"hugo": {"nginx": rule}, "moodle": {"nginx": rule}})
        )
        self.assertEqual(
            failures,
            [
                "trivy container moodle/nginx nginx:1.31.8-alpine: CVE-2026-0001 HIGH openssl 1.0 (fixed in 1.1)"
            ],
        )

    def test_an_image_tag_never_suppresses_the_host(self):
        target = SCRIPT.host_target("latest")
        failures, _warnings, _infos = SCRIPT.evaluate(
            [_finding()],
            {"host": target},
            _config(severity=STRICT),
            _suppressions(host={"trivy": (_tag_rule("latest"),)}),
            TODAY,
        )
        self.assertEqual(len(failures), 1)

    def test_suppressions_from_json(self):
        parsed = SCRIPT.suppressions_from_json(
            {
                "containers": {
                    "checkmk": {
                        "checkmk": [
                            {
                                "id": "CVE-2026-1",
                                "image_tag": None,
                                "until": "2026-12-31",
                            },
                            {
                                "id": None,
                                "image_tag": "2.4.0p39",
                                "until": "2026-12-31",
                            },
                        ]
                    }
                },
                "host": {},
            }
        )
        self.assertEqual(
            parsed.containers["checkmk"]["checkmk"],
            (
                SCRIPT.Suppression("CVE-2026-1", None, dt.date(2026, 12, 31)),
                SCRIPT.Suppression(None, "2.4.0p39", dt.date(2026, 12, 31)),
            ),
        )


class TestImageTag(TestCase):
    def test_cases(self):
        cases = {
            "checkmk/check-mk-raw:2.4.0p39": "2.4.0p39",
            "ghcr.io/infinito-nexus/core/mirror/docker.io/penpotapp/exporter:2.18.5": "2.18.5",
            "penpotapp/exporter:2.18.5@sha256:abc": "2.18.5",
            "registry.local:5000/app": "latest",
            "registry.local:5000/app:1.2": "1.2",
            "postgres@sha256:abc": "latest",
        }
        self.assertEqual({name: SCRIPT.image_tag(name) for name in cases}, cases)


class TestContainerTargets(TestCase):
    def test_each_owner_keeps_the_tag_its_container_runs(self):
        first = _container("a", "hugo", "nginx")
        second = SCRIPT.Container(
            id="id-b",
            name="b",
            stack="moodle",
            service="nginx",
            image="sha256:img",
            image_name="nginx:1.31.8-alpine@sha256:abc",
        )
        (target,) = SCRIPT.container_targets([first, second])
        self.assertEqual(
            (target.tag_of(("hugo", "nginx")), target.tag_of(("moodle", "nginx"))),
            ("1", "1.31.8-alpine"),
        )

    def test_the_host_has_no_image_tag(self):
        self.assertIsNone(SCRIPT.host_target("node").tag_of((None, None)))

    def test_containers_of_one_image_share_a_target(self):
        targets = SCRIPT.container_targets(
            [
                _container("a", "checkmk", "checkmk"),
                _container("b", "checkmk", "checkmk"),
            ]
        )
        self.assertEqual(len(targets), 1)
        self.assertEqual(
            targets[0].owners, (("checkmk", "checkmk"), ("checkmk", "checkmk"))
        )

    def test_the_target_key_is_the_image_digest(self):
        target = SCRIPT.container_targets([_container("a", image="sha256:abc")])[0]
        self.assertEqual(target.key, "abc")


EMPTY_REPORTS = {
    "trivy.json": {"SchemaVersion": 2},
    "grype.json": {"matches": []},
    "runtime.grype.json": {"matches": []},
    "json": {"results": []},
}


def _engine_layers(layer):
    return json.dumps([layer]) if layer else ""


def grype_database(path, built):
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE db_metadata (build_timestamp TEXT)")
        db.execute("INSERT INTO db_metadata VALUES (?)", (str(built),))
        db.commit()


class TestEngineIdentity(TestCase):
    @staticmethod
    def _store(image_id):
        def runner(argv):
            stdout = image_id if "{{.Id}}" in argv else json.dumps(SEED_LAYERS)
            return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

        return runner

    def test_both_image_stores_name_the_same_engine(self):
        layout = SCRIPT.Layout(
            runtime=("docker", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=Path("/db"),
            sbom=Path("/sbom"),
            work=Path("/work"),
            excludes=(),
            exclude_names=(),
        )
        self.assertEqual(
            {
                SCRIPT.engine_identity(layout, "grype:1", self._store(image_id))
                for image_id in ("sha256:index", "sha256:config")
            },
            {SCRIPT.layer_key(SEED_LAYERS)},
        )

    def test_an_unresolved_engine_has_no_identity(self):
        layout = SCRIPT.Layout(
            runtime=("docker", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=Path("/db"),
            sbom=Path("/sbom"),
            work=Path("/work"),
            excludes=(),
            exclude_names=(),
        )

        def runner(_argv):
            return SimpleNamespace(returncode=1, stdout="", stderr="no such image")

        self.assertIsNone(SCRIPT.engine_identity(layout, "grype:1", runner))


class FakeEngines:
    """A runner that answers every engine command with a fixture report."""

    def __init__(self, layout, reports, *, fail=(), image_ids=None):
        self.layout = layout
        self.reports = {**EMPTY_REPORTS, **reports}
        self.fail = fail
        self.image_ids = image_ids or {}
        self.calls = []
        self.active = 0
        self.peak = 0
        self.lock = threading.Lock()

    def __call__(self, argv):
        with self.lock:
            self.calls.append(list(argv))
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            text = " ".join(argv)
            for marker in self.fail:
                if marker in text:
                    return SimpleNamespace(returncode=2, stdout="", stderr="boom")
            if list(argv[1:3]) == ["image", "inspect"]:
                resolved = self.image_ids.get(argv[-1], "")
                return SimpleNamespace(
                    returncode=0 if resolved else 1, stdout=resolved, stderr=""
                )
            self._write(list(argv))
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        finally:
            with self.lock:
                self.active -= 1

    def _write(self, argv):
        mounts = {
            argv[index + 1].split(":")[1]: Path(argv[index + 1].split(":")[0])
            for index, arg in enumerate(argv)
            if arg == "-v"
        }
        for index, arg in enumerate(argv):
            if arg in ("--output", "--file", "--output-file"):
                name = Path(argv[index + 1]).name
                report = self.reports[name.split(".", 1)[1]]
                (self.layout.work / name).write_text(
                    json.dumps(report), encoding="utf-8"
                )
            if arg.startswith(("syft-json=", "cyclonedx-json=")):
                written = Path(arg.split("=", 1)[1])
                document = SYFT_PHP_IMAGE if arg.startswith("syft") else CYCLONEDX
                (mounts[str(written.parent)] / written.name).write_text(
                    json.dumps(document), encoding="utf-8"
                )


class TestScan(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for name in ("db", "sbom", "work"):
            (root / name).mkdir()
        self.layout = SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=root / "db",
            sbom=root / "sbom",
            work=root / "work",
            excludes=("/proc",),
            exclude_names=(),
        )
        self.images = {engine: f"{engine}:1" for engine in SCRIPT.ENGINES}
        self.targets = [SCRIPT.host_target("node")]

    def tearDown(self):
        self.tmp.cleanup()

    def _scan(self, config, reports, fail=(), image_ids=None):
        runner = FakeEngines(self.layout, reports, fail=fail, image_ids=image_ids)
        with mock.patch.object(SCRIPT, "pause") as self.pauses:
            findings, errors = SCRIPT.scan(
                self.targets,
                config,
                SCRIPT.Engines(self.images, runner),
                self.layout,
                "",
            )
        return findings, errors, runner

    def _download_calls(self, runner, flag):
        return [call for call in runner.calls if flag in call]

    def test_a_failing_database_download_is_retried_with_a_short_pause(self):
        _findings, _errors, runner = self._scan(
            _config(targets=["host"]), {}, fail=("--download-db-only",)
        )
        self.assertEqual(
            len(self._download_calls(runner, "--download-db-only")), SCRIPT.DB_ATTEMPTS
        )
        self.assertEqual(
            [call.args for call in self.pauses.call_args_list],
            [(SCRIPT.DB_RETRY_SECONDS,)] * (SCRIPT.DB_ATTEMPTS - 1),
        )

    def test_a_database_download_that_recovers_is_not_retried_again(self):
        attempts = []

        def flaky(argv):
            if "--download-db-only" in argv:
                attempts.append(argv)
                if len(attempts) == 1:
                    return SimpleNamespace(returncode=1, stdout="", stderr="timeout")
            return FakeEngines(self.layout, {})(argv)

        with mock.patch.object(SCRIPT, "pause"):
            _findings, errors = SCRIPT.scan(
                self.targets,
                _config(targets=["host"]),
                SCRIPT.Engines(self.images, flaky),
                self.layout,
                "",
            )
        self.assertEqual((len(attempts), errors), (2, []))

    def test_a_finding_is_never_retried(self):
        _findings, _errors, runner = self._scan(
            _config(targets=["host"]), {"trivy.json": TRIVY_HOST}
        )
        self.assertEqual(len(self._download_calls(runner, "rootfs")), 1)
        self.pauses.assert_not_called()

    def test_every_engine_reports_into_one_result(self):
        reports = {"trivy.json": TRIVY_HOST, "grype.json": GRYPE_HOST, "json": OSV_HOST}
        findings, errors, _runner = self._scan(_config(targets=["host"]), reports)
        self.assertEqual(errors, [])
        self.assertEqual({f.engine for f in findings}, {"trivy", "grype", "osv"})

    def test_the_parallel_runs_respect_the_worker_bound(self):
        _findings, _errors, runner = self._scan(
            _config(targets=["host"], workers=1), {}
        )
        self.assertEqual(runner.peak, 1)

    def test_a_failing_database_download_fails_loudly_and_skips_the_engine(self):
        findings, errors, runner = self._scan(
            _config(targets=["host"]),
            {"trivy.json": TRIVY_HOST},
            fail=("--download-db-only",),
        )
        self.assertTrue(
            any(error.startswith("trivy database: exited 2") for error in errors)
        )
        self.assertFalse(any("rootfs" in call for call in runner.calls))
        self.assertNotIn("trivy", {f.engine for f in findings})

    def test_a_provided_database_that_is_missing_fails_loudly(self):
        _findings, errors, runner = self._scan(
            _config(targets=["host"], engines=["syft", "grype"], db_update=False), {}
        )
        self.assertEqual(
            errors,
            [
                f"grype: provided database {self.layout.databases / 'grype' / '6/vulnerability.db'} is missing"
            ],
        )
        self.assertFalse(
            any("db" in call and "update" in call for call in runner.calls)
        )

    def test_a_pinned_trivy_run_still_scans_source_built_runtimes_with_grype(self):
        for engine in ("trivy", "grype"):
            for marker in SCRIPT.DB_MARKERS[engine]:
                path = self.layout.databases / engine / marker
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
        findings, errors, _runner = self._scan(
            _config(targets=["host"], engines=["syft", "trivy"], db_update=False),
            {"runtime.grype.json": GRYPE_PHP_RUNTIME},
        )
        self.assertEqual(errors, [])
        self.assertEqual(
            {(f.engine, f.id) for f in findings},
            {("grype", "CVE-2026-109618"), ("grype", "CVE-2026-109619")},
        )

    def _provide_trivy_database(self):
        for engine in ("trivy", "grype"):
            for marker in SCRIPT.DB_MARKERS[engine]:
                path = self.layout.databases / engine / marker
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("db", encoding="utf-8")

    def _pinned_container_scan(self, trivy_id, fail=()):
        for stale in self.layout.work.iterdir():
            stale.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            return self._scan(
                _config(
                    targets=["container"], engines=["syft", "trivy"], db_update=False
                ),
                {"trivy.json": TRIVY_HOST},
                fail=fail,
                image_ids={self.images["trivy"]: _engine_layers(trivy_id)},
            )

    def _trivy_calls(self, runner):
        return [call for call in runner.calls if "--image-src" in call]

    def test_an_unchanged_image_reuses_its_trivy_report_on_an_unchanged_database(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        first, first_errors, first_runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-1"
        )
        second, second_errors, second_runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-1"
        )
        self.assertEqual(
            (
                len(self._trivy_calls(first_runner)),
                len(self._trivy_calls(second_runner)),
                first_errors + second_errors,
            ),
            (1, 0, []),
        )
        self.assertEqual(second, first)
        self.assertTrue(any(f.engine == "trivy" for f in second))

    def test_a_refreshed_trivy_database_scans_the_image_again(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        self._pinned_container_scan(trivy_id="sha256:trivy-1")
        database = self.layout.databases / "trivy" / SCRIPT.DB_MARKERS["trivy"][0]
        database.write_text("refreshed db", encoding="utf-8")
        _findings, errors, runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-1"
        )
        self.assertEqual((len(self._trivy_calls(runner)), errors), (1, []))

    def test_a_trivy_tag_moved_to_another_image_scans_the_image_again(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        self._pinned_container_scan(trivy_id="sha256:trivy-1")
        _findings, errors, runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-2"
        )
        self.assertEqual((len(self._trivy_calls(runner)), errors), (1, []))

    def test_an_unresolved_trivy_image_reuses_no_report(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        self._pinned_container_scan(trivy_id="")
        _findings, errors, runner = self._pinned_container_scan(trivy_id="")
        self.assertEqual((len(self._trivy_calls(runner)), errors), (1, []))
        self.assertFalse(
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "trivy").exists()
        )

    def test_a_failed_trivy_run_leaves_no_report_to_reuse(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        _findings, errors, _runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-1", fail=("--image-src",)
        )
        self.assertTrue(errors)
        self.assertFalse(
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "trivy").exists()
        )
        _findings, _errors, runner = self._pinned_container_scan(
            trivy_id="sha256:trivy-1"
        )
        self.assertEqual(len(self._trivy_calls(runner)), 1)

    def test_the_host_is_scanned_by_trivy_on_every_run(self):
        self._provide_trivy_database()
        for _ in range(2):
            for stale in self.layout.work.iterdir():
                stale.unlink()
            _findings, _errors, runner = self._scan(
                _config(targets=["host"], engines=["syft", "trivy"], db_update=False),
                {},
            )
            self.assertEqual(
                len([call for call in runner.calls if "rootfs" in call]), 1
            )

    def test_a_reused_trivy_report_survives_the_prune_until_it_ages_out(self):
        self.targets = [CENTOS_TARGET]
        self._provide_trivy_database()
        self._pinned_container_scan(trivy_id="sha256:trivy-1")
        report = SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "trivy")
        _age(report)
        self._pinned_container_scan(trivy_id="sha256:trivy-1")
        SCRIPT.prune_sboms(self.layout)
        self.assertTrue(report.is_file())
        _age(report)
        SCRIPT.prune_sboms(self.layout)
        self.assertFalse(report.exists())

    def _provide_sbom_databases(self):
        grype = self.layout.databases / "grype" / SCRIPT.DB_MARKERS["grype"][0]
        osv = self.layout.databases / "osv" / SCRIPT.DB_MARKERS["osv"][0] / "npm.zip"
        for path in (grype, osv):
            path.parent.mkdir(parents=True, exist_ok=True)
        grype_database(grype, dt.datetime.now(tz=dt.UTC))
        osv.write_text("db", encoding="utf-8")
        return osv

    def _syft_image_ids(self):
        return {self.images["syft"]: _engine_layers("sha256:syft-1")}

    def _published(self):
        return dataclasses.replace(
            self.layout,
            sbom_tag=SCRIPT.sbom_fingerprint(
                self.layout, SCRIPT.layer_key(["sha256:syft-1"])
            ),
        )

    def _sbom_scan(self, engines, fail=(), osv_report=None):
        for stale in self.layout.work.iterdir():
            stale.unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            return self._scan(
                _config(targets=["container"], engines=engines, db_update=False),
                {"json": osv_report or {"results": []}},
                fail=fail,
                image_ids={
                    **self._syft_image_ids(),
                    self.images["grype"]: _engine_layers("sha256:grype-1"),
                    self.images["osv"]: _engine_layers("sha256:osv-1"),
                },
            )

    @staticmethod
    def _calls(runner, marker):
        return [call for call in runner.calls if any(marker in arg for arg in call)]

    def test_unchanged_sboms_reuse_their_osv_and_runtime_reports(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        report = json.loads(
            json.dumps(OSV_HOST).replace(OSV_SOURCE, "/work/abc.osv.cdx.json")
        )
        first, first_errors, first_runner = self._sbom_scan(
            ["syft", "osv"], osv_report=report
        )
        second, second_errors, second_runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual(
            (
                len(self._calls(first_runner, "osv.cdx.json")),
                len(self._calls(first_runner, "runtime.syft.json")),
                len(self._calls(second_runner, "osv.cdx.json")),
                len(self._calls(second_runner, "runtime.syft.json")),
                first_errors + second_errors,
            ),
            (1, 1, 0, 0, []),
        )
        self.assertEqual(second, first)
        self.assertTrue(any(f.engine == "osv" for f in second))

    def test_an_unchanged_sbom_reuses_its_grype_report(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        sbom = SCRIPT.sbom_paths(self._published(), CENTOS_TARGET)[0].name
        _findings, _errors, first = self._sbom_scan(["syft", "grype"])
        _findings, errors, runner = self._sbom_scan(["syft", "grype"])
        self.assertEqual(
            (
                len(self._calls(first, f"sbom:/sbom/{sbom}")),
                self._calls(runner, f"sbom:/sbom/{sbom}"),
                errors,
            ),
            (1, [], []),
        )

    def test_a_refreshed_osv_database_scans_the_sboms_again(self):
        self.targets = [CENTOS_TARGET]
        database = self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        database.write_text("refreshed db", encoding="utf-8")
        _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual((len(self._calls(runner, "osv.cdx.json")), errors), (1, []))

    def test_an_unreadable_database_scans_the_sboms_without_reuse(self):
        self.targets = [CENTOS_TARGET]
        database = self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        real_stat = Path.stat

        def refuse(path, *args, **kwargs):
            if path == database:
                raise PermissionError(13, "Permission denied", str(path))
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(Path, "stat", refuse):
            _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual((len(self._calls(runner, "osv.cdx.json")), errors), (1, []))

    def _rewrite_sbom(self, index, change):
        path = SCRIPT.sbom_paths(self._published(), CENTOS_TARGET)[index]
        document = SCRIPT._read_json(path)
        change(document)
        path.write_text(json.dumps(document), encoding="utf-8")

    def test_an_sbom_rebuilt_with_the_same_packages_reuses_its_osv_report(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        self._rewrite_sbom(
            1,
            lambda document: document.update(
                serialNumber="urn:uuid:another-run",
                metadata={"timestamp": "2026-11-28T00:00:00Z"},
            ),
        )
        _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual((len(self._calls(runner, "osv.cdx.json")), errors), (0, []))

    def test_an_sbom_with_a_changed_package_scans_osv_again(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        self._rewrite_sbom(
            1, lambda document: document["components"][0].update(version="9.9.9")
        )
        _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual((len(self._calls(runner, "osv.cdx.json")), errors), (1, []))

    def test_a_syft_sbom_rebuilt_with_the_same_binaries_reuses_its_runtime_report(
        self,
    ):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        self._rewrite_sbom(
            0,
            lambda document: document.update(
                descriptor={"timestamp": "2026-11-28T00:00:00Z"}
            ),
        )
        _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual(
            (len(self._calls(runner, "runtime.syft.json")), errors), (0, [])
        )

    def test_osv_scans_only_the_sboms_without_a_reusable_report(self):
        other = SCRIPT.Target("def", "container", "sha256:def", "quay.io/a/b:1", (), ())
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        self.targets = [CENTOS_TARGET, other]
        _findings, errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual(
            (
                [
                    arg
                    for call in self._calls(runner, "osv.cdx.json")
                    for arg in call
                    if arg.endswith("osv.cdx.json")
                ],
                errors,
            ),
            (["/work/def.osv.cdx.json"], []),
        )

    def test_a_failed_osv_run_leaves_no_report_to_reuse(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        _findings, errors, _runner = self._sbom_scan(["syft", "osv"], fail=("-L",))
        self.assertTrue(errors)
        self.assertFalse(
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "osv").exists()
        )
        _findings, _errors, runner = self._sbom_scan(["syft", "osv"])
        self.assertEqual(len(self._calls(runner, "osv.cdx.json")), 1)

    def test_the_reused_sbom_reports_survive_the_sbom_prune_until_they_age_out(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._sbom_scan(["syft", "osv"])
        cached = [
            SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, name)
            for name in ("osv", "runtime.grype")
        ]
        _age(*cached)
        self._sbom_scan(["syft", "osv"])
        SCRIPT.prune_sboms(self.layout)
        self.assertTrue(all(path.is_file() for path in cached))
        _age(*cached)
        SCRIPT.prune_sboms(self.layout)
        self.assertFalse(any(path.exists() for path in cached))

    def _seed(self, layers, recorded):
        seed = self.layout.databases / SCRIPT.SBOM_SEED
        seed.mkdir(exist_ok=True)
        key = SCRIPT.layer_key(layers)
        document = {
            **SYFT_PHP_IMAGE,
            "source": {
                "metadata": {"layers": [{"digest": digest} for digest in recorded]}
            },
        }
        (seed / f"{key}.syft.json").write_text(json.dumps(document), encoding="utf-8")
        (seed / f"{key}.cdx.json").write_text(json.dumps(CYCLONEDX), encoding="utf-8")

    def _layered_scan(self, image_ids):
        for stale in self.layout.work.iterdir():
            stale.unlink()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            _findings, errors, runner = self._scan(
                _config(
                    targets=["container"], engines=["syft", "grype"], db_update=False
                ),
                {},
                image_ids={
                    **self._syft_image_ids(),
                    self.images["grype"]: _engine_layers("sha256:grype-1"),
                    **image_ids,
                },
            )
        return errors, runner, out.getvalue()

    def test_a_seeded_sbom_replaces_the_syft_run(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        errors, runner, out = self._layered_scan(
            {CENTOS_TARGET.ref: json.dumps(SEED_LAYERS)}
        )
        syft_json, cyclonedx = SCRIPT.sbom_paths(self._published(), CENTOS_TARGET)
        self.assertEqual(
            (
                self._calls(runner, f"docker:{CENTOS_TARGET.ref}"),
                errors,
                SCRIPT._read_json(syft_json)["artifacts"],
                SCRIPT._read_json(cyclonedx),
            ),
            ([], [], SYFT_PHP_IMAGE["artifacts"], CYCLONEDX),
        )
        self.assertIn("1 SBOM(s) taken from the SBOM seed", out)

    def test_a_seed_recorded_for_other_layers_is_not_used(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, ["sha256:other"])
        _errors, runner, _out = self._layered_scan(
            {CENTOS_TARGET.ref: json.dumps(SEED_LAYERS)}
        )
        self.assertEqual(len(self._calls(runner, f"docker:{CENTOS_TARGET.ref}")), 1)

    def test_an_image_whose_layers_cannot_be_read_runs_syft(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        _errors, runner, _out = self._layered_scan({})
        self.assertEqual(len(self._calls(runner, f"docker:{CENTOS_TARGET.ref}")), 1)

    def _seeded_engines_scan(self):
        for stale in self.layout.work.iterdir():
            stale.unlink()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            findings, errors, runner = self._scan(
                _config(
                    targets=["container"], engines=["syft", "osv"], db_update=False
                ),
                {},
                image_ids={
                    self.images["grype"]: _engine_layers("sha256:grype-1"),
                    self.images["osv"]: _engine_layers("sha256:osv-1"),
                    CENTOS_TARGET.ref: json.dumps(SEED_LAYERS),
                },
            )
        return findings, errors, runner, out.getvalue()

    def _seed_report(self, name, fingerprint, report):
        path = (
            self.layout.databases
            / SCRIPT.SBOM_SEED
            / f"{SCRIPT.layer_key(SEED_LAYERS)}.{name}.json"
        )
        path.write_text(
            json.dumps({"fingerprint": fingerprint, "report": report}),
            encoding="utf-8",
        )

    def _osv_fingerprint(self):
        return SCRIPT.sbom_report_fingerprint(
            self.layout,
            "osv",
            SCRIPT.layer_key(["sha256:osv-1"]),
            SCRIPT.osv_args(False, ""),
            SCRIPT.osv_identity(SCRIPT.osv_sbom(CYCLONEDX, SYFT_PHP_IMAGE)),
        )

    def test_a_seeded_osv_report_replaces_the_osv_run(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        self._seed_report("osv", self._osv_fingerprint(), OSV_HOST)
        findings, errors, runner, out = self._seeded_engines_scan()
        self.assertEqual(
            (
                len(self._calls(runner, "osv.cdx.json")),
                errors,
                SCRIPT.report_cache_path(self.layout, CENTOS_TARGET, "osv").is_file(),
            ),
            (0, [], True),
        )
        self.assertTrue(any(finding.engine == "osv" for finding in findings))
        self.assertIn("osv: 1 report(s) taken from the SBOM seed", out)

    def test_a_seeded_report_of_another_fingerprint_is_not_used(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        self._seed_report("osv", "another", OSV_HOST)
        _findings, errors, runner, _out = self._seeded_engines_scan()
        self.assertEqual((len(self._calls(runner, "osv.cdx.json")), errors), (1, []))

    def test_a_seeded_runtime_report_replaces_the_runtime_pass(self):
        self.targets = [CENTOS_TARGET]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        seeded = SCRIPT._read_json(
            self.layout.databases
            / SCRIPT.SBOM_SEED
            / f"{SCRIPT.layer_key(SEED_LAYERS)}.syft.json"
        )
        self._seed_report(
            "runtime.grype",
            SCRIPT.sbom_report_fingerprint(
                self.layout,
                SCRIPT.RUNTIME_ENGINE,
                SCRIPT.layer_key(["sha256:grype-1"]),
                SCRIPT.match_args(
                    SCRIPT.runtime_args(
                        SCRIPT.Target("other", "container", "sha256:other", "x", (), ())
                    )
                ),
                SCRIPT.syft_identity(SCRIPT.runtime_sbom(seeded)),
            ),
            {"matches": []},
        )
        _findings, errors, runner, _out = self._seeded_engines_scan()
        self.assertEqual(
            (len(self._calls(runner, "runtime.syft.json")), errors), (0, [])
        )

    def test_the_host_is_never_taken_from_the_seed(self):
        self.targets = [SCRIPT.host_target("node")]
        self._provide_sbom_databases()
        self._seed(SEED_LAYERS, SEED_LAYERS)
        _errors, runner, _out = self._layered_scan({})
        self.assertEqual(len(self._calls(runner, f"dir:{SCRIPT.HOST_ROOT}")), 1)

    def test_the_provided_trivy_database_is_read_from_memory_cache(self):
        step = SCRIPT.trivy_step(
            self.layout,
            "trivy:1",
            self.targets[0],
            _config(db_update=False, engines=["syft", "trivy"]),
            [],
        )
        self.assertIn("memory", step.argv)

    def test_a_centos_10_image_runs_trivy_on_its_library_packages_only(self):
        self.targets = [CENTOS_TARGET]
        for path, document in zip(
            SCRIPT.sbom_paths(self._published(), CENTOS_TARGET),
            (SYFT_PHP_IMAGE, CENTOS_10),
            strict=True,
        ):
            path.write_text(json.dumps(document), encoding="utf-8")
        unmatched = [
            {**entry, "until": dt.date.max.isoformat()} for entry in UNMATCHED_OS
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            _findings, errors, runner = self._scan(
                _config(targets=["container"], trivy_unmatched_os=unmatched),
                {},
                image_ids=self._syft_image_ids(),
            )
        (trivy,) = [call for call in runner.calls if "--image-src" in call]
        self.assertEqual(
            (errors, trivy[trivy.index("--pkg-types") + 1]), ([], "library")
        )

    def test_a_target_whose_sbom_failed_keeps_its_os_packages_in_trivy(self):
        self.targets = [CENTOS_TARGET]
        SCRIPT.sbom_paths(self.layout, CENTOS_TARGET)[1].write_text(
            '{"components": [', encoding="utf-8"
        )
        _findings, errors, runner = self._scan(
            _config(targets=["container"], trivy_unmatched_os=UNMATCHED_OS),
            {},
            fail=("docker:sha256:abc",),
        )
        (trivy,) = [call for call in runner.calls if "--image-src" in call]
        self.assertEqual(
            (errors, "--pkg-types" in trivy),
            (["syft container quay.io/centos/centos:stream10: exited 2: boom"], False),
        )

    def test_an_sbom_cut_off_mid_write_is_built_again(self):
        self.targets = [CENTOS_TARGET]
        syft, cyclonedx = SCRIPT.sbom_paths(self.layout, CENTOS_TARGET)
        syft.write_text("", encoding="utf-8")
        cyclonedx.write_text(json.dumps(CENTOS_10), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            _findings, errors, runner = self._scan(_config(targets=["container"]), {})
        self.assertEqual(errors, [])
        self.assertTrue(any("docker:sha256:abc" in call for call in runner.calls))

    def test_without_syft_an_unreadable_sbom_keeps_the_os_packages_in_trivy(self):
        self.targets = [CENTOS_TARGET]
        for name, content in (("empty", ""), ("too deep", "[" * 100_000)):
            with self.subTest(name):
                SCRIPT.sbom_paths(self.layout, CENTOS_TARGET)[1].write_text(
                    content, encoding="utf-8"
                )
                _findings, errors, runner = self._scan(
                    _config(
                        targets=["container"],
                        engines=["trivy", "grype"],
                        trivy_unmatched_os=UNMATCHED_OS,
                    ),
                    {},
                )
                (trivy,) = [call for call in runner.calls if "--image-src" in call]
                self.assertEqual((errors, "--pkg-types" in trivy), ([], False))

    def test_a_failed_sbom_skips_the_sbom_readers_of_that_target(self):
        _findings, errors, runner = self._scan(
            _config(targets=["host"], engines=["syft", "grype"]),
            {},
            fail=("dir:/host",),
        )
        self.assertTrue(errors[0].startswith("syft host node: exited 2"))
        self.assertFalse(
            any(arg.startswith("sbom:") for call in runner.calls for arg in call)
        )

    def _lane(self, steps, runner):
        return SCRIPT.run_lane(
            steps, runner, self.layout.work, threading.BoundedSemaphore(1)
        )

    def test_osv_names_a_missing_ecosystem_database(self):
        result = SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="could not load db for PyPI ecosystem: no offline",
        )
        errors = self._lane(
            [_step("osv sbom", accept=SCRIPT.OSV_ACCEPTED_EXIT_CODES)],
            lambda _argv: result,
        )
        self.assertEqual(errors, ["osv sbom: no OSV database for PyPI"])

    def test_osv_exit_code_one_means_findings(self):
        result = SimpleNamespace(returncode=1, stdout="", stderr="")
        errors = self._lane(
            [_step("osv sbom", accept=SCRIPT.OSV_ACCEPTED_EXIT_CODES)],
            lambda _argv: result,
        )
        self.assertEqual(errors, [])

    def test_a_timed_out_engine_is_an_error(self):
        def hung(_argv):
            raise subprocess.TimeoutExpired(cmd="trivy", timeout=5)

        errors = self._lane([_step("trivy host node")], hung)
        self.assertEqual(errors, ["trivy host node: no result within 5s"])


def _age(*paths):
    unused = Path(paths[0]).stat().st_mtime - SCRIPT.SBOM_RETENTION_SECONDS - 60
    for path in paths:
        os.utime(path, (unused, unused))


def _step(label, *, accept=SCRIPT.SUCCESS, scratch="tmp-x", reads_image=False):
    return SCRIPT.Step(label, ("x",), accept, scratch, reads_image)


def _host_path(layout, container_path):
    return layout.work / Path(container_path).relative_to(SCRIPT.WORK)


class ExportingEngines(FakeEngines):
    def __init__(self, layout, reports, *, fail=()):
        super().__init__(layout, reports, fail=fail)
        self.exporting = 0
        self.exports = 0
        self.on_disk_peak = 0
        self.overlap = threading.Condition()

    def _export(self, argv):
        if argv[1] == "save":
            return Path(argv[argv.index("--output") + 1]), True
        if not any(arg.startswith("docker:") or arg == "--image-src" for arg in argv):
            return None, False
        tmpdir = next(arg for arg in argv if arg.startswith("TMPDIR="))
        scratch = _host_path(self.layout, tmpdir.split("=", 1)[1])
        return scratch / f"export-{threading.get_ident()}.tar", False

    def __call__(self, argv):
        argv = list(argv)
        export, archive = self._export(argv)
        if export is None:
            return super().__call__(argv)
        export.write_bytes(b"layer")
        with self.overlap:
            self.exporting += 1
            self.exports += 1
            self.overlap.notify_all()
            self.overlap.wait_for(lambda: self.exporting >= 2, timeout=0.1)
            tars = self.layout.work.rglob("*.tar")  # nocheck: project-walk tempdir
            self.on_disk_peak = max(self.on_disk_peak, len(list(tars)))
        try:
            if archive:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            result = super().__call__(argv)
        finally:
            with self.overlap:
                self.exporting -= 1
        if result.returncode == 0:
            export.unlink()
        return result


class TestScratch(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for name in ("db", "sbom", "work"):
            (root / name).mkdir()
        self.layout = SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=root / "db",
            sbom=root / "sbom",
            work=root / "work",
            excludes=("/proc",),
            exclude_names=(),
            image_mount=True,
        )
        self.images = {engine: f"{engine}:1" for engine in SCRIPT.ENGINES}
        self.containers = SCRIPT.container_targets(
            [_container(name, image=f"sha256:{name}") for name in ("a", "b", "c")]
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _scan(self, config, targets, *, reports=None, fail=()):
        runner = ExportingEngines(self.layout, reports or {}, fail=fail)
        with mock.patch.object(SCRIPT, "pause"):
            _findings, errors = SCRIPT.scan(
                targets, config, SCRIPT.Engines(self.images, runner), self.layout, ""
            )
        return runner, errors

    def _left_on_disk(self):
        return sorted(
            path.relative_to(self.layout.work).as_posix()
            for path in self.layout.work.rglob("*")  # nocheck: project-walk tempdir
            if path.suffix == ".tar" or path.name.startswith("tmp-")
        )

    def test_one_image_export_is_on_disk_at_a_time(self):
        runner, errors = self._scan(
            _config(), [*self.containers, SCRIPT.host_target("node")]
        )
        self.assertEqual(errors, [])
        self.assertEqual(runner.exports, 3)
        self.assertEqual(runner.on_disk_peak, 1)
        self.assertEqual(self._left_on_disk(), [])

    def test_a_scan_without_trivy_exports_no_image(self):
        for engine in ("grype", "osv"):
            with self.subTest(engine=engine):
                for stale in (*self.layout.sbom.iterdir(), *self.layout.work.iterdir()):
                    stale.unlink()
                runner, errors = self._scan(
                    _config(engines=["syft", engine]),
                    [*self.containers, SCRIPT.host_target("node")],
                )
                self.assertEqual(errors, [])
                self.assertEqual(runner.exports, 0)
                self.assertTrue(
                    all(
                        (self.layout.work / f"{key}.cdx.json").is_file()
                        for key in ("a", "b", "c", "host")
                    )
                )
                self.assertEqual(self._left_on_disk(), [])

    def _check(self, engine, reason):
        runner = ExportingEngines(None, {})
        real_scan = SCRIPT.scan

        def scan(targets, config, engines, layout, verdict):
            engines.runner.layout = layout
            return real_scan(targets, config, engines, layout, verdict)

        cache = Path(tempfile.mkdtemp(dir=self.tmp.name))
        with (
            mock.patch.object(SCRIPT, "docker_root", return_value="/var/lib/docker"),
            mock.patch.object(SCRIPT, "docker_versions", return_value=(None, None)),
            mock.patch.object(SCRIPT, "image_export_reason", return_value=reason),
            mock.patch.object(SCRIPT, "scan", side_effect=scan),
            mock.patch.object(SCRIPT, "pause"),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            _targets, _judged, errors = SCRIPT.vulnerability_check(
                [_container(name, image=f"sha256:{name}") for name in ("a", "b", "c")],
                _config(engines=["syft", engine]),
                self.images,
                _suppressions(),
                cache,
                cache / "sbom",
                cache / "db",
                [],
                [],
                runner,
                SCRIPT.Run("id", dt.datetime.now(tz=dt.UTC), "node", "test"),
            )
        return runner, errors, out.getvalue()

    def test_negative_control_an_sbom_row_exports_only_behind_the_export_gate(self):
        for engine in ("grype", "osv"):
            with self.subTest(engine=engine):
                exported, export_errors, export_output = self._check(engine, "forced")
                mounted, mount_errors, mount_output = self._check(engine, None)
                self.assertEqual((export_errors, mount_errors), ([], []))
                self.assertEqual((exported.exports, exported.on_disk_peak), (3, 1))
                self.assertEqual(
                    export_output.count("syft exports container images"), 1
                )
                self.assertEqual(sum(map(_reads_image, mounted.calls)), 3)
                self.assertEqual(mounted.exports, 0)
                self.assertNotIn("syft exports container images", mount_output)

    def test_syft_reads_every_image_through_its_own_image_mount(self):
        runner, errors = self._scan(_config(targets=["container"]), self.containers)
        mounts = [
            call[call.index("--mount") + 1]
            for call in runner.calls
            if "--mount" in call
        ]
        self.assertEqual(errors, [])
        self.assertEqual(
            sorted(mounts),
            [
                f"type=image,source=sha256:{name},destination=/image,readonly"
                for name in ("a", "b", "c")
            ],
        )

    def test_engines_reading_the_image_without_syft_export_one_at_a_time(self):
        runner, errors = self._scan(
            _config(targets=["container"], engines=["trivy", "grype", "osv"]),
            self.containers,
            reports={"osv.json": {"results": []}},
        )
        self.assertEqual(errors, [])
        self.assertEqual(runner.exports, 9)
        self.assertEqual(runner.on_disk_peak, 1)
        self.assertEqual(self._left_on_disk(), [])

    def test_a_failing_engine_leaves_no_export_behind(self):
        runner, errors = self._scan(
            _config(targets=["container"]),
            self.containers,
            fail=("dir:/image",),
        )
        self.assertEqual(
            errors,
            [f"syft container {name}:1: exited 2: boom" for name in ("a", "b", "c")],
        )
        self.assertEqual(runner.on_disk_peak, 1)
        self.assertEqual(self._left_on_disk(), [])

    def test_a_failing_osv_scan_removes_its_archive(self):
        runner, errors = self._scan(
            _config(targets=["container"], engines=["grype", "osv"]),
            self.containers[:1],
            fail=("--archive",),
        )
        self.assertEqual(errors, ["osv container a:1: exited 2: boom"])
        self.assertEqual(runner.on_disk_peak, 1)
        self.assertEqual(self._left_on_disk(), [])

    def test_a_raising_runner_still_removes_the_scratch(self):
        def crash(argv):
            (_host_path(self.layout, "/work/tmp-x") / "partial.tar").write_bytes(b"")
            raise OSError("engine vanished")

        with self.assertRaises(OSError):
            SCRIPT.run_lane(
                [_step("trivy container a:1", reads_image=True)],
                crash,
                self.layout.work,
                threading.BoundedSemaphore(1),
            )
        self.assertEqual(self._left_on_disk(), [])

    def test_a_killed_run_is_swept_by_the_next(self):
        cache = Path(self.tmp.name) / "cache"
        stale = cache / "run-killed"
        stale.mkdir(parents=True)
        (stale / "image.tar").write_bytes(b"layer")
        keep = cache / "db" / "grype" / "6" / "vulnerability.db"
        keep.parent.mkdir(parents=True)
        keep.write_bytes(b"db")
        with (
            mock.patch.object(SCRIPT, "docker_root", return_value="/var/lib/docker"),
            mock.patch.object(SCRIPT, "scan", return_value=([], [])),
        ):
            SCRIPT.vulnerability_check(
                [],
                _config(targets=["container"]),
                self.images,
                _suppressions(),
                cache,
                cache / "sbom",
                cache / "db",
                [],
                [],
                None,
                SCRIPT.Run("id", dt.datetime.now(tz=dt.UTC), "node", "test"),
            )
        self.assertFalse(stale.exists())
        self.assertTrue(keep.is_file())


def _reads_image(argv):
    return any(arg.startswith("type=image,") for arg in argv)


OK = SimpleNamespace(returncode=0, stdout="", stderr="")


class TestImageReadsAcrossNodes(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.shared = self.root / "vulnerability-db"

    def tearDown(self):
        self.tmp.cleanup()

    def _layout(self, node, databases):
        for part in ("sbom", "work"):
            (self.root / node / part).mkdir(parents=True)
        return SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=databases,
            sbom=self.root / node / "sbom",
            work=self.root / node / "work",
            excludes=(),
            exclude_names=(),
            image_mount=True,
        )

    def _scan(self, node, databases, runner):
        _findings, errors = SCRIPT.scan(
            SCRIPT.container_targets([_container(node, image=f"sha256:{node}")]),
            _config(targets=["container"], engines=["syft", "grype"]),
            SCRIPT.Engines(
                {engine: f"{engine}:1" for engine in SCRIPT.ENGINES}, runner
            ),
            self._layout(node, databases),
            "",
        )
        return errors

    def _slot_taken(self):
        probe = os.open(self.shared, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        finally:
            os.close(probe)
        return False

    def test_another_scan_of_the_database_directory_waits_while_one_reads_an_image(
        self,
    ):
        taken = []

        def engines(argv):
            if _reads_image(argv):
                taken.append(self._slot_taken())
            return OK

        errors = self._scan("wrk-01", self.shared, engines)
        self.assertEqual((errors, taken, self._slot_taken()), ([], [True], False))

    def test_nodes_with_their_own_database_directory_read_images_side_by_side(self):
        both = threading.Barrier(2, timeout=60)
        errors = []

        def engines(argv):
            if _reads_image(argv):
                both.wait()
            return OK

        nodes = [
            threading.Thread(
                target=lambda node=node: errors.extend(
                    self._scan(node, self.root / node / "db", engines)
                )
            )
            for node in ("wrk-01", "wrk-02")
        ]
        for node in nodes:
            node.start()
        for node in nodes:
            node.join()
        self.assertEqual((errors, both.broken), ([], False))

    def _removals(self, failure):
        started, removals = [], []

        def engines(argv):
            if _reads_image(argv):
                started.append(argv[argv.index("--name") + 1])
                raise failure
            if argv[1] == "rm":
                removals.append((argv[-1], self._slot_taken()))
            return OK

        return started, removals, engines

    def test_a_timed_out_image_read_removes_its_container_before_the_slot_frees(self):
        started, removals, engines = self._removals(
            subprocess.TimeoutExpired(cmd="container", timeout=5)
        )
        errors = self._scan("wrk-01", self.shared, engines)
        self.assertEqual(errors, ["syft container wrk-01:1: no result within 5s"])
        self.assertEqual(removals, [(started[0], True)])

    def test_a_crashed_image_read_removes_its_container_before_the_slot_frees(self):
        started, removals, engines = self._removals(OSError("client vanished"))
        with self.assertRaises(OSError):
            self._scan("wrk-01", self.shared, engines)
        self.assertEqual(removals, [(started[0], True)])

    def test_consecutive_runs_never_reuse_a_container_name(self):
        layout = self._layout("wrk-01", self.shared)
        (target,) = SCRIPT.container_targets([_container("wrk-01", image="sha256:a")])
        first, second = (
            SCRIPT.sbom_step(layout, "syft:1", target).container for _run in range(2)
        )
        self.assertTrue(first.startswith("work-tmp-syft-a-"))
        self.assertNotEqual(first, second)

    def test_a_database_directory_that_cannot_be_locked_fails_only_its_lanes(self):
        self.shared.write_text("", encoding="utf-8")
        layout = self._layout("wrk-01", self.shared)
        (target,) = SCRIPT.container_targets([_container("wrk-01", image="sha256:a")])
        calls = []
        (errors,) = SCRIPT.run_lanes(
            [[SCRIPT.sbom_step(layout, "syft:1", target)]],
            lambda argv: calls.append(argv) or OK,
            1,
            layout,
        )
        self.assertEqual(calls, [])
        self.assertEqual(len(errors), 1)
        self.assertTrue(
            errors[0].startswith(
                f"syft container wrk-01:1: no image slot on {self.shared}: "
            )
        )


class SandboxNodeEngines(FakeEngines):
    SOCKET = f"{SCRIPT.DOCKER_SOCKET}:{SCRIPT.DOCKER_SOCKET}:ro"

    def __call__(self, argv):
        argv = list(argv)
        runtime = argv[argv.index("--runtime") + 1] if "--runtime" in argv else "runsc"
        if (
            argv[:2] == ["container", "run"]
            and (self.SOCKET in argv or _reads_image(argv))
            and runtime != "runc"
        ):
            with self.lock:
                self.calls.append(argv)
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return super().__call__(argv)


MOUNT_API = "1.52"
MOUNTING_DOCKER = ("29.1.4", MOUNT_API)
EXPORTING_DOCKER = ("29.1.3", MOUNT_API)


class TestSandboxNode(TestCase):
    def _check(self, containers, docker):
        runner = SandboxNodeEngines(None, {})
        real_scan = SCRIPT.scan

        def scan(targets, config, engines, layout, verdict):
            engines.runner.layout = layout
            return real_scan(targets, config, engines, layout, verdict)

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            with (
                mock.patch.object(
                    SCRIPT, "docker_root", return_value="/var/lib/docker"
                ),
                mock.patch.object(SCRIPT, "docker_versions", return_value=docker),
                mock.patch.object(SCRIPT, "scan", side_effect=scan),
                mock.patch.object(SCRIPT, "pause"),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                _targets, _judged, errors = SCRIPT.vulnerability_check(
                    containers,
                    _config(),
                    {engine: f"{engine}:1" for engine in SCRIPT.ENGINES},
                    _suppressions(),
                    cache,
                    cache / "sbom",
                    cache / "db",
                    [],
                    [],
                    runner,
                    SCRIPT.Run("id", dt.datetime.now(tz=dt.UTC), "node", "test"),
                )
        return runner, errors, out.getvalue()

    def test_container_scans_pass_where_the_daemon_defaults_to_the_sandbox(self):
        for docker in (MOUNTING_DOCKER, EXPORTING_DOCKER):
            with self.subTest(docker=docker):
                runner, errors, _output = self._check(
                    [_container("a", image="sha256:a")], docker
                )
                self.assertEqual(errors, [])
                self.assertTrue(
                    any(SandboxNodeEngines.SOCKET in call for call in runner.calls)
                )

    def test_a_daemon_without_image_mounts_gives_syft_the_socket_on_runc(self):
        runner, errors, output = self._check(
            [_container("a", image="sha256:a")], EXPORTING_DOCKER
        )
        (syft,) = [call for call in runner.calls if "docker:sha256:a" in call]
        self.assertEqual(errors, [])
        self.assertFalse(any(_reads_image(call) for call in runner.calls))
        self.assertIn(SandboxNodeEngines.SOCKET, syft)
        self.assertEqual(syft[syft.index("--runtime") + 1], "runc")
        self.assertEqual(
            "".join(
                line
                for line in output.splitlines(keepends=True)
                if not line.startswith("⏱️")
            ),
            "ℹ️ syft exports container images instead of mounting them: Docker "
            "29.1.3 names an image mount's layer beyond 255 characters, fixed in "
            "29.1.4\n",
        )

    def test_only_runs_that_read_a_container_image_or_the_host_root_leave_the_sandbox(
        self,
    ):
        for docker in (MOUNTING_DOCKER, EXPORTING_DOCKER):
            with self.subTest(docker=docker):
                runner, _errors, _output = self._check(
                    [_container("a", image="sha256:a")], docker
                )
                runs = [
                    call for call in runner.calls if call[:2] == ["container", "run"]
                ]
                socket = [call for call in runs if SandboxNodeEngines.SOCKET in call]
                mounted = [call for call in runs if _reads_image(call)]
                host = [call for call in runs if "/:/host:ro" in call]
                leaving = [*socket, *mounted, *host]
                others = [call for call in runs if call not in leaving]
                self.assertTrue(socket)
                self.assertEqual(bool(mounted), docker == MOUNTING_DOCKER)
                self.assertTrue(host)
                self.assertTrue(others)
                for call in leaving:
                    self.assertIn("--runtime", call)
                    self.assertEqual(call[call.index("--runtime") + 1], "runc")
                for call in others:
                    self.assertNotIn("--runtime", call)


class TestImageMountGate(TestCase):
    def test_a_daemon_before_28_exports(self):
        self.assertEqual(
            SCRIPT.image_export_reason("27.5.1", MOUNT_API),
            "Docker 27.5.1 predates image mounts, which need 28.0.0",
        )

    def test_a_28_daemon_mounts(self):
        for version in ("28.0.0", "28.5.2"):
            with self.subTest(version=version):
                self.assertIsNone(SCRIPT.image_export_reason(version, MOUNT_API))

    def test_29_0_0_to_29_1_3_export_on_every_image_store(self):
        for version in ("29.0.0", "29.1.0", "29.1.3"):
            with self.subTest(version=version):
                self.assertEqual(
                    SCRIPT.image_export_reason(version, MOUNT_API),
                    f"Docker {version} names an image mount's layer beyond 255 "
                    "characters, fixed in 29.1.4",
                )

    def test_29_1_4_and_later_mount(self):
        for version in ("29.1.4", "29.2.0", "29.10.1", "30.0.0"):
            with self.subTest(version=version):
                self.assertIsNone(SCRIPT.image_export_reason(version, MOUNT_API))

    def test_a_suffixed_release_is_judged_by_its_patch_level(self):
        self.assertIsNone(SCRIPT.image_export_reason("29.1.4-ce", MOUNT_API))
        self.assertEqual(
            SCRIPT.image_export_reason("29.1.3-rc.1", MOUNT_API),
            "Docker 29.1.3-rc.1 names an image mount's layer beyond 255 "
            "characters, fixed in 29.1.4",
        )

    def test_an_unreadable_version_exports(self):
        for version in (None, "", "dev", "v29.2.0", "29.2"):
            with self.subTest(version=version):
                self.assertEqual(
                    SCRIPT.image_export_reason(version, MOUNT_API),
                    f"Docker server version {version!r} is unreadable",
                )

    def test_a_cli_below_api_1_48_exports_from_a_mounting_daemon(self):
        for api in ("1.47", "1.41"):
            with self.subTest(api=api):
                self.assertEqual(
                    SCRIPT.image_export_reason("29.1.4", api),
                    f"the docker CLI talks API {api}, image mounts need 1.48",
                )

    def test_a_cli_from_api_1_48_mounts(self):
        for api in ("1.48", "1.52", "2.0"):
            with self.subTest(api=api):
                self.assertIsNone(SCRIPT.image_export_reason("29.1.4", api))

    def test_an_unreadable_api_exports(self):
        for api in (None, "", "1", "v1.52", "1.52.0"):
            with self.subTest(api=api):
                self.assertEqual(
                    SCRIPT.image_export_reason("29.1.4", api),
                    f"Docker API version {api!r} is unreadable",
                )


class TestDockerVersions(TestCase):
    def _version(self, run):
        with mock.patch.object(SCRIPT.subprocess, "run", **run) as called:
            return SCRIPT.docker_versions(), called

    def test_one_version_call_reads_the_server_and_the_negotiated_api(self):
        versions, called = self._version(
            {"return_value": SimpleNamespace(stdout="29.1.4 1.52\n")}
        )
        self.assertEqual(versions, ("29.1.4", "1.52"))
        self.assertEqual(called.call_count, 1)
        self.assertEqual(
            called.call_args.args[0],
            [
                "container",
                "version",
                "--format",
                "{{.Server.Version}} {{.Client.APIVersion}}",
            ],
        )

    def test_a_failing_or_empty_version_call_reads_nothing(self):
        cases = {
            "no cli": {"side_effect": FileNotFoundError("container")},
            "daemon down": {
                "side_effect": subprocess.CalledProcessError(1, "container")
            },
            "hung": {"side_effect": subprocess.TimeoutExpired("container", 60)},
            "empty": {"return_value": SimpleNamespace(stdout="\n")},
        }
        for name, run in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self._version(run)[0], (None, None))

    def test_a_server_without_an_api_reads_only_the_server(self):
        versions, _ = self._version(
            {"return_value": SimpleNamespace(stdout="29.1.4\n")}
        )
        self.assertEqual(versions, ("29.1.4", None))


class TestSyftImageMount(TestCase):
    CONTAINERS = SCRIPT.container_targets([_container("a", image="sha256:a")])

    def _mount(self, config, targets, docker):
        with (
            mock.patch.object(SCRIPT, "docker_versions", return_value=docker) as read,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            mount = SCRIPT.syft_image_mount(config, targets)
        return mount, read.call_count, out.getvalue()

    def test_a_daemon_that_mounts_images_is_read_once_and_mounts(self):
        self.assertEqual(
            self._mount(_config(), self.CONTAINERS, MOUNTING_DOCKER), (True, 1, "")
        )

    def test_a_daemon_that_cannot_mount_names_the_reason_in_one_line(self):
        self.assertEqual(
            self._mount(_config(), self.CONTAINERS, ("27.5.1", "1.47")),
            (
                False,
                1,
                (
                    "ℹ️ syft exports container images instead of mounting them: "
                    "Docker 27.5.1 predates image mounts, which need 28.0.0\n"
                ),
            ),
        )

    def test_an_unreadable_daemon_falls_back_to_the_export(self):
        self.assertEqual(
            self._mount(_config(), self.CONTAINERS, (None, None)),
            (
                False,
                1,
                (
                    "ℹ️ syft exports container images instead of mounting them: "
                    "Docker server version None is unreadable\n"
                ),
            ),
        )

    def test_the_daemon_is_not_read_when_syft_reads_no_container(self):
        cases = {
            "without syft": (_config(engines=["trivy", "grype"]), self.CONTAINERS),
            "host only": (_config(), [SCRIPT.host_target("node")]),
        }
        for name, (config, targets) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(
                    self._mount(config, targets, MOUNTING_DOCKER), (False, 0, "")
                )


class TestCommands(TestCase):
    def setUp(self):
        self.layout = SCRIPT.Layout(
            runtime=("container", "run"),
            cpus=2.0,
            mem_limit="4g",
            databases=Path("/var/cache/v/db"),
            sbom=Path("/var/cache/v/sbom"),
            work=Path("/var/cache/v/run"),
            excludes=("/proc", "/var/lib/docker"),
            exclude_names=(),
            image_mount=True,
        )
        self.host = SCRIPT.host_target("node")
        self.container = SCRIPT.Target(
            "abc",
            "container",
            "sha256:abc",
            "app:1",
            (("app", "app"),),
            ((("app", "app"), "1"),),
        )

    def test_the_host_is_mounted_read_only(self):
        step = SCRIPT.trivy_step(self.layout, "trivy:1", self.host, _config(), [])
        self.assertIn("/:/host:ro", step.argv)

    def test_every_engine_writes_its_temp_files_to_its_scratch_in_the_work_mount(self):
        for engine in ("trivy", "grype", "osv", "syft"):
            with self.subTest(engine=engine):
                argv = SCRIPT.run_argv(
                    self.layout,
                    engine,
                    f"{engine}:1",
                    [],
                    target=None,
                    extra_env={},
                    scratch="tmp-x",
                )
                self.assertIn("TMPDIR=/work/tmp-x", argv)
                self.assertIn("/var/cache/v/run:/work", argv)

    def _option(self, engine, option, available):
        with mock.patch.object(
            SCRIPT.os, "sched_getaffinity", return_value=set(range(available))
        ):
            argv = SCRIPT.run_argv(
                self.layout,
                engine,
                f"{engine}:1",
                [],
                target=self.host,
                extra_env={},
                scratch="tmp-x",
            )
        return argv[argv.index(option) + 1]

    def test_every_engine_container_runs_under_the_cpu_and_memory_caps(self):
        for engine in ("trivy", "grype", "osv", "syft"):
            with self.subTest(engine=engine):
                self.assertEqual(self._option(engine, "--cpus", 20), "2.0")
                self.assertEqual(self._option(engine, "--memory", 20), "4g")

    def test_every_engine_collects_its_garbage_below_the_memory_cap(self):
        for mem_limit, cap in (
            ("4g", 4 * 2**30),
            ("1.5G", 1.5 * 2**30),
            ("512m", 2**29),
        ):
            layout = dataclasses.replace(self.layout, mem_limit=mem_limit)
            for engine in ("trivy", "grype", "osv", "syft"):
                with self.subTest(engine=engine, mem_limit=mem_limit):
                    argv = SCRIPT.run_argv(
                        layout,
                        engine,
                        f"{engine}:1",
                        [],
                        target=self.host,
                        extra_env={},
                        scratch="tmp-x",
                    )
                    (soft,) = [
                        int(entry.removeprefix("GOMEMLIMIT="))
                        for entry in argv
                        if entry.startswith("GOMEMLIMIT=")
                    ]
                    self.assertLess(cap / 2, soft)
                    self.assertLess(soft, cap)

    def test_the_cpu_cap_never_exceeds_the_cpus_of_the_node(self):
        self.assertEqual(self._option("syft", "--cpus", 1), "1")

    def test_a_cap_of_none_adds_no_flag(self):
        for cpus, mem_limit, absent in (
            (None, None, {"--cpus", "--memory"}),
            (None, "4g", {"--cpus"}),
            (2.0, None, {"--memory"}),
        ):
            layout = dataclasses.replace(self.layout, cpus=cpus, mem_limit=mem_limit)
            for engine in ("trivy", "grype", "osv", "syft"):
                with self.subTest(engine=engine, cpus=cpus, mem_limit=mem_limit):
                    argv = SCRIPT.run_argv(
                        layout,
                        engine,
                        f"{engine}:1",
                        [],
                        target=self.host,
                        extra_env={},
                        scratch="tmp-x",
                    )
                    self.assertFalse(absent & set(argv))
                    self.assertLessEqual({"--cpus", "--memory"} - absent, set(argv))
                    self.assertEqual(
                        any(entry.startswith("GOMEMLIMIT=") for entry in argv),
                        mem_limit is not None,
                    )

    def test_the_grype_database_update_writes_its_listing_to_its_scratch(self):
        (step,) = SCRIPT.db_steps("grype", self.layout, "grype:1")
        self.assertIn(f"TMPDIR=/work/{step.scratch}", step.argv)

    def test_parallel_engine_runs_never_share_a_scratch(self):
        steps = [
            SCRIPT.sbom_step(self.layout, "syft:1", self.container),
            SCRIPT.trivy_step(self.layout, "trivy:1", self.container, _config(), []),
            SCRIPT.grype_step(self.layout, "grype:1", self.container, _config()),
            SCRIPT.runtime_step(self.layout, "grype:1", self.container),
            SCRIPT.osv_sbom_step(self.layout, "osv:1", [self.container], True),
            *SCRIPT.db_steps("grype", self.layout, "grype:1"),
        ]
        scratches = [step.scratch for step in steps]
        self.assertEqual(len(set(scratches)), len(scratches))

    def test_only_runs_that_read_a_local_image_take_the_image_slot(self):
        without_syft = _config(engines=["grype", "osv"], targets=["container"])
        cases = {
            "syft container": SCRIPT.sbom_step(self.layout, "syft:1", self.container),
            "syft host": SCRIPT.sbom_step(self.layout, "syft:1", self.host),
            "trivy container": SCRIPT.trivy_step(
                self.layout, "trivy:1", self.container, _config(), []
            ),
            "trivy host": SCRIPT.trivy_step(
                self.layout, "trivy:1", self.host, _config(), []
            ),
            "grype sbom": SCRIPT.grype_step(
                self.layout, "grype:1", self.container, _config()
            ),
            "grype image": SCRIPT.grype_step(
                self.layout, "grype:1", self.container, without_syft
            ),
            "osv export": SCRIPT.osv_image_steps(
                self.layout, "osv:1", self.container, True
            )[0],
            "osv archive": SCRIPT.osv_image_steps(
                self.layout, "osv:1", self.container, True
            )[1],
        }
        self.assertEqual(
            {name for name, step in cases.items() if step.reads_image},
            {"syft container", "trivy container", "grype image", "osv export"},
        )

    def test_the_osv_sbom_run_takes_turns_behind_the_shared_slot(self):
        step = SCRIPT.osv_sbom_step(self.layout, "osv:1", [self.container], True)
        self.assertTrue(step.reads_image)
        self.assertNotIn("--runtime", step.argv)

    def test_syft_reads_a_container_image_through_a_read_only_image_mount(self):
        step = SCRIPT.sbom_step(self.layout, "syft:1", self.container)
        self.assertEqual(
            step.argv[step.argv.index("--mount") + 1],
            "type=image,source=sha256:abc,destination=/image,readonly",
        )
        self.assertNotIn("/var/run/docker.sock:/var/run/docker.sock:ro", step.argv)
        self.assertFalse(any(arg.startswith("docker:") for arg in step.argv))
        self.assertEqual(step.argv[step.argv.index("--runtime") + 1], "runc")

    def test_syft_catalogs_the_mounted_image_like_an_image_source(self):
        step = SCRIPT.sbom_step(self.layout, "syft:1", self.container)
        start = step.argv.index("scan") + 1
        self.assertEqual(
            list(step.argv[start : start + 5]),
            [
                "dir:/image",
                "--base-path",
                "/image",
                "--override-default-catalogers",
                "image,file",
            ],
        )

    def test_without_an_image_mount_syft_exports_the_image_through_the_socket(self):
        layout = dataclasses.replace(self.layout, image_mount=False)
        step = SCRIPT.sbom_step(layout, "syft:1", self.container)
        start = step.argv.index("scan") + 1
        self.assertEqual(step.argv[start], "docker:sha256:abc")
        self.assertIn("/var/run/docker.sock:/var/run/docker.sock:ro", step.argv)
        self.assertNotIn("--mount", step.argv)
        self.assertEqual(step.argv[step.argv.index("--runtime") + 1], "runc")
        self.assertTrue(step.reads_image)

    def test_osv_exports_into_the_scratch_its_scan_reads(self):
        export, scan = SCRIPT.osv_image_steps(
            self.layout, "osv:1", self.container, True
        )
        self.assertEqual(export.scratch, scan.scratch)
        self.assertIn(str(self.layout.work / export.scratch / "image.tar"), export.argv)
        self.assertIn(f"/work/{scan.scratch}/image.tar", scan.argv)

    def test_a_container_scan_reads_the_docker_socket_read_only(self):
        step = SCRIPT.trivy_step(self.layout, "trivy:1", self.container, _config(), [])
        self.assertIn("/var/run/docker.sock:/var/run/docker.sock:ro", step.argv)

    def test_every_trivy_run_ends_only_at_the_job_bound(self):
        steps = [
            SCRIPT.trivy_step(self.layout, "trivy:1", self.container, _config(), []),
            SCRIPT.trivy_step(self.layout, "trivy:1", self.host, _config(), []),
            *SCRIPT.db_steps("trivy", self.layout, "trivy:1"),
        ]
        for step in steps:
            with self.subTest(step=step.label):
                self.assertIn("--timeout", step.argv)
                self.assertEqual(
                    step.argv[step.argv.index("--timeout") + 1],
                    f"{SCRIPT.JOB_TIMEOUT_SECONDS}s",
                )

    def test_the_host_scan_skips_the_excluded_paths(self):
        step = SCRIPT.trivy_step(self.layout, "trivy:1", self.host, _config(), [])
        self.assertEqual(
            [
                step.argv[i + 1]
                for i, arg in enumerate(step.argv)
                if arg == "--skip-dirs"
            ],
            ['"/host/proc"', '"/host/var/lib/docker"'],
        )

    def test_syft_scans_the_host_with_the_image_catalogers(self):
        step = SCRIPT.sbom_step(self.layout, "syft:1", self.host)
        self.assertIn("--override-default-catalogers", step.argv)
        self.assertIn("./var/lib/docker", step.argv)

    def test_the_host_walk_runs_on_runc(self):
        steps = [
            SCRIPT.sbom_step(self.layout, "syft:1", self.host),
            SCRIPT.trivy_step(self.layout, "trivy:1", self.host, _config(), []),
        ]
        for step in steps:
            with self.subTest(step=step.label):
                self.assertIn("/:/host:ro", step.argv)
                self.assertEqual(step.argv[step.argv.index("--runtime") + 1], "runc")
                self.assertFalse(step.reads_image)

    def _host_skips(self, exclude_names):
        layout = dataclasses.replace(self.layout, exclude_names=exclude_names)
        steps = {
            "trivy": SCRIPT.trivy_step(layout, "trivy:1", self.host, _config(), []),
            "syft": SCRIPT.sbom_step(layout, "syft:1", self.host),
            "grype": SCRIPT.grype_step(
                layout, "grype:1", self.host, _config(engines=["grype"])
            ),
        }
        flags = {"trivy": "--skip-dirs", "syft": "--exclude", "grype": "--exclude"}
        return {
            engine: [
                step.argv[i + 1]
                for i, arg in enumerate(step.argv)
                if arg == flags[engine]
            ]
            for engine, step in steps.items()
        }

    def test_every_host_engine_skips_the_named_directories_at_any_depth(self):
        skips = self._host_skips(("node_modules", ".git", ".cache"))
        expected = {
            "trivy": [
                '"/host/proc"',
                '"/host/var/lib/docker"',
                '"/host/**/node_modules"',
                '"/host/**/.git"',
                '"/host/**/.cache"',
            ],
            "syft": [
                "./proc",
                "./var/lib/docker",
                "./**/node_modules",
                "./**/.git",
                "./**/.cache",
            ],
        }
        expected["grype"] = expected["syft"]
        self.assertEqual(skips, expected)

    def test_a_named_directory_with_glob_characters_matches_only_that_name(self):
        skips = self._host_skips(("a[b]*",))
        self.assertIn('"/host/**/a\\[b\\]\\*"', skips["trivy"])
        self.assertIn("./**/a\\[b\\]\\*", skips["syft"])
        self.assertIn("./**/a\\[b\\]\\*", skips["grype"])

    def test_container_scans_ignore_the_named_directories(self):
        layout = dataclasses.replace(self.layout, exclude_names=("node_modules",))
        steps = [
            SCRIPT.trivy_step(layout, "trivy:1", self.container, _config(), []),
            SCRIPT.sbom_step(layout, "syft:1", self.container),
        ]
        for step in steps:
            with self.subTest(step=step.label):
                self.assertNotIn("--skip-dirs", step.argv)
                self.assertNotIn("--exclude", step.argv)

    def test_grype_reads_the_sbom_when_syft_runs(self):
        step = SCRIPT.grype_step(self.layout, "grype:1", self.container, _config())
        self.assertIn("sbom:/sbom/abc.syft.json", step.argv)

    def test_grype_reading_the_sbom_gets_neither_the_socket_nor_the_host(self):
        for target in (self.container, self.host):
            with self.subTest(kind=target.kind):
                step = SCRIPT.grype_step(self.layout, "grype:1", target, _config())
                self.assertNotIn(
                    "/var/run/docker.sock:/var/run/docker.sock:ro", step.argv
                )
                self.assertNotIn("/:/host:ro", step.argv)
                self.assertNotIn("--runtime", step.argv)

    def test_grype_reads_the_image_without_syft(self):
        step = SCRIPT.grype_step(
            self.layout,
            "grype:1",
            self.container,
            _config(engines=["grype"], targets=["container"]),
        )
        self.assertIn("docker:sha256:abc", step.argv)

    def test_osv_without_syft_exports_the_image(self):
        steps = SCRIPT.osv_image_steps(self.layout, "osv:1", self.container, False)
        self.assertEqual(steps[0].argv[:2], ("container", "save"))

    def _osv_downloads(self, config, age_hours):
        with tempfile.TemporaryDirectory() as tmp:
            databases = Path(tmp)
            if age_hours is not None:
                path = databases / "osv" / SCRIPT.OSV_DB_LAYOUT / "npm.zip"
                path.parent.mkdir(parents=True)
                path.write_text("db", encoding="utf-8")
                stamp = time.time() - age_hours * 3600
                os.utime(path, (stamp, stamp))
            return SCRIPT.OSV_DOWNLOAD in SCRIPT.osv_args(
                SCRIPT.osv_downloads(databases, config), "/work/osv.json"
            )

    def test_osv_downloads_a_missing_or_stale_database_when_asked(self):
        for age_hours in (None, 7):
            with self.subTest(age_hours=age_hours):
                self.assertTrue(self._osv_downloads(_config(), age_hours))

    def test_osv_keeps_a_database_younger_than_its_max_age(self):
        self.assertFalse(self._osv_downloads(_config(), 1))

    def test_osv_never_downloads_without_db_update(self):
        config = _config(db_update=False, engines=["syft", "osv"])
        for age_hours in (None, 1, 7):
            with self.subTest(age_hours=age_hours):
                self.assertFalse(self._osv_downloads(config, age_hours))


class TestParseProbe(TestCase):
    def test_startup_warnings_before_the_probe_line_are_skipped(self):
        stdout = f"PHP Warning:  Module 'redis' already loaded\n{MARKER}||0\n"
        self.assertEqual(
            SCRIPT.parse_probe(stdout).settings,
            {"expose_php": False, "session.upload_progress.enabled": False},
        )

    def test_enabled_settings_are_reported_on(self):
        self.assertEqual(
            SCRIPT.parse_probe(f"\n{MARKER}|1|1\n").settings,
            {"expose_php": True, "session.upload_progress.enabled": True},
        )

    def test_output_without_the_probe_line_raises(self):
        with self.assertRaises(SCRIPT.ProbeError):
            SCRIPT.parse_probe("Segmentation fault\n")

    def test_a_probe_line_with_missing_fields_raises(self):
        with self.assertRaises(SCRIPT.ProbeError):
            SCRIPT.parse_probe(f"{MARKER}|1\n")


class TestIdentity(TestCase):
    def test_compose_labels_give_project_and_service(self):
        labels = {
            "com.docker.compose.project": "nextcloud",
            "com.docker.compose.service": "cron",
        }
        self.assertEqual(SCRIPT.identity(labels), ("nextcloud", "cron"))

    def test_swarm_labels_strip_the_stack_prefix(self):
        labels = {
            "com.docker.stack.namespace": "nextcloud",
            "com.docker.swarm.service.name": "nextcloud_nextcloud",
        }
        self.assertEqual(SCRIPT.identity(labels), ("nextcloud", "nextcloud"))

    def test_a_container_without_labels_has_no_identity(self):
        self.assertEqual(SCRIPT.identity(None), (None, None))


def _probe(expose_php=False, upload_progress=False):
    return SCRIPT.PhpProbe(
        settings={
            "expose_php": expose_php,
            "session.upload_progress.enabled": upload_progress,
        }
    )


def _check(containers, probes, hardened):
    return SCRIPT.check(
        containers,
        hardened,
        lambda container_id: probes[container_id],
        lambda _container_id: True,
    )


class TestCheck(TestCase):
    def test_a_hardened_service_with_expose_php_on_fails(self):
        failures, _infos = _check(
            [_container("wp", "wordpress", "wordpress")],
            {"id-wp": _probe(expose_php=True)},
            {"wordpress": ["wordpress"]},
        )
        self.assertEqual(
            failures, ["wp: expose_php on, the php_hardening ini is not in effect"]
        )

    def test_a_hardened_service_with_both_settings_off_passes(self):
        self.assertEqual(
            _check(
                [_container("wp", "wordpress", "wordpress")],
                {"id-wp": _probe()},
                {"wordpress": ["wordpress"]},
            ),
            ([], []),
        )

    def test_a_sidecar_of_a_hardened_stack_is_info_only(self):
        failures, infos = _check(
            [_container("nc-cron", "nextcloud", "cron")],
            {"id-nc-cron": _probe(upload_progress=True)},
            {"nextcloud": ["nextcloud"]},
        )
        self.assertEqual(failures, [])
        self.assertEqual(
            infos,
            [
                "nc-cron: session.upload_progress.enabled on (sidecar without php_hardening)"
            ],
        )

    def test_a_container_outside_hardened_stacks_is_not_probed(self):
        self.assertEqual(
            _check(
                [_container("app", "other", "app")], {}, {"wordpress": ["wordpress"]}
            ),
            ([], []),
        )

    def test_a_hardened_service_without_php_fails(self):
        failures, _infos = _check(
            [_container("wp", "wordpress", "wordpress")],
            {"id-wp": None},
            {"wordpress": ["wordpress"]},
        )
        self.assertEqual(
            failures, ["wp: declares php_hardening but has no php to verify it"]
        )

    def test_a_probe_error_in_a_running_container_is_a_failure(self):
        def broken(_container_id):
            raise SCRIPT.ProbeError("php exited 255: boom")

        failures, _infos = SCRIPT.check(
            [_container("wp", "wordpress", "wordpress")],
            {"wordpress": ["wordpress"]},
            broken,
            lambda _container_id: True,
        )
        self.assertEqual(failures, ["wp: php exited 255: boom"])

    def _check_with_answers(self, answers, running_states):
        calls = []

        def probe(_container_id):
            calls.append(_container_id)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        with mock.patch.object(SCRIPT.time, "sleep") as sleep:
            outcome = SCRIPT.check(
                [_container("worker", "shopware", "worker")],
                {"shopware": ["worker"]},
                probe,
                lambda _container_id: running_states.pop(0),
            )
        return outcome, len(calls), sleep

    def test_a_container_recycled_in_place_during_its_probe_passes(self):
        outcome, probes, sleep = self._check_with_answers(
            [SCRIPT.ProbeKilledError("php exited 137: "), _probe()], [True]
        )
        self.assertEqual(outcome, ([], []))
        self.assertEqual(probes, 2)
        sleep.assert_called_once_with(SCRIPT.RECYCLE_SETTLE_SECONDS)

    def test_a_probe_killed_twice_in_a_running_container_is_a_failure(self):
        outcome, probes, _sleep = self._check_with_answers(
            [
                SCRIPT.ProbeKilledError("php exited 137: "),
                SCRIPT.ProbeKilledError("php exited 137: "),
            ],
            [True, True],
        )
        self.assertEqual(outcome, (["worker: php exited 137: "], []))
        self.assertEqual(probes, 2)

    def test_a_container_stopped_after_its_killed_probe_is_info_only(self):
        outcome, probes, _sleep = self._check_with_answers(
            [
                SCRIPT.ProbeKilledError("php exited 137: "),
                SCRIPT.ProbeError("php exited 1: container is not running"),
            ],
            [True, False],
        )
        self.assertEqual(
            outcome,
            (
                [],
                ["worker: not running when inspected after its probe error, skipped"],
            ),
        )
        self.assertEqual(probes, 2)

    def test_a_probe_error_other_than_a_kill_is_not_retried(self):
        outcome, probes, sleep = self._check_with_answers(
            [SCRIPT.ProbeError("php did not answer within 60s")], [True]
        )
        self.assertEqual(outcome, (["worker: php did not answer within 60s"], []))
        self.assertEqual(probes, 1)
        sleep.assert_not_called()

    def test_a_container_that_stopped_before_its_probe_is_info_only(self):
        def gone(_container_id):
            raise SCRIPT.ProbeError(
                "php exited 1: Error response from daemon: container x is not running"
            )

        failures, infos = SCRIPT.check(
            [_container("worker", "shopware", "worker")],
            {"shopware": ["worker"]},
            gone,
            lambda _container_id: False,
        )
        self.assertEqual(failures, [])
        self.assertEqual(
            infos, ["worker: not running when inspected after its probe error, skipped"]
        )


class TestContainerRunning(TestCase):
    def _running(self, returncode, stdout, stderr):
        completed = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        with mock.patch.object(SCRIPT.subprocess, "run", return_value=completed):
            return SCRIPT.container_running("abc")

    def test_a_running_container_runs(self):
        self.assertTrue(self._running(0, "true\n", ""))

    def test_a_stopped_container_does_not_run(self):
        self.assertFalse(self._running(0, "false\n", ""))

    def test_a_removed_container_does_not_run(self):
        self.assertFalse(self._running(1, "", "Error: No such container: abc"))

    def test_a_removed_podman_container_does_not_run(self):
        self.assertFalse(self._running(125, "", 'Error: no such container "abc"'))

    def test_a_failed_inspection_keeps_the_probe_error(self):
        self.assertTrue(
            self._running(
                1,
                "",
                "Cannot connect to the Docker daemon. Is the docker daemon running?",
            )
        )

    def test_a_failed_inspection_does_not_hide_a_probe_failure(self):
        def broken(_container_id):
            raise SCRIPT.ProbeError("php exited 255: boom")

        completed = SimpleNamespace(
            returncode=1, stdout="", stderr="permission denied while trying to connect"
        )
        with mock.patch.object(SCRIPT.subprocess, "run", return_value=completed):
            failures, infos = SCRIPT.check(
                [_container("wp", "wordpress", "wordpress")],
                {"wordpress": ["wordpress"]},
                broken,
                SCRIPT.container_running,
            )
        self.assertEqual(failures, ["wp: php exited 255: boom"])
        self.assertEqual(infos, [])

    def test_an_engine_that_does_not_answer_counts_as_running(self):
        timeout = SCRIPT.subprocess.TimeoutExpired(cmd="container", timeout=1)
        with mock.patch.object(SCRIPT.subprocess, "run", side_effect=timeout):
            self.assertTrue(SCRIPT.container_running("abc"))


class TestProbePhp(TestCase):
    def _run(self, returncode, stdout="", stderr=""):
        completed = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        with mock.patch.object(SCRIPT.subprocess, "run", return_value=completed):
            return SCRIPT.probe_php("abc")

    def test_exit_127_means_no_php(self):
        self.assertIsNone(self._run(127, stderr="executable file not found"))

    def test_another_non_zero_exit_raises(self):
        with self.assertRaises(SCRIPT.ProbeError):
            self._run(255, stderr="PHP Fatal error")

    def test_a_timeout_raises(self):
        with (
            mock.patch.object(
                SCRIPT.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(cmd="php", timeout=60),
            ),
            self.assertRaises(SCRIPT.ProbeError),
        ):
            SCRIPT.probe_php("abc")


class TestRunningContainers(TestCase):
    def test_the_image_of_every_container_is_read(self):
        def fake_run(args, **_kwargs):
            if args[:2] == ["container", "ps"]:
                return SimpleNamespace(returncode=0, stdout="id-app\n", stderr="")
            inspected = [
                {
                    "Id": "id-app",
                    "Name": "/app",
                    "Image": "sha256:abc",
                    "Config": {"Labels": None, "Image": "app:1"},
                }
            ]
            return SimpleNamespace(
                returncode=0, stdout=json.dumps(inspected), stderr=""
            )

        with mock.patch.object(SCRIPT.subprocess, "run", side_effect=fake_run):
            container = SCRIPT.running_containers()[0]
        self.assertEqual(
            (container.image, container.image_name), ("sha256:abc", "app:1")
        )


RUN = SCRIPT.Run(
    id="run-1",
    started=dt.datetime(2026, 10, 31, 0, 0, 5, tzinfo=dt.UTC),
    host="node",
    environment="production",
)
NEXTCLOUD = SCRIPT.Target(
    "abc",
    "container",
    "sha256:abc",
    "nextcloud:31",
    (("nextcloud", "nextcloud"), ("nextcloud", "cron")),
    ((("nextcloud", "nextcloud"), "31"), (("nextcloud", "cron"), "31")),
)


def _verdict(target, owner, *, action, rule=None, **fields):
    return SCRIPT.Verdict(
        _finding(target=target.key, **fields),
        target,
        owner,
        rule,
        rule is not None,
        action,
    )


def _outcome(verdicts, *, errors=(), failed=False, targets=()):
    return SCRIPT.Outcome(
        run=RUN,
        targets=tuple(targets),
        records=tuple(SCRIPT.record(verdict, RUN) for verdict in verdicts),
        errors=tuple(errors),
        engines=("grype", "syft"),
        failed=failed,
        finished=1793404805.5,
    )


class TestRecord(TestCase):
    def test_a_container_record_names_owner_image_and_suppression(self):
        verdict = _verdict(
            NEXTCLOUD,
            ("nextcloud", "nextcloud"),
            action="warn",
            rule=_rule(until=dt.date(2026, 12, 31)),
            engine="osv",
        )
        self.assertEqual(
            SCRIPT.record(verdict, RUN),
            {
                "run_id": "run-1",
                "timestamp": "2026-10-31T00:00:05Z",
                "host": "node",
                "environment": "production",
                "target": "nextcloud/nextcloud",
                "kind": "container",
                "image": "nextcloud:31@sha256:abc",
                "scanner": "osv",
                "id": "CVE-2026-0001",
                "severity": "HIGH",
                "package": "openssl",
                "installed_version": "1.0",
                "fixed_version": "1.1",
                "suppressed": True,
                "suppressed_until": "2026-12-31",
                "verdict": "suppressed",
            },
        )

    def test_a_host_record_names_the_host_as_target_and_image(self):
        record = SCRIPT.record(
            _verdict(SCRIPT.host_target("node"), (None, None), action="fail"), RUN
        )
        self.assertEqual(
            (record["target"], record["image"], record["kind"]),
            ("node", "node", "host"),
        )

    def test_an_unsuppressed_record_carries_its_action_and_no_until(self):
        record = SCRIPT.record(
            _verdict(SCRIPT.host_target("node"), (None, None), action="fail"), RUN
        )
        self.assertEqual(
            (record["verdict"], record["suppressed"], record["suppressed_until"]),
            ("fail", False, None),
        )

    def test_a_finding_without_a_fix_has_no_fixed_version(self):
        record = SCRIPT.record(
            _verdict(SCRIPT.host_target("node"), (None, None), action="fail", fixed=""),
            RUN,
        )
        self.assertIsNone(record["fixed_version"])


class TestJournalEvents(TestCase):
    def test_each_owner_of_a_shared_image_gets_its_own_line(self):
        outcome = _outcome(
            [_verdict(NEXTCLOUD, ("nextcloud", "nextcloud"), action="fail")],
            targets=[NEXTCLOUD],
        )
        self.assertEqual(
            [
                (event["target"], event["counts"], event["verdict"])
                for event in outcome.target_events()
            ],
            [
                ("nextcloud/cron", {"fail": 0, "warn": 0, "suppressed": 0}, "ok"),
                (
                    "nextcloud/nextcloud",
                    {"fail": 1, "warn": 0, "suppressed": 0},
                    "fail",
                ),
            ],
        )

    def test_a_target_with_warnings_only_is_warn(self):
        host = SCRIPT.host_target("node")
        outcome = _outcome(
            [
                _verdict(host, (None, None), action="warn"),
                _verdict(host, (None, None), action="fail", rule=_rule()),
            ],
            targets=[host],
        )
        self.assertEqual(
            outcome.target_events()[0]["counts"],
            {"fail": 0, "warn": 1, "suppressed": 1},
        )
        self.assertEqual(outcome.target_events()[0]["verdict"], "warn")

    def test_an_engine_error_fails_the_summary_without_findings(self):
        summary = _outcome(
            [], errors=["grype database: exited 1"], failed=True
        ).summary_event()
        self.assertEqual(
            summary,
            {
                "event": "hlth_runtime.summary",
                "run_id": "run-1",
                "counts": {"fail": 0, "warn": 0, "suppressed": 0},
                "errors": 1,
                "verdict": "fail",
            },
        )


class TestMetrics(TestCase):
    def _lines(self, outcome):
        return outcome.metrics().splitlines()

    def test_one_series_counts_the_findings_of_one_label_set(self):
        host = SCRIPT.host_target("node")
        lines = self._lines(
            _outcome(
                [
                    _verdict(host, (None, None), action="fail", severity="CRITICAL"),
                    _verdict(
                        host,
                        (None, None),
                        action="fail",
                        severity="CRITICAL",
                        ids=("CVE-2026-0002",),
                    ),
                ]
            )
        )
        self.assertIn(
            'infinito_hlth_runtime_findings{host="node",target="node",kind="host",'
            'image="node",severity="CRITICAL",scanner="trivy",verdict="fail"} 2',
            lines,
        )

    def test_every_series_names_the_host_that_ran(self):
        lines = self._lines(
            _outcome(
                [_verdict(NEXTCLOUD, ("nextcloud", "nextcloud"), action="warn")],
                errors=["grype database: exited 1"],
            )
        )
        series = [line for line in lines if not line.startswith("#")]
        self.assertEqual(
            (len(series), [line for line in series if 'host="node"' not in line]),
            (5, []),
        )

    def test_no_series_names_the_vulnerability(self):
        text = _outcome(
            [_verdict(NEXTCLOUD, ("nextcloud", "nextcloud"), action="warn")]
        ).metrics()
        labels = re.findall(r"(\w+)=\"", text.split("_findings{", 1)[1].split("}")[0])
        self.assertEqual((tuple(labels), "CVE-" in text), (SCRIPT.METRIC_LABELS, False))

    def test_every_metric_declares_help_and_gauge_type(self):
        lines = self._lines(_outcome([]))
        for name in (
            "findings",
            "last_run_timestamp_seconds",
            "last_run_success",
            "scanner_errors",
        ):
            with self.subTest(metric=name):
                metric = f"infinito_hlth_runtime_{name}"
                self.assertTrue(
                    any(line.startswith(f"# HELP {metric} ") for line in lines)
                )
                self.assertIn(f"# TYPE {metric} gauge", lines)

    def test_the_last_run_carries_its_time_and_success(self):
        lines = self._lines(_outcome([], failed=True))
        self.assertIn(
            'infinito_hlth_runtime_last_run_timestamp_seconds{host="node"} 1793404805',
            lines,
        )
        self.assertIn('infinito_hlth_runtime_last_run_success{host="node"} 0', lines)

    def test_scanner_errors_are_counted_per_engine_with_clean_engines_at_zero(self):
        lines = self._lines(
            _outcome(
                [],
                errors=[
                    "grype database: exited 1",
                    "grype: provided database /db/grype/6/vulnerability.db is missing",
                    "osv export app:1: exited 1",
                ],
            )
        )
        self.assertEqual(
            [
                line
                for line in lines
                if line.startswith("infinito_hlth_runtime_scanner")
            ],
            [
                'infinito_hlth_runtime_scanner_errors{host="node",scanner="grype"} 2',
                'infinito_hlth_runtime_scanner_errors{host="node",scanner="osv"} 1',
                'infinito_hlth_runtime_scanner_errors{host="node",scanner="syft"} 0',
            ],
        )

    def test_label_values_are_escaped(self):
        target = SCRIPT.Target(
            "abc",
            "container",
            "sha256:abc",
            'odd"\\name\n',
            ((None, None),),
            (((None, None), "latest"),),
        )
        text = _outcome([_verdict(target, (None, None), action="warn")]).metrics()
        self.assertIn('image="odd\\"\\\\name\\n@sha256:abc"', text)


class TestWriteAtomic(TestCase):
    def test_the_file_is_replaced_without_a_leftover_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "infinito_hlth_runtime.prom"
            SCRIPT.write_atomic(path, "old\n")
            SCRIPT.write_atomic(path, "new\n")
            text = path.read_text()  # nocheck: cache-read tempdir file rewritten
            self.assertEqual(
                ([p.name for p in Path(tmp).iterdir()], text),
                (["infinito_hlth_runtime.prom"], "new\n"),
            )

    def test_two_nodes_of_one_pid_replace_one_shared_report(self):
        real_replace = Path.replace
        both_staged = threading.Barrier(2, timeout=10)
        errors: list[Exception] = []

        def replace_once_both_staged(staged, target):
            both_staged.wait()
            return real_replace(staged, target)

        def node(path, text):
            try:
                SCRIPT.write_atomic(path, text)
            except Exception as exc:
                errors.append(exc)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            with mock.patch.object(Path, "replace", replace_once_both_staged):
                nodes = [
                    threading.Thread(target=node, args=(path, text))
                    for text in ("wrk-01\n", "wrk-02\n")
                ]
                for thread in nodes:
                    thread.start()
                for thread in nodes:
                    thread.join()
            text = path.read_text()  # nocheck: cache-read tempdir file rewritten
            self.assertEqual(
                (
                    errors,
                    [p.name for p in Path(tmp).iterdir()],
                    text in {"wrk-01\n", "wrk-02\n"},
                ),
                ([], ["report.json"], True),
            )

    def test_the_replaced_file_keeps_the_mode_of_a_plain_new_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "plain"
            plain.write_text("")
            path = Path(tmp) / "infinito_hlth_runtime.prom"
            SCRIPT.write_atomic(path, "new\n")
            self.assertEqual(path.stat().st_mode, plain.stat().st_mode)


NO_SUPPRESSIONS = {"containers": {}, "host": {}}
MAIN_SCAN = {
    "targets": ["host"],
    "engines": ["grype"],
    "severity": SEVERITY,
    "fixed_only": True,
    "workers": 1,
    "cpus": 1.0,
    "mem_limit": "1g",
    "db_update": True,
    "trivy_unmatched_os": [],
    "osv_db_max_age_hours": 6,
}
SHIPPED_SCAN = {
    **MAIN_SCAN,
    "severity": role_services()["runtime"]["severity"],
}
DEVELOPMENT_SCAN = {
    **MAIN_SCAN,
    "severity": merge_with_defaults(
        {ROLE: {"services": role_services()}},
        {
            ROLE: load_yaml(str(PROJECT_ROOT / DEV_INVENTORY_VARS_FILE))[
                "applications"
            ].get(ROLE, {})
        },
    )[ROLE]["services"]["runtime"]["severity"],
}
CRITICAL_FINDING = _finding(engine="grype", severity="CRITICAL")
HIGH_FINDING = _finding(engine="grype", ids=("CVE-2026-0002",))


class TestMain(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for name in ("cache", "report", "log", "metrics"):
            (self.root / name).mkdir()
        self.metrics = self.root / "metrics" / "infinito_hlth_runtime.prom"
        self.host = "node"

    def tearDown(self):
        self.tmp.cleanup()

    def _args(self, scan, suppressions, metrics, phase):
        return [
            "--phase",
            phase,
            "--scan",
            json.dumps(scan),
            "--hardened",
            "{}",
            "--images",
            "{}",
            "--suppressions",
            json.dumps(suppressions),
            "--cache-dir",
            str(self.root / "cache"),
            "--sbom-dir",
            str(self.root / "cache" / "sbom"),
            "--database-dir",
            str(self.root / "cache" / "db"),
            "--host-excludes",
            "[]",
            "--host-exclude-names",
            "[]",
            "--environment",
            "production",
            "--host",
            self.host,
            "--report-dir",
            str(self.root / "report"),
            "--log-dir",
            str(self.root / "log"),
            *metrics,
        ]

    def _early(self, scan, side_effect):
        with (
            mock.patch.object(SCRIPT.subprocess, "run", side_effect=side_effect),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            code = SCRIPT.main(self._args(scan, NO_SUPPRESSIONS, [], "probe"))
        return code, out.getvalue()

    def _run(self, argv):
        """
        Args:
            argv: the arguments of :meth:`_args` for the scan phase.

        Returns:
            The exit code of the scan phase, after the probe phase kept the
            containers for it.
        """
        probe = list(argv)
        probe[probe.index("--phase") + 1] = "probe"
        self.assertEqual(SCRIPT.main(probe), 0)
        return SCRIPT.main(argv)

    def _main(
        self,
        findings,
        *,
        errors=(),
        suppressions=NO_SUPPRESSIONS,
        metrics=None,
        scan=MAIN_SCAN,
    ):
        flags = ["--metrics-file", str(self.metrics)] if metrics is None else metrics
        with (
            mock.patch.object(SCRIPT, "running_containers", return_value=[]),
            mock.patch.object(SCRIPT, "check", return_value=([], [])),
            mock.patch.object(SCRIPT, "docker_root", return_value="/var/lib/docker"),
            mock.patch.object(SCRIPT, "host_network_mounts", return_value=[]),
            mock.patch.object(
                SCRIPT, "scan", return_value=(list(findings), list(errors))
            ),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            code = self._run(self._args(scan, suppressions, flags, "scan"))
        return code, out.getvalue()

    def test_the_host_scan_gets_the_named_directories_of_the_role(self):
        argv = self._args(MAIN_SCAN, NO_SUPPRESSIONS, [], "scan")
        argv[argv.index("--host-exclude-names") + 1] = json.dumps(
            ["node_modules", ".git", "node_modules"]
        )
        layouts = []

        def scan(targets, config, engines, layout, verdict):
            layouts.append(layout)
            return [], []

        with (
            mock.patch.object(SCRIPT, "running_containers", return_value=[]),
            mock.patch.object(SCRIPT, "check", return_value=([], [])),
            mock.patch.object(SCRIPT, "docker_root", return_value="/var/lib/docker"),
            mock.patch.object(SCRIPT, "host_network_mounts", return_value=[]),
            mock.patch.object(SCRIPT, "scan", side_effect=scan),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self._run(argv)
        self.assertEqual(
            [layout.exclude_names for layout in layouts], [(".git", "node_modules")]
        )

    def _report(self):
        path = self.root / "report" / "report.json"
        text = path.read_text()  # nocheck: cache-read tempdir report of main()
        return json.loads(text)

    def test_an_invalid_scan_config_fails_with_one_line(self):
        code, output = self._early(
            {"targets": ["host"]}, AssertionError("no engine call expected")
        )
        self.assertEqual((code, len(output.splitlines())), (1, 1))
        self.assertIn("scan config lacks", output)

    def test_a_hung_container_listing_fails_with_one_line(self):
        code, output = self._early(
            MAIN_SCAN, subprocess.TimeoutExpired(cmd=["container", "ps"], timeout=60)
        )
        self.assertEqual((code, len(output.splitlines())), (1, 1))
        self.assertIn("timed out after 60 seconds", output)

    def _phase(self, argv, containers, verdict, scanned):
        """
        Args:
            argv: the arguments of one phase.
            containers: what ``container ps`` lists, or an exception it raises.
            verdict: what the PHP probe finds, or an exception it raises.
            scanned: collects the image of every container target the
                engines get.

        Returns:
            The phase's exit code and output.
        """

        def scan(targets, *_engine_context):
            scanned.extend(t.ref for t in targets if t.kind == "container")
            return [], []

        with (
            mock.patch.object(SCRIPT, "running_containers", side_effect=containers),
            mock.patch.object(SCRIPT, "check", side_effect=verdict),
            mock.patch.object(SCRIPT, "docker_root", return_value="/var/lib/docker"),
            mock.patch.object(SCRIPT, "host_network_mounts", return_value=[]),
            mock.patch.object(SCRIPT, "syft_image_mount", return_value=False),
            mock.patch.object(SCRIPT, "scan", side_effect=scan),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            code = SCRIPT.main(argv)
        return code, out.getvalue()

    def test_a_container_stopped_after_the_probe_is_still_judged(self):
        scan = {**MAIN_SCAN, "targets": ["container"]}
        listed = [
            _container("web", "app", "web", "sha256:web"),
            _container("db", "app", "db", "sha256:db"),
        ]
        scanned: list[str] = []
        unexpected = AssertionError("the scan phase lists and probes nothing")

        probed = self._phase(
            self._args(scan, NO_SUPPRESSIONS, [], "probe"),
            [listed],
            [(["web: expose_php is on"], ["db: no php"])],
            scanned,
        )
        code, output = self._phase(
            self._args(scan, NO_SUPPRESSIONS, [], "scan"),
            unexpected,
            unexpected,
            scanned,
        )

        self.assertEqual(probed, (0, ""))
        self.assertEqual((code, sorted(scanned)), (1, ["sha256:db", "sha256:web"]))
        self.assertIn("❌ web: expose_php is on", output)
        self.assertIn("ℹ️ db: no php", output)

    def test_a_scan_without_the_probe_of_its_run_fails(self):
        first, _ = self._main([])
        argv = self._args(MAIN_SCAN, NO_SUPPRESSIONS, [], "scan")

        code, output = self._phase(argv, [[]], [([], [])], [])

        self.assertEqual((first, code), (0, 1))
        self.assertIn("no probe of this run to scan", output)

    def test_a_finding_mapped_to_fail_fails_the_run(self):
        code, output = self._main([CRITICAL_FINDING])
        self.assertEqual(code, 1)
        self.assertIn(
            "❌ grype host node: CVE-2026-0001 CRITICAL openssl 1.0 (fixed in 1.1)",
            output,
        )

    def test_a_finding_mapped_to_warn_passes_with_a_warning(self):
        code, output = self._main([HIGH_FINDING])
        self.assertEqual((code, "❌" in output), (0, False))
        self.assertIn(
            "⚠️ grype host node: CVE-2026-0002 HIGH openssl 1.0 (fixed in 1.1)", output
        )

    def test_a_suppressed_finding_is_info_and_passes(self):
        suppressions = {
            "containers": {},
            "host": {
                "grype": [
                    {"id": "CVE-2026-0001", "image_tag": None, "until": "2099-12-31"}
                ]
            },
        }
        code, output = self._main([CRITICAL_FINDING], suppressions=suppressions)
        self.assertEqual(code, 0)
        self.assertIn(
            "ℹ️ grype host node: CVE-2026-0001 CRITICAL openssl 1.0 (fixed in 1.1) "
            "suppressed until 2099-12-31",
            output,
        )

    def test_an_engine_error_still_fails_the_check(self):
        code, output = self._main([], errors=["grype database: exited 1"])
        self.assertEqual(code, 1)
        self.assertIn("❌ grype database: exited 1", output)

    def test_the_shipped_threshold_fails_on_a_critical(self):
        code, output = self._main([CRITICAL_FINDING], scan=SHIPPED_SCAN)
        self.assertEqual((SHIPPED_SCAN["severity"]["CRITICAL"], code), ("fail", 1))
        self.assertIn(
            "❌ grype host node: CVE-2026-0001 CRITICAL openssl 1.0 (fixed in 1.1)",
            output,
        )

    def test_the_development_inventory_reports_a_critical_without_failing(self):
        code, output = self._main([CRITICAL_FINDING], scan=DEVELOPMENT_SCAN)
        self.assertEqual((code, "❌" in output), (0, False))
        self.assertIn(
            "⚠️ grype host node: CVE-2026-0001 CRITICAL openssl 1.0 (fixed in 1.1)",
            output,
        )
        self.assertEqual(
            [(item["id"], item["verdict"]) for item in self._report()["findings"]],
            [("CVE-2026-0001", "warn")],
        )

    def test_the_development_inventory_still_fails_on_an_engine_error(self):
        code, output = self._main(
            [CRITICAL_FINDING],
            errors=["grype database: exited 1"],
            scan=DEVELOPMENT_SCAN,
        )
        self.assertEqual(code, 1)
        self.assertIn("❌ grype database: exited 1", output)

    def test_the_journal_has_one_json_line_per_target(self):
        _code, output = self._main([CRITICAL_FINDING, HIGH_FINDING])
        events = [json.loads(line) for line in output.splitlines() if line[:1] == "{"]
        target = events[0]
        self.assertEqual(
            (len(events), target["event"], target["target"], target["kind"]),
            (2, "hlth_runtime.target", "node", "host"),
        )
        self.assertEqual(
            (target["counts"], target["verdict"]),
            ({"fail": 1, "warn": 1, "suppressed": 0}, "fail"),
        )

    def test_the_journal_ends_with_the_summary(self):
        _code, output = self._main([HIGH_FINDING])
        summary = json.loads(output.splitlines()[-1])
        self.assertEqual(
            {key: summary[key] for key in ("event", "counts", "errors", "verdict")},
            {
                "event": "hlth_runtime.summary",
                "counts": {"fail": 0, "warn": 1, "suppressed": 0},
                "errors": 0,
                "verdict": "warn",
            },
        )

    def test_the_report_holds_the_summary_and_the_records(self):
        self._main(
            [CRITICAL_FINDING, HIGH_FINDING], errors=["grype database: exited 1"]
        )
        report = self._report()
        self.assertEqual(
            (
                report["host"],
                report["environment"],
                report["verdict"],
                report["counts"],
                report["errors"],
                [(item["id"], item["verdict"]) for item in report["findings"]],
            ),
            (
                "node",
                "production",
                "fail",
                {"fail": 1, "warn": 1, "suppressed": 0},
                ["grype database: exited 1"],
                [("CVE-2026-0001", "fail"), ("CVE-2026-0002", "warn")],
            ),
        )

    def test_the_report_holds_the_last_run_only(self):
        self._main([CRITICAL_FINDING])
        self._main([])
        self.assertEqual(
            (self._report()["findings"], self._report()["verdict"]), ([], "ok")
        )

    def test_findings_are_appended_across_runs(self):
        self._main([CRITICAL_FINDING])
        self._main([HIGH_FINDING])
        path = self.root / "log" / "findings.jsonl"
        text = path.read_text()  # nocheck: cache-read tempdir log of two runs
        records = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(
            [item["id"] for item in records], ["CVE-2026-0001", "CVE-2026-0002"]
        )
        self.assertNotEqual(records[0]["run_id"], records[1]["run_id"])

    def test_the_metrics_file_is_written_when_asked(self):
        self._main([CRITICAL_FINDING])
        text = self.metrics.read_text()  # nocheck: cache-read tempdir metrics of main()
        self.assertIn(
            'infinito_hlth_runtime_findings{host="node",target="node",kind="host",'
            'image="node",severity="CRITICAL",scanner="grype",verdict="fail"} 1',
            text.splitlines(),
        )

    def test_the_inventory_host_names_the_report_and_every_series(self):
        self.host = "wrk-01"
        self._main([CRITICAL_FINDING])
        text = self.metrics.read_text()  # nocheck: cache-read tempdir metrics of main()
        series = [line for line in text.splitlines() if not line.startswith("#")]
        self.assertEqual(
            (
                self._report()["host"],
                [line for line in series if 'host="wrk-01"' not in line],
            ),
            ("wrk-01", []),
        )

    def test_no_metrics_file_is_written_without_the_flag(self):
        self._main([CRITICAL_FINDING], metrics=[])
        written = list(self.root.rglob("*.prom"))  # nocheck: project-walk tempdir
        self.assertEqual(written, [])

    def test_no_metrics_file_is_written_for_an_empty_flag(self):
        self._main([CRITICAL_FINDING], metrics=["--metrics-file", ""])
        written = list(self.root.rglob("*.prom"))  # nocheck: project-walk tempdir
        self.assertEqual(written, [])


if __name__ == "__main__":
    main()
