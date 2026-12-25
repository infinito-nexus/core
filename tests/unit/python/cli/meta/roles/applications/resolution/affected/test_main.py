# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cli.meta.roles.applications.resolution.affected import __main__ as affected_main
from cli.meta.roles.applications.resolution.combined import repo_paths
from utils.cache import files
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import (
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)


def _mk_app_role(root: Path, role: str, app_id: str) -> None:
    role_dir = root / "roles" / role
    (role_dir / "meta").mkdir(parents=True, exist_ok=True)
    (role_dir / "vars").mkdir(parents=True, exist_ok=True)
    (role_dir / ROLE_FILE_VARS_MAIN).write_text(
        f"application_id: {app_id}\n", encoding="utf-8"
    )


def _mk_non_app_role(root: Path, role: str) -> None:
    """Create a role folder without ``application_id``."""
    (root / "roles" / role / "meta").mkdir(parents=True, exist_ok=True)


def _write_run_after(root: Path, role: str, run_after: list[str]) -> None:
    dump_yaml(
        root / "roles" / role / ROLE_FILE_META_SERVICES,
        {role: {"run_after": run_after}},
    )


def _write_sso_consumer(root: Path, role: str, variants: list[bool]) -> None:
    """A role consuming shared `sso`, with one variant per `variants` entry
    that either keeps the consumption or switches it off."""
    dump_yaml(
        root / "roles" / role / ROLE_FILE_META_SERVICES,
        {role: {}, "sso": {"enabled": True, "shared": True, "flavor": "oidc"}},
    )
    dump_yaml(
        root / "roles" / role / ROLE_FILE_META_VARIANTS,
        [
            {"services": {"sso": {"enabled": consumes, "shared": consumes}}}
            for consumes in variants
        ],
    )


def _write_dependencies(root: Path, role: str, deps: list[str]) -> None:
    dump_yaml(
        root / "roles" / role / ROLE_FILE_META_MAIN,
        {"dependencies": deps},
    )


def _write_tasks(root: Path, role: str, tasks: list[dict]) -> None:
    path = root / "roles" / role / ROLE_FILE_TASKS_MAIN
    path.parent.mkdir(parents=True, exist_ok=True)
    dump_yaml(path, tasks)


class TestAffected(unittest.TestCase):
    def test_seed_only_when_no_consumers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "leaf", "leaf")
            _mk_app_role(root, "other", "other")

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                self.assertEqual(
                    affected_main.affected_roles(["leaf"]),
                    ["leaf"],
                )

    def test_a_run_after_consumer_is_not_affected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "leaf", "leaf")
            _mk_app_role(root, "consumer", "consumer")
            _write_run_after(root, "consumer", ["leaf"])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                self.assertEqual(affected_main.affected_roles(["leaf"]), ["leaf"])
                self.assertEqual(affected_main.affected_selection(["leaf"]), ["leaf"])

    def test_dependencies_consumer_is_included_transitively(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "leaf", "leaf")
            _mk_app_role(root, "mid", "mid")
            _mk_app_role(root, "top", "top")
            _write_dependencies(root, "mid", ["leaf"])
            _write_dependencies(root, "top", ["mid"])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                self.assertEqual(
                    affected_main.affected_roles(["leaf"]),
                    ["leaf", "mid", "top"],
                )

    def test_shared_service_consumer_is_included(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "web-app-keycloak", "keycloak")
            _mk_app_role(root, "web-app-consumer", "consumer")
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_SERVICES,
                {
                    "consumer": {},
                    "sso": {"enabled": True, "shared": True, "flavor": "oidc"},
                },
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_roles(["web-app-keycloak"])
                self.assertIn("web-app-keycloak", got)
                self.assertIn("web-app-consumer", got)

    def test_only_the_variants_reaching_the_seed_are_kept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "web-app-keycloak", "keycloak")
            _mk_app_role(root, "web-app-consumer", "consumer")
            _write_sso_consumer(root, "web-app-consumer", [True, False, True])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-keycloak"])
            self.assertIn("web-app-consumer#0,2", got)

    def test_a_role_whose_variants_all_reach_the_seed_stays_bare(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "web-app-keycloak", "keycloak")
            _mk_app_role(root, "web-app-consumer", "consumer")
            _write_sso_consumer(root, "web-app-consumer", [True, True])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-keycloak"])
            self.assertIn("web-app-consumer", got)

    def test_the_narrowing_follows_a_parents_variant_one_generation_up(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "web-app-keycloak", "keycloak")
            _mk_app_role(root, "web-app-matomo", "matomo")
            _mk_app_role(root, "web-app-consumer", "consumer")
            _write_sso_consumer(root, "web-app-matomo", [True, False])
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_SERVICES,
                {"consumer": {}, "matomo": {"enabled": True, "shared": True}},
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_VARIANTS,
                [{"services": {"matomo": {"enabled": True, "shared": True}}}] * 2,
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-keycloak"])
            self.assertIn("web-app-consumer#0", got)

    def test_each_variant_is_judged_with_the_pins_its_own_round_runs(self) -> None:
        """Variant 1 reaches the seed only through its own pin moving the
        partner, and an unrelated role's pin would move the subject itself;
        only the round the planner deploys for each variant keeps both."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for role in (
                "web-app-keycloak",
                "web-app-matomo",
                "web-app-consumer",
                "web-app-other",
            ):
                _mk_app_role(root, role, role)
            off = {"enabled": False, "shared": False}
            on = {"enabled": True, "shared": True}
            dump_yaml(
                root / "roles" / "web-app-matomo" / ROLE_FILE_META_SERVICES,
                {"matomo": {}, "sso": off},
            )
            dump_yaml(
                root / "roles" / "web-app-matomo" / ROLE_FILE_META_VARIANTS,
                [{}, {}, {"services": {"sso": on}}],
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_SERVICES,
                {"consumer": {}, "sso": on, "matomo": on},
            )
            (root / "roles" / "web-app-consumer" / ROLE_FILE_META_VARIANTS).write_text(
                "- services:\n"
                "    matomo: {enabled: false, shared: false}\n"
                "- services:\n"
                "    sso: {enabled: false, shared: false}\n"
                "    # variant-pin: web-app-matomo#2\n"
                "    matomo: {enabled: true, shared: true}\n"
                "- services:\n"
                "    sso: {enabled: false, shared: false}\n"
                "    matomo: {enabled: false, shared: false}\n",
                encoding="utf-8",
            )
            dump_yaml(
                root / "roles" / "web-app-other" / ROLE_FILE_META_SERVICES,
                {"other": {}, "matomo": off},
            )
            (root / "roles" / "web-app-other" / ROLE_FILE_META_VARIANTS).write_text(
                "- services:\n"
                "    # variant-pin: web-app-consumer#2\n"
                "    matomo: {enabled: false, shared: false}\n"
                "- {}\n",
                encoding="utf-8",
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-keycloak"])
            self.assertIn("web-app-consumer#0,1", got)

    def test_a_role_no_round_of_which_deploys_the_seed_is_left_out(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for role in ("web-app-n8n", "web-app-matrix", "web-app-discourse"):
                _mk_app_role(root, role, role)
            off = {"enabled": False, "shared": False}
            on = {"enabled": True, "shared": True}
            dynamic = "{{ 'web-app-n8n' in group_names }}"
            dump_yaml(
                root / "roles" / "web-app-matrix" / ROLE_FILE_META_SERVICES,
                {"matrix": {}, "n8n": {"enabled": dynamic, "shared": dynamic}},
            )
            dump_yaml(
                root / "roles" / "web-app-matrix" / ROLE_FILE_META_VARIANTS,
                [{"services": {"n8n": off}}, {"services": {"n8n": on}}],
            )
            dump_yaml(
                root / "roles" / "web-app-discourse" / ROLE_FILE_META_SERVICES,
                {"discourse": {}, "matrix": on},
            )
            dump_yaml(
                root / "roles" / "web-app-discourse" / ROLE_FILE_META_VARIANTS,
                [{}, {"services": {"matrix": off}}],
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                self.assertIn(
                    "web-app-discourse", affected_main.affected_roles(["web-app-n8n"])
                )
                got = affected_main.affected_selection(["web-app-n8n"])
            self.assertEqual(got, ["web-app-matrix#1", "web-app-n8n"])

    def test_a_service_key_a_variant_switches_on_reaches_the_seed(self) -> None:
        shapes = {
            "only the variant declares it": (
                {"moodle": {}},
                {"enabled": True, "shared": True},
            ),
            "disk shares it, the variant enables it": (
                {"moodle": {}, "lam": {"shared": True}},
                {"enabled": True},
            ),
        }
        for label, (disk, variant) in shapes.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                _mk_app_role(root, "web-app-lam", "web-app-lam")
                _mk_app_role(root, "web-app-moodle", "web-app-moodle")
                dump_yaml(
                    root / "roles" / "web-app-moodle" / ROLE_FILE_META_SERVICES, disk
                )
                dump_yaml(
                    root / "roles" / "web-app-moodle" / ROLE_FILE_META_VARIANTS,
                    [{"services": {"lam": variant}}, {}],
                )

                with patch.object(repo_paths, "PROJECT_ROOT", root):
                    got = affected_main.affected_selection(["web-app-lam"])
                self.assertEqual(got, ["web-app-lam", "web-app-moodle#0"])

    def test_a_nested_services_demand_on_a_provider_reaches_the_seed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for role in ("web-app-keycloak", "web-app-matomo", "web-app-consumer"):
                _mk_app_role(root, role, role)
            off = {"enabled": False, "shared": False}
            on = {"enabled": True, "shared": True}
            dump_yaml(
                root / "roles" / "web-app-matomo" / ROLE_FILE_META_SERVICES,
                {"matomo": {"shared": True}, "sso": off},
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_SERVICES,
                {"consumer": {}, "matomo": on},
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_VARIANTS,
                [{"services": {"matomo": {**on, "services": {"sso": on}}}}, {}],
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-keycloak"])
            self.assertIn("web-app-consumer#0", got)

    def test_an_include_selects_the_includer_and_the_rounds_deploying_it(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for role in ("svc-net-firewall", "svc-net-tor", "web-app-consumer"):
                _mk_app_role(root, role, role)
            off = {"enabled": False, "shared": False}
            on = {"enabled": True, "shared": True}
            _write_tasks(
                root,
                "svc-net-tor",
                [{"ansible.builtin.include_role": {"name": "svc-net-firewall"}}],
            )
            dump_yaml(
                root / "roles" / "svc-net-tor" / ROLE_FILE_META_VARIANTS, [{}, {}]
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_SERVICES,
                {"consumer": {}, "tor": on},
            )
            dump_yaml(
                root / "roles" / "web-app-consumer" / ROLE_FILE_META_VARIANTS,
                [{"services": {"tor": on}}, {"services": {"tor": off}}],
            )

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["svc-net-firewall"])
            self.assertEqual(
                got, ["svc-net-firewall", "svc-net-tor", "web-app-consumer#0"]
            )

    def test_an_include_gated_on_the_included_roles_group_adds_nothing(self) -> None:
        gate = "'web-app-openwebui' in group_names"
        include = {
            "ansible.builtin.include_role": {
                "name": "web-app-openwebui",
                "tasks_from": "utils/refresh_model_grants.yml",
            }
        }
        shapes = {
            "own when": [{**include, "when": [gate, "flag | bool"]}],
            "enclosing block": [{"block": [include], "when": gate}],
        }
        for label, tasks in shapes.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                for role in ("web-app-openwebui", "svc-ai-litellm"):
                    _mk_app_role(root, role, role)
                _write_tasks(root, "svc-ai-litellm", tasks)

                with patch.object(repo_paths, "PROJECT_ROOT", root):
                    got = affected_main.affected_selection(["web-app-openwebui"])
                self.assertEqual(got, ["web-app-openwebui"])

    def test_includes_chain_transitively(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for role in ("dsk-a", "dsk-b", "dsk-c", "dsk-d"):
                _mk_app_role(root, role, role)
            _write_tasks(root, "dsk-b", [{"include_role": {"name": "dsk-a"}}])
            _write_tasks(root, "dsk-c", [{"block": [{"import_role": "dsk-b"}]}])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["dsk-a"])
            self.assertEqual(got, ["dsk-a", "dsk-b", "dsk-c"])

    def test_a_seed_keeps_every_variant_of_its_own_role(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "web-app-keycloak", "keycloak")
            _mk_app_role(root, "web-app-consumer", "consumer")
            _write_sso_consumer(root, "web-app-consumer", [True, False])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                got = affected_main.affected_selection(["web-app-consumer"])
            self.assertEqual(got, ["web-app-consumer"])

    def test_unknown_role_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "leaf", "leaf")
            with (
                patch.object(repo_paths, "PROJECT_ROOT", root),
                self.assertRaises(SystemExit),
            ):
                affected_main.affected_roles(["does-not-exist"])

    def test_non_modellable_seed_exits_with_sentinel_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_non_app_role(root, "sys-helper")
            _mk_app_role(root, "consumer", "consumer")

            with (
                patch.object(repo_paths, "PROJECT_ROOT", root),
                patch.object(files, "PROJECT_ROOT", root),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    affected_main.affected_roles(["sys-helper"])
                self.assertEqual(
                    ctx.exception.code,
                    affected_main.EXIT_NON_MODELLABLE_SEED,
                )

    def test_a_non_app_seed_behind_run_after_is_still_non_modellable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_non_app_role(root, "sys-helper")
            _mk_app_role(root, "consumer", "consumer")
            _write_run_after(root, "consumer", ["sys-helper"])

            with (
                patch.object(repo_paths, "PROJECT_ROOT", root),
                patch.object(files, "PROJECT_ROOT", root),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    affected_main.affected_roles(["sys-helper"])
                self.assertEqual(
                    ctx.exception.code,
                    affected_main.EXIT_NON_MODELLABLE_SEED,
                )

    def test_a_non_app_seed_selects_its_applications_and_their_consumers(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_non_app_role(root, "sys-helper")
            for role in ("dev-core", "dev-python", "web-app-other"):
                _mk_app_role(root, role, role)
            _write_tasks(root, "dev-core", [{"include_role": {"name": "sys-helper"}}])
            _write_dependencies(root, "dev-python", ["dev-core"])

            with (
                patch.object(repo_paths, "PROJECT_ROOT", root),
                patch.object(files, "PROJECT_ROOT", root),
            ):
                got = affected_main.affected_selection(["sys-helper"])
            self.assertEqual(got, ["dev-core", "dev-python"])

    def test_main_prints_space_separated_sorted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, "leaf", "leaf")
            _mk_app_role(root, "consumer", "consumer")
            _write_dependencies(root, "consumer", ["leaf"])

            with patch.object(repo_paths, "PROJECT_ROOT", root):
                buf = io.StringIO()
                with (
                    redirect_stdout(buf),
                    patch(
                        "sys.argv",
                        ["prog", "--changed-roles", "leaf"],
                    ),
                ):
                    affected_main.main()
                self.assertEqual(buf.getvalue().strip(), "consumer leaf")


if __name__ == "__main__":
    unittest.main()
