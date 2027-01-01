# covers: default.env roles/**
"""Unit tests for `utils.cleanup.nginx_vhosts`."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from utils.cache.yaml import _reset_cache_for_tests, dump_yaml
from utils.cleanup import nginx_vhosts as mod
from utils.cleanup.nginx_vhosts import (
    iter_vhost_files_for_entity,
    main,
    purge_vhost_files_for_entities,
)
from utils.domains.default_primary import default_domain_primary
from utils.roles.categories import categories_file
from utils.roles.mapping import ROLE_FILE_META_DOMAINS, ROLE_FILE_VARS_MAIN

DOMAIN_PRIMARY = default_domain_primary()


class NginxVhostsTestBase(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self.tmp = Path(tempfile.mkdtemp(prefix="nginx_vhosts_test_"))

        self.roles_dir = self.tmp / "roles"
        self.roles_dir.mkdir(parents=True, exist_ok=True)
        dump_yaml(
            categories_file(self.tmp),
            {
                "roles": {
                    "web": {
                        "app": {"title": "Applications", "invokable": True},
                        "svc": {"title": "Services", "invokable": True},
                    }
                }
            },
        )

        self.nginx_dir = self.tmp / "etc-nginx"
        self.servers_dir = self.nginx_dir / "conf.d" / "servers"
        (self.servers_dir / "http").mkdir(parents=True, exist_ok=True)
        (self.servers_dir / "https").mkdir(parents=True, exist_ok=True)

        root = patch("utils.roles.categories.PROJECT_ROOT", self.tmp)
        root.start()
        self.addCleanup(root.stop)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _mk_role(
        self,
        name: str,
        *,
        application_id: str,
        canonical: list[str],
        aliases: list[str] | None = None,
    ) -> None:
        rd = self.roles_dir / name
        (rd / "vars").mkdir(parents=True, exist_ok=True)
        (rd / "meta").mkdir(parents=True, exist_ok=True)
        dump_yaml(rd / ROLE_FILE_VARS_MAIN, {"application_id": application_id})
        domains_block: dict = {"canonical": canonical}
        if aliases is not None:
            domains_block["aliases"] = aliases
        dump_yaml(
            rd / ROLE_FILE_META_DOMAINS,
            domains_block,
        )

    def _touch_vhost(self, domain: str, protocol: str = "https") -> Path:
        f = self.servers_dir / protocol / f"{domain}.conf"
        f.write_text("# fake vhost\n", encoding="utf-8")
        return f


class TestIterVhostFiles(NginxVhostsTestBase, unittest.TestCase):
    def test_yields_existing_files_only(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        existing = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")

        got = list(
            iter_vhost_files_for_entity(
                "matomo",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, [existing])

    def test_includes_aliases(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
            aliases=[f"stats.{DOMAIN_PRIMARY}"],
        )
        f1 = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")
        f2 = self._touch_vhost(f"stats.{DOMAIN_PRIMARY}", "https")

        got = sorted(
            iter_vhost_files_for_entity(
                "matomo",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, sorted([f1, f2]))

    def test_a_web_role_without_declared_domains_is_found_by_its_default(self) -> None:
        self._mk_role("web-svc-menu", application_id="web-svc-menu", canonical=[])
        (self.roles_dir / "web-svc-menu" / ROLE_FILE_META_DOMAINS).unlink()
        own = self._touch_vhost(f"menu.{DOMAIN_PRIMARY}", "https")

        got = list(
            iter_vhost_files_for_entity(
                "menu",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, [own])

    def test_unknown_entity_is_empty(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")

        got = list(
            iter_vhost_files_for_entity(
                "no-such-entity",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, [])

    def test_yields_www_redirect_variant(self) -> None:
        self._mk_role(
            "web-svc-cdn",
            application_id="web-svc-cdn",
            canonical=[f"cdn.{DOMAIN_PRIMARY}"],
        )
        bare = self._touch_vhost(f"cdn.{DOMAIN_PRIMARY}", "https")
        redirect = self._touch_vhost(f"www.cdn.{DOMAIN_PRIMARY}", "https")

        got = sorted(
            iter_vhost_files_for_entity(
                "cdn",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, sorted([bare, redirect]))

    def test_www_prefixed_domain_not_double_prefixed(self) -> None:
        self._mk_role(
            "web-opt-rdr-www",
            application_id="web-opt-rdr-www",
            canonical=[f"www.w3redirect.{DOMAIN_PRIMARY}"],
        )
        existing = self._touch_vhost(f"www.w3redirect.{DOMAIN_PRIMARY}", "https")
        self._touch_vhost(f"www.www.w3redirect.{DOMAIN_PRIMARY}", "https")

        got = list(
            iter_vhost_files_for_entity(
                "opt-rdr-www",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(got, [existing])


class TestPurgeVhostFiles(NginxVhostsTestBase, unittest.TestCase):
    def test_removes_only_matching_vhosts(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        self._mk_role(
            "web-app-dashboard",
            application_id="web-app-dashboard",
            canonical=[f"dashboard.{DOMAIN_PRIMARY}"],
        )

        matomo_https = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")
        dashboard_https = self._touch_vhost(f"dashboard.{DOMAIN_PRIMARY}", "https")
        unrelated = self._touch_vhost(f"unrelated.{DOMAIN_PRIMARY}", "https")

        removed = purge_vhost_files_for_entities(
            ["dashboard"],
            nginx_dir=self.nginx_dir,
            domain_primary=DOMAIN_PRIMARY,
            roles_dir=self.roles_dir,
        )

        self.assertEqual(removed, [dashboard_https])
        self.assertFalse(dashboard_https.exists())
        self.assertTrue(matomo_https.exists())
        self.assertTrue(unrelated.exists())

    def test_no_match_returns_empty(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )

        removed = purge_vhost_files_for_entities(
            ["matomo"],
            nginx_dir=self.nginx_dir,
            domain_primary=DOMAIN_PRIMARY,
            roles_dir=self.roles_dir,
        )
        self.assertEqual(removed, [])

    def test_removes_www_redirect_variant(self) -> None:
        self._mk_role(
            "web-svc-cdn",
            application_id="web-svc-cdn",
            canonical=[f"cdn.{DOMAIN_PRIMARY}"],
        )
        bare = self._touch_vhost(f"cdn.{DOMAIN_PRIMARY}", "https")
        redirect = self._touch_vhost(f"www.cdn.{DOMAIN_PRIMARY}", "https")
        unrelated = self._touch_vhost(f"www.unrelated.{DOMAIN_PRIMARY}", "https")

        removed = sorted(
            purge_vhost_files_for_entities(
                ["cdn"],
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )

        self.assertEqual(removed, sorted([bare, redirect]))
        self.assertFalse(bare.exists())
        self.assertFalse(redirect.exists())
        self.assertTrue(unrelated.exists())

    def test_multiple_entities_in_one_call(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        self._mk_role(
            "web-app-dashboard",
            application_id="web-app-dashboard",
            canonical=[f"dashboard.{DOMAIN_PRIMARY}"],
        )

        matomo_https = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")
        dashboard_https = self._touch_vhost(f"dashboard.{DOMAIN_PRIMARY}", "https")

        removed = sorted(
            purge_vhost_files_for_entities(
                ["matomo", "dashboard"],
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertEqual(removed, sorted([matomo_https, dashboard_https]))
        self.assertFalse(matomo_https.exists())
        self.assertFalse(dashboard_https.exists())


class TestMainShim(NginxVhostsTestBase, unittest.TestCase):
    def test_no_argv_prints_usage_and_returns_2(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            rc = main([])
        self.assertEqual(rc, 2)
        self.assertIn("usage:", stderr.getvalue())

    def test_main_reports_noop_when_nothing_to_remove(self) -> None:
        """With no roles and no vhost files, main still returns 0 and says so."""
        stdout = io.StringIO()
        with patch.object(mod, "ROLES_DIR", self.roles_dir), redirect_stdout(stdout):
            rc = main(["nonexistent"])
        self.assertEqual(rc, 0)
        self.assertIn("No nginx vhost files to remove", stdout.getvalue())

    def test_candidates_lists_absent_paths_and_removes_nothing(self) -> None:
        self._mk_role(
            "web-app-matomo",
            application_id="web-app-matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        existing = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")
        stdout = io.StringIO()
        with (
            patch.object(mod, "ROLES_DIR", self.roles_dir),
            patch.dict(
                os.environ,
                {"NGINX_DIR": str(self.nginx_dir), "DOMAIN": DOMAIN_PRIMARY},
            ),
            redirect_stdout(stdout),
        ):
            rc = main(["--candidates", "matomo"])
        self.assertEqual(rc, 0)
        printed = stdout.getvalue().splitlines()
        self.assertIn(str(existing), printed)
        self.assertIn(
            str(self.servers_dir / "http" / f"www.matomo.{DOMAIN_PRIMARY}.conf"),
            printed,
        )
        self.assertTrue(existing.exists())

    def test_candidates_without_an_entity_prints_usage(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            rc = main(["--candidates"])
        self.assertEqual(rc, 2)
        self.assertIn("usage:", stderr.getvalue())


class TestOnionVhostVariant(NginxVhostsTestBase, unittest.TestCase):
    ONION = "abc123def456ghij789klmno000pqrstuvwx111yz222abc333def444gh.onion"

    def _write_node_onion(self, address: str) -> None:
        from utils.tor_onion import identity_hs_dir

        hs = identity_hs_dir(self.roles_dir.parent)
        hs.mkdir(parents=True, exist_ok=True)
        (hs / "hostname").write_text(address + "\n", encoding="ascii")

    def test_onion_vhost_included_when_node_onion_set(self):
        self._mk_role(
            "web-app-matomo",
            application_id="matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        clearnet = self._touch_vhost(f"matomo.{DOMAIN_PRIMARY}", "https")
        onion = self._touch_vhost(f"matomo.{self.ONION}", "http")
        self._write_node_onion(self.ONION)
        found = set(
            iter_vhost_files_for_entity(
                "matomo",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertIn(clearnet, found)
        self.assertIn(onion, found)

    def test_onion_vhost_ignored_when_node_onion_unset(self):
        self._mk_role(
            "web-app-matomo",
            application_id="matomo",
            canonical=[f"matomo.{DOMAIN_PRIMARY}"],
        )
        onion = self._touch_vhost(f"matomo.{self.ONION}", "http")
        found = set(
            iter_vhost_files_for_entity(
                "matomo",
                nginx_dir=self.nginx_dir,
                domain_primary=DOMAIN_PRIMARY,
                roles_dir=self.roles_dir,
            )
        )
        self.assertNotIn(onion, found)


class TestResolveDomainPrimary(unittest.TestCase):
    """Domain precedence: explicit arg > DOMAIN > INFINITO_DOMAIN > default.

    The INFINITO_DOMAIN fallback keeps the vhost purge correct on nodes whose
    domain differs from the default (e.g. a .onion node), where DOMAIN is unset
    but INFINITO_DOMAIN carries the real DOMAIN_PRIMARY.
    """

    def test_explicit_arg_wins(self) -> None:
        with patch.dict(os.environ, {"DOMAIN": "x", "INFINITO_DOMAIN": "y"}):
            self.assertEqual(mod._resolve_domain_primary("explicit"), "explicit")

    def test_domain_env_preferred(self) -> None:
        with patch.dict(
            os.environ, {"DOMAIN": "a.example", "INFINITO_DOMAIN": "b.onion"}
        ):
            self.assertEqual(mod._resolve_domain_primary(None), "a.example")

    def test_falls_back_to_infinito_domain(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "DOMAIN"}
        env["INFINITO_DOMAIN"] = "node.onion"
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(mod._resolve_domain_primary(None), "node.onion")

    def test_default_when_nothing_set(self) -> None:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DOMAIN", "INFINITO_DOMAIN")
        }
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(mod._resolve_domain_primary(None), DOMAIN_PRIMARY)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
