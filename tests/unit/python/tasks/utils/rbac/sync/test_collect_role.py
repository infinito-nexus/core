# covers: ansible.cfg meta/distros.yml plugins/__init__.py plugins/filter/** plugins/lookup/__init__.py plugins/lookup/registry_vendors.py tasks/utils/rbac/sync/collect_role.yml tasks/utils/rbac/users.yml utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/base.py utils/cache/carrier.py utils/cache/files.py utils/cache/gitignore.py utils/cache/hosts.py utils/cache/records.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/cache/yaml.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/distros.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/paths.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/__init__.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/services/registry.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/categories.py utils/roles/custom.py utils/roles/dependency_resolver.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/lifecycle.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/security/__init__.py utils/security/engine.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py utils/yaml_bootstrap.py
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.templating.ansible import _trust_as_template

TASKS = PROJECT_ROOT / "tasks/utils/rbac/sync/collect_role.yml"
USERS = PROJECT_ROOT / "tasks/utils/rbac/users.yml"
HOOK = "web-app-erpnext"
MAPPED_GROUP = "/roles/web-app-consumer/auditor"
TENANT_GROUP = "/roles/web-app-consumer/t.example/auditor"


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(TASKS), trusted_as_template=True)


def _index(predicate) -> int:
    return next(index for index, task in enumerate(_tasks()) if predicate(task))


def _render(expression: str, role: str):
    templar = Templar(
        loader=DataLoader(),
        variables={"rbac_sync_role": role, "rbac_sync_application_id": HOOK},
    )
    return templar.template(_trust_as_template(expression))


def _check():
    return _tasks()[_index(lambda task: "ansible.builtin.assert" in task)]


def _members_vars():
    return _tasks()[_index(lambda task: "members.yml" in str(task))]["vars"]


def _group(role: str) -> tuple[str, str]:
    members = _members_vars()
    return (
        _render(members["rbac_members_application_id"], role),
        _render(members["rbac_members_role"], role),
    )


def _passes(role: str) -> bool:
    check = _check()
    if not _render("{{ " + check["when"] + " }}", role):
        return True
    return all(
        _render("{{ " + condition + " }}", role)
        for condition in check["ansible.builtin.assert"]["that"]
    )


class TestCollectRole(unittest.TestCase):
    def test_a_role_name_is_a_role_of_the_hooks_application(self) -> None:
        self.assertEqual(_group("manager"), (HOOK, "manager"))
        self.assertTrue(_passes("manager"))

    def test_a_group_path_names_a_role_of_another_application(self) -> None:
        for path in (MAPPED_GROUP, "roles/web-app-consumer/auditor/"):
            with self.subTest(path=path):
                self.assertEqual(_group(path), ("web-app-consumer", "auditor"))
                self.assertTrue(_passes(path))

    def test_a_path_of_another_shape_fails_the_check(self) -> None:
        for path in (TENANT_GROUP, "/roles/web-app-consumer"):
            with self.subTest(path=path):
                self.assertFalse(_passes(path))

    def test_the_check_runs_before_the_member_lookup(self) -> None:
        self.assertEqual(
            _group(TENANT_GROUP),
            ("web-app-consumer", "auditor"),
            "the parse alone reads a tenant path as the tenant-less group",
        )
        self.assertLess(
            _index(lambda task: "ansible.builtin.assert" in task),
            _index(lambda task: "members.yml" in str(task)),
        )


def _users_include():
    return _tasks()[_index(lambda task: "users.yml" in str(task))]


def _users_filter(role: str) -> str:
    include = _users_include()
    variables = {
        "rbac_sync_role": role,
        "LDAP": {"USER": {"ATTRIBUTES": {"ID": "uid"}}},
    }
    templar = Templar(loader=DataLoader(), variables=variables)
    holding = templar.template(
        _trust_as_template(include["vars"]["rbac_users_holding"])
    )
    search = DataLoader().load_from_file(str(USERS), trusted_as_template=True)[0]
    filter_templar = Templar(
        loader=DataLoader(), variables={"rbac_users_holding": holding}
    )
    return filter_templar.template(search["community.general.ldap_search"]["filter"])


class TestUsersRoles(unittest.TestCase):
    def test_users_lists_every_account_and_an_attribute_only_its_holders(self) -> None:
        self.assertEqual(_users_filter("@users"), "(uid=*)")
        self.assertEqual(_users_filter("@users:jpegPhoto"), "(jpegPhoto=*)")

    def test_a_users_role_reads_the_accounts_and_never_a_role_group(self) -> None:
        members_when = _tasks()[_index(lambda task: "members.yml" in str(task))]["when"]
        users_when = _users_include()["when"]
        for role, users in (
            ("@users", True),
            ("@users:jpegPhoto", True),
            ("administrator", False),
            (MAPPED_GROUP, False),
        ):
            with self.subTest(role=role):
                self.assertIs(_render("{{ " + users_when + " }}", role), users)
                self.assertIs(_render("{{ " + members_when + " }}", role), not users)


if __name__ == "__main__":
    unittest.main()
