# covers: ansible.cfg group_vars/all/01_modes.yml meta/distros.yml plugins/filter/** plugins/lookup/registry_vendors.py utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/hosts.py utils/cache/records.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/dependency_resolver.py utils/roles/lifecycle.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py
import argparse
import unittest
from typing import Any, ClassVar

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from cli.administration.deploy.dedicated import modes
from cli.administration.deploy.dedicated.paths import MODES_FILE
from utils.cache.yaml import load_yaml_any


class TestModeValidate(unittest.TestCase):
    spec: ClassVar[dict[str, Any]]
    parser: ClassVar[argparse.ArgumentParser]

    @classmethod
    def setUpClass(cls):
        cls.parser = argparse.ArgumentParser()
        cls.spec = modes.add_dynamic_mode_args(
            cls.parser, modes.load_modes_from_yaml(MODES_FILE)
        )

    def _resolve(self, *argv: str) -> dict[str, Any]:
        return modes.build_modes_from_args(self.spec, self.parser.parse_args(argv))

    def _default_validate(self, debug: bool) -> bool:
        variables = {
            key: trust_as_template(value) if isinstance(value, str) else value
            for key, value in load_yaml_any(MODES_FILE).items()
        }
        variables["DEBUG"] = debug
        templar = Templar(loader=DataLoader(), variables=variables)
        return templar.evaluate_conditional(trust_as_template("VALIDATE | bool"))

    def test_the_playbook_default_follows_debug(self):
        self.assertIs(load_yaml_any(MODES_FILE)["DEBUG"], False)
        self.assertIs(self._default_validate(debug=False), False)
        self.assertIs(self._default_validate(debug=True), True)

    def test_no_flag_leaves_the_playbook_default(self):
        self.assertNotIn("VALIDATE", self._resolve())

    def test_validate_false_reaches_the_playbook(self):
        self.assertIs(self._resolve("--validate", "false")["VALIDATE"], False)

    def test_validate_true_reaches_the_playbook(self):
        self.assertIs(self._resolve("--validate", "true")["VALIDATE"], True)


if __name__ == "__main__":
    unittest.main()
