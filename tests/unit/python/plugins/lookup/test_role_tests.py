# covers: ansible.cfg meta/distros.yml plugins/filter/** plugins/lookup/registry_vendors.py utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/carrier.py utils/cache/hosts.py utils/cache/records.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/distros.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/__init__.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/services/registry.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/categories.py utils/roles/dependency_resolver.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/lifecycle.py utils/roles/meta_lookup.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/security/__init__.py utils/security/engine.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py utils/yaml_bootstrap.py
"""Unit tests for the `role_tests` lookup plugin.

Pins the contract: two terms (application_id, dotted path), values read
from ``roles/<application_id>/meta/tests.yml`` under ``playbook_dir``,
missing file/key falls back to the ``default`` kwarg.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from plugins.lookup.role_tests import LookupModule
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_TESTS

RUN_AFTER_EXPRESSION = "{{ invokables | difference([application_id]) }}"


class TestRoleTestsLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        tests_yml = cls.root / "roles" / "svc-runner" / ROLE_FILE_META_TESTS
        tests_yml.parent.mkdir(parents=True)
        dump_yaml(
            tests_yml,
            {
                "cli": {"timeout": 9000},
                "playwright": {"run_after": RUN_AFTER_EXPRESSION},
            },
        )

    def test_a_jinja_value_renders_with_the_queried_role_as_application_id(self):
        variables = {
            "playbook_dir": str(self.root),
            "application_id": "web-app-caller",
            "invokables": ["svc-runner", "web-app-caller", "web-app-x"],
        }
        lookup = LookupModule(
            loader=DataLoader(),
            templar=Templar(loader=DataLoader(), variables=variables),
        )
        [rendered] = lookup.run(
            ["svc-runner", "playwright.run_after"], variables=variables
        )
        self.assertEqual(sorted(rendered), ["web-app-caller", "web-app-x"])

    def test_a_jinja_value_stays_raw_without_a_templar(self):
        self.assertEqual(
            self._run(["svc-runner", "playwright.run_after"]), [RUN_AFTER_EXPRESSION]
        )

    def _run(self, terms, **kwargs):
        return LookupModule().run(
            terms, variables={"playbook_dir": str(self.root)}, **kwargs
        )

    def test_reads_dotted_value(self):
        self.assertEqual(self._run(["svc-runner", "cli.timeout"]), [9000])

    def test_missing_key_returns_default(self):
        self.assertEqual(self._run(["svc-runner", "cli.missing"], default=3600), [3600])

    def test_missing_file_returns_default(self):
        self.assertEqual(self._run(["web-app-x", "cli.timeout"], default=""), [""])

    def test_missing_default_is_none(self):
        self.assertEqual(self._run(["web-app-x", "cli.timeout"]), [None])

    def test_requires_two_terms(self):
        with self.assertRaises(AnsibleError):
            self._run(["svc-runner"])
        with self.assertRaises(AnsibleError):
            self._run(["svc-runner", "cli.timeout", "extra"])

    def test_requires_playbook_dir(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run(["svc-runner", "cli.timeout"], variables={})


if __name__ == "__main__":
    unittest.main()
