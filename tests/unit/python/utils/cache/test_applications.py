# covers: ansible.cfg meta/categories.yml meta/distros.yml roles/**
"""Focused unit tests for ``utils.cache.applications``.

Pins the public API (`get_application_defaults`, `get_variants`,
`get_merged_applications`) plus the cache invariants (per-roles_dir
keying, deep-copy on read), and the strict ansible-free import-time
contract that the GitHub Actions runner-host CLI path depends on.

The matrix-deploy variants loader is exhaustively covered in
test_variants.py; this file owns the module-API contract.
"""

from __future__ import annotations

import tempfile
import textwrap
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.parsing.vault import (
    EncryptedString,
    VaultLib,
    VaultSecret,
    VaultSecretsContext,
)
from ansible.template import Templar

from tests.utils.cross_app_templar import CrossAppTemplar
from utils.cache import applications as cache_apps
from utils.cache.carrier import (
    APPLICATIONS_RENDERED_FACT,
    CarrierInvisibleError,
    merged_applications_cache_key,
)
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_DIR_META_ADDONS,
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_MCP,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
    ROLE_FILE_META_VARIANTS,
    ROLE_FILE_META_VOLUMES,
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def _seed_minimal_roles(tmp: Path) -> Path:
    """Create a minimal `<tmp>/roles/web-app-foo/meta/...` tree
    so applications/variants can resolve a real role.
    """
    roles = tmp / "roles"
    role = roles / "web-app-foo"
    _write(
        role / ROLE_FILE_META_SERVICES,
        """
        foo:
          image: foo
          version: latest
        """,
    )
    _write(
        role / ROLE_FILE_META_USERS,
        """
        administrator: {}
        """,
    )
    return roles


class TestGetApplicationDefaults(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_returns_dict_per_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertIn("web-app-foo", defaults)
            self.assertIn("services", defaults["web-app-foo"])

    def test_caches_per_roles_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            first = cache_apps.get_application_defaults(roles_dir=roles)
            first["web-app-foo"]["mutated"] = True
            second = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertNotIn("mutated", second["web-app-foo"])

    def test_users_block_rewritten_to_lookup_jinja(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            users = defaults["web-app-foo"]["users"]
            self.assertEqual(
                users["administrator"],
                "{{ lookup('users', 'administrator') }}",
            )


class TestGetCanonicalVolumes(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_forces_rebuild_when_registry_empty(self):
        cache_apps._CANONICAL_VOLUMES_BY_ROLE.clear()
        self.assertIn(
            "ollama_models",
            cache_apps.get_canonical_volumes("svc-ai-ollama"),
        )

    def test_warm_defaults_cache_does_not_mask_empty_registry(self):
        cache_apps.get_application_defaults()
        cache_apps._CANONICAL_VOLUMES_BY_ROLE.clear()
        self.assertIn(
            "ollama_models",
            cache_apps.get_canonical_volumes("svc-ai-ollama"),
        )


class TestGetVariants(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_returns_single_variant_when_no_meta_variants_yml(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variants = cache_apps.get_variants(roles_dir=roles)
            self.assertEqual(len(variants["web-app-foo"]), 1)

    def test_returns_multiple_variants_when_meta_variants_yml_lists_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_VARIANTS,
                """
                - {}
                - services:
                    foo:
                      image: foo-alt
                """,
            )
            variants = cache_apps.get_variants(roles_dir=roles)
            self.assertEqual(len(variants["web-app-foo"]), 2)
            self.assertEqual(
                variants["web-app-foo"][0]["services"]["foo"]["image"],
                "foo",
            )
            self.assertEqual(
                variants["web-app-foo"][1]["services"]["foo"]["image"],
                "foo-alt",
            )

    def test_caches_per_roles_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            first = cache_apps.get_variants(roles_dir=roles)
            first["web-app-foo"][0]["mutated"] = True
            second = cache_apps.get_variants(roles_dir=roles)
            self.assertNotIn("mutated", second["web-app-foo"][0])


class TestGetVariantOverridesOnly(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_returns_single_empty_override_when_no_meta_variants_yml(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            overrides = cache_apps.get_variant_overrides_only(roles_dir=roles)
            self.assertEqual(overrides["web-app-foo"], [{}])

    def test_returns_raw_overrides_without_base_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_VARIANTS,
                """
                - {}
                - services:
                    foo:
                      image: foo-alt
                """,
            )
            overrides = cache_apps.get_variant_overrides_only(roles_dir=roles)
            self.assertEqual(overrides["web-app-foo"][0], {})
            self.assertEqual(
                overrides["web-app-foo"][1],
                {"services": {"foo": {"image": "foo-alt"}}},
            )

    def test_caches_per_roles_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            first = cache_apps.get_variant_overrides_only(roles_dir=roles)
            first["web-app-foo"][0]["mutated"] = True
            second = cache_apps.get_variant_overrides_only(roles_dir=roles)
            self.assertNotIn("mutated", second["web-app-foo"][0])


class TestBuildRoleBaseConfig(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_empty_meta_yields_empty_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            role = Path(tmp) / "roles" / "web-app-empty"
            (role / "meta").mkdir(parents=True)
            self.assertEqual(
                cache_apps._build_role_base_config(role, role.parent),
                {},
            )


class TestIndexedLocalNetwork(unittest.TestCase):
    MOVED_POOL = "10.64.0.0/12"

    def setUp(self) -> None:
        _reset_cache_for_tests()

    def _local(self, networks: str, variables: dict | None = None) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(roles / "web-app-foo" / ROLE_FILE_META_NETWORKS, networks)
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
        return merged["web-app-foo"]["networks"]["local"]

    def test_outside_a_play_the_index_takes_its_slot_of_the_shipped_pool(self):
        local = self._local("local:\n  index: 41\n")
        self.assertEqual(local["subnet"], "10.192.41.0/24")
        self.assertEqual(local["index"], 41)

    def test_the_pool_the_play_sets_moves_the_subnet(self):
        local = self._local(
            "local:\n  index: 41\n",
            {"NETWORK_ROLE_INDEX_POOL": self.MOVED_POOL},
        )
        self.assertEqual(local["subnet"], "10.64.41.0/24")

    def test_a_prefixlen_narrows_the_slot(self):
        local = self._local("local:\n  index: 105\n  prefixlen: 28\n")
        self.assertEqual(local["subnet"], "10.192.105.0/28")

    def test_a_resolver_host_follows_the_pool_the_play_sets(self):
        local = self._local(
            "local:\n  index: 208\n  dns_resolver_host: 53\n",
            {"NETWORK_ROLE_INDEX_POOL": self.MOVED_POOL},
        )
        self.assertEqual(local["dns_resolver"], "10.64.208.53")

    def test_an_outside_pool_subnet_stays_literal(self):
        local = self._local(
            "local:\n  subnet: 10.7.7.0/24\n  index: 83\n  outside_pool: true\n",
            {"NETWORK_ROLE_INDEX_POOL": self.MOVED_POOL},
        )
        self.assertEqual(local["subnet"], "10.7.7.0/24")

    def test_an_inventory_index_moves_the_role(self):
        local = self._local(
            "local:\n  index: 41\n",
            {"applications": {"web-app-foo": {"networks": {"local": {"index": 7}}}}},
        )
        self.assertEqual(local["subnet"], "10.192.7.0/24")

    def test_a_reference_pool_without_a_templar_fails_loudly(self):
        with self.assertRaises(ValueError):
            self._local(
                "local:\n  index: 41\n",
                {"NETWORK_ROLE_INDEX_POOL": "{{ NETWORK_PRIVATE_CIDRS.role }}"},
            )

    def test_an_index_outside_the_pool_names_the_role(self):
        with self.assertRaisesRegex(ValueError, "web-app-foo networks.local"):
            self._local("local:\n  index: 4096\n")

    def test_the_defaults_carry_the_index_and_no_subnet(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_NETWORKS, "local:\n  index: 41\n"
            )
            local = cache_apps.get_application_defaults(roles_dir=roles)["web-app-foo"][
                "networks"
            ]["local"]
        self.assertEqual(local, {"index": 41})

    def test_two_pools_never_share_a_cached_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_NETWORKS, "local:\n  index: 41\n"
            )
            subnets = [
                cache_apps.get_merged_applications(
                    variables={"NETWORK_ROLE_INDEX_POOL": pool},
                    roles_dir=roles,
                    templar=None,
                )["web-app-foo"]["networks"]["local"]["subnet"]
                for pool in ("10.192.0.0/12", self.MOVED_POOL)
            ]
        self.assertEqual(subnets, ["10.192.41.0/24", "10.64.41.0/24"])


class TestAddonsNormalization(unittest.TestCase):
    """Each `meta/addons/<id>.yml` file (root = the addon spec) is loaded into
    `applications.<role>.addons.<id>` with its enable state normalised: the
    loader is the single place that resolves `required`/`enabled` defaults so
    every consumer reads one already-resolved view.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()

    def _addon_file(self, roles: Path, addon_id: str, spec_yaml: str) -> None:
        _write(
            roles / "web-app-foo" / ROLE_DIR_META_ADDONS / f"{addon_id}.yml",
            spec_yaml,
        )

    def _defaults_with_addon(self, tmp: Path, addon_id: str, spec_yaml: str) -> dict:
        roles = _seed_minimal_roles(tmp)
        self._addon_file(roles, addon_id, spec_yaml)
        defaults = cache_apps.get_application_defaults(roles_dir=roles)
        return defaults["web-app-foo"]["addons"]

    def test_required_true_defaults_enabled_true(self):
        with tempfile.TemporaryDirectory() as tmp:
            addons = self._defaults_with_addon(
                Path(tmp),
                "core_module",
                """
                mechanism: module
                source: upstream
                required: true
                """,
            )
            self.assertTrue(addons["core_module"]["enabled"])
            self.assertTrue(addons["core_module"]["required"])

    def test_optional_addon_defaults_enabled_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            addons = self._defaults_with_addon(
                Path(tmp),
                "opt",
                """
                mechanism: plugin
                source: upstream
                """,
            )
            self.assertIs(addons["opt"]["enabled"], False)
            self.assertIs(addons["opt"]["required"], False)

    def test_explicit_enabled_jinja_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            expr = (
                "{{ lookup('config', application_id, 'services.ldap.enabled') | bool }}"
            )
            addons = self._defaults_with_addon(
                Path(tmp),
                "ldapauth",
                f"""
                mechanism: addon
                source: upstream
                enabled: "{expr}"
                bridges:
                  - ldap
                """,
            )
            self.assertEqual(addons["ldapauth"]["enabled"], expr)

    def test_explicit_enabled_false_on_optional_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            addons = self._defaults_with_addon(
                Path(tmp),
                "bridge_net",
                """
                mechanism: bridge
                source: upstream
                required: false
                enabled: false
                """,
            )
            self.assertIs(addons["bridge_net"]["enabled"], False)

    def test_normalization_does_not_corrupt_yaml_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            self._addon_file(
                roles,
                "opt",
                """
                mechanism: plugin
                source: upstream
                """,
            )
            first = cache_apps.get_application_defaults(roles_dir=roles)
            first["web-app-foo"]["addons"]["opt"]["enabled"] = "mutated"
            _reset_cache_for_tests()
            second = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertIs(second["web-app-foo"]["addons"]["opt"]["enabled"], False)


class TestGetMergedApplicationsRespectsOverrides(unittest.TestCase):
    """Smoke test that `get_merged_applications` deep-merges runtime
    `applications` overrides on top of the role defaults. The full
    rendering pipeline (with templar) is covered in test_data.py and
    integration suites; this file pins the contract from the
    applications module's perspective.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_runtime_override_wins_over_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            merged = cache_apps.get_merged_applications(
                variables={
                    "applications": {
                        "web-app-foo": {
                            "services": {"foo": {"image": "override"}},
                        }
                    }
                },
                roles_dir=roles,
                templar=None,
            )
            self.assertEqual(
                merged["web-app-foo"]["services"]["foo"]["image"],
                "override",
            )


class TestEachApplicationRendersWithItsOwnId(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_application_id_in_meta_names_the_role_that_declares_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = Path(tmp) / "roles"
            for role in ("web-app-foo", "web-app-bar"):
                _write(
                    roles / role / ROLE_FILE_META_SERVICES,
                    """
                    probe:
                      owner: "{{ application_id }}"
                    """,
                )
            variables = {"application_id": "web-app-deploying"}
            merged = cache_apps.get_merged_applications(
                variables=variables,
                roles_dir=roles,
                templar=Templar(loader=DataLoader(), variables=variables),
            )
            self.assertEqual(
                {"web-app-foo": "web-app-foo", "web-app-bar": "web-app-bar"},
                {
                    role: merged[role]["services"]["probe"]["owner"]
                    for role in ("web-app-foo", "web-app-bar")
                },
            )


class TestGetMergedApplicationsCarrierFact(unittest.TestCase):
    """The constructor renders once and parks the payload with its cache key in
    `_INFINITO_APPLICATIONS_RENDERED`. A worker process whose in-process cache is
    empty serves that payload when the key matches and renders only when it
    does not.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()

    @staticmethod
    def _variables() -> dict:
        return {
            "applications": {
                "web-app-foo": {"services": {"foo": {"image": "override"}}}
            }
        }

    def test_matching_key_serves_the_carried_payload_without_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variables = self._variables()
            key = merged_applications_cache_key(variables, roles_dir=roles)
            carried = {"web-app-foo": {"carried": True}}
            variables[APPLICATIONS_RENDERED_FACT] = {
                "key": [key[0], list(key[1])],
                "applications": carried,
            }
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)

    def test_stale_key_falls_back_to_a_fresh_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variables = self._variables()
            key = merged_applications_cache_key(variables, roles_dir=roles)
            variables[APPLICATIONS_RENDERED_FACT] = {
                "key": [key[0], ["stale"] * len(key[1])],
                "applications": {"web-app-foo": {"carried": True}},
            }
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertNotIn("carried", merged["web-app-foo"])
            self.assertEqual(
                merged["web-app-foo"]["services"]["foo"]["image"], "override"
            )

    def test_a_changed_tokens_file_keeps_the_carrier(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            tokens = Path(tmp) / "tokens.yml"
            tokens.write_text("{}\n", encoding="utf-8")
            variables = self._variables()
            variables["FILE_TOKENS"] = str(tokens)
            key = merged_applications_cache_key(variables, roles_dir=roles)
            carried = {"web-app-foo": {"carried": True}}
            variables[APPLICATIONS_RENDERED_FACT] = {
                "key": [key[0], list(key[1])],
                "applications": carried,
            }
            tokens.write_text(
                "users: {no-reply: {tokens: {web-app-stalwart: minted}}}\n",
                encoding="utf-8",
            )
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)

    def _park_from_the_tokens_file(self, tmp: Path, token: str) -> tuple:
        roles = _seed_minimal_roles(tmp)
        tokens = tmp / "tokens.yml"
        tokens.write_text(
            f"users: {{no-reply: {{tokens: {{web-app-stalwart: {token}}}}}}}\n",
            encoding="utf-8",
        )
        variables = self._variables()
        variables["FILE_TOKENS"] = str(tokens)
        key = merged_applications_cache_key(variables, roles_dir=roles)
        carried = {"web-app-foo": {"carried": True}}
        variables[APPLICATIONS_RENDERED_FACT] = {
            "key": [key[0], list(key[1])],
            "applications": carried,
        }
        return roles, variables, carried

    def test_the_store_fact_with_the_file_tokens_keeps_the_carrier(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles, variables, carried = self._park_from_the_tokens_file(
                Path(tmp), "minted"
            )
            variables["sys_token_store_users"] = {
                "no-reply": {"tokens": {"web-app-stalwart": "minted"}}
            }
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)

    def test_the_store_fact_with_other_tokens_than_the_file_keeps_the_carrier(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            roles, variables, carried = self._park_from_the_tokens_file(
                Path(tmp), "minted"
            )
            variables["sys_token_store_users"] = {
                "no-reply": {"tokens": {"web-app-stalwart": "rotated"}}
            }
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)

    def test_a_changed_store_fact_keeps_the_carrier(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variables = self._variables()
            variables["sys_token_store_users"] = {}
            key = merged_applications_cache_key(variables, roles_dir=roles)
            carried = {"web-app-foo": {"carried": True}}
            variables[APPLICATIONS_RENDERED_FACT] = {
                "key": [key[0], list(key[1])],
                "applications": carried,
            }
            variables["sys_token_store_users"] = {
                "no-reply": {"tokens": {"web-app-stalwart": "minted"}}
            }
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)

    def test_malformed_carrier_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            for carrier in ("not-a-mapping", {"key": "x", "applications": {}}, {}):
                _reset_cache_for_tests()
                variables = self._variables()
                variables[APPLICATIONS_RENDERED_FACT] = carrier
                merged = cache_apps.get_merged_applications(
                    variables=variables, roles_dir=roles, templar=None
                )
                self.assertEqual(
                    merged["web-app-foo"]["services"]["foo"]["image"], "override"
                )

    def test_a_carrier_parked_only_in_the_fact_cache_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variables = self._variables()
            key = merged_applications_cache_key(variables, roles_dir=roles)
            variables["ansible_facts"] = {
                APPLICATIONS_RENDERED_FACT: {
                    "key": [key[0], list(key[1])],
                    "applications": {"web-app-foo": {"carried": True}},
                }
            }
            with self.assertRaises(CarrierInvisibleError):
                cache_apps.get_merged_applications(
                    variables=variables, roles_dir=roles, templar=None
                )

    def test_a_carrier_visible_as_a_variable_ignores_the_fact_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            variables = self._variables()
            key = merged_applications_cache_key(variables, roles_dir=roles)
            carried = {"web-app-foo": {"carried": True}}
            carrier = {"key": [key[0], list(key[1])], "applications": carried}
            variables[APPLICATIONS_RENDERED_FACT] = carrier
            variables["ansible_facts"] = {APPLICATIONS_RENDERED_FACT: carrier}
            merged = cache_apps.get_merged_applications(
                variables=variables, roles_dir=roles, templar=None
            )
            self.assertIs(merged, carried)


class TestNestedLookupsReuseTheUnrenderedView(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_nested_calls_during_one_render_build_the_defaults_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_SERVICES,
                """
                foo:
                  image: "pre-{{ nested }}"
                  version: "v-{{ nested }}"
                """,
            )
            variables = {
                "applications": {
                    "web-app-foo": {"volumes": {"data": {"type": "volume"}}}
                }
            }
            nested_views = []

            class _NestingTemplar:
                def __init__(self) -> None:
                    self.available_variables: dict = {}

                def template(self, value, **_kwargs):
                    nested_views.append(
                        cache_apps.get_merged_applications(
                            variables=self.available_variables,
                            roles_dir=roles,
                            templar=self,
                        )
                    )
                    return "rendered"

            with mock.patch.object(
                cache_apps,
                "get_application_defaults",
                wraps=cache_apps.get_application_defaults,
            ) as defaults:
                rendered = cache_apps.get_merged_applications(
                    variables=variables, roles_dir=roles, templar=_NestingTemplar()
                )

            self.assertEqual(defaults.call_count, 1)
            self.assertGreaterEqual(len(nested_views), 2)
            self.assertTrue(all(view is nested_views[0] for view in nested_views))
            self.assertIn("volumes", nested_views[0]["web-app-foo"])
            self.assertEqual(
                rendered["web-app-foo"]["services"]["foo"]["image"], "rendered"
            )

    def test_a_nested_lookup_reads_an_inventory_vault_value_as_plaintext(self):
        secrets = [("default", VaultSecret(b"unit-test-vault-password"))]
        ciphertext = VaultLib(secrets).encrypt("a/b+c=d").decode()
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_SERVICES,
                """
                foo:
                  image: "pre-{{ nested }}"
                """,
            )
            variables = {
                "applications": {
                    "web-app-foo": {
                        "secrets": {
                            "credentials": {
                                "key": EncryptedString(ciphertext=ciphertext)
                            }
                        }
                    }
                }
            }
            nested_views = []

            class _NestingTemplar:
                def __init__(self) -> None:
                    self.available_variables: dict = {}

                def template(self, value, **_kwargs):
                    nested_views.extend(
                        cache_apps.get_merged_applications(
                            variables=scope, roles_dir=roles, templar=self
                        )
                        for scope in (
                            self.available_variables,
                            {**self.available_variables, "DOMAIN_PRIMARY": "other"},
                        )
                    )
                    return "rendered"

            with mock.patch.object(
                VaultSecretsContext, "_current", VaultSecretsContext(secrets)
            ):
                cache_apps.get_merged_applications(
                    variables=variables, roles_dir=roles, templar=_NestingTemplar()
                )

            self.assertGreaterEqual(len(nested_views), 2)
            for view in nested_views:
                key = view["web-app-foo"]["secrets"]["credentials"]["key"]
                self.assertIsInstance(key, str)
                self.assertEqual("a/b+c=d", key)


class TestRecursiveMetaWalk(unittest.TestCase):
    """`_build_role_base_config` walks the whole `meta/` tree: every
    `meta/**/*.yml` lands at the matching nested path under
    `applications.<app>` (the live `meta/addons/` case plus any deeper
    nesting), while `main.yml`/`variants.yml` stay out as build mechanism.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_nested_dirs_map_to_nested_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            role = roles / "web-app-foo"
            _write(role / "meta" / "extra" / "widget.yml", "color: blue\n")
            _write(role / "meta" / "a" / "b" / "c.yml", "deep: true\n")
            cfg = cache_apps.get_application_defaults(roles_dir=roles)["web-app-foo"]
            self.assertEqual(cfg["extra"]["widget"], {"color": "blue"})
            self.assertEqual(cfg["a"]["b"]["c"], {"deep": True})

    def test_main_and_variants_yml_stay_out_of_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            role = roles / "web-app-foo"
            _write(role / ROLE_FILE_META_MAIN, "galaxy_info:\n  description: x\n")
            _write(role / ROLE_FILE_META_VARIANTS, "- services: {foo: {image: alt}}\n")
            cfg = cache_apps.get_application_defaults(roles_dir=roles)["web-app-foo"]
            self.assertNotIn("main", cfg)
            self.assertNotIn("variants", cfg)


class TestVolumesFoldedRawIntoMerged(unittest.TestCase):
    """`get_merged_applications` re-attaches the raw `meta/volumes.yml` subtree
    onto `applications.<app>.volumes` AFTER the templar render, so the merged
    SPOT carries volumes with their Jinja `source:` strings unrendered.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()

    def test_volumes_present_and_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            _write(
                roles / "web-app-foo" / ROLE_FILE_META_VOLUMES,
                """
                data:
                  type: volume
                  source: "{{ lookup('container', 'web-app-foo', 'x') }}"
                """,
            )
            merged = cache_apps.get_merged_applications(
                variables={}, roles_dir=roles, templar=None
            )
            vols = merged["web-app-foo"]["volumes"]
            self.assertEqual(
                vols["data"]["source"],
                "{{ lookup('container', 'web-app-foo', 'x') }}",
            )

    def test_volumes_absent_when_role_has_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            merged = cache_apps.get_merged_applications(
                variables={}, roles_dir=roles, templar=None
            )
            self.assertNotIn("volumes", merged["web-app-foo"])


class TestDeriveMcpPresence(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()

    @staticmethod
    def _seed_pair(tmp: Path) -> Path:
        roles = tmp / "roles"
        _write(
            roles / "web-app-prov" / ROLE_FILE_META_SERVICES,
            """
            prov:
              image: prov
              version: latest
            cons:
              mcp_consumer: true
            """,
        )
        _write(
            roles / "web-app-prov" / ROLE_FILE_META_MCP,
            """
            direction: server
            """,
        )
        _write(
            roles / "web-app-cons" / ROLE_FILE_META_SERVICES,
            """
            cons:
              image: cons
              version: latest
              mcp_consumer: true
            """,
        )
        _write(
            roles / "web-app-cons" / ROLE_FILE_META_MCP,
            """
            direction: client
            """,
        )
        return roles

    def test_provider_resolves_to_its_admitted_consumers(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertEqual(
                defaults["web-app-prov"]["mcp"]["enabled"],
                "{{ 'web-app-cons' in group_names }}",
            )
            self.assertEqual(
                defaults["web-app-prov"]["mcp"]["shared"],
                defaults["web-app-prov"]["mcp"]["enabled"],
            )

    def test_provider_that_excludes_its_only_consumer_resolves_to_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            _write(
                roles / "web-app-prov" / ROLE_FILE_META_SERVICES,
                """
                prov:
                  image: prov
                  version: latest
                cons:
                  mcp_consumer: false
                """,
            )
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertIs(defaults["web-app-prov"]["mcp"]["enabled"], False)

    def test_configured_value_wins_over_the_derivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            _write(
                roles / "web-app-prov" / ROLE_FILE_META_MCP,
                """
                direction: server
                enabled: false
                shared: false
                """,
            )
            defaults = cache_apps.get_application_defaults(roles_dir=roles)
            self.assertIs(defaults["web-app-prov"]["mcp"]["enabled"], False)

    def test_every_variant_carries_the_derived_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            _write(
                roles / "web-app-prov" / ROLE_FILE_META_VARIANTS,
                """
                - {}
                - services:
                    prov:
                      image: prov-alt
                """,
            )
            variants = cache_apps.get_variants(roles_dir=roles)["web-app-prov"]
            self.assertEqual(len(variants), 2)
            for variant in variants:
                self.assertEqual(
                    variant["mcp"]["enabled"],
                    "{{ 'web-app-cons' in group_names }}",
                )

    def test_derivation_leaves_the_yaml_cache_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            mcp_path = roles / "web-app-prov" / ROLE_FILE_META_MCP
            cache_apps.get_application_defaults(roles_dir=roles)
            raw = load_yaml_any(str(mcp_path), default_if_missing={})
            self.assertNotIn("enabled", raw)
            self.assertNotIn("shared", raw)

    def test_variant_override_wins_over_the_derivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = self._seed_pair(Path(tmp))
            _write(
                roles / "web-app-prov" / ROLE_FILE_META_VARIANTS,
                """
                - {}
                - mcp:
                    enabled: false
                    shared: false
                """,
            )
            variants = cache_apps.get_variants(roles_dir=roles)["web-app-prov"]
            self.assertEqual(
                variants[0]["mcp"]["enabled"],
                "{{ 'web-app-cons' in group_names }}",
            )
            self.assertIs(variants[1]["mcp"]["enabled"], False)


class TestGetMergedApplicationsMemoisesTheGuardedPath(unittest.TestCase):
    """A re-entrant call returns before the main cache is written, because its
    payload carries no users and keeps its volumes. It is memoised on the
    render guard instead, or one template render rebuilds the payload for
    every ``lookup('applications')`` it makes.
    """

    def setUp(self) -> None:
        _reset_cache_for_tests()
        cache_apps._RENDER_GUARD.applications = False
        cache_apps._RENDER_GUARD.nested_payloads = {}
        self.addCleanup(setattr, cache_apps._RENDER_GUARD, "applications", False)
        self.addCleanup(setattr, cache_apps._RENDER_GUARD, "nested_payloads", {})

    def _merged(self, roles):
        return cache_apps.get_merged_applications(
            variables={}, roles_dir=roles, templar=None
        )

    def test_a_re_entrant_call_serves_the_payload_it_already_built(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            cache_apps._RENDER_GUARD.applications = True

            first = self._merged(roles)
            second = self._merged(roles)

            self.assertIs(first, second)

    def test_the_memo_does_not_outlive_the_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            cache_apps._RENDER_GUARD.applications = True
            guarded = self._merged(roles)

            cache_apps._RENDER_GUARD.applications = False
            cache_apps._RENDER_GUARD.nested_payloads = {}
            _reset_cache_for_tests()
            after = self._merged(roles)

            self.assertIsNot(guarded, after)

    def test_the_guarded_payload_never_reaches_the_main_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            roles = _seed_minimal_roles(Path(tmp))
            cache_apps._RENDER_GUARD.applications = True
            before = set(cache_apps._MERGED_APPLICATIONS_CACHE)

            self._merged(roles)

            self.assertEqual(set(cache_apps._MERGED_APPLICATIONS_CACHE), before)


_CROSS_APP_SCOPE = {"DOMAIN_PRIMARY": "example.org"}

_CROSS_APP_SERVICES = {
    "web-app-a": {
        "api": {"host": "api.example.org", "owner": "web-app-a", "label": "one"}
    },
    "web-app-b": {"client": {"target": "api.example.org", "owner": "web-app-b"}},
}


def _seed_cross_app_roles(tmp: Path) -> Path:
    roles = tmp / "roles"
    _write(
        roles / "web-app-a" / ROLE_FILE_META_SERVICES,
        """
        api:
          host: "api.{{ DOMAIN_PRIMARY }}"
          owner: "{{ application_id }}"
          label: "{{ SOFTWARE }}"
        """,
    )
    _write(
        roles / "web-app-b" / ROLE_FILE_META_SERVICES,
        """
        client:
          target: "{{ ref web-app-a services.api.host }}"
          owner: "{{ application_id }}"
        """,
    )
    return roles


class TestLazyApplications(unittest.TestCase):
    def setUp(self) -> None:
        _reset_cache_for_tests()
        self.addCleanup(_reset_cache_for_tests)
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.roles = _seed_cross_app_roles(Path(tmpdir.name))

    def _templar(self) -> CrossAppTemplar:
        return CrossAppTemplar(self.roles, {"SOFTWARE": "one"})

    def _lazy(self, templar: CrossAppTemplar, scope: dict | None = None):
        return cache_apps.get_lazy_applications(
            variables=dict(scope or _CROSS_APP_SCOPE),
            roles_dir=self.roles,
            templar=templar,
        )

    def _spy(self):
        return mock.patch.object(
            cache_apps,
            "_render_with_templar",
            wraps=cache_apps._render_with_templar,
        )

    def test_reading_one_application_renders_only_that_application(self):
        templar = self._templar()
        with self._spy() as spy:
            services = self._lazy(templar)["web-app-a"]["services"]
        self.assertEqual(services, _CROSS_APP_SERVICES["web-app-a"])
        self.assertEqual(
            [call.kwargs["variables"]["application_id"] for call in spy.call_args_list],
            ["web-app-a"],
        )
        self.assertEqual({app for app, _ in templar.rendered}, {"web-app-a"})

    def test_a_cross_application_read_renders_only_the_reading_application(self):
        templar = self._templar()
        with self._spy() as spy:
            target = self._lazy(templar)["web-app-b"]["services"]["client"]["target"]
        self.assertEqual(target, "api.example.org")
        self.assertEqual(
            [call.kwargs["variables"]["application_id"] for call in spy.call_args_list],
            ["web-app-b"],
        )

    def test_reading_one_at_a_time_equals_the_full_render(self):
        full = cache_apps.get_merged_applications(
            variables=dict(_CROSS_APP_SCOPE),
            roles_dir=self.roles,
            templar=self._templar(),
        )
        self.assertIsInstance(full, dict)
        self.assertEqual(
            {app: config["services"] for app, config in full.items()},
            _CROSS_APP_SERVICES,
        )
        _reset_cache_for_tests()
        lazy = self._lazy(self._templar())
        self.assertIsInstance(lazy, cache_apps.LazyApplications)
        self.assertEqual(sorted(lazy), sorted(full))
        self.assertEqual({app: lazy[app] for app in sorted(lazy, reverse=True)}, full)

    def test_the_full_render_serves_the_applications_already_read(self):
        lazy = self._lazy(self._templar())
        first = lazy["web-app-b"]
        full = cache_apps.get_merged_applications(
            variables=dict(_CROSS_APP_SCOPE),
            roles_dir=self.roles,
            templar=self._templar(),
        )
        self.assertIs(full["web-app-b"], first)
        self.assertIs(full, lazy.materialize())

    def test_changed_variables_render_their_own_payload(self):
        templar = self._templar()

        def target(scope: dict) -> object:
            return self._lazy(templar, scope)["web-app-b"]["services"]["client"][
                "target"
            ]

        self.assertEqual(target({"DOMAIN_PRIMARY": "a.example"}), "api.a.example")
        self.assertEqual(target({"DOMAIN_PRIMARY": "b.example"}), "api.b.example")
        pinned = {
            "DOMAIN_PRIMARY": "a.example",
            "applications": {
                "web-app-a": {"services": {"api": {"host": "pinned.example"}}}
            },
        }
        self.assertEqual(target(pinned), "pinned.example")
        with self._spy() as spy:
            self.assertEqual(target({"DOMAIN_PRIMARY": "a.example"}), "api.a.example")
        self.assertEqual(spy.call_count, 0)

    def test_a_later_read_renders_with_the_scope_of_the_creating_call(self):
        templar = self._templar()
        lazy = self._lazy(templar)
        templar.available_variables = {"SOFTWARE": "two"}
        self.assertEqual(lazy["web-app-a"]["services"]["api"]["label"], "one")
        self.assertEqual(templar.available_variables, {"SOFTWARE": "two"})

    def test_a_view_renders_only_the_paths_it_names(self):
        templar = self._templar()
        view = cache_apps.get_merged_applications(
            variables=dict(_CROSS_APP_SCOPE),
            roles_dir=self.roles,
            templar=templar,
            paths=(("services", "api"),),
        )
        self.assertEqual(
            view,
            {
                "web-app-a": {
                    "services": {"api": _CROSS_APP_SERVICES["web-app-a"]["api"]}
                },
                "web-app-b": {"services": {}},
            },
        )
        self.assertNotIn(
            "{{ ref web-app-a services.api.host }}",
            [text for _, text in templar.rendered],
        )


if __name__ == "__main__":
    unittest.main()
