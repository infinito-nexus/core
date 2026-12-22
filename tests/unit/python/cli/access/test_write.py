from __future__ import annotations

import os
import re
import shutil
import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING

from cli.access import read, write

from ._inventory import EDGE_HOSTS, AccessInventory

if TYPE_CHECKING:
    from pathlib import Path


class TestWrite(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_a_refusal_writes_nothing(self) -> None:
        refusals = (
            ("source", "add", "any", "10.0.0.0/8"),
            ("source", "remove", "office"),
            ("class", "internal", "--add", "office"),
            ("route", "web-app-keycloak", "console", "internal"),
            ("route", "web-app-nonexistent", "admin", "internal"),
        )
        before = self.inventory.snapshot()
        for argv in refusals:
            with self.subTest(argv=argv):
                code, out, _ = self.inventory.run(*argv)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertEqual(self.inventory.snapshot(), before)

    def test_the_writer_check_catches_a_write(self) -> None:
        before = self.inventory.snapshot()
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertNotEqual(self.inventory.snapshot(), before)

    def test_classes_held_in_group_vars_are_never_overwritten(self) -> None:
        group_vars = self.inventory.root / "group_vars"
        group_vars.mkdir()
        (group_vars / "all.yml").write_text(
            "ACCESS_CLASSES:\n  public: [any]\n  internal: [mesh]\n"
            "  administrator: [mesh]\n",
            encoding="utf-8",
        )
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("class", "internal", "--add", "docker")
        self.assertEqual(code, 1)
        self.assertIn("ACCESS_CLASSES", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_inline_inventory_vars_are_a_foreign_level(self) -> None:
        self.inventory.inventory.write_text(
            self.inventory.inventory.read_text(encoding="utf-8")  # nocheck: cache-read
            + "  vars:\n    ACCESS_SOURCES:\n      office: 10.200.0.0/24\n",
            encoding="utf-8",
        )
        code, _, err = self.inventory.run("source", "add", "lab", "10.201.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("ACCESS_SOURCES", err)

    def test_unrelated_group_vars_leave_the_writer_free(self) -> None:
        group_vars = self.inventory.root / "group_vars"
        group_vars.mkdir()
        (group_vars / "all.yml").write_text(
            "DOMAIN_PRIMARY: example.org\n", encoding="utf-8"
        )
        code, _, _ = self.inventory.run("class", "internal", "--remove", "docker")
        self.assertEqual(code, 0)

    def test_divergent_edge_hosts_are_refused(self) -> None:
        self.inventory.run("source", "add", "office", "10.200.0.0/24")
        first = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        first.write_text(
            first.read_text(encoding="utf-8").replace(  # nocheck: cache-read
                "10.200.0.0/24", "10.202.0.0/24"
            ),
            encoding="utf-8",
        )
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("class", "administrator", "--add", "office")
        self.assertEqual(code, 1)
        self.assertIn("different access settings", err)
        self.assertEqual(self.inventory.snapshot(), before)
        code, _, _ = self.inventory.run("show")
        self.assertEqual(code, 1)

    def test_an_inline_host_var_is_a_foreign_level(self) -> None:
        self.inventory.inventory.write_text(
            self.inventory.inventory.read_text(
                encoding="utf-8"
            ).replace(  # nocheck: cache-read
                "        edge-1: {}\n",
                "        edge-1:\n          ACCESS_CLASSES:\n"
                "            public: [any]\n            internal: [mesh]\n"
                "            administrator: [mesh]\n",
            ),
            encoding="utf-8",
        )
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("class", "internal", "--add", "docker")
        self.assertEqual(code, 1)
        self.assertIn("edge-1: ACCESS_CLASSES", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_an_ini_inventory_is_read_like_ansible_reads_it(self) -> None:
        ini = self.inventory.root / "inventory.ini"
        ini.write_text(
            '[svc-prx-openresty]\nedge-1 ACCESS_SOURCES=\'{"lab": "10.9.0.0/24"}\'\n'
            "edge-2\n",
            encoding="utf-8",
        )
        self.inventory.inventory = ini
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("edge-1: ACCESS_SOURCES", err)
        ini.write_text("[svc-prx-openresty]\nedge-1\nedge-2\n", encoding="utf-8")
        code, out, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("[INFO] wrote"), len(EDGE_HOSTS))

    def test_an_unreadable_vault_file_is_refused(self) -> None:
        group_vars = self.inventory.root / "group_vars"
        group_vars.mkdir()
        (group_vars / "all.yml").write_text(
            "$ANSIBLE_VAULT;1.1;AES256\n6231\n", encoding="utf-8"
        )
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("secret", err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_divergent_port_classes_are_refused(self) -> None:
        first = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        first.write_text(
            first.read_text(encoding="utf-8")  # nocheck: cache-read
            + "  svc-ai-litellm:\n    routes:\n      ports:\n"
            "        litellm:\n          http: public\n",
            encoding="utf-8",
        )
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("different access settings", err)

    def test_a_verb_that_changes_nothing_writes_nothing(self) -> None:
        self.inventory.run("route", "web-app-keycloak", "admin", "internal")
        before = self.inventory.snapshot()
        code, out, _ = self.inventory.run(
            "route", "web-app-keycloak", "admin", "internal"
        )
        self.assertEqual(code, 0)
        self.assertNotIn("[INFO] wrote", out)
        self.assertEqual(self.inventory.snapshot(), before)
        code, out, _ = self.inventory.run(
            "route", "web-app-keycloak", "admin", "administrator"
        )
        self.assertEqual(out.count("[INFO] wrote"), len(EDGE_HOSTS))


class TestTheFileAnsibleReads(unittest.TestCase):
    def setUp(self) -> None:
        self.fresh()

    def fresh(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)
        self.own = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"

    def tree(self) -> dict[str, str]:
        return {
            str(path.relative_to(self.inventory.host_vars)): (
                path.read_text(encoding="utf-8")  # nocheck: cache-read
                if path.is_file()
                else ""
            )
            for path in sorted(
                self.inventory.host_vars.rglob("*")  # nocheck: project-walk
            )
        }

    def assert_refused_naming(self, read: Path) -> None:
        before = self.tree()
        code, out, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("[REFUSED] "), err)
        self.assertRegex(err, re.escape(str(read)) + r"(?![\w.-])")
        self.assertEqual(self.tree(), before)

    def test_a_host_vars_directory_shadows_the_file_the_cli_writes(self) -> None:
        for content in (
            "ansible_host: 192.0.2.10\n",
            "ACCESS_SOURCES:\n  lab: 10.9.0.0/24\n",
            None,
        ):
            with self.subTest(content=content):
                self.fresh()
                directory = self.inventory.host_vars / EDGE_HOSTS[0]
                directory.mkdir()
                if content is not None:
                    (directory / "main.yml").write_text(content, encoding="utf-8")
                self.assert_refused_naming(directory)

    def test_a_yaml_or_json_file_is_never_shadowed_by_a_new_yml(self) -> None:
        for suffix in (".yaml", ".json"):
            with self.subTest(suffix=suffix):
                self.fresh()
                self.own.unlink()
                foreign = self.own.with_suffix(suffix)
                foreign.write_text('{"ansible_host": "192.0.2.10"}\n', encoding="utf-8")
                self.assert_refused_naming(foreign)
                self.assertFalse(self.own.exists())

    def test_a_sibling_the_yml_shadows_is_refused(self) -> None:
        foreign = self.own.with_suffix(".json")
        foreign.write_text('{"ansible_host": "192.0.2.10"}\n', encoding="utf-8")
        self.assert_refused_naming(foreign)
        _, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertRegex(err, "ignores " + re.escape(str(foreign)))
        self.assertNotIn("merge", err)

    def test_host_vars_in_several_inventories_are_refused(self) -> None:
        first = AccessInventory()
        self.addCleanup(first.close)
        self.inventory.preceding = [first.inventory]
        self.assert_refused_naming(first.host_vars / f"{EDGE_HOSTS[0]}.yml")
        _, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertIn(str(self.own), err)

    def test_one_inventory_without_own_host_vars_stays_writable(self) -> None:
        first = AccessInventory()
        self.addCleanup(first.close)
        shutil.rmtree(first.host_vars)
        self.inventory.preceding = [first.inventory]
        code, out, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("[INFO] wrote"), len(EDGE_HOSTS))

    def test_owned_keys_missing_from_the_effective_vars_are_refused(self) -> None:
        owned = {EDGE_HOSTS[0]: {"ACCESS_SOURCES": {"office": ["10.200.0.0/24"]}}}
        with self.assertRaises(read.AccessRefusedError) as raised:
            read.refuse_foreign_levels(
                self.inventory.host_vars, [EDGE_HOSTS[0]], owned, {EDGE_HOSTS[0]: {}}
            )
        self.assertIn("ACCESS_SOURCES", str(raised.exception))
        read.refuse_foreign_levels(
            self.inventory.host_vars, [EDGE_HOSTS[0]], owned, owned
        )


class TestYamlBoolWords(unittest.TestCase):
    def refused(self, text: str) -> str:
        """
        Args:
            text: YAML appended to the host_vars file of every edge host.

        Returns:
            The stderr of a refused ``show``.
        """
        inventory = AccessInventory()
        self.addCleanup(inventory.close)
        for host in EDGE_HOSTS:
            path = inventory.host_vars / f"{host}.yml"
            path.write_text(
                path.read_text(encoding="utf-8")  # nocheck: cache-read
                + text,
                encoding="utf-8",
            )
        code, out, err = inventory.run("show")
        self.assertEqual((code, out), (1, ""))
        return err

    def test_a_hand_written_bool_word_is_named_as_such(self) -> None:
        appended = (
            "ACCESS_SOURCES:\n  on: 10.9.0.0/16\n",
            (
                "ACCESS_CLASSES:\n  public: [any]\n  internal: [mesh]\n"
                "  administrator: [no]\n"
            ),
        )
        for text in appended:
            with self.subTest(text=text):
                self.assertIn("YAML 1.1 bool word", self.refused(text))

    def test_a_hand_written_null_name_is_named_as_such(self) -> None:
        appended = (
            "ACCESS_SOURCES:\n  null: 10.9.0.0/16\n",
            "ACCESS_SOURCES:\n  ~: 10.9.0.0/16\n",
            (
                "ACCESS_CLASSES:\n  public: [any]\n  internal: [mesh]\n"
                "  administrator: [any]\n  null: [lan]\n"
            ),
        )
        for text in appended:
            with self.subTest(text=text):
                self.assertIn("YAML null", self.refused(text))


class TestSymlinkedInventory(unittest.TestCase):
    def test_host_vars_beside_the_link_are_the_ones_ansible_reads(self) -> None:
        inventory = AccessInventory()
        self.addCleanup(inventory.close)
        elsewhere = inventory.root / "elsewhere"
        elsewhere.mkdir()
        target = elsewhere / inventory.inventory.name
        inventory.inventory.replace(target)
        inventory.inventory.symlink_to(target)
        code, out, err = inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("[INFO] wrote"), len(EDGE_HOSTS))
        self.assertEqual(inventory.run("show")[0], 0)
        self.assertFalse((elsewhere / "host_vars").exists())
        inventory.host_vars = elsewhere / "host_vars"
        inventory.host_vars.mkdir()
        code, _, err = inventory.run("show")
        self.assertEqual(code, 1)
        self.assertIn("is not a host_vars directory", err)


class TestUnreadableSettings(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def rewrite(self, transform) -> None:
        for host in EDGE_HOSTS:
            path = self.inventory.host_vars / f"{host}.yml"
            path.write_text(
                transform(path.read_text(encoding="utf-8")),  # nocheck: cache-read
                encoding="utf-8",
            )

    def assert_refused(self) -> None:
        before = self.inventory.snapshot()
        code, out, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("[REFUSED] "), err)
        self.assertEqual(self.inventory.snapshot(), before)

    def test_a_whole_file_vault_in_the_own_host_vars_is_refused(self) -> None:
        self.rewrite(lambda _text: "$ANSIBLE_VAULT;1.1;AES256\n6231\n")
        self.assert_refused()

    def test_an_inline_vault_under_an_access_key_is_refused(self) -> None:
        self.rewrite(
            lambda text: (
                text + "ACCESS_SOURCES: !vault |\n  $ANSIBLE_VAULT;1.1;AES256\n  6231\n"
            )
        )
        self.assert_refused()

    def test_templated_routes_are_refused(self) -> None:
        self.rewrite(
            lambda text: text.replace(
                "  web-app-keycloak:\n",
                '  web-app-keycloak:\n    routes: "{{ keycloak_routes }}"\n',
            )
        )
        self.assert_refused()

    def test_literal_settings_stay_writable(self) -> None:
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)


class TestWriteTarget(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = AccessInventory()
        self.addCleanup(self.inventory.close)

    def test_a_host_vars_dir_ansible_does_not_read_is_refused(self) -> None:
        elsewhere = self.inventory.root / "elsewhere"
        elsewhere.mkdir()
        self.inventory.host_vars = elsewhere
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("is not a host_vars directory", err)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_failed_write_removes_only_its_own_staging_file(self) -> None:
        path = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        foreign = path.with_name(f".{path.name}.tmp")
        broken = mock.Mock()
        broken.return_value.dump.side_effect = RuntimeError("disk full")
        with mock.patch.object(write, "round_trip_yaml", broken):
            with self.assertRaises(RuntimeError):
                write.replace_atomically(path, {"a": 1})
            self.assertFalse(os.path.lexists(foreign))

            def swap_in_a_foreign_file(*_args):
                foreign.unlink()
                foreign.write_text("another run\n", encoding="utf-8")
                raise RuntimeError("disk full")

            broken.return_value.dump.side_effect = swap_in_a_foreign_file
            with self.assertRaises(RuntimeError):
                write.replace_atomically(path, {"a": 1})
        self.assertTrue(foreign.exists())

    def test_the_write_keeps_the_mode_and_leaves_no_temporary_file(self) -> None:
        path = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        path.chmod(0o600)
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            [
                entry.name
                for entry in self.inventory.host_vars.iterdir()
                if entry.name.startswith(".")
            ],
            [],
        )

    def test_a_symlinked_host_vars_file_is_refused(self) -> None:
        real = self.inventory.root / "real"
        real.mkdir()
        link = self.inventory.host_vars / f"{EDGE_HOSTS[1]}.yml"
        target = real / link.name
        link.replace(target)
        link.symlink_to(target)
        before = self.inventory.snapshot()
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("symlinks", err)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.inventory.snapshot(), before)

    def test_a_new_host_vars_file_is_private_to_its_owner(self) -> None:
        for host in EDGE_HOSTS:
            (self.inventory.host_vars / f"{host}.yml").unlink()
        umask = os.umask(0o000)
        self.addCleanup(os.umask, umask)
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)
        created = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        self.assertEqual(created.stat().st_mode & 0o777, 0o600)

    def test_a_leftover_on_the_second_host_leaves_the_first_unchanged(self) -> None:
        second = self.inventory.host_vars / f"{EDGE_HOSTS[1]}.yml"
        leftovers = (
            second.with_name(f".{second.name}.tmp"),
            self.inventory.host_vars / f".{EDGE_HOSTS[0]}.yml.tmp",
        )
        for leftover, symlink in zip(leftovers, (False, True), strict=True):
            with self.subTest(symlink=symlink):
                if symlink:
                    leftover.symlink_to(self.inventory.root / "nowhere")
                else:
                    leftover.write_text("left behind\n", encoding="utf-8")
                before = self.inventory.text(EDGE_HOSTS[0])
                code, out, err = self.inventory.run(
                    "source", "add", "office", "10.200.0.0/24"
                )
                self.assertEqual((code, out), (1, ""))
                self.assertIn("earlier run", err)
                self.assertEqual(self.inventory.text(EDGE_HOSTS[0]), before)
                leftover.unlink()
        code, _, _ = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 0)

    def test_a_staging_file_of_any_earlier_run_is_refused(self) -> None:
        path = self.inventory.host_vars / f"{EDGE_HOSTS[0]}.yml"
        stale = path.with_name(f".{path.name}.tmp")
        stale.write_text("left behind\n", encoding="utf-8")
        before = self.inventory.text(EDGE_HOSTS[0])
        stale_size = stale.stat().st_size
        code, _, err = self.inventory.run("source", "add", "office", "10.200.0.0/24")
        self.assertEqual(code, 1)
        self.assertIn("earlier run", err)
        self.assertEqual(self.inventory.text(EDGE_HOSTS[0]), before)
        self.assertEqual(stale.stat().st_size, stale_size)


if __name__ == "__main__":
    unittest.main()
