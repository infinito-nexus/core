# covers: ansible.cfg meta/categories.yml meta/distros.yml plugins/filter/** plugins/lookup/** roles/** utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/hosts.py utils/cache/records.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/networks/infra.py utils/networks/instances.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/lifecycle.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py
# nocheck: comments-valid  explanatory WHY-comments predate the stricter lint
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from ansible.errors import AnsibleError

from plugins.lookup.applications import LookupModule as ApplicationsLookup
from plugins.lookup.email import RESOLUTION_ORDER, LookupModule, provider_view_carrier
from utils.cache import applications as cache_applications
from utils.cache import base as cache_base
from utils.cache import tokens as cache_tokens
from utils.cache.carrier import APPLICATIONS_RENDERED_FACT, PROVIDER_VIEW_RENDERED_FACT
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_DOMAINS,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
)


def _write_role_config(base_dir: Path, role_name: str, payload: dict) -> None:
    config_path = base_dir / "roles" / role_name / ROLE_FILE_META_SERVICES
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(dump_yaml_str(payload), encoding="utf-8")


class TestEmailLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        _reset_cache_for_tests()
        cls.addClassCleanup(_reset_cache_for_tests)

    def setUp(self) -> None:
        cache_base._reset()
        self.lookup = LookupModule()
        self.lookup._templar = None
        self._cwd = str(Path.cwd())
        self._tmpdir = tempfile.TemporaryDirectory()
        self._tmp = Path(self._tmpdir.name)
        (self._tmp / "roles").mkdir(parents=True, exist_ok=True)
        os.chdir(self._tmp)
        self._tokens_store_patcher = patch.object(
            cache_tokens, "load_store_users", return_value={}
        )
        self._tokens_store_patcher.start()

    def tearDown(self) -> None:
        self._tokens_store_patcher.stop()
        os.chdir(self._cwd)
        self._tmpdir.cleanup()

    def test_returns_plugin_defaults_when_no_vars(self) -> None:
        result = self.lookup.run([], variables={"inventory_hostname": "host1"})[0]
        self.assertTrue(result["enabled"])
        self.assertEqual(result["host"], "localhost")
        self.assertEqual(result["port"], 25)
        self.assertEqual(result["from"], "root@host1.localdomain")
        self.assertEqual(result["username"], "root@host1.localdomain")
        self.assertEqual(result["password"], "")
        self.assertFalse(result["tls"])
        self.assertFalse(result["auth"])
        self.assertTrue(result["smtp"])

    def test_host_is_localhost_when_not_external_under_tls(self) -> None:
        result = self.lookup.run(
            [],
            variables={"inventory_hostname": "host1", "TLS_ENABLED": True},
        )[0]
        self.assertEqual(result["host"], "localhost")
        self.assertFalse(result["auth"])
        self.assertFalse(result["tls"])

    def test_keys_are_lowercased_without_prefix(self) -> None:
        result = self.lookup.run([], variables={})[0]
        for key in result:
            self.assertFalse(key.startswith("SYSTEM_EMAIL_"))
            self.assertEqual(key, key.lower())

    def test_group_var_overrides_plugin_default(self) -> None:
        variables = {
            "SYSTEM_EMAIL_HOST": "smtp.example.org",
            "SYSTEM_EMAIL_PORT": 465,
            "SYSTEM_EMAIL_TLS": True,
            "inventory_hostname": "host1",
        }
        result = self.lookup.run([], variables=variables)[0]
        self.assertEqual(result["host"], "smtp.example.org")
        self.assertEqual(result["port"], 465)
        self.assertTrue(result["tls"])
        self.assertEqual(result["from"], "root@host1.localdomain")

    def test_onion_domain_disables_tls_but_keeps_auth(self) -> None:
        """An onion mail host has no TLS certificate, so the relay speaks
        plaintext — Tor already encrypts the transport. AUTH must survive that:
        without credentials the message reaches Mailu unauthenticated with a
        local envelope sender, and rspamd's antispoof rule rejects it with
        554 5.7.1. Plaintext submission is port 587; 25 is the inbound MX and
        offers no AUTH at all."""
        variables = {
            "MAIL_PROVIDER": "web-app-mailu",
            "groups": {"web-app-mailu": ["host1"]},
            "SYSTEM_EMAIL_HOST": "mail.abc123.onion",
            "TLS_ENABLED": True,
            "DOMAIN_PRIMARY": "abc123.onion",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run([], variables=variables)[0]
        self.assertFalse(result["tls"])
        self.assertTrue(result["auth"])
        self.assertEqual(result["port"], 587)

    def test_clearnet_external_keeps_tls(self) -> None:
        variables = {
            "MAIL_PROVIDER": "web-app-mailu",
            "groups": {"web-app-mailu": ["host1"]},
            "SYSTEM_EMAIL_HOST": "mail.example.org",
            "TLS_ENABLED": True,
            "DOMAIN_PRIMARY": "example.org",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run([], variables=variables)[0]
        self.assertTrue(result["tls"])
        self.assertEqual(result["port"], 465)

    def test_the_axis_matrix_stays_where_it_was_measured(self) -> None:
        """Decoupling auth from tls may only move the two cases it was meant to.

        The clearnet default and the local relay must render byte-identically,
        or a change aimed at the onion has silently reached every deploy."""
        cases = [
            ("mail.example.org", True, True, {"tls": True, "auth": True, "port": 465}),
            (
                "mail.example.org",
                False,
                True,
                {"tls": False, "auth": True, "port": 587},
            ),
            ("mail.x.onion", True, True, {"tls": False, "auth": True, "port": 587}),
            (
                "mail.example.org",
                True,
                False,
                {"tls": False, "auth": False, "port": 25},
            ),
        ]
        for host, tls_enabled, external, expected in cases:
            with self.subTest(host=host, tls=tls_enabled, external=external):
                variables = {
                    "MAIL_PROVIDER": "web-app-mailu",
                    "groups": {"web-app-mailu": ["host1"]} if external else {},
                    "SYSTEM_EMAIL_HOST": host,
                    "TLS_ENABLED": tls_enabled,
                    "DOMAIN_PRIMARY": host.split(".", 1)[1],
                    "inventory_hostname": "host1",
                }
                result = self.lookup.run([], variables=variables)[0]
                for key, value in expected.items():
                    self.assertEqual(
                        bool(result[key]) if key != "port" else result[key], value
                    )

    def test_auth_mechanism_is_named_only_where_msmtp_would_refuse(self) -> None:
        """msmtp aborts with EX_UNAVAILABLE when it has to pick a mechanism
        itself on a cleartext link, so the onion relay needs PLAIN spelled out.
        The TLS and the no-relay cases must keep rendering on and off, or the
        change reaches deploys it was never meant to touch."""
        cases = [
            ("mail.example.org", True, True, "on"),
            ("mail.x.onion", True, True, "plain"),
            ("mail.example.org", True, False, "off"),
        ]
        for host, tls_enabled, external, expected in cases:
            with self.subTest(host=host, external=external):
                variables = {
                    "MAIL_PROVIDER": "web-app-mailu",
                    "groups": {"web-app-mailu": ["host1"]} if external else {},
                    "SYSTEM_EMAIL_HOST": host,
                    "TLS_ENABLED": tls_enabled,
                    "DOMAIN_PRIMARY": host.split(".", 1)[1],
                    "inventory_hostname": "host1",
                }
                result = self.lookup.run([], variables=variables)[0]
                self.assertEqual(result["auth_mechanism"], expected)

    def test_empty_string_falls_back_to_plugin_default(self) -> None:
        variables = {
            "SYSTEM_EMAIL_HOST": "",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run([], variables=variables)[0]
        self.assertEqual(result["host"], "localhost")

    def test_application_override_wins_over_defaults(self) -> None:
        # Per the file root of meta/services.yml IS the services map
        # (no `compose.services` envelope).
        _write_role_config(
            self._tmp,
            "web-app-x",
            {"email": {"host": "smtp.app.org", "port": 587}},
        )
        variables = {
            "SYSTEM_EMAIL_HOST": "smtp.global.org",
            "SYSTEM_EMAIL_PORT": 25,
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            ["web-app-x"],
            variables=variables,
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["host"], "smtp.app.org")
        self.assertEqual(result["port"], 587)
        self.assertEqual(result["from"], "root@host1.localdomain")

    def test_missing_application_returns_defaults(self) -> None:
        variables = {
            "SYSTEM_EMAIL_HOST": "smtp.global.org",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            ["web-app-unknown"],
            variables=variables,
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["host"], "smtp.global.org")

    def test_application_without_email_service_returns_defaults(self) -> None:
        _write_role_config(
            self._tmp,
            "web-app-nomail",
            {"logout": {"enabled": True}},
        )
        variables = {
            "SYSTEM_EMAIL_HOST": "smtp.global.org",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            ["web-app-nomail"],
            variables=variables,
            roles_dir=str(self._tmp / "roles"),
        )[0]
        self.assertEqual(result["host"], "smtp.global.org")

    def test_too_many_terms_raises(self) -> None:
        with self.assertRaises(AnsibleError):
            self.lookup.run(["a", "b"], variables={})

    def test_an_onion_relay_never_announces_starttls(self) -> None:
        # No CA issues a certificate for a .onion name, so a client that
        # verifies the peer can never complete the handshake -- Ruby's
        # Net::SMTP drops the mail after three silent retries. Tor already
        # carries the confidentiality, which is why `tls` is False here too.
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {"sso": {"enabled": True}},
        )
        variables = {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["web-app-mailprov", "web-app-keycloak"],
            "groups": {"web-app-mailprov": ["host1"], "web-app-keycloak": ["host1"]},
            "TLS_ENABLED": True,
            "SYSTEM_EMAIL_HOST": "mail." + "a" * 56 + ".onion",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles")
        )[0]
        self.assertFalse(result["start_tls"])
        self.assertFalse(result["tls"])

    def test_a_provider_behind_sso_keeps_authenticated_submission(self) -> None:
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {"sso": {"enabled": True}},
        )
        variables = {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["web-app-mailprov", "web-app-keycloak"],
            "groups": {"web-app-mailprov": ["host1"], "web-app-keycloak": ["host1"]},
            "TLS_ENABLED": True,
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles")
        )[0]
        self.assertEqual(result["port"], 465)
        self.assertTrue(result["auth"])
        self.assertEqual(result["auth_mechanism"], "on")
        self.assertFalse(result["start_tls"])

    def test_a_provider_without_plaintext_submission_falls_back_to_its_mx(
        self,
    ) -> None:
        """Stalwart's default config binds the implicit-TLS client ports and the
        MX, never 587, so the onion path (which drops TLS) has no submission
        listener to reach. The port follows what the provider declares, and AUTH
        drops with it: an MX offers none, and announcing it aborts msmtp with
        EX_UNAVAILABLE before a message is ever sent."""
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {"mailprov": {"ports": {"public": {"smtp": 25, "smtps": 465}}}},
        )
        variables = {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["web-app-mailprov"],
            "groups": {"web-app-mailprov": ["host1"]},
            "SYSTEM_EMAIL_HOST": "mail.x.onion",
            "TLS_ENABLED": True,
            "DOMAIN_PRIMARY": "x.onion",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles")
        )[0]
        self.assertFalse(result["tls"])
        self.assertEqual(result["port"], 25)
        self.assertFalse(result["auth"])
        self.assertEqual(result["auth_mechanism"], "off")

    def test_a_provider_declaring_submission_keeps_the_authenticated_path(
        self,
    ) -> None:
        """Mailu binds 587, so the same onion target stays on plaintext
        submission with AUTH PLAIN. The MX fallback above must not reach a
        provider that declares a submission listener."""
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {
                "mailprov": {
                    "ports": {"public": {"smtp": 25, "smtps": 465, "submission": 587}}
                }
            },
        )
        variables = {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["web-app-mailprov"],
            "groups": {"web-app-mailprov": ["host1"]},
            "SYSTEM_EMAIL_HOST": "mail.x.onion",
            "TLS_ENABLED": True,
            "DOMAIN_PRIMARY": "x.onion",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles")
        )[0]
        self.assertFalse(result["tls"])
        self.assertEqual(result["port"], 587)
        self.assertTrue(result["auth"])
        self.assertEqual(result["auth_mechanism"], "plain")

    def _seed_internal_submission(self, *, consumer_shared: bool) -> str:
        """
        Args:
            consumer_shared: the consumer's ``services.email.shared`` flag.

        Returns:
            The roles directory.
        """
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {
                "mailprov": {
                    "shared": True,
                    "covers": ["email"],
                    "ports": {
                        "public": {"smtp": 25, "smtps": 465},
                        "internal": {"smtp": 25, "smtps": 465, "submission": 587},
                    },
                },
                "email": {"enabled": True, "shared": True},
            },
        )
        networks = self._tmp / "roles" / "web-app-mailprov" / ROLE_FILE_META_NETWORKS
        networks.write_text(
            dump_yaml_str(
                {
                    "overlay": {
                        "modes": ["compose", "swarm"],
                        "topology": "shared_net",
                        "consumer": {"key": "email"},
                    }
                }
            ),
            encoding="utf-8",
        )
        _write_role_config(
            self._tmp,
            "web-app-x",
            {"email": {"enabled": True, "shared": consumer_shared}},
        )
        return str(self._tmp / "roles")

    def _internal_variables(self, host: str, tls_enabled: bool) -> dict:
        return {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["web-app-mailprov", "web-app-x"],
            "groups": {"web-app-mailprov": ["host1"]},
            "SYSTEM_EMAIL_HOST": host,
            "TLS_ENABLED": tls_enabled,
            "DOMAIN_PRIMARY": host.split(".", 1)[1],
            "inventory_hostname": "host1",
        }

    def _assert_each_key_matches_the_full_run(
        self, variables: dict, roles_dir: str, keys
    ) -> dict:
        full = self.lookup.run(["web-app-x"], variables=variables, roles_dir=roles_dir)[
            0
        ]
        for short_key in keys:
            with self.subTest(key=short_key):
                value = self.lookup.run(
                    ["web-app-x"],
                    variables=variables,
                    roles_dir=roles_dir,
                    key=short_key,
                )[0]
                self.assertEqual(value, full[short_key])
        return full

    def test_a_network_member_submits_to_the_provider_service_on_tls_off(
        self,
    ) -> None:
        roles_dir = self._seed_internal_submission(consumer_shared=True)
        for host, tls_enabled in (("mail.x.onion", True), ("mail.x.test", False)):
            with self.subTest(host=host, tls=tls_enabled):
                result = self.lookup.run(
                    ["web-app-x"],
                    variables=self._internal_variables(host, tls_enabled),
                    roles_dir=roles_dir,
                )[0]
                self.assertEqual(result["host"], "mailprov")
                self.assertEqual(result["port"], 587)
                self.assertTrue(result["auth"])
                self.assertEqual(result["auth_mechanism"], "plain")
                self.assertFalse(result["tls"])
                self.assertFalse(result["start_tls"])

    def test_a_network_member_never_falls_back_to_the_mx(self) -> None:
        roles_dir = self._seed_internal_submission(consumer_shared=True)
        variables = self._internal_variables("mail.x.onion", True)

        member = self.lookup.run(
            ["web-app-x"], variables=variables, roles_dir=roles_dir
        )[0]
        host_level = self.lookup.run([], variables=variables, roles_dir=roles_dir)[0]

        self.assertEqual((host_level["port"], host_level["auth"]), (25, False))
        self.assertNotEqual((member["port"], member["auth"]), (25, False))
        self.assertNotEqual(member["host"], host_level["host"])

    def test_a_network_member_keeps_smtps_when_tls_is_on(self) -> None:
        roles_dir = self._seed_internal_submission(consumer_shared=True)
        result = self.lookup.run(
            ["web-app-x"],
            variables=self._internal_variables("mail.x.test", True),
            roles_dir=roles_dir,
        )[0]
        self.assertEqual(result["host"], "mail.x.test")
        self.assertEqual(result["port"], 465)
        self.assertTrue(result["tls"])
        self.assertTrue(result["auth"])
        self.assertEqual(result["auth_mechanism"], "on")

    def test_the_internal_endpoint_needs_membership_of_the_provider_network(
        self,
    ) -> None:
        roles_dir = self._seed_internal_submission(consumer_shared=False)
        variables = self._internal_variables("mail.x.onion", True)
        for application_id in ("web-app-x", "web-app-mailprov"):
            with self.subTest(application_id=application_id):
                result = self.lookup.run(
                    [application_id], variables=variables, roles_dir=roles_dir
                )[0]
                self.assertEqual(result["host"], "mail.x.onion")
                self.assertEqual(result["port"], 25)

    def test_key_returns_the_internal_endpoint_the_full_mapping_carries(
        self,
    ) -> None:
        roles_dir = self._seed_internal_submission(consumer_shared=True)
        variables = self._internal_variables("mail.x.onion", True)
        self._assert_each_key_matches_the_full_run(
            variables, roles_dir, RESOLUTION_ORDER
        )

    def test_computed_defaults_are_templated(self) -> None:
        self.lookup._templar = _DummyTemplar(
            {"DOMAIN_PRIMARY_RESOLVED": "mail.example.org"}
        )
        variables = {
            "DOMAIN_PRIMARY": "{{ DOMAIN_PRIMARY_RESOLVED }}",
            "inventory_hostname": "host1",
        }
        result = self.lookup.run([], variables=variables)[0]
        self.assertEqual(result["domain"], "mail.example.org")

    def test_key_returns_the_value_the_full_mapping_carries(self) -> None:
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {
                "mailprov": {
                    "ports": {"public": {"smtp": 25, "smtps": 465, "submission": 587}}
                }
            },
        )
        cases = (
            {"inventory_hostname": "host1"},
            {"inventory_hostname": "host1", "TLS_ENABLED": True},
            {
                "SYSTEM_EMAIL_HOST": "smtp.example.org",
                "SYSTEM_EMAIL_PORT": 465,
                "SYSTEM_EMAIL_TLS": True,
                "SYSTEM_EMAIL_TIMEOUT": "45",
                "inventory_hostname": "host1",
            },
            {
                "MAIL_PROVIDER": "web-app-mailprov",
                "group_names": ["web-app-mailprov"],
                "groups": {"web-app-mailprov": ["host1"]},
                "SYSTEM_EMAIL_HOST": "mail.x.onion",
                "TLS_ENABLED": True,
                "DOMAIN_PRIMARY": "x.onion",
                "inventory_hostname": "host1",
            },
        )
        roles_dir = str(self._tmp / "roles")
        for variables in cases:
            full = self.lookup.run([], variables=variables, roles_dir=roles_dir)[0]
            for short_key in RESOLUTION_ORDER:
                with self.subTest(variables=variables, key=short_key):
                    value = self.lookup.run(
                        [], variables=variables, roles_dir=roles_dir, key=short_key
                    )[0]
                    self.assertEqual(value, full[short_key])

    def test_key_applies_the_application_override(self) -> None:
        _write_role_config(
            self._tmp,
            "web-app-x",
            {"email": {"HOST": "smtp.app.org", "port": 587}},
        )
        variables = {
            "SYSTEM_EMAIL_HOST": "smtp.global.org",
            "SYSTEM_EMAIL_PORT": 25,
            "inventory_hostname": "host1",
        }
        roles_dir = str(self._tmp / "roles")
        full = self._assert_each_key_matches_the_full_run(
            variables, roles_dir, ("host", "port", "external", "from")
        )
        self.assertEqual(full["host"], "smtp.app.org")
        self.assertEqual(full["port"], 587)

    def test_unknown_key_raises(self) -> None:
        with self.assertRaises(AnsibleError):
            self.lookup.run([], variables={}, key="externl")


class TestProviderOnionIsClusterWide(unittest.TestCase):
    """In swarm only the manager is in svc-net-tor, so a worker renders the
    provider's clearnet name while the provider (onion-primary on the
    manager) never deployed a certificate for it. TLS must follow the
    provider host's view, not the worker's."""

    ONION = "a" * 56 + ".onion"
    TOR_ON = "{{ 'svc-net-tor' in group_names }}"
    STALWART_PORTS: ClassVar[dict[str, int]] = {"smtp": 25, "smtps": 465}
    MAILU_PORTS: ClassVar[dict[str, int]] = {
        "smtp": 25,
        "smtps": 465,
        "submission": 587,
    }

    @classmethod
    def setUpClass(cls) -> None:
        _reset_cache_for_tests()
        cls.addClassCleanup(_reset_cache_for_tests)

    def setUp(self) -> None:
        from ansible.parsing.dataloader import DataLoader
        from ansible.template import Templar

        cache_base._reset()
        _reset_cache_for_tests()
        self.lookup = LookupModule()
        self.lookup._templar = Templar(loader=DataLoader(), variables={})
        self._cwd = str(Path.cwd())
        self._tmpdir = tempfile.TemporaryDirectory()
        self._tmp = Path(self._tmpdir.name)
        (self._tmp / "roles").mkdir(parents=True, exist_ok=True)
        os.chdir(self._tmp)
        self._tokens_store_patcher = patch.object(
            cache_tokens, "load_store_users", return_value={}
        )
        self._tokens_store_patcher.start()

    def tearDown(self) -> None:
        self._tokens_store_patcher.stop()
        os.chdir(self._cwd)
        self._tmpdir.cleanup()

    def _seed(self, *, ports, node=None, provider_tor=None) -> None:
        """Write the tor provider and the mail provider roles.

        Args:
            ports: the mail provider's published SMTP ports.
            node: svc-net-tor's node onion; defaults to ``ONION``.
            provider_tor: the mail provider's ``tor`` block; defaults to
                enabled on svc-net-tor hosts.
        """
        _write_role_config(
            self._tmp,
            "svc-net-tor",
            {
                "tor": {
                    "enabled": True,
                    "shared": True,
                    "node": self.ONION if node is None else node,
                }
            },
        )
        _write_role_config(
            self._tmp,
            "web-app-mailprov",
            {
                "mailprov": {"ports": {"public": ports}},
                "tor": provider_tor or {"enabled": self.TOR_ON},
            },
        )
        domains = self._tmp / "roles" / "web-app-mailprov" / ROLE_FILE_META_DOMAINS
        domains.write_text(
            dump_yaml_str({"canonical": {"mail": "mail.x.test"}, "aliases": []}),
            encoding="utf-8",
        )

    def _worker(self, *, tor_hosts=("mgr",), network_mode="") -> dict:
        manager = {"group_names": ["web-app-mailprov", "svc-net-tor"]}
        if network_mode:
            manager["NETWORK_MODE"] = network_mode
        return {
            "MAIL_PROVIDER": "web-app-mailprov",
            "group_names": ["svc-swarm-node"],
            "groups": {
                "web-app-mailprov": ["mgr"],
                "svc-net-tor": list(tor_hosts),
            },
            "hostvars": {
                "mgr": manager,
                "other": {"group_names": ["svc-net-tor"]},
            },
            "SYSTEM_EMAIL_HOST": "mail.x.test",
            "TLS_ENABLED": True,
            "DOMAIN_PRIMARY": "x.test",
            "inventory_hostname": "wrk",
        }

    def _run(self, variables: dict) -> dict:
        return self.lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles")
        )[0]

    def test_worker_of_an_onion_stalwart_drops_tls_and_auth(self) -> None:
        self._seed(ports=self.STALWART_PORTS)

        result = self._run(self._worker(network_mode="tor"))

        self.assertFalse(result["tls"])
        self.assertFalse(result["start_tls"])
        self.assertFalse(result["auth"])
        self.assertEqual(result["port"], 25)

    def test_worker_of_an_onion_mailu_keeps_plain_submission(self) -> None:
        self._seed(ports=self.MAILU_PORTS)

        result = self._run(self._worker(network_mode="tor"))

        self.assertFalse(result["tls"])
        self.assertEqual(result["port"], 587)
        self.assertTrue(result["auth"])
        self.assertEqual(result["auth_mechanism"], "plain")

    def test_worker_key_lookup_skips_the_provider_onion_probe(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        variables = self._worker(network_mode="tor")
        roles_dir = str(self._tmp / "roles")

        with patch.object(
            LookupModule, "_provider_onion_primary", return_value=True
        ) as probe:
            external = self.lookup.run(
                [], variables=variables, roles_dir=roles_dir, key="external"
            )[0]
            timeout = self.lookup.run(
                [], variables=variables, roles_dir=roles_dir, key="timeout"
            )[0]
            probe.assert_not_called()
            full = self._run(variables)
            probe.assert_called()

        self.assertIs(external, True)
        self.assertEqual(external, full["external"])
        self.assertEqual(timeout, full["timeout"])

    def test_tor_on_another_host_keeps_tls(self) -> None:
        self._seed(ports=self.STALWART_PORTS)

        result = self._run(self._worker(tor_hosts=("other",)))

        self.assertTrue(result["tls"])
        self.assertEqual(result["port"], 465)

    def test_dual_stack_provider_keeps_tls(self) -> None:
        self._seed(ports=self.STALWART_PORTS)

        result = self._run(self._worker())

        self.assertTrue(result["tls"])

    def test_empty_tor_node_keeps_tls(self) -> None:
        self._seed(ports=self.STALWART_PORTS, node="")

        result = self._run(self._worker())

        self.assertTrue(result["tls"])

    def _park(self, variables: dict) -> dict:
        lookup = ApplicationsLookup()
        lookup._templar = self.lookup._templar
        return lookup.run(
            [], variables=variables, roles_dir=str(self._tmp / "roles"), carrier=True
        )[0]

    def _provider_view(self, worker: dict, **overrides) -> dict:
        manager = worker["hostvars"]["mgr"]
        view = dict(worker, inventory_hostname="mgr")
        view["group_names"] = manager["group_names"]
        if manager.get("NETWORK_MODE"):
            view["NETWORK_MODE"] = manager["NETWORK_MODE"]
        view.update(overrides)
        return view

    def _worker_with_carrier(self) -> dict:
        worker = self._worker(network_mode="tor")
        worker[APPLICATIONS_RENDERED_FACT] = self._park(worker)
        return worker

    def _run_counting_renders(self, worker: dict) -> tuple[dict, int]:
        """Run the lookup and count the applications payload renders.

        Args:
            worker: the variables the lookup runs with.

        Returns:
            The lookup result and how often the payload rendered. A payload
            render renders every application once, so the renders of the
            mail provider's own entry count the payload renders.
        """
        _reset_cache_for_tests()
        with patch.object(
            cache_applications,
            "_render_with_templar",
            wraps=cache_applications._render_with_templar,
        ) as render:
            result = self._run(worker)
        provider = worker["MAIL_PROVIDER"]
        payload_renders = sum(
            call.kwargs["variables"].get("application_id") == provider
            for call in render.call_args_list
        )
        return result, payload_renders

    def test_worker_reads_the_provider_view_from_the_provider_carrier(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._worker_with_carrier()
        expected, baseline_renders = self._run_counting_renders(worker)
        worker["hostvars"]["mgr"][APPLICATIONS_RENDERED_FACT] = self._park(
            self._provider_view(worker)
        )

        result, renders = self._run_counting_renders(worker)

        self.assertEqual(baseline_renders, 1)
        self.assertEqual(renders, 0)
        self.assertEqual(result, expected)

    def test_worker_renders_when_the_provider_carrier_key_differs(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._worker_with_carrier()
        expected, _ = self._run_counting_renders(worker)
        worker["hostvars"]["mgr"][APPLICATIONS_RENDERED_FACT] = self._park(
            self._provider_view(worker, group_names=["web-app-mailprov"])
        )

        result, renders = self._run_counting_renders(worker)

        self.assertGreater(renders, 0)
        self.assertEqual(result, expected)
        self.assertFalse(result["tls"])

    def test_worker_reads_the_provider_carrier_untemplated(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._worker_with_carrier()
        expected, _ = self._run_counting_renders(worker)
        raw = {
            "mgr": dict(
                worker["hostvars"]["mgr"],
                **{APPLICATIONS_RENDERED_FACT: self._park(self._provider_view(worker))},
            )
        }
        worker["hostvars"] = _RawGetHostvars(worker["hostvars"], raw)

        result, renders = self._run_counting_renders(worker)

        self.assertEqual(renders, 0)
        self.assertEqual(result, expected)

    MESH: ClassVar[dict[str, str]] = {
        "mgr": "10.13.0.1",
        "wrk": "10.13.0.2",
        "wrk2": "10.13.0.3",
    }

    def _mesh_apps(self, host: str) -> dict:
        return {
            "svc-net-wireguard": {
                "networks": {"interfaces": [{"host": host, "address": self.MESH[host]}]}
            }
        }

    def _mesh_worker(self, *, host: str = "wrk", network_mode: str = "tor") -> dict:
        """A worker with its own mesh interface in ``applications``.

        Args:
            host: the worker's inventory hostname.
            network_mode: the manager's ``NETWORK_MODE``.
        """
        _write_role_config(
            self._tmp, "svc-net-wireguard", {"wireguard": {"enabled": True}}
        )
        worker = self._worker(network_mode=network_mode)
        worker["inventory_hostname"] = host
        worker["applications"] = self._mesh_apps(host)
        worker["hostvars"]["mgr"]["applications"] = self._mesh_apps("mgr")
        return worker

    def _park_manager_carrier(self, worker: dict) -> None:
        worker["hostvars"]["mgr"][APPLICATIONS_RENDERED_FACT] = self._park(
            self._provider_view(worker, applications=self._mesh_apps("mgr"))
        )

    def _park_provider_view(self, worker: dict) -> dict | None:
        return provider_view_carrier(
            worker,
            templar=self.lookup._templar,
            roles_dir=str(self._tmp / "roles"),
        )

    def test_a_mesh_worker_renders_the_provider_view_the_manager_carrier_misses(
        self,
    ) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._mesh_worker()
        expected, _ = self._run_counting_renders(worker)
        worker[APPLICATIONS_RENDERED_FACT] = self._park(worker)
        self._park_manager_carrier(worker)

        result, renders = self._run_counting_renders(worker)

        self.assertEqual(renders, 1)
        self.assertEqual(result, expected)

    def test_a_mesh_worker_reads_the_provider_view_parked_for_it(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._mesh_worker()
        expected, fresh_renders = self._run_counting_renders(worker)
        worker[APPLICATIONS_RENDERED_FACT] = self._park(worker)
        self._park_manager_carrier(worker)
        _reset_cache_for_tests()
        worker[PROVIDER_VIEW_RENDERED_FACT] = self._park_provider_view(worker)

        result, renders = self._run_counting_renders(worker)

        self.assertGreater(fresh_renders, 0)
        self.assertIsNotNone(worker[PROVIDER_VIEW_RENDERED_FACT])
        self.assertEqual(renders, 0)
        for key in RESOLUTION_ORDER:
            self.assertEqual(result[key], expected[key], key)
        self.assertEqual(result, expected)
        self.assertFalse(result["tls"])
        self.assertIsNone(self._park_provider_view(worker))

    def test_a_provider_view_parked_for_another_view_is_never_served(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        worker = self._mesh_worker()
        worker[APPLICATIONS_RENDERED_FACT] = self._park(worker)
        worker[PROVIDER_VIEW_RENDERED_FACT] = self._park_provider_view(worker)
        onion, onion_renders = self._run_counting_renders(worker)
        dual_stack = self._mesh_worker(network_mode="")
        other_worker = self._mesh_worker(host="wrk2")
        expected = {
            "dual_stack": self._run_counting_renders(dual_stack)[0],
            "other_worker": self._run_counting_renders(other_worker)[0],
        }
        stale = {"dual_stack": dual_stack, "other_worker": other_worker}
        for variables in stale.values():
            variables[APPLICATIONS_RENDERED_FACT] = self._park(variables)
            variables[PROVIDER_VIEW_RENDERED_FACT] = worker[PROVIDER_VIEW_RENDERED_FACT]

        results = {name: self._run_counting_renders(v) for name, v in stale.items()}

        self.assertEqual(onion_renders, 0)
        self.assertFalse(onion["tls"])
        for name, (result, renders) in results.items():
            self.assertEqual(renders, 1, name)
            for key in RESOLUTION_ORDER:
                self.assertEqual(result[key], expected[name][key], (name, key))
        self.assertTrue(results["dual_stack"][0]["tls"])

    def test_the_provider_host_and_a_clearnet_provider_park_no_view(self) -> None:
        self._seed(ports=self.STALWART_PORTS)
        provider_host = self._provider_view(
            self._mesh_worker(), applications=self._mesh_apps("mgr")
        )
        clearnet = self._mesh_worker()
        clearnet["groups"] = dict(clearnet["groups"], **{"svc-net-tor": ["other"]})

        with patch.object(
            cache_applications,
            "_render_with_templar",
            wraps=cache_applications._render_with_templar,
        ) as render:
            parked = [self._park_provider_view(v) for v in (provider_host, clearnet)]

        self.assertEqual(parked, [None, None])
        self.assertEqual(render.call_count, 0)


class _RawGetHostvars(dict):
    def __init__(self, templated: dict, raw: dict) -> None:
        super().__init__(templated)
        self._raw = raw

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, _RawGetHostvars)
            and dict.__eq__(self, other)
            and self._raw == other._raw
        )

    def raw_get(self, host: str) -> dict:
        return self._raw[host]


class _DummyTemplar:
    def __init__(self, available_variables: dict[str, str]) -> None:
        self.available_variables = available_variables

    def template(self, value, fail_on_undefined=False):
        if isinstance(value, str):
            rendered = value
            for key, replacement in self.available_variables.items():
                rendered = rendered.replace(f"{{{{ {key} }}}}", str(replacement))
            return rendered
        return value


if __name__ == "__main__":
    unittest.main()
