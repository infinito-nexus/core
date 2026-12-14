from __future__ import annotations

import hashlib
import tarfile
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.update import wazuh_agent_pins
from utils.update.docker import (
    DockerImageVersionEntry,
    DockerImageVersionUpdate,
    apply_updates,
)

VARS = """---
WAZUH_AGENT_VERSION: "{{ lookup('config', 'web-app-wazuh', 'services.manager.version') }}"
# Param WAZUH_AGENT_SOURCE_PINS: version -> {source, deps}.
WAZUH_AGENT_SOURCE_PINS:
  "4.14.9":
    source: "aa"
    deps:
      "curl": "bb"

WAZUH_AGENT_PACKAGE: "wazuh-agent"
"""
SERVICES = """---
manager:
  image: wazuh/wazuh-manager
  version: "4.14.9"
"""
DEPS = {"zlib": "11", "curl": "22"}


def _written(path):
    return path.read_text()  # nocheck: cache-read  temp file the updater just wrote


def _fetch(_version, dest):
    dest.write_bytes(b"tarball")


class TestSourcePins(unittest.TestCase):
    def test_the_source_hash_and_the_sorted_deps_come_from_the_release(self):
        pins = wazuh_agent_pins.source_pins(
            "4.14.11", Path("deps_manifest.sh"), fetch=_fetch, manifest=lambda *_: DEPS
        )
        self.assertEqual(
            pins,
            {
                "source": hashlib.sha256(b"tarball").hexdigest(),
                "deps": {"curl": "22", "zlib": "11"},
            },
        )

    def test_two_runs_that_disagree_pin_nothing(self):
        runs = iter([DEPS, {**DEPS, "zlib": "99"}])
        with self.assertRaisesRegex(RuntimeError, "zlib"):
            wazuh_agent_pins.source_pins(
                "4.14.11", Path("x"), fetch=_fetch, manifest=lambda *_: next(runs)
            )

    def test_an_empty_manifest_pins_nothing(self):
        with self.assertRaises(RuntimeError):
            wazuh_agent_pins.source_pins(
                "4.14.11", Path("x"), fetch=_fetch, manifest=lambda *_: {}
            )


class TestDepsManifest(unittest.TestCase):
    def test_the_role_script_hashes_what_make_deps_unpacks(self):
        script = (
            PROJECT_ROOT / "roles/sys-svc-wazuh-agent" / wazuh_agent_pins.DEPS_MANIFEST
        )
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "wazuh-4.14.11" / "src"
            tree.mkdir(parents=True)
            (tree / "Makefile").write_text(
                "deps:\n\tmkdir -p external/zlib\n\tprintf 'z' > external/zlib/zlib.h\n"
            )
            tarball = Path(tmp) / "source.tar.gz"
            with tarfile.open(tarball, "w:gz") as archive:
                archive.add(tree.parent, arcname="wazuh-4.14.11")
            manifest = wazuh_agent_pins.deps_manifest(tarball, script)
        self.assertEqual(list(manifest), ["zlib"])
        self.assertRegex(manifest["zlib"], r"^[0-9a-f]{64}$")


class TestUnsafeMembers(unittest.TestCase):
    def test_a_member_outside_the_unpack_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("../escape", "/etc/passwd"):
                with self.subTest(name=name):
                    member = tarfile.TarInfo(name)
                    with self.assertRaises(RuntimeError):
                        wazuh_agent_pins._refuse_unsafe([member], Path(tmp))

    def test_a_link_is_refused(self):
        member = tarfile.TarInfo("src/link")
        member.type = tarfile.SYMTYPE
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            wazuh_agent_pins._refuse_unsafe([member], Path(tmp))


class TestWithPins(unittest.TestCase):
    def test_the_new_version_joins_the_block_and_the_rest_stays(self):
        text = wazuh_agent_pins.with_pins(
            VARS, "4.14.11", {"source": "cc", "deps": {"curl": "dd"}}
        )
        data = load_yaml_str(text)
        self.assertEqual(
            data["WAZUH_AGENT_SOURCE_PINS"]["4.14.11"],
            {"source": "cc", "deps": {"curl": "dd"}},
        )
        self.assertEqual(data["WAZUH_AGENT_SOURCE_PINS"]["4.14.9"]["source"], "aa")
        self.assertEqual(data["WAZUH_AGENT_PACKAGE"], "wazuh-agent")
        self.assertEqual(wazuh_agent_pins.pinned_versions(text), {"4.14.9", "4.14.11"})


class TestManagerBump(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.services = root / "roles" / "web-app-wazuh" / ROLE_FILE_META_SERVICES
        self.vars = root / "roles" / "sys-svc-wazuh-agent" / ROLE_FILE_VARS_MAIN
        self.services.parent.mkdir(parents=True)
        self.vars.parent.mkdir(parents=True)
        self.services.write_text(SERVICES)
        self.vars.write_text(VARS)
        self.update = DockerImageVersionUpdate(
            DockerImageVersionEntry(
                role="web-app-wazuh",
                service="manager",
                image="wazuh/wazuh-manager",
                version="4.14.9",
                config_path=self.services,
            ),
            "4.14.11",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_manager_bump_writes_the_agent_pins_with_it(self):
        pins = {"source": "cc", "deps": {"curl": "dd"}}
        with mock.patch.object(wazuh_agent_pins, "source_pins", return_value=pins):
            changed = apply_updates([self.update])
        self.assertEqual(set(changed), {self.services, self.vars})
        self.assertIn('"4.14.11"', _written(self.services))
        self.assertEqual(
            load_yaml_str(_written(self.vars))["WAZUH_AGENT_SOURCE_PINS"]["4.14.11"],
            pins,
        )

    def test_a_manager_bump_without_pins_fails_and_writes_nothing(self):
        with (
            mock.patch.object(
                wazuh_agent_pins, "source_pins", side_effect=RuntimeError("disagree")
            ),
            self.assertRaises(RuntimeError),
        ):
            apply_updates([self.update])
        self.assertEqual(_written(self.services), SERVICES)
        self.assertEqual(_written(self.vars), VARS)

    def test_an_already_pinned_version_is_not_computed_again(self):
        self.vars.write_text(
            wazuh_agent_pins.with_pins(VARS, "4.14.11", {"source": "cc", "deps": {}})
        )
        with mock.patch.object(wazuh_agent_pins, "source_pins") as compute:
            changed = apply_updates([self.update])
        compute.assert_not_called()
        self.assertEqual(changed, [self.services])

    def test_another_service_bump_computes_no_pins(self):
        other = DockerImageVersionUpdate(
            DockerImageVersionEntry(
                role="web-app-wazuh",
                service="indexer",
                image="wazuh/wazuh-indexer",
                version="4.14.9",
                config_path=self.services,
            ),
            "4.14.11",
        )
        with mock.patch.object(wazuh_agent_pins, "source_pins") as compute:
            apply_updates([other])
        compute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
