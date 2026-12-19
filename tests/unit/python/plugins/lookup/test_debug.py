# covers: ansible.cfg meta/categories.yml meta/distros.yml plugins/filter/** plugins/lookup/registry_vendors.py roles/sys-svc-compose/vars/main.yml roles/sys-svc-sshd/vars/main.yml roles/web-app-gitea/vars/main.yml utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/carrier.py utils/cache/hosts.py utils/cache/records.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/distros.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/__init__.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/services/registry.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/dependency_resolver.py utils/roles/lifecycle.py utils/roles/meta_lookup.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/security/__init__.py utils/security/engine.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py utils/yaml_bootstrap.py
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from plugins.lookup.debug import LookupModule as DebugLookup
from plugins.lookup.validate import LookupModule as ValidateLookup

LOOKUPS = {"debug": (DebugLookup, "DEBUG"), "validate": (ValidateLookup, "VALIDATE")}


class _Config:
    def __init__(self, applications):
        self.applications = applications
        self.calls = []

    def run(self, terms, variables=None, roles_dir=None):
        self.calls.append(list(terms))
        node = self.applications.get(terms[0])
        if node is None:
            return [terms[2]]
        for key in terms[1].split("."):
            if not isinstance(node, dict) or key not in node:
                return [terms[2]]
            node = node[key]
        return [node]


def _lookup(switch, variables, applications=None, terms=(), templar=None):
    module_class, _ = LOOKUPS[switch]
    module = module_class()
    module._templar = templar
    module._loader = None
    config = _Config(applications or {})
    with mock.patch("plugins.lookup.debug.lookup_loader.get", return_value=config):
        return module.run(list(terms), variables=variables)[0], config


def _overriding(entity, switch, value):
    return {"services": {entity: {switch: {"enabled": value}}}}


class TestModeSwitchLookups(unittest.TestCase):
    def test_an_unset_switch_falls_back_to_the_global(self):
        for switch, (_, name) in LOOKUPS.items():
            for value in (True, False):
                with self.subTest(switch=switch, value=value):
                    result, _ = _lookup(
                        switch, {"application_id": "web-app-gitea", name: value}
                    )
                    self.assertIs(result, value)

    def test_a_set_override_wins_over_the_global_in_both_polarities(self):
        for switch, (_, name) in LOOKUPS.items():
            for value in (True, False):
                with self.subTest(switch=switch, value=value):
                    result, _ = _lookup(
                        switch,
                        {"application_id": "web-app-gitea", name: not value},
                        {"web-app-gitea": _overriding("gitea", switch, value)},
                    )
                    self.assertIs(result, value)

    def test_an_override_of_another_entity_is_not_read(self):
        result, _ = _lookup(
            "debug",
            {"application_id": "web-app-gitea", "DEBUG": False},
            {"web-app-gitea": _overriding("other", "debug", True)},
        )
        self.assertIs(result, False)

    def test_the_switch_path_uses_the_primary_entity(self):
        _, config = _lookup(
            "validate", {"application_id": "sys-svc-compose", "VALIDATE": True}
        )
        self.assertEqual(
            config.calls, [["sys-svc-compose", "services.svc-compose.validate", {}]]
        )

    def test_string_extra_vars_are_booleans(self):
        for switch, (_, name) in LOOKUPS.items():
            for raw, expected in (("true", True), ("false", False), ("False", False)):
                with self.subTest(switch=switch, raw=raw):
                    result, _ = _lookup(
                        switch, {"application_id": "web-app-gitea", name: raw}
                    )
                    self.assertIs(result, expected)

    def test_a_string_override_is_a_boolean(self):
        result, _ = _lookup(
            "debug",
            {"application_id": "web-app-gitea", "DEBUG": True},
            {"web-app-gitea": _overriding("gitea", "debug", "false")},
        )
        self.assertIs(result, False)

    def test_a_templated_global_is_rendered(self):
        variables = {
            "application_id": "web-app-gitea",
            "VALIDATE": trust_as_template("{{ 'true' | bool }}"),
        }
        templar = Templar(loader=DataLoader(), variables=variables)
        result, _ = _lookup("validate", variables, templar=templar)
        self.assertIs(result, True)

    def test_the_term_overrides_application_id(self):
        result, config = _lookup(
            "debug",
            {"application_id": "web-app-gitea", "DEBUG": False},
            {"sys-svc-sshd": _overriding("svc-sshd", "debug", True)},
            terms=("sys-svc-sshd",),
        )
        self.assertIs(result, True)
        self.assertEqual(config.calls[0][0], "sys-svc-sshd")

    def test_neither_term_nor_application_id_fails_naming_the_lookup(self):
        for switch, (_, name) in LOOKUPS.items():
            with (
                self.subTest(switch=switch),
                self.assertRaisesRegex(AnsibleError, rf"lookup\('{switch}'\)"),
            ):
                _lookup(switch, {name: True})

    def test_an_undefined_global_fails(self):
        with self.assertRaisesRegex(AnsibleError, "DEBUG is not defined"):
            _lookup("debug", {"application_id": "web-app-gitea"})

    def test_a_non_boolean_value_fails(self):
        with self.assertRaisesRegex(AnsibleError, "not a boolean"):
            _lookup("debug", {"application_id": "web-app-gitea", "DEBUG": "maybe"})

    def test_a_switch_that_is_no_mapping_fails(self):
        with self.assertRaisesRegex(AnsibleError, "must be a mapping"):
            _lookup(
                "debug",
                {"application_id": "web-app-gitea", "DEBUG": False},
                {"web-app-gitea": {"services": {"gitea": {"debug": True}}}},
            )

    def test_more_than_one_term_fails(self):
        with self.assertRaisesRegex(AnsibleError, "at most one term"):
            _lookup("debug", {"DEBUG": True}, terms=("a", "b"))


if __name__ == "__main__":
    unittest.main()
