# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup.applications import LookupModule, _reset_cache_for_tests
from utils.cache import base as cache_base
from utils.cache.carrier import merged_applications_cache_key
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES


def _write_config(base_dir: Path, application_id: str, config: dict) -> None:
    config_path = base_dir / "roles" / application_id / ROLE_FILE_META_SERVICES
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(dump_yaml_str(config), encoding="utf-8")


class _RecordingTemplar:
    """
    Args:
        answers: what each template source renders to.
    """

    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers
        self.asked: list[str] = []
        self.available_variables: dict = {}

    def template(self, text: str, **_kwargs: object) -> str:
        self.asked.append(str(text))
        return self.answers.get(str(text), text)


class TestApplicationsLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _reset_cache_for_tests()
        cls.addClassCleanup(_reset_cache_for_tests)

    def setUp(self) -> None:
        cache_base._reset()
        self.lookup = LookupModule()
        self._cwd = str(Path.cwd())
        self._tmpdir = tempfile.TemporaryDirectory()
        self._tmp = Path(self._tmpdir.name)
        os.chdir(self._tmp)

        _write_config(
            self._tmp,
            "web-app-foo",
            {"smtp": {"host": "mail.example.org"}, "feature": {"enabled": True}},
        )
        _write_config(self._tmp, "web-app-bar", {})

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        self._tmpdir.cleanup()

    def test_returns_full_mapping(self) -> None:
        result = self.lookup.run([], variables={}, roles_dir=str(self._tmp / "roles"))[
            0
        ]
        self.assertIn("web-app-foo", result)
        self.assertIn("web-app-bar", result)
        self.assertEqual(
            result["web-app-foo"]["services"]["smtp"]["host"], "mail.example.org"
        )

    def test_returns_single_entry(self) -> None:
        result = self.lookup.run(
            ["web-app-foo"],
            variables={},
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["services"]["smtp"]["host"], "mail.example.org")

    def test_applies_inventory_override(self) -> None:
        result = self.lookup.run(
            ["web-app-foo"],
            variables={
                "applications": {
                    "web-app-foo": {
                        "services": {"smtp": {"host": "override.example.org"}}
                    }
                }
            },
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["services"]["smtp"]["host"], "override.example.org")
        self.assertTrue(result["services"]["feature"]["enabled"])

    def test_ignores_non_mapping_runtime_applications_placeholder(self) -> None:
        result = self.lookup.run(
            ["web-app-foo"],
            variables={"applications": "web-app-foo"},
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["services"]["smtp"]["host"], "mail.example.org")
        self.assertTrue(result["services"]["feature"]["enabled"])

    def test_missing_entry_raises_without_default(self) -> None:
        with self.assertRaises(AnsibleError):
            self.lookup.run(
                ["web-app-missing"],
                variables={},
                roles_dir=str(self._tmp / "roles"),
            )

    def test_missing_entry_returns_default_when_provided(self) -> None:
        default_value = {"fallback": True}
        result = self.lookup.run(
            ["web-app-missing", default_value],
            variables={},
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result, default_value)

    def test_carrier_form_returns_cache_key_and_full_mapping(self) -> None:
        variables = {
            "applications": {
                "web-app-foo": {"services": {"smtp": {"host": "override.example.org"}}}
            }
        }
        roles_dir = str(self._tmp / "roles")
        result = self.lookup.run(
            [], variables=variables, roles_dir=roles_dir, carrier=True
        )[0]
        key = merged_applications_cache_key(variables, roles_dir=roles_dir)
        self.assertEqual(result["key"], [key[0], list(key[1])])
        self.assertEqual(
            result["applications"]["web-app-foo"]["services"]["smtp"]["host"],
            "override.example.org",
        )

    def test_lazy_form_renders_only_the_application_that_is_read(self) -> None:
        _write_config(self._tmp, "web-app-foo", {"foo": {"name": "{{ name }}"}})
        _write_config(self._tmp, "web-app-bar", {"bar": {"name": "{{ other }}"}})
        templar = _RecordingTemplar({"{{ name }}": "foo", "{{ other }}": "bar"})
        lookup = LookupModule(templar=templar)
        variables = {"DOMAIN_PRIMARY": "lazy.example"}
        roles_dir = str(self._tmp / "roles")

        applications = lookup.run(
            [], variables=variables, roles_dir=roles_dir, lazy=True
        )[0]
        self.assertEqual([], templar.asked)
        services = applications.get("web-app-foo")["services"]
        self.assertEqual("foo", services["foo"]["name"])
        self.assertIn("{{ name }}", templar.asked)
        self.assertNotIn("{{ other }}", templar.asked)
        self.assertIsNone(applications.get("web-app-absent"))

        full = lookup.run([], variables=variables, roles_dir=roles_dir)[0]
        self.assertEqual(full["web-app-foo"], applications["web-app-foo"])
        self.assertEqual("bar", full["web-app-bar"]["services"]["bar"]["name"])

    def test_lazy_form_rejects_terms_and_the_carrier(self) -> None:
        for terms, carrier in ((["web-app-foo"], False), ([], True)):
            with self.subTest(terms=terms), self.assertRaises(AnsibleError):
                self.lookup.run(terms, variables={}, lazy=True, carrier=carrier)

    def test_paths_form_renders_only_the_named_keys_of_every_application(self) -> None:
        _write_config(self._tmp, "web-app-foo", {"foo": {"name": "{{ name }}"}})
        _write_config(self._tmp, "web-app-bar", {"bar": {"name": "{{ other }}"}})
        templar = _RecordingTemplar({"{{ name }}": "foo", "{{ other }}": "bar"})
        parts = LookupModule(templar=templar).run(
            [],
            variables={"DOMAIN_PRIMARY": "paths.example"},
            roles_dir=str(self._tmp / "roles"),
            paths=[["services", "foo"]],
        )[0]
        self.assertEqual({"services": {"foo": {"name": "foo"}}}, parts["web-app-foo"])
        self.assertEqual({"services": {}}, parts["web-app-bar"])
        self.assertNotIn("{{ other }}", templar.asked)

    def test_paths_form_rejects_terms_the_carrier_and_lazy(self) -> None:
        for terms, option in (
            (["web-app-foo"], {}),
            ([], {"carrier": True}),
            ([], {"lazy": True}),
        ):
            with (
                self.subTest(terms=terms, option=option),
                self.assertRaisesRegex(AnsibleError, "paths="),
            ):
                self.lookup.run(terms, variables={}, paths=(("services",),), **option)

    def test_carrier_form_rejects_terms(self) -> None:
        with self.assertRaises(AnsibleError):
            self.lookup.run(
                ["web-app-foo"],
                variables={},
                roles_dir=str(self._tmp / "roles"),
                carrier=True,
            )


if __name__ == "__main__":
    unittest.main()
