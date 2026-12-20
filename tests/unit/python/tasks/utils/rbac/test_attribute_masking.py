# covers: ansible.cfg meta/distros.yml plugins/__init__.py plugins/filter/** plugins/lookup/__init__.py plugins/lookup/registry_vendors.py tasks/utils/rbac/members.yml tasks/utils/rbac/sync/collect_role.yml tasks/utils/rbac/sync/register.yml tasks/utils/rbac/users.yml utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/base.py utils/cache/carrier.py utils/cache/hosts.py utils/cache/records.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/distros.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/paths.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/__init__.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/services/registry.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/categories.py utils/roles/dependency_resolver.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/lifecycle.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/security/__init__.py utils/security/engine.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py utils/yaml_bootstrap.py
from __future__ import annotations

import unittest
from itertools import product

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

RECORDS = ("community.general.ldap_search", "ansible.builtin.set_fact")
CARRIERS = {
    "tasks/utils/rbac/members.yml": ("rbac_members_attributes", RECORDS),
    "tasks/utils/rbac/users.yml": ("rbac_users_attributes", RECORDS),
    "tasks/utils/rbac/sync/collect_role.yml": ("rbac_sync_attributes", RECORDS),
    "tasks/utils/rbac/sync/register.yml": (
        "rbac_sync_attributes",
        ("ansible.builtin.command",),
    ),
}


def _carrying_tasks(rel: str, modules: tuple[str, ...]) -> list[dict]:
    return [
        task
        for task in load_yaml_str(read_text(str(PROJECT_ROOT / rel)))
        if any(key in task for key in modules)
    ]


def _masked(task: dict, parameter: str, mask: bool, attributes: list[str]) -> bool:
    templar = Templar(
        loader=DataLoader(),
        variables={"MASK_CREDENTIALS_IN_LOGS": mask, parameter: attributes},
    )
    return templar.template(_trust_as_template(task["no_log"]))


class TestMemberRecordsWithAttributesStayOutOfTheLog(unittest.TestCase):
    def test_every_task_that_carries_members_is_masked_by_its_attributes(self) -> None:
        for rel, (parameter, modules) in CARRIERS.items():
            tasks = _carrying_tasks(rel, modules)
            self.assertTrue(tasks, rel)
            for task, (mask, attributes) in product(
                tasks, product((True, False), ([], ["street"]))
            ):
                with self.subTest(
                    file=rel, task=task["name"], mask=mask, attributes=attributes
                ):
                    self.assertIn("no_log", task)
                    self.assertIs(
                        _masked(task, parameter, mask, attributes),
                        mask or bool(attributes),
                    )


if __name__ == "__main__":
    unittest.main()
